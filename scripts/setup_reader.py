"""Create or refresh the application's read-only role and grant it the selected release schema."""

import argparse
import json
import re
import sys
from contextlib import closing
from pathlib import Path

for _entry in (str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)
from backend import vocab
from import_core import require
from import_vastbase import connection

CONNECT_KEYS = vocab.CONNECT_KEYS
config_path = vocab.config_path

WRITE_PRIVILEGES = "INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"


def reader_settings(path, admin):
    require(path.is_file(), f"Missing reader config: {path.name}")
    try:
        reader = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError(f"Invalid JSON in {path.name}") from None
    require(isinstance(reader, dict) and {"host", "port", "dbname", "user"} <= reader.keys(),
            "Reader config requires host, port, dbname, user")
    require(not reader.keys() - set(CONNECT_KEYS), "Unknown reader config keys")
    require(re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", str(reader.get("user", ""))),
            "Reader config requires a lowercase role name")
    require(isinstance(reader.get("password"), str) and reader["password"].strip() and
            reader["password"] != "REPLACE_IN_PRIVATE_CONFIG", "Reader config requires a password")
    require(reader["user"] != admin.get("user"), "Reader must be a different role from the import account")
    return reader


def plan_reader(db, reader, schemas, dedicated=False):
    """Read-only preflight. Existing logins must prove ownership before any grants."""
    name = reader["user"]
    with db.cursor() as c:
        c.execute("SELECT current_database()")
        dbname = c.fetchone()[0]
        require(dbname == reader["dbname"], "Reader configuration targets a different database")
        c.execute("SELECT shobj_description(oid, 'pg_authid'), rolsuper, rolcreatedb, rolcreaterole, "
                  "EXISTS (SELECT 1 FROM pg_auth_members WHERE member=r.oid OR roleid=r.oid), "
                  "EXISTS (SELECT 1 FROM pg_shdepend WHERE refclassid='pg_authid'::regclass "
                  "AND refobjid=r.oid AND deptype='o') FROM pg_roles r WHERE rolname=%s", (name,))
        row = c.fetchone()
        tag = "QiHuang-KG reader / " + dbname
        for schema in schemas:
            c.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='build'", (schema,))
            require(c.fetchone(), f"Not a release schema: {schema}")
        return dict(database=dbname, role=name, schemas=schemas, action="reuse" if row else "create",
                    managed=bool(row and row[0] == tag), tag=tag, conflicts=bool(row and (any(row[1:]) or
                    row[0] not in (None, tag))), grants=["CONNECT", "USAGE", "SELECT"],
                    public_changes=["REVOKE TEMPORARY on database if required",
                                    "REVOKE CREATE on public if required"] if dedicated else [])


def grant(db, reader, schemas, *, dedicated=False, adopt=False):
    """Only change an account dedicated to this database. Never reset a password or membership."""
    from psycopg2 import sql
    import psycopg2
    plan = plan_reader(db, reader, schemas, dedicated)
    require(not plan["conflicts"], "Role has ownership, memberships, administrative privileges or unrelated metadata")
    name = reader["user"]
    role = sql.Identifier(name)
    database = sql.Identifier(plan["database"])
    verb = plan["action"]
    hardened = []
    with db.cursor() as c:
        if verb == "create":
            c.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %s").format(role),
                      (reader["password"],))
        else:
            require(plan["managed"] or (adopt and name == "qihuang_reader"),
                    "Unmanaged role. Use a new account or explicitly adopt the dedicated qihuang_reader")
            with closing(psycopg2.connect(**reader)) as existing, existing.cursor() as probe:
                probe.execute("SELECT current_user, current_database(), inet_server_addr(), inet_server_port()")
                c.execute("SELECT %s, current_database(), inet_server_addr(), inet_server_port()", (name,))
                require(probe.fetchone() == c.fetchone(), "Existing role credentials target a different server")
            c.execute("SELECT * FROM pg_roles WHERE rolname=%s", (name,))
            attrs = dict(zip((d[0] for d in c.description), c.fetchone()))
            require(not (attrs.get("rolreplication") or attrs.get("rolbypassrls")), "Role has extra privileges")
        if not plan["managed"]:
            c.execute(sql.SQL("COMMENT ON ROLE {} IS %s").format(role), (plan["tag"],))
        c.execute(sql.SQL("ALTER ROLE {} IN DATABASE {} SET default_transaction_read_only = on").format(role, database))
        c.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, role))
        c.execute("SELECT has_schema_privilege(%s, 'public', 'CREATE'), "
                  "has_database_privilege(%s, current_database(), 'TEMPORARY')", (name, name))
        create, temp = c.fetchone()
        require(dedicated or not (create or temp),
                "Shared privileges require DBA review. Only use --dedicated on a dedicated database")
        if create:
            c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            hardened.append("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        if temp:
            c.execute(sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(database))
            hardened.append("REVOKE TEMPORARY ON DATABASE FROM PUBLIC")
        tables = 0
        for schema in schemas:
            c.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema=%s AND table_name='build'",
                      (schema,))
            require(c.fetchone()[0] == 1, f"Not a release schema: {schema}")
            target = sql.Identifier(schema)
            c.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(target, role))
            c.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(target, role))
            c.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                      "WHERE n.nspname=%s AND c.relkind IN ('r','v') ORDER BY c.relname", (schema,))
            for (relation,) in c.fetchall():
                qualified = sql.Identifier(schema, relation).as_string(c)
                c.execute("SELECT has_table_privilege(%s,%s,'SELECT'), has_table_privilege(%s,%s,%s)",
                          (name, qualified, name, qualified, WRITE_PRIVILEGES))
                readable, writable = c.fetchone()
                require(readable and not writable, f"Unexpected privileges on {schema}.{relation}")
                tables += 1
        # Do not publish grants to a role that could already write outside these schemas.
        c.execute("SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                  "WHERE c.relkind IN ('r','p','v','m','f') AND n.nspname NOT IN ('pg_catalog','information_schema') "
                  "AND has_table_privilege(%s,c.oid,%s) LIMIT 1", (name, WRITE_PRIVILEGES))
        require(not c.fetchone(), "Reader has write privileges. Review existing grants before continuing")
        c.execute("SELECT n.nspname FROM pg_namespace n WHERE has_schema_privilege(%s, n.oid, 'CREATE')", (name,))
        require(not c.fetchall(), "Reader can still create objects in a schema")
        c.execute("SELECT has_database_privilege(%s,current_database(),'CREATE') OR "
                  "has_database_privilege(%s,current_database(),'TEMPORARY'), rolsuper, rolcreaterole, rolcreatedb "
                  "FROM pg_roles WHERE rolname=%s", (name, name, name))
        require(not any(c.fetchone()), "Reader has administrative privileges")
    db.commit()
    return dict(role=name, action=verb.lower(), schemas=schemas, relations=tables, hardened=hardened,
                default_transaction_read_only="on")


def verify_as_reader(reader, admin_user, schemas):
    """Log in as the role and try each way to write; every attempt must fail for lack of privilege."""
    import psycopg2
    from psycopg2 import sql
    statements = [sql.SQL("SET ROLE {}").format(sql.Identifier(admin_user)),
                  sql.SQL("CREATE TABLE public.reader_probe (id INTEGER)"),
                  sql.SQL("CREATE TEMPORARY TABLE reader_probe (id INTEGER)"),
                  sql.SQL("CREATE SCHEMA reader_probe")]
    for schema in schemas:
        target = sql.Identifier(schema)
        statements += [sql.SQL("CREATE TABLE {}.reader_probe (id INTEGER)").format(target),
                       sql.SQL("INSERT INTO {0}.dataset SELECT * FROM {0}.dataset WHERE false").format(target),
                       sql.SQL("UPDATE {}.entity SET label=label WHERE false").format(target),
                       sql.SQL("DELETE FROM {}.evidence WHERE false").format(target)]
    require(not reader.keys() - set(CONNECT_KEYS), "Unknown reader config keys")
    db = psycopg2.connect(**reader)
    try:
        with db.cursor() as c:
            c.execute("SHOW default_transaction_read_only")
            require(c.fetchone()[0] == "on", "Reader sessions do not default to read-only")
            for schema in schemas:
                c.execute(sql.SQL("SELECT count(*) FROM {}.build").format(sql.Identifier(schema)))
                require(c.fetchone()[0] == 1, f"Reader cannot read {schema}")
            c.execute("SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                      "WHERE c.relkind IN ('r','p','v','m','f') AND n.nspname NOT IN ('pg_catalog','information_schema') "
                      "AND n.nspname NOT LIKE 'pg\\_toast%%' AND has_table_privilege(c.oid,%s)", (WRITE_PRIVILEGES,))
            writable = c.fetchall()
            require(not writable, f"Reader can write to {writable[:3]}")
            # Any role the reader belongs to is one it may SET ROLE to, whatever that role can do.
            c.execute("SELECT rolname FROM pg_roles WHERE rolname <> current_user "
                      "AND pg_has_role(current_user, oid, 'MEMBER') ORDER BY rolname")
            roles = [row[0] for row in c.fetchall()]
            require(not roles, f"Reader is a member of {roles[:3]}")
            db.rollback()
            for statement in statements:
                # Lift the session default first, so only privileges can stop the write.
                c.execute("SET TRANSACTION READ WRITE")
                try:
                    c.execute(statement)
                except psycopg2.Error as error:
                    require(error.pgcode == "42501", f"Unexpected SQLSTATE {error.pgcode}: {statement.as_string(c)}")
                else:
                    raise ValueError(f"Reader was allowed: {statement.as_string(c)}")
                finally:
                    db.rollback()
    finally:
        db.close()
    return len(statements)


def format_cli_error(error):
    if isinstance(error, (ValueError, ImportError)):
        return f"Blocked: {error}"
    pgcode = getattr(error, "pgcode", None)
    if pgcode is not None or type(error).__module__.startswith("psycopg2"):
        return f"Failed: {type(error).__name__}; SQLSTATE={pgcode}"
    if isinstance(error, OSError):
        return f"Failed: {type(error).__name__}"
    return f"Failed: {type(error).__name__}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("vastbase", "postgresql"), default="postgresql")
    parser.add_argument("--schema", action="append", help="Release schema; default: config/app.json. Repeatable")
    parser.add_argument("--dry-run", action="store_true", help="Only print the plan, without writing")
    parser.add_argument("--dedicated", action="store_true", help="Permit hardening PUBLIC on a dedicated database")
    parser.add_argument("--adopt-existing", action="store_true", help="Adopt an unmarked dedicated qihuang_reader")
    args = parser.parse_args()
    admin_path = config_path(f"{args.engine}.json")
    if admin_path.is_file():
        try:
            admin = json.loads(admin_path.read_text(encoding="utf-8"))
        except ValueError:
            raise ValueError(f"Invalid JSON in {admin_path.name}") from None
        require(isinstance(admin, dict), f"Invalid config object in {admin_path.name}")
    else:
        admin = {}
    reader = reader_settings(config_path(f"{args.engine}_reader.json"), admin)
    if admin:
        require(all(reader[k] == admin.get(k) for k in ("dbname", "host", "port")),
                "Reader and import configuration must target the same database")
    if args.schema:
        schemas = args.schema
    else:
        app_path = config_path("app.json")
        require(app_path.is_file(), "Missing app.json; supply --schema or run setup_services.py")
        try:
            app_data = json.loads(app_path.read_text(encoding="utf-8"))
        except ValueError:
            raise ValueError("Invalid JSON in app.json") from None
        require(isinstance(app_data, dict) and isinstance(app_data.get("schema"), str),
                "app.json requires a schema string")
        schemas = [app_data["schema"]]
    for schema in schemas:
        require(re.fullmatch(vocab.SCHEMA_PATTERN, schema), "Invalid release schema name")
    with closing(connection(admin_path, args.engine)) as db:
        with db.cursor() as c:
            c.execute("SELECT current_user")
            admin_user = c.fetchone()[0]
        require(reader["user"] != admin_user, "Reader must be a different role from the connected import account")
        plan = plan_reader(db, reader, schemas, args.dedicated)
        print(json.dumps(plan, ensure_ascii=False), file=sys.stderr, flush=True)
        if args.dry_run:
            db.rollback()
            return
        result = grant(db, reader, schemas, dedicated=args.dedicated, adopt=args.adopt_existing)
        result["write_attempts_denied"] = verify_as_reader(reader, admin_user, schemas)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(format_cli_error(error))

"""Initialize the isolated qihuang_study schema, procedure, triggers, view, and least-privilege grants.

Safe to re-run: never drops existing study_note or study_note_audit data.

Usage:
    .venv/bin/python scripts/setup_study.py --engine postgresql --dry-run
    .venv/bin/python scripts/setup_study.py --engine vastbase
"""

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
DDL_PATH = Path(__file__).resolve().parent / "study_ddl.sql"


def study_writer_settings(path):
    """Validate optional dedicated study writer config without ever falling back to admin credentials."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError(f"Invalid JSON in {path.name}") from None
    require(isinstance(data, dict) and {"host", "port", "dbname", "user"} <= data.keys(),
            f"{path.name} requires host, port, dbname, user")
    require(not data.keys() - set(CONNECT_KEYS), f"Unknown keys in {path.name}")
    require(re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", str(data.get("user", ""))),
            f"{path.name} requires a lowercase role name")
    require(isinstance(data.get("password"), str) and data["password"].strip() and
            data["password"] != "REPLACE_IN_PRIVATE_CONFIG",
            f"{path.name} requires a configured password")
    return data


def build_grant_plan(engine, writer_user, admin_user):
    """Return least-privilege SQL grant descriptions for the study writer role."""
    grants = [
        "USAGE ON SCHEMA qihuang_study",
        "SELECT, INSERT, UPDATE, DELETE ON TABLE qihuang_study.study_note",
        "SELECT ON TABLE qihuang_study.study_note_audit",
        "SELECT ON TABLE qihuang_study.v_study_tag_summary",
        "EXECUTE ON PROCEDURE qihuang_study.sp_save_study_note",
    ]
    same_account = bool(writer_user and admin_user and writer_user == admin_user)
    return dict(
        engine=engine,
        schema=vocab.STUDY_SCHEMA,
        ddl=str(DDL_PATH.name),
        writer_role=writer_user,
        same_as_admin=same_account,
        grants=grants if (writer_user and not same_account) else [],
        note="Shared managed account: DDL objects owned by admin role; separate least-privilege writer recommended."
        if same_account or not writer_user
        else "Dedicated study writer receives least-privilege access (no direct write to study_note_audit or core tables).",
    )


def apply_grants(cursor, writer_user, dbname):
    from psycopg2 import sql

    role = sql.Identifier(writer_user)
    database = sql.Identifier(dbname)
    cursor.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, role))
    cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA qihuang_study TO {}").format(role))
    cursor.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE qihuang_study.study_note TO {}").format(role))
    cursor.execute(sql.SQL("REVOKE ALL ON TABLE qihuang_study.study_note_audit FROM {}").format(role))
    cursor.execute(sql.SQL("GRANT SELECT ON TABLE qihuang_study.study_note_audit TO {}").format(role))
    cursor.execute(sql.SQL("GRANT SELECT ON TABLE qihuang_study.v_study_tag_summary TO {}").format(role))
    cursor.execute(
        sql.SQL(
            "GRANT EXECUTE ON PROCEDURE qihuang_study.sp_save_study_note("
            "VARCHAR, VARCHAR, INTEGER, VARCHAR, TEXT, VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT) TO {}"
        ).format(role)
    )


def verify_objects(cursor):
    """Verify required M8 tables, view, triggers, and stored procedure exist in qihuang_study."""
    cursor.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema=%s ORDER BY table_name",
        (vocab.STUDY_SCHEMA,),
    )
    tables = [row[0] for row in cursor.fetchall()]
    cursor.execute(
        "SELECT routine_name FROM information_schema.routines WHERE routine_schema=%s ORDER BY routine_name",
        (vocab.STUDY_SCHEMA,),
    )
    routines = [row[0] for row in cursor.fetchall()]
    cursor.execute(
        "SELECT trigger_name FROM information_schema.triggers WHERE trigger_schema=%s ORDER BY trigger_name",
        (vocab.STUDY_SCHEMA,),
    )
    triggers = sorted({row[0] for row in cursor.fetchall()})
    return dict(tables=tables, routines=routines, triggers=triggers)


VASTBASE_PROC_SQL = """
CREATE OR REPLACE PROCEDURE qihuang_study.sp_save_study_note(
    p_op VARCHAR(10),
    p_id VARCHAR(36),
    p_expected_version INTEGER,
    p_entity_id VARCHAR(200),
    p_entity_label TEXT,
    p_entity_type VARCHAR(40),
    p_related_entity_id VARCHAR(200),
    p_title VARCHAR(120),
    p_tag VARCHAR(40),
    p_content TEXT
)
AS
DECLARE
    v_current_version INTEGER;
BEGIN
    IF p_op = 'INSERT' THEN
        INSERT INTO qihuang_study.study_note (
            id, entity_id, entity_label, entity_type, related_entity_id,
            title, tag, content, version, created_at, updated_at
        ) VALUES (
            p_id, p_entity_id, p_entity_label, p_entity_type, p_related_entity_id,
            p_title, p_tag, p_content, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        );
    ELSIF p_op = 'UPDATE' THEN
        SELECT version INTO v_current_version
        FROM qihuang_study.study_note
        WHERE id = p_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'study note not found: %', p_id USING ERRCODE = 'P0002';
        END IF;

        IF v_current_version <> p_expected_version THEN
            RAISE EXCEPTION 'study note version conflict: expected %, got %', p_expected_version, v_current_version
                USING ERRCODE = 'P0001';
        END IF;

        UPDATE qihuang_study.study_note
        SET entity_id = p_entity_id,
            entity_label = p_entity_label,
            entity_type = p_entity_type,
            related_entity_id = p_related_entity_id,
            title = p_title,
            tag = p_tag,
            content = p_content
        WHERE id = p_id;
    ELSE
        RAISE EXCEPTION 'unsupported study operation: %', p_op USING ERRCODE = '22023';
    END IF;
END;
"""


def render_ddl(ddl_text: str, engine: str) -> str:
    """Adapt procedure header syntax for Vastbase G100 / openGauss while keeping PostgreSQL DDL untouched."""
    if engine != "vastbase":
        return ddl_text
    marker = "CREATE OR REPLACE PROCEDURE qihuang_study.sp_save_study_note("
    idx = ddl_text.find(marker)
    require(idx >= 0, "sp_save_study_note missing from study_ddl.sql")
    return ddl_text[:idx] + VASTBASE_PROC_SQL.strip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("postgresql", "vastbase"), required=True,
                        help="Target relational database engine")
    parser.add_argument("--dry-run", action="store_true",
                        help="Inspect target config and print DDL/grant plan without mutating the database")
    args = parser.parse_args(argv)

    require(DDL_PATH.is_file(), f"Missing study DDL file: {DDL_PATH}")
    ddl_text = DDL_PATH.read_text(encoding="utf-8")
    admin_cfg_path = config_path(f"{args.engine}.json")
    writer_cfg_path = config_path(f"{args.engine}_study.json")
    writer = study_writer_settings(writer_cfg_path)

    if args.dry_run:
        admin_user = None
        if admin_cfg_path.is_file():
            try:
                admin_user = json.loads(admin_cfg_path.read_text(encoding="utf-8")).get("user")
            except ValueError:
                admin_user = None
        plan = build_grant_plan(args.engine, writer["user"] if writer else None, admin_user)
        plan["status"] = "dry_run"
        plan["ddl_bytes"] = len(ddl_text.encode("utf-8"))
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    with closing(connection(admin_cfg_path, args.engine)) as db:
        with db.cursor() as c:
            c.execute("SELECT current_user, current_database()")
            admin_user, dbname = c.fetchone()
            c.execute("SET LOCAL TIME ZONE 'UTC'")
            c.execute(render_ddl(ddl_text, args.engine))
            if writer and writer["user"] != admin_user:
                require(writer["dbname"] == dbname, "Study writer config targets a different database")
                apply_grants(c, writer["user"], dbname)
            objects = verify_objects(c)
        db.commit()

    plan = build_grant_plan(args.engine, writer["user"] if writer else None, admin_user)
    result = dict(status="initialized", **plan, objects=objects)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)

"""Small, read-only database access functions shared by the API and environment checks."""

import atexit
import json
import queue
import re
import threading
from contextlib import contextmanager

import psycopg2
from neo4j import GraphDatabase, READ_ACCESS, WRITE_ACCESS
from neo4j.exceptions import DriverError, Neo4jError
from psycopg2 import sql
from psycopg2.extras import RealDictCursor

from backend import vocab

ROOT = vocab.ROOT
TYPES = vocab.TYPES
SAMPLE_FORMULA = vocab.SAMPLE_FORMULA
UNAVAILABLE_ERRORS = vocab.UNAVAILABLE_ERRORS
CONNECT_KEYS = vocab.CONNECT_KEYS
config_dir = vocab.config_dir
ERROR_STATUS = {
    "origin_denied": 403,
    "entity_not_found": 404, "evidence_not_found": 404, "note_not_found": 404, "not_found": 404,
    "method_not_allowed": 405,
    "snapshot_changed": 409, "note_conflict": 409, "invalid_query": 422, "invalid_type": 422,
    "unsupported_entity_type": 422, "evidence_pointer_invalid": 500, "internal_error": 500,
    "model_http_error": 502, "model_invalid_response": 502, "model_incomplete": 502,
}


class ServiceError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def config(name):
    try:
        data = json.loads((config_dir() / f"{name}.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except (OSError, ValueError):
        raise ServiceError(f"{name}_not_configured", f"{name} 配置缺失或格式不正确") from None


def application():
    settings = config("app")
    if (settings.get("database_engine") not in ("postgresql", "vastbase") or
            not re.fullmatch(vocab.SCHEMA_PATTERN, settings.get("schema", "")) or
            not re.fullmatch(vocab.BUILD_ID_PATTERN, settings.get("build_id", ""))):
        raise ServiceError("invalid_app_config", "数据库类型或发布批次配置无效")
    return settings


def selected(build_id):
    """The release settings, refusing a request pinned to another batch."""
    settings = application()
    if build_id is not None and build_id != settings["build_id"]:
        raise ServiceError("snapshot_changed", "数据批次已更新，请刷新后重试")
    return settings


_VASTBASE_IDLE = queue.LifoQueue(maxsize=5)


def _take_idle(params):
    try:
        previous, db = _VASTBASE_IDLE.get_nowait()
    except queue.Empty:
        return None
    if previous == params and not db.closed:
        return db
    db.close()
    return None


def _begin_read(db, settings):
    db.set_session(readonly=True, isolation_level="REPEATABLE READ")
    with db.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(sql.SQL(
            "SET LOCAL search_path TO {}, pg_catalog; SET LOCAL statement_timeout='3000ms'; "
            "SELECT id, current_setting('transaction_read_only') AS read_only FROM build"
        ).format(sql.Identifier(settings["schema"])))
        rows = cursor.fetchall()
        if len(rows) != 1 or rows[0]["id"] != settings["build_id"]:
            raise ServiceError("build_mismatch", "关系数据库版本与应用配置不一致")
        if rows[0]["read_only"] != "on":
            raise ServiceError("database_unavailable", "数据库未启用只读事务")


@contextmanager
def relational(build_id=None, *, _settings=None):
    settings = _settings or selected(build_id)
    # Enforce read-only transactions even when a managed database supplies only one role.
    reader_name = settings["database_engine"] + "_reader"
    raw = config(reader_name)
    if not {"host", "port", "dbname", "user"} <= raw.keys() or raw.keys() - set(CONNECT_KEYS):
        raise ServiceError(f"{reader_name}_not_configured", f"{reader_name} 配置缺失或格式不正确")
    params = {**raw, "connect_timeout": 3}
    remote = settings["database_engine"] == "vastbase"
    db = _take_idle(params) if remote else None
    try:
        for attempt in range(2):
            reused = db is not None
            try:
                if db is None:
                    db = psycopg2.connect(**params)
                _begin_read(db, settings)
                break
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as error:
                if not remote or attempt or error.pgcode or not (reused or "timeout" in str(error).lower()):
                    raise
                if db is not None:
                    db.close()
                    db = None
        # Never replay a query once the caller has received its cursor.
        with db.cursor(cursor_factory=RealDictCursor) as cursor:
            yield cursor
        if remote:
            try:
                db.rollback()
                _VASTBASE_IDLE.put_nowait((params, db))
                db = None
            except (queue.Full, psycopg2.Error):
                pass
    except psycopg2.Error:
        raise ServiceError("database_unavailable", "关系数据库暂时不可用") from None
    finally:
        if db is not None:
            db.close()


def _study_error(error):
    """Map PostgreSQL/Vastbase SQLSTATE codes in qihuang_study to M8 API ServiceError codes."""
    code = getattr(error, "pgcode", None)
    if code in ("3F000", "42P01", "42883"):
        return ServiceError("study_not_initialized", "学习笔记库尚未初始化，请先运行初始化脚本")
    if code == "P0002":
        return ServiceError("note_not_found", "该学习笔记不存在或已被删除")
    if code == "P0001":
        return ServiceError("note_conflict", "笔记已被其他操作修改，请重新加载最新版本")
    if code in ("22023", "23514", "22001"):
        return ServiceError("invalid_query", "学习笔记字段内容或长度不符合要求")
    return ServiceError("database_unavailable", "学习笔记数据库暂时不可用")


@contextmanager
def study_relational(build_id=None, *, _settings=None):
    """Dedicated read-write connection for qihuang_study; never falls back to core admin credentials."""
    settings = _settings or selected(build_id)
    study_name = settings["database_engine"] + "_study"
    raw = config(study_name)
    if not {"host", "port", "dbname", "user"} <= raw.keys() or raw.keys() - set(CONNECT_KEYS):
        raise ServiceError(f"{study_name}_not_configured", f"{study_name} 配置缺失或格式不正确")
    params = {**raw, "connect_timeout": 3}
    db = None
    try:
        db = psycopg2.connect(**params)
        db.set_session(readonly=False, isolation_level="READ COMMITTED", autocommit=False)
        with db.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(vocab.STUDY_SCHEMA)))
            cursor.execute("SET LOCAL statement_timeout='3000ms'")
            cursor.execute("SET LOCAL TIME ZONE 'UTC'")
            yield cursor
        db.commit()
    except ServiceError:
        if db is not None:
            try:
                db.rollback()
            except psycopg2.Error:
                pass
        raise
    except psycopg2.Error as error:
        if db is not None:
            try:
                db.rollback()
            except psycopg2.Error:
                pass
        raise _study_error(error) from None
    except Exception:
        if db is not None:
            try:
                db.rollback()
            except psycopg2.Error:
                pass
        raise
    finally:
        if db is not None:
            db.close()


_NEO4J_LOCK = threading.Lock()
_NEO4J_DRIVER = None


def _neo4j_settings():
    settings = config("neo4j")
    uri, user, password = settings.get("uri"), settings.get("user"), settings.get("password")
    database = settings.get("database", "neo4j")
    if not all(isinstance(v, str) and v.strip() for v in (uri, user, password, database)):
        raise ServiceError("neo4j_not_configured", "neo4j 配置缺失或格式不正确")
    return dict(uri=uri, user=user, password=password, database=database)


def _neo4j_driver(settings):
    global _NEO4J_DRIVER
    key = (settings["uri"], settings["user"], settings["password"])
    old = None
    with _NEO4J_LOCK:
        if _NEO4J_DRIVER is not None and _NEO4J_DRIVER[0] == key:
            return _NEO4J_DRIVER[1]
        if _NEO4J_DRIVER is not None:
            old = _NEO4J_DRIVER[1]
            _NEO4J_DRIVER = None
        driver = GraphDatabase.driver(
            settings["uri"], auth=(settings["user"], settings["password"]),
            connection_timeout=3, connection_acquisition_timeout=5,
            max_transaction_retry_time=0,
        )
        _NEO4J_DRIVER = (key, driver)
    if old is not None:
        try:
            old.close()
        except Exception:
            pass
    return driver


def close_graph_driver():
    global _NEO4J_DRIVER
    with _NEO4J_LOCK:
        current = _NEO4J_DRIVER
        _NEO4J_DRIVER = None
    if current is not None:
        try:
            current[1].close()
        except Exception:
            pass


atexit.register(close_graph_driver)


@contextmanager
def graph(readonly=False):
    settings = _neo4j_settings()
    mode = READ_ACCESS if readonly else WRITE_ACCESS
    try:
        driver = _neo4j_driver(settings)
        with driver.session(database=settings["database"], default_access_mode=mode) as session:
            yield session
    except ServiceError:
        raise
    except (Neo4jError, DriverError, OSError):
        raise ServiceError("neo4j_unavailable", "图数据库暂时不可用") from None


def database_health():
    settings = selected(None)
    with relational(_settings=settings) as c:
        if settings["database_engine"] == "vastbase":
            c.execute("SELECT pg_catalog.vb_version() AS version")
        else:
            c.execute("SELECT version() AS version")
        version = c.fetchone()["version"]
        c.execute("SELECT id FROM build")
        build = c.fetchone()["id"]
    return dict(status="ready", engine=settings["database_engine"], version=version, build_id=build)


def graph_health():
    build = application()["build_id"]
    with graph(readonly=True) as session:
        version = session.run("CALL dbms.components() YIELD versions RETURN versions[0] AS version").single()["version"]
        scopes = {row["scope"] for row in session.run(
            "MATCH (p:Projection {build_id:$build, complete:true}) WHERE p.scope IN ['full','bootstrap'] "
            "RETURN p.scope AS scope", build=build)}
    # A complete full projection (M3) takes precedence; the bootstrap sample remains the fallback.
    projection = "full" if "full" in scopes else "sample" if "bootstrap" in scopes else "not_ready"
    return dict(status="ready", version=version, projection=projection, build_id=build if scopes else None)


def stats(build_id=None):
    with relational(build_id) as c:
        c.execute("SELECT type,count(*) AS count FROM entity GROUP BY type ORDER BY type")
        types = dict((r["type"], r["count"]) for r in c.fetchall())
        c.execute("SELECT relation,count(*) AS count FROM edge GROUP BY relation ORDER BY relation")
        relations = dict((r["relation"], r["count"]) for r in c.fetchall())
        c.execute("SELECT count(*) AS count FROM evidence")
        evidence = c.fetchone()["count"]
        c.execute("SELECT id,title,version_label FROM dataset ORDER BY id")
        datasets = c.fetchall()
        c.execute("SELECT id FROM build")
        build = c.fetchone()["id"]
    return dict(build_id=build, entities=sum(types.values()), edges=sum(relations.values()),
                business_records=sum(types.values()) + sum(relations.values()), evidence=evidence,
                entity_types=types, relations=relations, datasets=datasets)


def sample_source():
    with relational() as c:
        c.execute("SELECT id FROM build")
        build = c.fetchone()["id"]
        c.execute("SELECT id,source_id,relation,target_id FROM edge WHERE source_id=%s "
                  "AND relation IN ('CONTAINS','ASSOCIATED_WITH_PATTERN') ORDER BY id", (SAMPLE_FORMULA,))
        edges = c.fetchall()
        ids = [SAMPLE_FORMULA] + [e["target_id"] for e in edges]
        c.execute("SELECT id,label,type FROM entity WHERE id=ANY(%s) ORDER BY id", (ids,))
        nodes = c.fetchall()
        grouped = {edge["id"]: [] for edge in edges}
        if grouped:
            c.execute("SELECT id,edge_id FROM evidence WHERE edge_id=ANY(%s) ORDER BY " + vocab.EVIDENCE_ORDER,
                      (list(grouped),))
            for row in c.fetchall():
                grouped[row["edge_id"]].append(row["id"])
        for edge in edges:
            edge["evidence_ids"] = grouped[edge["id"]]
    return dict(nodes=nodes, edges=edges, build_id=build, scope="bootstrap")


def sample_graph(build_id=None):
    build = selected(build_id)["build_id"]
    with graph(readonly=True) as session:
        marker = session.run("MATCH (p:Projection {scope:'bootstrap',build_id:$build,complete:true}) RETURN p.generation AS generation", build=build).single()
        if not marker:
            raise ServiceError("projection_not_ready", "当前批次的样例图尚未构建")
        generation = marker.get("generation") or build
        nodes = session.run(
            "MATCH (n:Entity {build_id:$build}) "
            "WHERE n.scope='bootstrap' OR EXISTS { (n)-[:LINK {build_id:$build,scope:'bootstrap'}]-(:Entity {build_id:$build}) } "
            "RETURN n.id AS id,n.label AS label,n.type AS type ORDER BY id", build=generation).data()
        edges = session.run("MATCH (s:Entity {build_id:$build})-[r:LINK {build_id:$build,scope:'bootstrap'}]->(t:Entity) "
                            "RETURN r.id AS id,s.id AS source_id,t.id AS target_id,r.relation AS relation,"
                            "r.evidence_ids AS evidence_ids ORDER BY id", build=generation).data()
    return dict(nodes=nodes, edges=edges, build_id=build, scope="bootstrap")

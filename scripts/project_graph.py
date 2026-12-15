"""Project the selected relational release into Neo4j (spec §6.1).

Run after the relational import and setup_services.py:
    .venv/bin/python scripts/project_graph.py            # build, or verify and reuse a complete projection
    .venv/bin/python scripts/project_graph.py --rebuild  # rewrite and re-verify the current batch
    .venv/bin/python scripts/project_graph.py --prune <build_id>  # remove an old batch, never the current one
"""

import argparse
import hashlib
import json
import sys
import time
import secrets
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

for _entry in (str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)
from psycopg2 import sql
from backend import graph, services, vocab
from import_core import canonical, require, write_json
from import_vastbase import connection, identify

ROOT = vocab.ROOT
config_path = vocab.config_path

BATCH = 5000
CONSTRAINTS = (
    "CREATE CONSTRAINT entity_identity IF NOT EXISTS FOR (n:Entity) REQUIRE (n.build_id,n.id) IS UNIQUE",
    "CREATE CONSTRAINT projection_identity IF NOT EXISTS FOR (p:Projection) REQUIRE (p.build_id,p.scope) IS UNIQUE",
)


def relational_rows(db, schema, build):
    """Read the whole release from one snapshot through the import account, without writing."""
    db.set_session(readonly=True, isolation_level="REPEATABLE READ")
    with db.cursor() as c:
        c.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
        c.execute("SELECT id FROM build")
        require([r[0] for r in c.fetchall()] == [build], "Relational build differs from config/app.json")
        c.execute("SELECT id,label,type,category FROM entity ORDER BY id")
        nodes = [dict(zip(("id", "label", "type", "category"), row)) for row in c.fetchall()]
        # Same evidence order as the API, so graph edges list evidence like the detail page does.
        c.execute("SELECT edge_id, array_agg(id ORDER BY " + vocab.EVIDENCE_ORDER + ") FROM evidence "
                  "WHERE edge_id IS NOT NULL GROUP BY edge_id")
        evidence = dict(c.fetchall())
        c.execute("SELECT id,source_id,target_id,relation,properties_json,quality_state FROM edge ORDER BY id")
        edges = []
        for id_, source, target, relation, properties, quality in c.fetchall():
            row = dict(id=id_, source_id=source, target_id=target, relation=relation, quality_state=quality,
                       evidence_ids=evidence.get(id_, []))
            values = json.loads(properties)
            if values.get("position_source") == "target_id_order":
                values["position"] = None  # a system-assigned order is not a source claim (spec §5.6)
            row.update({k: values.get(k) for k in vocab.EDGE_PROPERTIES} if relation == "CONTAINS"
                       else dict.fromkeys(vocab.EDGE_PROPERTIES))
            edges.append(row)
    db.rollback()
    return nodes, edges


def batches(rows):
    for start in range(0, len(rows), BATCH):
        yield rows[start:start + BATCH]


def ensure_constraints(session, timeout=60):
    for statement in CONSTRAINTS:
        session.run(statement).consume()
    session.run(f"CALL db.awaitIndexes({int(timeout)})").consume()


def prepare(session):
    for statement in (*CONSTRAINTS, "CREATE INDEX link_identity IF NOT EXISTS FOR ()-[r:LINK]-() ON (r.build_id, r.id)"):
        session.run(statement).consume()
    session.run("CALL db.awaitIndexes(60)").consume()


def bootstrap_subset(nodes, edges):
    sample_edges = sorted(
        (dict(id=e["id"], source_id=e["source_id"], relation=e["relation"],
              target_id=e["target_id"], evidence_ids=list(e["evidence_ids"]))
         for e in edges
         if e["source_id"] == vocab.SAMPLE_FORMULA
         and e["relation"] in ("CONTAINS", "ASSOCIATED_WITH_PATTERN")),
        key=lambda e: e["id"],
    )
    wanted = {vocab.SAMPLE_FORMULA, *(e["target_id"] for e in sample_edges)}
    sample_nodes = sorted(
        (dict(id=n["id"], label=n["label"], type=n["type"]) for n in nodes if n["id"] in wanted),
        key=lambda n: n["id"],
    )
    return sample_nodes, sample_edges


def write_bootstrap(session, build, sample_nodes, sample_edges):
    """Maintain the M0/M1 sample projection without overwriting full-projection node scopes."""
    if not sample_nodes:
        return
    payload = dict(nodes=sample_nodes, edges=sample_edges, build_id=build, scope="bootstrap")
    sha = hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()
    def _tx(tx):
        tx.run("UNWIND $rows AS row MERGE (n:Entity {build_id:$build,id:row.id}) "
               "ON CREATE SET n.label=row.label, n.type=row.type, n.scope='bootstrap'",
               rows=sample_nodes, build=build).consume()
        tx.run("UNWIND $rows AS row MATCH (s:Entity {build_id:$build,id:row.source_id}) "
               "MATCH (t:Entity {build_id:$build,id:row.target_id}) "
               "MERGE (s)-[r:LINK {build_id:$build,id:row.id,scope:'bootstrap'}]->(t) "
               "SET r.relation=row.relation, r.evidence_ids=row.evidence_ids",
               rows=sample_edges, build=build).consume()
        tx.run("MERGE (p:Projection {build_id:$build,scope:'bootstrap'}) "
               "SET p.complete=true, p.node_count=$nodes, p.edge_count=$edges, p.source_sha256=$sha",
               build=build, nodes=len(sample_nodes), edges=len(sample_edges), sha=sha).consume()
    session.execute_write(_tx)


def write(session, build, nodes, edges):
    for kind, label in vocab.TYPE_LABELS.items():
        rows = [n for n in nodes if n["type"] == kind]
        # The label comes from the fixed map above, never from data; a bootstrap sample node keeps its scope.
        for chunk in batches(rows):
            session.execute_write(lambda tx: tx.run(
                f"UNWIND $rows AS row MERGE (n:Entity {{build_id:$build,id:row.id}}) SET n:{label}, "
                "n.label=row.label, n.type=row.type, n.category=row.category, n.scope=coalesce(n.scope,'full')",
                rows=chunk, build=build).consume())
    for chunk in batches(edges):
        # Full edges are keyed with scope so the bootstrap sample's relationships stay untouched.
        session.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row MATCH (s:Entity {build_id:$build,id:row.source_id}) "
            "MATCH (t:Entity {build_id:$build,id:row.target_id}) "
            "MERGE (s)-[r:LINK {build_id:$build,id:row.id,scope:'full'}]->(t) "
            "SET r.relation=row.relation, r.quality_state=row.quality_state, r.evidence_ids=row.evidence_ids, "
            "r.role=row.role, r.position=row.position, r.dosage_raw=row.dosage_raw",
            rows=chunk, build=build).consume())


def jsonable(node_map):
    """Driver 5 hands temporal properties back as neo4j.time.DateTime, which json.dumps rejects."""
    return {key: getattr(value, "iso_format", lambda: value)() for key, value in node_map.items()}


def content_digest(rows):
    # Sort compact row hashes, retaining duplicates. Evidence array order is significant.
    hashes = [hashlib.sha256(canonical(dict(row)).encode("utf-8")).digest() for row in rows]
    return hashlib.sha256(b"".join(sorted(hashes))).hexdigest()


def verify(session, build, nodes, edges):
    node_ids, edge_ids = [], []

    def records(statement, ids):
        for row in session.run(statement, build=build):
            ids.append(row["id"])
            yield row

    node_sha = content_digest(records(
        "MATCH (n:Entity {build_id:$build}) RETURN n.id AS id, n.type AS type, n.label AS label, "
        "n.category AS category", node_ids))
    edge_sha = content_digest(records(
        "MATCH (s)-[r:LINK {build_id:$build,scope:'full'}]->(t) "
        "RETURN r.id AS id, CASE WHEN s.build_id=$build AND s:Entity THEN s.id END AS source_id, "
        "CASE WHEN t.build_id=$build AND t:Entity THEN t.id END AS target_id, r.relation AS relation, "
        "r.quality_state AS quality_state, r.evidence_ids AS evidence_ids, r.role AS role, "
        "r.position AS position, r.dosage_raw AS dosage_raw", edge_ids))
    expected = graph.id_digest([n["id"] for n in nodes], [e["id"] for e in edges])
    actual = graph.id_digest(node_ids, edge_ids)
    expected_nodes, expected_edges = content_digest(nodes), content_digest(edges)
    checks = dict(node_count=len(node_ids) == len(nodes), edge_count=len(edge_ids) == len(edges),
                  id_digest=actual == expected, node_content=node_sha == expected_nodes,
                  edge_content=edge_sha == expected_edges)
    return dict(checks=checks, node_count=len(node_ids), edge_count=len(edge_ids),
                relational=dict(node_count=len(nodes), edge_count=len(edges), id_digest=expected,
                                node_sha256=expected_nodes, edge_sha256=expected_edges),
                id_digest=actual, node_sha256=node_sha, edge_sha256=edge_sha)


def publish(tx, staging, build, result, projected_at, sample_sha):
    # Publish two pointers atomically. In-flight readers stay pinned to their old physical generation.
    tx.run("MERGE (p:Projection {build_id:$build,scope:'bootstrap'}) SET p.source_sha256=$sha, "
           "p.generation=$staging, p.complete=true, p.node_count=$nodes, p.edge_count=$edges",
           build=build, staging=staging, sha=sample_sha, nodes=result["sample_nodes"], edges=result["sample_edges"]).consume()
    tx.run("MERGE (p:Projection {build_id:$build,scope:'full'}) SET p.complete=true, p.node_count=$nodes, "
           "p.edge_count=$edges, p.id_digest=$digest, p.projected_at=$at, p.node_sha256=$ns, "
           "p.edge_sha256=$es, p.generation=$staging",
           build=build, staging=staging, nodes=result["node_count"], edges=result["edge_count"], digest=result["id_digest"],
           at=projected_at, ns=result["node_sha256"], es=result["edge_sha256"]).consume()


def memory(session):
    try:
        record = session.run("CALL dbms.queryJmx('java.lang:type=Memory') YIELD attributes "
                             "RETURN attributes.HeapMemoryUsage.value.properties AS heap").single()
        return {k: record["heap"][k] for k in ("used", "committed", "max")}
    except Exception:
        return None


def project(rebuild):
    settings = services.application()
    build, engine = settings["build_id"], settings["database_engine"]
    started = time.monotonic()
    with closing(connection(config_path(f"{engine}.json"), engine)) as db:
        identify(db, engine)
        nodes, edges = relational_rows(db, settings["schema"], build)
    read_seconds = time.monotonic() - started
    sample_nodes, sample_edges = bootstrap_subset(nodes, edges)
    with services.graph() as session:
        prepare(session)
        marker = session.run("MATCH (p:Projection {build_id:$build,scope:'full'}) RETURN p{.*} AS p",
                             build=build).single()
        boot_ready = session.run(
            "MATCH (p:Projection {build_id:$build,scope:'bootstrap',complete:true}) RETURN count(p) AS n",
            build=build).single()["n"]
        if marker and marker["p"].get("complete") is True and not rebuild:
            result = verify(session, marker["p"].get("generation", build), nodes, edges)
            require(all(result["checks"].values()), "Existing projection differs from PostgreSQL; rerun with --rebuild")
            if not boot_ready:
                write_bootstrap(session, build, sample_nodes, sample_edges)
            return dict(status="reused", build_id=build, **result, projection=jsonable(marker["p"]), heap=memory(session))
        # Always use a new namespace, even if an interrupted projection of this batch exists.
        staging = secrets.token_hex(32)
        archived = marker["p"].get("generation", build) if marker else None
        print(f"Building graph generation {staging}", file=sys.stderr, flush=True)
        write_started = time.monotonic()
        write(session, staging, nodes, edges)
        write_bootstrap(session, staging, sample_nodes, sample_edges)
        write_seconds = time.monotonic() - write_started
        result = verify(session, staging, nodes, edges)
        require(all(result["checks"].values()), f"Projection verification failed for {staging}: {result['checks']}")
        projected_at = datetime.now(timezone.utc).isoformat()
        payload = dict(nodes=sample_nodes, edges=sample_edges, build_id=build, scope="bootstrap")
        sample_sha = hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()
        result.update(sample_nodes=len(sample_nodes), sample_edges=len(sample_edges), generation=staging)
        session.execute_write(publish, staging, build, result, projected_at, sample_sha)
        heap = memory(session)
    return dict(status="projected", build_id=build, archived_build=archived if marker or boot_ready else None,
                **result, projected_at=projected_at, batch_size=BATCH,
                seconds=dict(read=round(read_seconds, 1), write=round(write_seconds, 1),
                             total=round(time.monotonic() - started, 1)), heap=heap)


def prune(old):
    build = services.application()["build_id"]
    require(old != build, "Refusing to prune the batch selected in config/app.json")
    removed = 0
    with services.graph() as session:
        require(not session.run("MATCH (p:Projection {generation:$old,complete:true}) RETURN p LIMIT 1",
                                old=old).single(), "Refusing to prune a published generation")
        while True:
            count = session.execute_write(lambda tx: tx.run(
                "MATCH (n:Entity {build_id:$old}) WITH n LIMIT $batch DETACH DELETE n RETURN count(*) AS n",
                old=old, batch=BATCH).single()["n"])
            removed += count
            if not count:
                break
        session.run("MATCH (p:Projection {build_id:$old}) DELETE p", old=old).consume()
    return dict(status="pruned", build_id=old, nodes_removed=removed)


def redact_error(error):
    if isinstance(error, (services.ServiceError, ValueError, ImportError)):
        return str(error)
    pgcode = getattr(error, "pgcode", None)
    return f"{type(error).__name__}; SQLSTATE={pgcode}" if pgcode else type(error).__name__


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="Rewrite even when a complete projection exists")
    parser.add_argument("--prune", metavar="BUILD_ID", help="Remove every node and edge of an old batch")
    parser.add_argument("--report", type=Path, default=ROOT / "var/graph-projection-report.json")
    args = parser.parse_args()
    try:
        report = prune(args.prune) if args.prune else project(args.rebuild)
    except Exception as error:
        report = dict(
            status="blocked" if isinstance(error, (services.ServiceError, ValueError, ImportError)) else "failed",
            error=redact_error(error),
        )
    report["checked_at"] = datetime.now(timezone.utc).isoformat()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] in ("projected", "reused", "pruned") else 1


if __name__ == "__main__":
    sys.exit(main())

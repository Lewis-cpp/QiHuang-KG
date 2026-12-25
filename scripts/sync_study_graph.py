"""Audit and optionally repair the Neo4j study subgraph against qihuang_study.study_note.

Default mode is read-only diff checking; pass --apply to repair discrepancies during a maintenance window.
Never touches core Entity, LINK, or Projection nodes.

Usage:
    .venv/bin/python scripts/sync_study_graph.py
    .venv/bin/python scripts/sync_study_graph.py --apply
"""

import argparse
import json
import sys
from pathlib import Path

for _entry in (str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from backend import graph, services, study, vocab

config_path = vocab.config_path

STUDY_CONSTRAINTS = (
    "CREATE CONSTRAINT study_note_id IF NOT EXISTS FOR (n:StudyNote) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT study_tag_name IF NOT EXISTS FOR (t:StudyTag) REQUIRE t.name IS UNIQUE",
)

GRAPH_STATE_CYPHER = (
    "MATCH (n:StudyNote) "
    "OPTIONAL MATCH (n)-[:ANNOTATES {scope:'study'}]->(m:Entity {build_id:$generation}) "
    "OPTIONAL MATCH (n)-[:COMPARES {scope:'study'}]->(c:Entity {build_id:$generation}) "
    "OPTIONAL MATCH (n)-[:TAGGED_WITH {scope:'study'}]->(t:StudyTag) "
    "RETURN n.id AS id, n.entity_id AS entity_id, n.title AS title, n.tag AS tag, "
    "       n.version AS version, n.updated_at AS updated_at, "
    "       collect(DISTINCT m.id) AS annotates, collect(DISTINCT c.id) AS compares, "
    "       collect(DISTINCT t.name) AS tags"
)

ORPHAN_TAGS_CYPHER = (
    "MATCH (t:StudyTag) "
    "WHERE NOT EXISTS { (:StudyNote)-[:TAGGED_WITH {scope:'study'}]->(t) } "
    "RETURN t.name AS name ORDER BY name"
)

DELETE_ORPHAN_TAGS_CYPHER = (
    "MATCH (t:StudyTag) "
    "WHERE NOT EXISTS { (:StudyNote)-[:TAGGED_WITH {scope:'study'}]->(t) } "
    "DETACH DELETE t RETURN count(t) AS removed"
)


def load_relational_notes(settings) -> dict[str, dict]:
    with services.study_relational(_settings=settings) as c:
        c.execute("SELECT " + study.NOTE_COLUMNS + " FROM qihuang_study.study_note ORDER BY id")
        return {row["id"]: study.serialize_note(row) for row in c.fetchall()}


def load_graph_state(session, generation: str) -> tuple[dict[str, dict], list[str]]:
    rows = session.run(GRAPH_STATE_CYPHER, generation=generation).data()
    graph_notes = {}
    for row in rows:
        graph_notes[row["id"]] = dict(
            id=row["id"],
            entity_id=row["entity_id"],
            title=row["title"],
            tag=row["tag"],
            version=row["version"],
            updated_at=row["updated_at"],
            annotates=sorted(row["annotates"] or []),
            compares=sorted(row["compares"] or []),
            tags=sorted(row["tags"] or []),
        )
    orphan_tags = [row["name"] for row in session.run(ORPHAN_TAGS_CYPHER).data()]
    return graph_notes, orphan_tags


def load_resolvable_entities(session, generation: str, entity_ids: set[str]) -> set[str]:
    if not entity_ids:
        return set()
    rows = session.run(
        "MATCH (e:Entity {build_id:$generation}) WHERE e.id IN $ids RETURN e.id AS id",
        generation=generation,
        ids=sorted(entity_ids),
    ).data()
    return {row["id"] for row in rows}


def compute_diff(rel_notes: dict[str, dict], graph_notes: dict[str, dict], resolvable: set[str], orphan_tags: list[str]) -> dict:
    """Compare relational truth against Neo4j study subgraph."""
    missing = []
    stale = []
    unresolved = []

    for note_id, note in sorted(rel_notes.items()):
        needed = {note["entity_id"]}
        if note["related_entity_id"]:
            needed.add(note["related_entity_id"])
        if not needed <= resolvable:
            unresolved.append(note_id)
            continue

        g = graph_notes.get(note_id)
        if g is None:
            missing.append(note_id)
            continue

        expected_compares = [note["related_entity_id"]] if note["related_entity_id"] else []
        matches = (
            g["entity_id"] == note["entity_id"]
            and g["title"] == note["title"]
            and g["tag"] == note["tag"]
            and g["version"] == note["version"]
            and g["updated_at"] == note["updated_at"]
            and g["annotates"] == [note["entity_id"]]
            and g["compares"] == expected_compares
            and g["tags"] == [note["tag"]]
        )
        if not matches:
            stale.append(note_id)

    orphaned = sorted(note_id for note_id in graph_notes if note_id not in rel_notes)
    return dict(
        missing=missing,
        stale=stale,
        orphaned=orphaned,
        orphan_tags=sorted(orphan_tags),
        unresolved=unresolved,
        discrepancies=len(missing) + len(stale) + len(orphaned) + len(orphan_tags) + len(unresolved),
    )


def ensure_study_constraints(session, timeout: int = 30) -> None:
    for stmt in STUDY_CONSTRAINTS:
        session.run(stmt).consume()
    session.run(f"CALL db.awaitIndexes({int(timeout)})").consume()


def apply_repairs(session, generation: str, rel_notes: dict[str, dict], diff: dict, timeout: int = 30) -> dict:
    ensure_study_constraints(session, timeout=timeout)
    replayed = 0
    for note_id in diff["missing"] + diff["stale"]:
        note = rel_notes[note_id]
        rec = session.run(
            study.SYNC_UPSERT_CYPHER,
            generation=generation,
            id=note["id"],
            entity_id=note["entity_id"],
            related_entity_id=note["related_entity_id"],
            title=note["title"],
            tag=note["tag"],
            version=note["version"],
            updated_at=note["updated_at"],
        ).single()
        if rec and rec["synced"] == 1:
            replayed += 1

    removed_notes = 0
    for note_id in diff["orphaned"] + diff["unresolved"]:
        rec = session.run(study.SYNC_DELETE_CYPHER, id=note_id).single()
        if rec:
            removed_notes += int(rec["removed"])

    tag_rec = session.run(DELETE_ORPHAN_TAGS_CYPHER).single()
    removed_tags = int(tag_rec["removed"]) if tag_rec else 0
    return dict(replayed=replayed, removed_notes=removed_notes, removed_tags=removed_tags)


def run_sync(*, apply_changes: bool = False, timeout: int = 30) -> tuple[dict, int]:
    settings = services.application()
    build = settings["build_id"]
    rel_notes = load_relational_notes(settings)
    referenced_entities = {
        eid
        for note in rel_notes.values()
        for eid in (note["entity_id"], note["related_entity_id"])
        if eid
    }

    with services.graph(readonly=not apply_changes) as session:
        generation = graph.require_projection(session, build)
        resolvable = load_resolvable_entities(session, generation, referenced_entities)
        graph_notes, orphan_tags = load_graph_state(session, generation)
        before = compute_diff(rel_notes, graph_notes, resolvable, orphan_tags)

        applied = None
        after = before
        if apply_changes:
            applied = apply_repairs(session, generation, rel_notes, before, timeout=timeout)
            after_gen = graph.require_projection(session, build)
            if after_gen != generation:
                raise services.ServiceError("projection_not_ready", "同步期间图谱物理版本已切换，请重新执行")
            graph_notes_after, orphan_tags_after = load_graph_state(session, after_gen)
            after = compute_diff(rel_notes, graph_notes_after, resolvable, orphan_tags_after)

    report = dict(
        mode="apply" if apply_changes else "check",
        build_id=build,
        generation=generation,
        relational_notes=len(rel_notes),
        before=before,
        applied=applied,
        after=after,
    )
    exit_code = 0 if after["discrepancies"] == 0 else 1
    return report, exit_code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Apply repairs to Neo4j study nodes and relationships (default is check-only)")
    parser.add_argument("--timeout", type=int, default=30,
                        help="Index wait timeout in seconds when creating Neo4j constraints")
    args = parser.parse_args(argv)
    report, code = run_sync(apply_changes=args.apply, timeout=args.timeout)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (services.ServiceError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(2)

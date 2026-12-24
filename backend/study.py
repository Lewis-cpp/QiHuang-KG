"""M8 study workspace: CRUD via stored procedure, trigger-backed audit, and Neo4j study subgraph sync."""

from datetime import datetime, timezone
import threading
import uuid

from backend import graph, queries, services, vocab

_NOTE_LOCKS_GUARD = threading.Lock()
_NOTE_LOCKS: dict[str, threading.Lock] = {}

NOTE_COLUMNS = (
    "id, entity_id, entity_label, entity_type, related_entity_id, "
    "title, tag, content, version, created_at, updated_at"
)

RELATED_NOTES_CYPHER = (
    "MATCH (c:Entity {build_id:$generation, id:$entity_id})"
    "-[r:LINK {build_id:$generation, scope:'full'}]-"
    "(e:Entity {build_id:$generation})"
    "<-[:ANNOTATES {scope:'study'}]-(n:StudyNote) "
    "WHERE e.id <> c.id "
    "RETURN DISTINCT n.id AS note_id, n.version AS version, e.id AS entity_id, "
    "r.relation AS relation, startNode(r).id AS source_id "
    "ORDER BY note_id, entity_id, relation, source_id "
    "LIMIT $limit"
)

SYNC_UPSERT_CYPHER = (
    "MATCH (main:Entity {build_id:$generation, id:$entity_id}) "
    "WITH main "
    "OPTIONAL MATCH (rel:Entity {build_id:$generation, id:$related_entity_id}) "
    "WITH main, rel "
    "WHERE $related_entity_id IS NULL OR rel IS NOT NULL "
    "MERGE (n:StudyNote {id:$id}) "
    "SET n.entity_id = $entity_id, n.title = $title, n.tag = $tag, "
    "    n.version = $version, n.updated_at = $updated_at "
    "WITH n, main, rel "
    "OPTIONAL MATCH (n)-[old:ANNOTATES|COMPARES|TAGGED_WITH {scope:'study'}]->() "
    "DELETE old "
    "WITH n, main, rel "
    "MERGE (t:StudyTag {name:$tag}) "
    "MERGE (n)-[:ANNOTATES {scope:'study'}]->(main) "
    "MERGE (n)-[:TAGGED_WITH {scope:'study'}]->(t) "
    "FOREACH (_ IN CASE WHEN rel IS NOT NULL THEN [1] ELSE [] END | "
    "  MERGE (n)-[:COMPARES {scope:'study'}]->(rel)"
    ") "
    "RETURN count(DISTINCT n) AS synced"
)

SYNC_DELETE_CYPHER = (
    "MATCH (n:StudyNote {id:$id}) "
    "OPTIONAL MATCH (n)-[r:ANNOTATES|COMPARES|TAGGED_WITH {scope:'study'}]-() "
    "DELETE r, n "
    "RETURN count(DISTINCT n) AS removed"
)


def _note_lock(note_id: str) -> threading.Lock:
    with _NOTE_LOCKS_GUARD:
        lock = _NOTE_LOCKS.get(note_id)
        if lock is None:
            lock = threading.Lock()
            _NOTE_LOCKS[note_id] = lock
        return lock


def format_timestamp(value) -> str | None:
    """Format DB timestamp values as timezone-aware UTC ISO 8601 strings."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")
    return str(value)


def serialize_note(row: dict) -> dict:
    return dict(
        id=row["id"],
        entity_id=row["entity_id"],
        entity_label=row["entity_label"],
        entity_type=row["entity_type"],
        related_entity_id=row["related_entity_id"],
        title=row["title"],
        tag=row["tag"],
        content=row["content"],
        version=int(row["version"]),
        created_at=format_timestamp(row["created_at"]),
        updated_at=format_timestamp(row["updated_at"]),
    )


def serialize_audit(row: dict) -> dict:
    return dict(
        audit_id=int(row["audit_id"]),
        note_id=row["note_id"],
        entity_id=row["entity_id"],
        action=row["action"],
        old_title=row["old_title"],
        new_title=row["new_title"],
        changed_at=format_timestamp(row["changed_at"]),
    )


def _resolve_entities(entity_id: str, related_entity_id: str | None, build_id: str) -> tuple[dict, str]:
    """Validate main entity and optional related entity in one read-only core snapshot."""
    with services.relational(build_id) as c:
        build = queries.current_build(c)
        main = queries.require_entity(c, entity_id)
        if related_entity_id is not None:
            queries.require_entity(c, related_entity_id)
    return dict(id=main["id"], label=main["label"], type=main["type"]), build


def _fetch_note(cursor, note_id: str) -> dict | None:
    cursor.execute("SELECT " + NOTE_COLUMNS + " FROM qihuang_study.study_note WHERE id = %s", (note_id,))
    row = cursor.fetchone()
    return serialize_note(row) if row is not None else None


def sync_note_to_graph(note_id: str, build_id: str) -> bool:
    """Re-read the latest committed note state and sync it into Neo4j; never fails the HTTP write."""
    with _note_lock(note_id):
        try:
            with services.study_relational(build_id) as c:
                latest = _fetch_note(c, note_id)
        except services.ServiceError:
            return False

        try:
            with services.graph(readonly=False) as session:
                generation = graph.require_projection(session, build_id)
                if latest is None:
                    session.run(SYNC_DELETE_CYPHER, id=note_id).consume()
                    return True
                record = session.run(
                    SYNC_UPSERT_CYPHER,
                    generation=generation,
                    id=latest["id"],
                    entity_id=latest["entity_id"],
                    related_entity_id=latest["related_entity_id"],
                    title=latest["title"],
                    tag=latest["tag"],
                    version=latest["version"],
                    updated_at=latest["updated_at"],
                ).single()
                if not record or record["synced"] != 1:
                    return False
                # Re-check that the published generation did not switch mid-sync.
                after_gen = graph.require_projection(session, build_id)
                return after_gen == generation
        except (services.ServiceError, Exception):
            return False


def list_notes(
    entity_id: str | None = None,
    tag: str | None = None,
    q: str = "",
    page: int = 1,
    page_size: int = 20,
    build_id: str | None = None,
) -> dict:
    settings = services.selected(build_id)
    build = settings["build_id"]
    clauses: list[str] = []
    params: list[object] = []

    if entity_id is not None:
        clauses.append("entity_id = %s")
        params.append(entity_id)
    if tag is not None:
        clauses.append("tag = %s")
        params.append(tag)
    cleaned_q = q.strip()
    if cleaned_q:
        pattern = "%" + queries.like_escape(cleaned_q) + "%"
        clauses.append("(title LIKE %s ESCAPE '\\' OR content LIKE %s ESCAPE '\\')")
        params.extend([pattern, pattern])

    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    offset = (page - 1) * page_size

    with services.study_relational(_settings=settings) as c:
        c.execute("SELECT count(*) AS total FROM qihuang_study.study_note" + where, params)
        total = int(c.fetchone()["total"])
        c.execute(
            "SELECT " + NOTE_COLUMNS + " FROM qihuang_study.study_note" + where
            + " ORDER BY updated_at DESC, id ASC LIMIT %s OFFSET %s",
            params + [page_size, offset],
        )
        items = [serialize_note(row) for row in c.fetchall()]
        c.execute("SELECT tag, note_count, last_updated_at FROM qihuang_study.v_study_tag_summary ORDER BY tag")
        summary_rows = c.fetchall()

    tag_summary = [
        dict(
            tag=row["tag"],
            note_count=int(row["note_count"]),
            last_updated_at=format_timestamp(row["last_updated_at"]),
        )
        for row in summary_rows
    ]
    return dict(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        tag_summary=tag_summary,
        build_id=build,
    )


def create_note(
    *,
    build_id: str,
    entity_id: str,
    related_entity_id: str | None,
    title: str,
    tag: str,
    content: str,
) -> dict:
    settings = services.selected(build_id)
    entity, build = _resolve_entities(entity_id, related_entity_id, settings["build_id"])
    note_id = str(uuid.uuid4())

    with services.study_relational(_settings=settings) as c:
        c.execute(
            "CALL qihuang_study.sp_save_study_note(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                "INSERT",
                note_id,
                None,
                entity["id"],
                entity["label"],
                entity["type"],
                related_entity_id,
                title,
                tag,
                content,
            ),
        )
        note = _fetch_note(c, note_id)
        if note is None:
            raise services.ServiceError("database_unavailable", "学习笔记保存后未能回读")

    synced = sync_note_to_graph(note_id, build)
    return dict(note=note, graph_synced=synced, build_id=build)


def update_note(
    note_id: str,
    *,
    build_id: str,
    entity_id: str,
    related_entity_id: str | None,
    title: str,
    tag: str,
    content: str,
    version: int,
) -> dict:
    settings = services.selected(build_id)
    entity, build = _resolve_entities(entity_id, related_entity_id, settings["build_id"])

    with services.study_relational(_settings=settings) as c:
        c.execute(
            "CALL qihuang_study.sp_save_study_note(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                "UPDATE",
                note_id,
                version,
                entity["id"],
                entity["label"],
                entity["type"],
                related_entity_id,
                title,
                tag,
                content,
            ),
        )
        note = _fetch_note(c, note_id)
        if note is None:
            raise services.ServiceError("note_not_found", "该学习笔记不存在或已被删除")

    synced = sync_note_to_graph(note_id, build)
    return dict(note=note, graph_synced=synced, build_id=build)


def delete_note(note_id: str, version: int, build_id: str) -> dict:
    settings = services.selected(build_id)
    build = settings["build_id"]

    with services.study_relational(_settings=settings) as c:
        c.execute("SELECT version FROM qihuang_study.study_note WHERE id = %s FOR UPDATE", (note_id,))
        row = c.fetchone()
        if row is None:
            raise services.ServiceError("note_not_found", "该学习笔记不存在或已被删除")
        if int(row["version"]) != version:
            raise services.ServiceError("note_conflict", "笔记已被其他操作修改，请重新加载最新版本")
        c.execute("DELETE FROM qihuang_study.study_note WHERE id = %s", (note_id,))

    synced = sync_note_to_graph(note_id, build)
    return dict(deleted_id=note_id, graph_synced=synced, build_id=build)


def list_audit(note_id: str | None = None, limit: int = 20, build_id: str | None = None) -> dict:
    settings = services.selected(build_id)
    build = settings["build_id"]

    with services.study_relational(_settings=settings) as c:
        if note_id is not None:
            c.execute(
                "SELECT audit_id, note_id, entity_id, action, old_title, new_title, changed_at "
                "FROM qihuang_study.study_note_audit WHERE note_id = %s "
                "ORDER BY changed_at DESC, audit_id DESC LIMIT %s",
                (note_id, limit),
            )
        else:
            c.execute(
                "SELECT audit_id, note_id, entity_id, action, old_title, new_title, changed_at "
                "FROM qihuang_study.study_note_audit "
                "ORDER BY changed_at DESC, audit_id DESC LIMIT %s",
                (limit,),
            )
        items = [serialize_audit(row) for row in c.fetchall()]

    return dict(items=items, build_id=build)


def related_notes(entity_id: str, limit: int = 20, build_id: str | None = None) -> dict:
    """One-hop related notes discovered via Neo4j LINK edges and verified against relational state."""
    settings = services.selected(build_id)
    build = settings["build_id"]
    with services.graph(readonly=True) as session:
        generation = graph.require_projection(session, build)
        candidates = session.run(
            RELATED_NOTES_CYPHER,
            generation=generation,
            entity_id=entity_id,
            limit=limit,
        ).data()

    if not candidates:
        return dict(items=[], build_id=build)

    candidate_ids = list(dict.fromkeys(row["note_id"] for row in candidates))
    with services.study_relational(_settings=settings) as c:
        c.execute(
            "SELECT " + NOTE_COLUMNS + " FROM qihuang_study.study_note WHERE id = ANY(%s)",
            (candidate_ids,),
        )
        fresh = {row["id"]: serialize_note(row) for row in c.fetchall()}

    items = []
    for row in candidates:
        note = fresh.get(row["note_id"])
        # Filter deleted, version-mismatched, or re-targeted notes so stale graph edges never leak.
        if note is None:
            continue
        if note["version"] != int(row["version"]) or note["entity_id"] != row["entity_id"]:
            continue
        items.append(dict(note=note, relation=row["relation"], source_id=row["source_id"]))

    return dict(items=items, build_id=build)

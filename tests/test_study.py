"""Offline behavioral, contract, and security tests for M8 Study Workspace.

Covers A01-A09 offline behavioral contracts without mutating PostgreSQL, Vastbase, or Neo4j:
    python -m unittest -v tests.test_study
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT), str(ROOT / "scripts")):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from backend import graph, queries, services, study, vocab
from backend.app import app
import setup_study
import sync_study_graph

BUILD_ID = "a" * 64
SCHEMA = "qihuang_" + "a" * 24
SI_JUN = "bencaodian:formula:si_jun_zi_tang"
REN_SHEN = "bencaodian:herb:ren_shen"
GAN_CAO = "bencaodian:herb:gan_cao"
NOTE_UUID_1 = "11111111-1111-4111-8111-111111111111"
NOTE_UUID_2 = "22222222-2222-4222-8222-222222222222"


class InMemoryStudyStore:
    """Simulates qihuang_study.study_note, sp_save_study_note, triggers, and v_study_tag_summary."""

    def __init__(self):
        self.notes: dict[str, dict] = {}
        self.audits: list[dict] = []
        self.calls: list[tuple] = []
        self._audit_seq = 0
        self._tick = 0

    def _now(self) -> datetime:
        self._tick += 1
        return datetime(2026, 12, 24, 12, 0, self._tick, tzinfo=timezone.utc)

    def cursor(self):
        store = self

        class _Cursor:
            def __init__(self):
                self._rows = []

            def execute(self, stmt, params=None):
                params = tuple(params or ())
                if stmt.startswith("CALL qihuang_study.sp_save_study_note"):
                    store.calls.append(params)
                    op, nid, exp_ver, eid, elabel, etype, rel_id, title, tag, content = params
                    now = store._now()
                    if op == "INSERT":
                        store.notes[nid] = dict(
                            id=nid, entity_id=eid, entity_label=elabel, entity_type=etype,
                            related_entity_id=rel_id, title=title, tag=tag, content=content,
                            version=1, created_at=now, updated_at=now,
                        )
                        store._audit_seq += 1
                        store.audits.append(dict(
                            audit_id=store._audit_seq, note_id=nid, entity_id=eid,
                            action="INSERT", old_title=None, new_title=title, changed_at=now,
                        ))
                    elif op == "UPDATE":
                        existing = store.notes.get(nid)
                        if existing is None:
                            raise services.ServiceError("note_not_found", "该学习笔记不存在或已被删除")
                        if existing["version"] != exp_ver:
                            raise services.ServiceError("note_conflict", "笔记已被其他操作修改，请重新加载最新版本")
                        old_title = existing["title"]
                        existing.update(
                            entity_id=eid, entity_label=elabel, entity_type=etype,
                            related_entity_id=rel_id, title=title, tag=tag, content=content,
                            version=existing["version"] + 1, updated_at=now,
                        )
                        store._audit_seq += 1
                        store.audits.append(dict(
                            audit_id=store._audit_seq, note_id=nid, entity_id=eid,
                            action="UPDATE", old_title=old_title, new_title=title, changed_at=now,
                        ))
                    self._rows = []
                elif stmt.startswith("SELECT version FROM qihuang_study.study_note WHERE id = %s FOR UPDATE"):
                    row = store.notes.get(params[0])
                    self._rows = [{"version": row["version"]}] if row else []
                elif stmt.startswith("DELETE FROM qihuang_study.study_note WHERE id = %s"):
                    removed = store.notes.pop(params[0])
                    now = store._now()
                    store._audit_seq += 1
                    store.audits.append(dict(
                        audit_id=store._audit_seq, note_id=removed["id"], entity_id=removed["entity_id"],
                        action="DELETE", old_title=removed["title"], new_title=None, changed_at=now,
                    ))
                    self._rows = []
                elif stmt.startswith("SELECT " + study.NOTE_COLUMNS + " FROM qihuang_study.study_note WHERE id = %s"):
                    row = store.notes.get(params[0])
                    self._rows = [dict(row)] if row else []
                elif stmt.startswith("SELECT " + study.NOTE_COLUMNS + " FROM qihuang_study.study_note WHERE id = ANY(%s)"):
                    wanted = set(params[0])
                    self._rows = [dict(n) for nid, n in store.notes.items() if nid in wanted]
                elif stmt.startswith("SELECT count(*) AS total FROM qihuang_study.study_note"):
                    filtered = self._filter(stmt, params)
                    self._rows = [{"total": len(filtered)}]
                elif stmt.startswith("SELECT " + study.NOTE_COLUMNS + " FROM qihuang_study.study_note"):
                    limit, offset = params[-2], params[-1]
                    filtered = self._filter(stmt, params[:-2])
                    filtered.sort(key=lambda r: r["id"])
                    filtered.sort(key=lambda r: r["updated_at"], reverse=True)
                    self._rows = [dict(r) for r in filtered[offset : offset + limit]]
                elif stmt.startswith("SELECT tag, note_count, last_updated_at FROM qihuang_study.v_study_tag_summary"):
                    grouped = {}
                    for n in store.notes.values():
                        cur = grouped.get(n["tag"])
                        if cur is None:
                            grouped[n["tag"]] = {"tag": n["tag"], "note_count": 1, "last_updated_at": n["updated_at"]}
                        else:
                            cur["note_count"] += 1
                            if n["updated_at"] > cur["last_updated_at"]:
                                cur["last_updated_at"] = n["updated_at"]
                    self._rows = [grouped[k] for k in sorted(grouped)]
                elif "FROM qihuang_study.study_note_audit" in stmt:
                    rows = list(store.audits)
                    if "WHERE note_id = %s" in stmt:
                        nid, limit = params
                        rows = [a for a in rows if a["note_id"] == nid]
                    else:
                        limit = params[0]
                    rows.sort(key=lambda a: (a["changed_at"], a["audit_id"]), reverse=True)
                    self._rows = [dict(a) for a in rows[:limit]]
                else:
                    raise AssertionError(f"Unexpected study SQL: {stmt!r}")

            def _filter(self, stmt, params):
                rows = list(store.notes.values())
                idx = 0
                if "entity_id = %s" in stmt:
                    eid = params[idx]
                    idx += 1
                    rows = [r for r in rows if r["entity_id"] == eid]
                if "tag = %s" in stmt:
                    tag = params[idx]
                    idx += 1
                    rows = [r for r in rows if r["tag"] == tag]
                if "title LIKE %s" in stmt:
                    pat = params[idx]
                    idx += 2
                    needle = pat.strip("%").replace(r"\%", "%").replace(r"\_", "_").replace(r"\\", "\\")
                    rows = [r for r in rows if needle in r["title"] or needle in r["content"]]
                return rows

            def fetchone(self):
                return self._rows[0] if self._rows else None

            def fetchall(self):
                return list(self._rows)

        return _Cursor()


class StudyWorkspaceAPITests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        self.store = InMemoryStudyStore()
        self.entities = {
            SI_JUN: {"id": SI_JUN, "label": "四君子汤", "type": "formula"},
            REN_SHEN: {"id": REN_SHEN, "label": "人参", "type": "herb"},
            GAN_CAO: {"id": GAN_CAO, "label": "甘草", "type": "herb"},
        }

    def _patch_env(self, *, graph_session=None):
        settings = {"database_engine": "vastbase", "schema": SCHEMA, "build_id": BUILD_ID}

        @contextmanager
        def fake_core(build_id=None, *, _settings=None):
            if build_id is not None and build_id != BUILD_ID:
                raise services.ServiceError("snapshot_changed", "数据批次已更新，请刷新后重试")
            cur = MagicMock()

            def exec_core(stmt, params=None):
                if stmt == "SELECT id FROM build":
                    cur.fetchone.return_value = {"id": BUILD_ID}
                elif stmt == "SELECT * FROM entity WHERE id=%s":
                    cur.fetchone.return_value = self.entities.get(params[0])
                else:
                    raise AssertionError(f"Unexpected core SQL: {stmt}")

            cur.execute.side_effect = exec_core
            yield cur

        @contextmanager
        def fake_study(build_id=None, *, _settings=None):
            if build_id is not None and build_id != BUILD_ID:
                raise services.ServiceError("snapshot_changed", "数据批次已更新，请刷新后重试")
            yield self.store.cursor()

        @contextmanager
        def fake_graph(readonly=False):
            if graph_session is None:
                raise services.ServiceError("neo4j_unavailable", "图数据库暂时不可用")
            yield graph_session

        return (
            patch.object(services, "application", return_value=settings),
            patch.object(services, "relational", side_effect=fake_core),
            patch.object(services, "study_relational", side_effect=fake_study),
            patch.object(services, "graph", side_effect=fake_graph),
        )

    def test_a01_uninitialized_study_returns_503_without_affecting_core(self):
        class MissingSchemaError(services.psycopg2.Error):
            pgcode = "3F000"

        settings = {"database_engine": "vastbase", "schema": SCHEMA, "build_id": BUILD_ID}
        study_cfg = {"host": "127.0.0.1", "port": 5432, "dbname": "db04", "user": "study_writer"}
        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.execute.side_effect = MissingSchemaError("no schema")

        with patch.object(services, "application", return_value=settings), \
                patch.object(services, "config", return_value=study_cfg), \
                patch.object(services.psycopg2, "connect", return_value=db):
            r = self.client.get("/api/v1/study/notes")
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["error"]["code"], "study_not_initialized")
            db.rollback.assert_called_once()
            db.close.assert_called_once()

        # Core live endpoint unaffected
        self.assertEqual(self.client.get("/api/v1/health/live").status_code, 200)

    def test_a02_a05_crud_call_procedure_audit_order_and_optimistic_locking(self):
        fake_session = MagicMock()
        fake_session.run.side_effect = lambda cypher, **kw: MagicMock(
            single=lambda: (
                {"complete": True, "generation": BUILD_ID}
                if "Projection" in cypher
                else {"synced": 1, "removed": 1}
            ),
            consume=lambda: None,
        )

        p1, p2, p3, p4 = self._patch_env(graph_session=fake_session)
        with p1, p2, p3, p4:
            # 1. Create -> 201 + graph_synced=True + sp_save_study_note called
            r_create = self.client.post(
                "/api/v1/study/notes",
                json={
                    "build_id": BUILD_ID,
                    "entity_id": SI_JUN,
                    "related_entity_id": REN_SHEN,
                    "title": "四君子汤组成复习",
                    "tag": "配伍心得",
                    "content": "人参为君药，白术为臣药。",
                },
            )
            self.assertEqual(r_create.status_code, 201, r_create.text)
            created = r_create.json()
            self.assertTrue(created["graph_synced"])
            note = created["note"]
            self.assertEqual(note["version"], 1)
            self.assertEqual(note["entity_label"], "四君子汤")
            self.assertEqual(note["entity_type"], "formula")
            self.assertEqual(self.store.calls[0][0], "INSERT")

            # 2. Update with valid version -> 200, version=2
            r_update = self.client.put(
                f"/api/v1/study/notes/{note['id']}",
                json={
                    "build_id": BUILD_ID,
                    "entity_id": SI_JUN,
                    "related_entity_id": GAN_CAO,
                    "title": "四君子汤配伍精要",
                    "tag": "功效记忆",
                    "content": "益气健脾，甘草调和诸药。",
                    "version": 1,
                },
            )
            self.assertEqual(r_update.status_code, 200)
            self.assertEqual(r_update.json()["note"]["version"], 2)
            self.assertEqual(self.store.calls[1][0], "UPDATE")

            # 3. Stale version update -> 409 note_conflict
            r_conflict = self.client.put(
                f"/api/v1/study/notes/{note['id']}",
                json={
                    "build_id": BUILD_ID,
                    "entity_id": SI_JUN,
                    "related_entity_id": None,
                    "title": "旧版本覆盖尝试",
                    "tag": "其他",
                    "content": "应被拒绝",
                    "version": 1,
                },
            )
            self.assertEqual(r_conflict.status_code, 409)
            self.assertEqual(r_conflict.json()["error"]["code"], "note_conflict")

            # 4. List notes with keyword & tag summary
            r_list = self.client.get("/api/v1/study/notes", params={"q": "健脾", "tag": "功效记忆"})
            self.assertEqual(r_list.status_code, 200)
            listed = r_list.json()
            self.assertEqual(listed["total"], 1)
            self.assertEqual(listed["tag_summary"], [{"tag": "功效记忆", "note_count": 1, "last_updated_at": listed["items"][0]["updated_at"]}])

            # 5. Delete with wrong version -> 409; right version -> 200; repeat -> 404
            r_del_bad = self.client.delete(f"/api/v1/study/notes/{note['id']}", params={"version": 1, "build_id": BUILD_ID})
            self.assertEqual(r_del_bad.status_code, 409)
            r_del_ok = self.client.delete(f"/api/v1/study/notes/{note['id']}", params={"version": 2, "build_id": BUILD_ID})
            self.assertEqual(r_del_ok.status_code, 200)
            self.assertEqual(r_del_ok.json()["deleted_id"], note["id"])
            r_del_404 = self.client.delete(f"/api/v1/study/notes/{note['id']}", params={"version": 2, "build_id": BUILD_ID})
            self.assertEqual(r_del_404.status_code, 404)
            self.assertEqual(r_del_404.json()["error"]["code"], "note_not_found")

            # 6. Audit retains INSERT -> UPDATE -> DELETE in reverse chronological order
            r_audit = self.client.get("/api/v1/study/audit", params={"note_id": note["id"]})
            self.assertEqual(r_audit.status_code, 200)
            audits = r_audit.json()["items"]
            self.assertEqual([a["action"] for a in audits], ["DELETE", "UPDATE", "INSERT"])
            self.assertEqual(audits[0]["old_title"], "四君子汤配伍精要")
            self.assertIsNone(audits[0]["new_title"])
            self.assertEqual(audits[2]["new_title"], "四君子汤组成复习")
            self.assertIsNone(audits[2]["old_title"])

    def test_a07_graph_offline_degrades_write_to_graph_synced_false_and_related_to_503(self):
        p1, p2, p3, p4 = self._patch_env(graph_session=None)
        with p1, p2, p3, p4:
            r = self.client.post(
                "/api/v1/study/notes",
                json={
                    "build_id": BUILD_ID,
                    "entity_id": REN_SHEN,
                    "related_entity_id": None,
                    "title": "人参补气笔记",
                    "tag": "功效记忆",
                    "content": "大补元气。",
                },
            )
            self.assertEqual(r.status_code, 201)
            self.assertFalse(r.json()["graph_synced"])

            # Related query must report 503 neo4j_unavailable rather than silently returning 0 items
            r_rel = self.client.get("/api/v1/study/related", params={"entity_id": SI_JUN})
            self.assertEqual(r_rel.status_code, 503)
            self.assertEqual(r_rel.json()["error"]["code"], "neo4j_unavailable")

    def test_a04_related_notes_preserves_direction_and_filters_stale_graph_candidates(self):
        # Seed one current note (v2) and one note whose entity changed
        now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)
        self.store.notes[NOTE_UUID_1] = dict(
            id=NOTE_UUID_1, entity_id=REN_SHEN, entity_label="人参", entity_type="herb",
            related_entity_id=None, title="人参君药笔记", tag="配伍心得", content="四君子汤君药。",
            version=2, created_at=now, updated_at=now,
        )
        self.store.notes[NOTE_UUID_2] = dict(
            id=NOTE_UUID_2, entity_id=GAN_CAO, entity_label="甘草", entity_type="herb",
            related_entity_id=None, title="甘草笔记", tag="其他", content="调和诸药。",
            version=3, created_at=now, updated_at=now,
        )

        fake_session = MagicMock()
        fake_session.run.side_effect = [
            MagicMock(single=lambda: {"complete": True, "generation": BUILD_ID}),
            MagicMock(data=lambda: [
                # Valid fresh match
                {"note_id": NOTE_UUID_1, "version": 2, "entity_id": REN_SHEN, "relation": "CONTAINS", "source_id": SI_JUN},
                # Stale version match (graph has v1, DB has v3) -> must be filtered out
                {"note_id": NOTE_UUID_2, "version": 1, "entity_id": GAN_CAO, "relation": "CONTAINS", "source_id": SI_JUN},
                # Deleted note -> must be filtered out
                {"note_id": "33333333-3333-4333-8333-333333333333", "version": 1, "entity_id": REN_SHEN, "relation": "CONTAINS", "source_id": SI_JUN},
            ]),
        ]

        p1, p2, p3, p4 = self._patch_env(graph_session=fake_session)
        with p1, p2, p3, p4:
            r = self.client.get("/api/v1/study/related", params={"entity_id": SI_JUN})
        self.assertEqual(r.status_code, 200)
        items = r.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["note"]["id"], NOTE_UUID_1)
        self.assertEqual(items[0]["relation"], "CONTAINS")
        self.assertEqual(items[0]["source_id"], SI_JUN)

    def test_a09_origin_guard_and_validation_boundaries(self):
        # Cross-site POST, PUT, DELETE on /api/v1/study/* are blocked with 403 origin_denied
        for method, path in (
            ("POST", "/api/v1/study/notes"),
            ("PUT", f"/api/v1/study/notes/{NOTE_UUID_1}"),
            ("DELETE", f"/api/v1/study/notes/{NOTE_UUID_1}?version=1&build_id={BUILD_ID}"),
        ):
            r = self.client.request(method, path, headers={"Sec-Fetch-Site": "cross-site"}, json={})
            self.assertEqual(r.status_code, 403, (method, path))
            self.assertEqual(r.json()["error"]["code"], "origin_denied")

        # Same entity_id and related_entity_id rejected -> 422
        r_same = self.client.post(
            "/api/v1/study/notes",
            json={
                "build_id": BUILD_ID,
                "entity_id": SI_JUN,
                "related_entity_id": SI_JUN,
                "title": "自对比",
                "tag": "易混鉴别",
                "content": "内容",
            },
        )
        self.assertEqual(r_same.status_code, 422)
        self.assertEqual(r_same.json()["error"]["code"], "invalid_query")

        # Blank content, invalid tag, oversized title, invalid UUID -> 422
        for payload in (
            {"build_id": BUILD_ID, "entity_id": SI_JUN, "title": "  ", "tag": "其他", "content": "正文"},
            {"build_id": BUILD_ID, "entity_id": SI_JUN, "title": "标题", "tag": "非法标签", "content": "正文"},
            {"build_id": BUILD_ID, "entity_id": SI_JUN, "title": "标" * 121, "tag": "其他", "content": "正文"},
            {"build_id": BUILD_ID, "entity_id": SI_JUN, "title": "标题", "tag": "其他", "content": "正" * 10001},
        ):
            self.assertEqual(self.client.post("/api/v1/study/notes", json=payload).status_code, 422)
        self.assertEqual(self.client.delete(f"/api/v1/study/notes/not-a-uuid?version=1&build_id={BUILD_ID}").status_code, 422)


class StudyScriptsOfflineTests(unittest.TestCase):
    def test_sync_study_graph_diff_and_repair_logic(self):
        rel_notes = {
            NOTE_UUID_1: {
                "id": NOTE_UUID_1, "entity_id": SI_JUN, "related_entity_id": REN_SHEN,
                "title": "四君子汤", "tag": "配伍心得", "version": 2, "updated_at": "2026-12-24T12:00:00Z",
            },
            NOTE_UUID_2: {
                "id": NOTE_UUID_2, "entity_id": "bencaodian:formula:removed_old", "related_entity_id": None,
                "title": "历史条目", "tag": "其他", "version": 1, "updated_at": "2026-12-24T12:00:00Z",
            },
        }
        graph_notes = {
            NOTE_UUID_1: {
                "id": NOTE_UUID_1, "entity_id": SI_JUN, "title": "四君子汤", "tag": "配伍心得",
                "version": 1, "updated_at": "2026-12-24T11:00:00Z",
                "annotates": [SI_JUN], "compares": [], "tags": ["配伍心得"],
            },
            "99999999-9999-4999-8999-999999999999": {
                "id": "99999999-9999-4999-8999-999999999999", "entity_id": REN_SHEN, "title": "孤立节点",
                "tag": "其他", "version": 1, "updated_at": "2026-12-24T10:00:00Z",
                "annotates": [REN_SHEN], "compares": [], "tags": ["其他"],
            },
        }
        diff = sync_study_graph.compute_diff(rel_notes, graph_notes, {SI_JUN, REN_SHEN}, ["旧空标签"])
        self.assertEqual(diff["stale"], [NOTE_UUID_1])
        self.assertEqual(diff["orphaned"], ["99999999-9999-4999-8999-999999999999"])
        self.assertEqual(diff["unresolved"], [NOTE_UUID_2])
        self.assertEqual(diff["orphan_tags"], ["旧空标签"])
        self.assertEqual(diff["discrepancies"], 4)

    def test_setup_study_dry_run_honors_config_dir_and_ddl_constraints(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp)
            (cfg / "vastbase.json").write_text(
                json.dumps({"host": "127.0.0.1", "port": 5432, "dbname": "db04", "user": "admin_user", "password": "pw"}),
                encoding="utf-8",
            )
            (cfg / "vastbase_study.json").write_text(
                json.dumps({"host": "127.0.0.1", "port": 5432, "dbname": "db04", "user": "study_writer", "password": "pw2"}),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"QIHUANG_CONFIG_DIR": str(cfg)}):
                code = setup_study.main(["--engine", "vastbase", "--dry-run"])
            self.assertEqual(code, 0)

        ddl = (ROOT / "scripts" / "study_ddl.sql").read_text(encoding="utf-8")
        for token in (
            "CREATE SCHEMA IF NOT EXISTS qihuang_study",
            "qihuang_study.study_note",
            "qihuang_study.study_note_audit",
            "qihuang_study.v_study_tag_summary",
            "trg_study_note_touch",
            "trg_study_note_audit",
            "CREATE OR REPLACE PROCEDURE qihuang_study.sp_save_study_note",
            "SECURITY DEFINER",
        ):
            self.assertIn(token, ddl)

        vb_ddl = setup_study.render_ddl(ddl, "vastbase")
        self.assertIn("AS\nDECLARE", vb_ddl)
        self.assertNotIn("LANGUAGE plpgsql\nSET search_path = qihuang_study, pg_catalog\nAS $$", vb_ddl.split("sp_save_study_note")[1])
        self.assertEqual(setup_study.render_ddl(ddl, "postgresql"), ddl)


if __name__ == "__main__":
    unittest.main()

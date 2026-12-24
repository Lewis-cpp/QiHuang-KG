"""Governance regression suite for backend SSOT, lifecycle, error bounds, and OpenAPI contracts."""

import ast
import io
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient
from neo4j import READ_ACCESS, WRITE_ACCESS
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import ai, explain, graph, model_client, queries, schemas, services, vocab
from backend.app import app


class BackendGovernanceTests(unittest.TestCase):
    def test_vocab_and_schemas_zero_driver_dependencies(self):
        vocab_tree = ast.parse((ROOT / "backend/vocab.py").read_text(encoding="utf-8"))
        vocab_imports = {
            node.module if isinstance(node, ast.ImportFrom) else alias.name
            for node in ast.walk(vocab_tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in (node.names if isinstance(node, ast.Import) else [None])
        }
        self.assertEqual(vocab_imports, {"os", "pathlib", "re", "unicodedata"})
        self.assertTrue(vocab_imports <= sys.stdlib_module_names)

        schemas_tree = ast.parse((ROOT / "backend/schemas.py").read_text(encoding="utf-8"))
        forbidden = {"psycopg2", "neo4j", "fastapi", "starlette", "httpx", "services"}
        for node in ast.walk(schemas_tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name.split(".")[0], forbidden)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn((node.module or "").split(".")[0], forbidden)
                for alias in node.names:
                    self.assertNotIn(alias.name, forbidden)

        self.assertEqual(set(vocab.TYPES), set(vocab.TYPE_LABELS))
        self.assertEqual(set(services.ERROR_STATUS) & set(vocab.UNAVAILABLE_ERRORS), set())
        self.assertEqual(vocab.chinese(vocab.NATURE_V1, "unknown_code"), "unknown_code")
        with self.assertRaises(ValueError):
            vocab.resolve_json_pointer({"a": "scalar"}, "/a/0")
        with self.assertRaises(ValueError):
            vocab.resolve_json_pointer({"a": 1}, None)

    def test_evidence_priority_order_in_explain_and_sample_source(self):
        # 十枣汤 -> 大戟 (da_ji_2) has both curated and source_quote correction evidence.
        bundle = explain.gather("bencaodian:formula:shi_zao_tang")
        da_ji = next(m for m in bundle["materials"] if m["kind"] == "composition" and m["herb"] == "大戟")
        with services.relational() as c:
            c.execute("SELECT id, kind FROM evidence WHERE id = ANY(%s)", (da_ji["evidence_ids"],))
            kinds = {row["id"]: row["kind"] for row in c.fetchall()}
        self.assertEqual(kinds[da_ji["evidence_ids"][0]], "source_quote")

        client = TestClient(app)
        rel = client.get(
            "/api/v1/relation-queries",
            params={"template": "formula_herbs", "entity_id": "bencaodian:formula:shi_zao_tang"},
        ).json()
        da_ji_edge = next(e for e in rel["edges"].values() if e["target_id"] == "bencaodian:herb:da_ji_2")
        self.assertEqual(da_ji["evidence_ids"], da_ji_edge["evidence_ids"])

        sample = services.sample_source()
        self.assertEqual(len(sample["nodes"]), 6)
        self.assertEqual(len(sample["edges"]), 5)
        self.assertTrue(all(edge["evidence_ids"] for edge in sample["edges"]))

    def test_health_and_sample_avoid_torn_config_reads_and_derive_bootstrap_nodes(self):
        real = services.application()

        def single_read():
            calls = iter([real])
            return lambda: next(calls, {**real, "build_id": "0" * 64, "database_engine": "vastbase"})

        with patch.object(services, "application", side_effect=single_read()):
            db_health = services.database_health()
        self.assertEqual(db_health["build_id"], real["build_id"])
        self.assertEqual(db_health["engine"], real["database_engine"])

        with patch.object(services, "application", side_effect=single_read()):
            g_health = services.graph_health()
        self.assertEqual(g_health["build_id"], real["build_id"])

        # sample_graph queries nodes via bootstrap LINK existence as well as legacy scope property.
        fake_session = MagicMock()
        fake_session.run.side_effect = [
            MagicMock(single=lambda: {"p": True}),
            MagicMock(data=lambda: [{"id": "n1", "label": "四君子汤", "type": "formula"}]),
            MagicMock(data=lambda: [{"id": "e1", "source_id": "n1", "target_id": "n2",
                                     "relation": "CONTAINS", "evidence_ids": ["ev1"]}]),
        ]
        with patch.object(services, "graph") as graph_ctx:
            graph_ctx.return_value.__enter__.return_value = fake_session
            sample = services.sample_graph()
        graph_ctx.assert_called_once_with(readonly=True)
        node_cypher = fake_session.run.call_args_list[1].args[0]
        self.assertIn(":LINK {build_id:$build,scope:'bootstrap'}", node_cypher)
        self.assertEqual(sample["scope"], "bootstrap")

    def test_reader_config_validation_and_non_mutation(self):
        real_app = services.application()
        original = {"host": "127.0.0.1", "port": 15432, "dbname": "qihuang", "user": "qihuang_reader", "connect_timeout": 10}
        snapshot = dict(original)

        def fake_config(name):
            return real_app if name == "app" else original

        with patch.object(services, "config", side_effect=fake_config), \
                patch.object(services.psycopg2, "connect", side_effect=services.psycopg2.OperationalError("down")) as connect:
            with self.assertRaises(services.ServiceError) as ctx:
                with services.relational():
                    pass
            self.assertEqual(ctx.exception.code, "database_unavailable")
            self.assertEqual(connect.call_args.kwargs["connect_timeout"], 3)
            self.assertEqual(original, snapshot, "caller config dict must not be mutated")

        bad_reader = {**original, "unexpected_option": "1"}
        with patch.object(services, "config", side_effect=lambda n: real_app if n == "app" else bad_reader):
            with self.assertRaises(services.ServiceError) as ctx:
                with services.relational():
                    pass
            self.assertEqual(ctx.exception.code, real_app["database_engine"] + "_reader_not_configured")

    def test_reject_writable_transaction_before_query(self):
        with patch.object(services, "_take_idle", return_value=None), patch.object(services.psycopg2, "connect") as connect:
            db = connect.return_value
            cursor = db.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [{"id": services.application()["build_id"], "read_only": "off"}]
            with self.assertRaises(services.ServiceError) as ctx:
                with services.relational():
                    self.fail("writable transaction exposed to caller")
            self.assertEqual(ctx.exception.code, "database_unavailable")
            db.close.assert_called_once()

    def test_vastbase_reuses_only_clean_connections_and_reconnects_before_yield(self):
        settings = dict(services.application(), database_engine="vastbase")
        params = dict(host="localhost", port=5432, dbname="test", user="reader")
        timeout = services.psycopg2.OperationalError("timeout expired")
        first, second = MagicMock(closed=False), MagicMock(closed=False)
        for db in (first, second):
            db.cursor.return_value.__enter__.return_value.fetchall.return_value = [
                dict(id=settings["build_id"], read_only="on")]
        with patch.object(services, "_VASTBASE_IDLE", services.queue.LifoQueue(1)), \
                patch.object(services, "config", return_value=params), \
                patch.object(services.psycopg2, "connect", side_effect=[timeout, first, second]) as connect:
            for _ in range(2):
                with services.relational(_settings=settings):
                    pass
            self.assertEqual(connect.call_count, 2)
            self.assertEqual(first.rollback.call_count, 2)
            first.set_session.side_effect = services.psycopg2.InterfaceError("closed")
            with self.assertRaises(services.ServiceError):
                with services.relational(_settings=settings):
                    raise timeout
            first.close.assert_called_once()
            second.close.assert_called_once()
            self.assertEqual(connect.call_count, 3)

    def test_neo4j_driver_reuse_readonly_mode_and_narrow_error_boundary(self):
        fake_driver_a, fake_driver_b = MagicMock(), MagicMock()
        cfg_a = {"uri": "bolt://127.0.0.1:17687", "user": "neo4j", "password": "pw1", "database": "neo4j"}
        cfg_b = {"uri": "bolt://127.0.0.1:17687", "user": "neo4j", "password": "pw2", "database": "neo4j"}
        services.close_graph_driver()
        try:
            with patch.object(services, "config", return_value=cfg_a), \
                    patch.object(services.GraphDatabase, "driver", side_effect=[fake_driver_a, fake_driver_b]) as factory:
                with services.graph(readonly=True):
                    pass
                with services.graph(readonly=False):
                    pass
                self.assertEqual(factory.call_count, 1)
                self.assertEqual(fake_driver_a.session.call_args_list[0].kwargs["default_access_mode"], READ_ACCESS)
                self.assertEqual(fake_driver_a.session.call_args_list[1].kwargs["default_access_mode"], WRITE_ACCESS)

                # Caller ValueError/KeyError must propagate instead of being masked as neo4j_unavailable.
                with self.assertRaises(ValueError):
                    with services.graph(readonly=True):
                        raise ValueError("verification failed")
                with self.assertRaises(KeyError):
                    with services.graph(readonly=True):
                        raise KeyError("bug_key")

            # Rotating credentials closes the previous driver and creates a new one.
            with patch.object(services, "config", return_value=cfg_b), \
                    patch.object(services.GraphDatabase, "driver", return_value=fake_driver_b):
                with services.graph(readonly=True):
                    pass
            fake_driver_a.close.assert_called_once()

            # Incomplete neo4j.json raises neo4j_not_configured rather than KeyError.
            with patch.object(services, "config", return_value={"uri": "bolt://127.0.0.1:17687"}):
                with self.assertRaises(services.ServiceError) as ctx:
                    with services.graph(readonly=True):
                        pass
                self.assertEqual(ctx.exception.code, "neo4j_not_configured")
        finally:
            services.close_graph_driver()

    def test_build_scoped_lexicon_and_category_caches(self):
        explain._LEXICON_CACHE.clear()
        explain.gather("bencaodian:formula:si_jun_zi_tang")

        real_relational = services.relational

        class CountingCursor:
            def __init__(self, inner):
                self.inner = inner
                self.statements = []

            def execute(self, sql, params=None):
                self.statements.append(sql)
                return self.inner.execute(sql, params) if params is not None else self.inner.execute(sql)

            def __getattr__(self, name):
                return getattr(self.inner, name)

        captured = []

        def tracked_relational(build_id=None, **kw):
            from contextlib import contextmanager

            @contextmanager
            def _ctx():
                with real_relational(build_id, **kw) as c:
                    wrapped = CountingCursor(c)
                    captured.append(wrapped)
                    yield wrapped

            return _ctx()

        with patch.object(services, "relational", side_effect=tracked_relational):
            explain.gather("bencaodian:formula:zhu_ling_tang")
        joined = "\n".join(captured[0].statements)
        self.assertNotIn("WHERE type='herbal_piece'", joined, "cached lexicon must skip full-table scans")

        ai._CATEGORY_CACHE.clear()
        with services.relational() as c:
            build = queries.current_build(c)
            first = ai.categories(c, "formula", build)
        no_db_cursor = MagicMock()
        no_db_cursor.execute.side_effect = AssertionError("Category cache miss on identical build_id")
        self.assertEqual(ai.categories(no_db_cursor, "formula", build), first)

    def test_model_client_config_types_slot_reentrancy_logging_and_permissions(self):
        bad_configs = [
            {"base_url": "https://example.com/v1", "model": "m", "api_key": "k", "timeout_seconds": "bad"},
            {"base_url": "https://example.com/v1", "model": "m", "api_key": "k", "timeout_seconds": True},
            {"base_url": "https://example.com/v1", "model": "m", "api_key": "k", "max_completion_tokens": None},
            {"base_url": "https://example.com/v1", "model": "m", "api_key": 12345},
            {"base_url": 123, "model": "m", "api_key": "k"},
        ]
        client = TestClient(app, raise_server_exceptions=False)
        for bad in bad_configs:
            with patch.object(model_client, "config", return_value=bad), \
                    patch.dict(os.environ, {}, clear=False):
                os.environ.pop("QIHUANG_MODEL_API_KEY", None)
                with self.assertRaises(services.ServiceError) as ctx:
                    model_client.settings()
                self.assertEqual(ctx.exception.code, "invalid_model_config")
                self.assertEqual(model_client.status()["status"], "not_configured")
                res = client.post("/api/v1/ai/query", json={"question": "四君子汤"})
                self.assertEqual(res.status_code, 503)
                self.assertEqual(res.json()["error"]["code"], "invalid_model_config")

        # Explain holds its single slot across attempt 1 and attempt 2, even when the 2nd slot is already busy,
        # and records validation_failed on BOTH failed attempts.
        bad_out = {"sections": [{"heading": "组成与配伍", "sentences": [{"text": "黄芪为君药。", "citations": ["M2"]}]}],
                   "insufficient": []}
        calls = []

        def fake_post_json(request):
            calls.append(1)
            return httpx.Response(200, json={
                "id": f"req-{len(calls)}",
                "model": "concrete-model-v1",
                "usage": {"completion_tokens": 7},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(bad_out, ensure_ascii=False)}}],
            })

        selected = dict(base_url="https://model.example.invalid/v1", model="alias-model", api_key="secret-k",
                        timeout=2.0, tokens=64, fingerprint="fp")
        real_httpx_client = httpx.Client
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "nested" / "ai-calls.jsonl"
            # Occupy 1 of the 2 global slots before calling explain().
            self.assertTrue(model_client.SLOTS.acquire(blocking=False))
            try:
                with patch.object(model_client, "settings", return_value=selected), \
                        patch.object(model_client, "CALL_LOG", log_path), \
                        patch.object(model_client.httpx, "Client",
                                     side_effect=lambda **kw: real_httpx_client(
                                         transport=httpx.MockTransport(fake_post_json), **kw)):
                    res = client.post("/api/v1/ai/explain", json={"entity_id": vocab.SAMPLE_FORMULA})
            finally:
                model_client.SLOTS.release()

            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["status"], "explanation_unavailable")
            self.assertEqual(body["attempts"], 2)
            self.assertEqual(len(calls), 2)
            from private_files import is_private
            self.assertTrue(is_private(log_path))
            entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
            validation_entries = [e for e in entries if e["status"] == "validation_failed"]
            self.assertEqual([e["attempt"] for e in validation_entries], [1, 2])
            ok_entries = [e for e in entries if e["status"] == "ok"]
            self.assertTrue(all(e["model"] == "concrete-model-v1" for e in ok_entries))

        # Both slots must be free after completion.
        self.assertTrue(model_client.SLOTS.acquire(blocking=False))
        self.assertTrue(model_client.SLOTS.acquire(blocking=False))
        model_client.SLOTS.release()
        model_client.SLOTS.release()

    def test_openapi_completeness_request_validation_and_safe_error_logging(self):
        spec = app.openapi()
        api_paths = [p for p in spec["paths"] if p.startswith("/api/v1/")]
        self.assertEqual(len(api_paths), 17)
        for path in api_paths:
            for method, operation in spec["paths"][path].items():
                schema_200 = operation["responses"]["200"]["content"]["application/json"]["schema"]
                self.assertIn("$ref", schema_200, f"{method.upper()} {path} missing 200 response_model")
                self.assertIn("405", operation["responses"])
        health_503 = spec["paths"]["/api/v1/health"]["get"]["responses"]["503"]["content"]["application/json"]["schema"]
        self.assertTrue(health_503["$ref"].endswith("/Health"))

        # AIQueryRequest enforces mutual exclusion directly at schema validation time.
        for bad in ({}, {"question": "四君子汤", "target_type": "formula"}, {"conditions": []}):
            with self.assertRaises(ValidationError):
                schemas.AIQueryRequest(**bad)

        # Unhandled exception logging attaches path/method/stack on LogRecord while never leaking str(error).
        records = []

        class CapturingHandler(logging.Handler):
            def emit(self, record):
                records.append(record)

        stream = io.StringIO()
        stream_handler = logging.StreamHandler(stream)
        capture_handler = CapturingHandler()
        logger = logging.getLogger("backend.app")
        logger.addHandler(stream_handler)
        logger.addHandler(capture_handler)
        try:
            client = TestClient(app, raise_server_exceptions=False)
            with patch.object(services, "stats", side_effect=RuntimeError("DSN=postgresql://secret-pw@host")):
                res = client.get("/api/v1/stats")
            self.assertEqual(res.status_code, 500)
            self.assertEqual(stream.getvalue().strip(), "Unhandled API exception: RuntimeError")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].method, "GET")
            self.assertEqual(records[0].path, "/api/v1/stats")
            self.assertIn("in stats", records[0].stack)
            self.assertNotIn("secret-pw", records[0].stack)
        finally:
            logger.removeHandler(stream_handler)
            logger.removeHandler(capture_handler)

    def test_cypher_pushed_down_two_hop_pagination(self):
        client = TestClient(app)
        herb = "bencaodian:herb:gan_cao"
        first = client.get("/api/v1/graph/paths",
                           params={"template": "herb_patterns_via_formula", "entity_id": herb, "limit": 5, "offset": 0}).json()
        second = client.get("/api/v1/graph/paths",
                            params={"template": "herb_patterns_via_formula", "entity_id": herb, "limit": 5, "offset": 5}).json()
        beyond = client.get("/api/v1/graph/paths",
                            params={"template": "herb_patterns_via_formula", "entity_id": herb, "limit": 5, "offset": 10000}).json()
        self.assertEqual(first["total"], 52)
        self.assertEqual(len(first["paths"]), 5)
        self.assertEqual(len(second["paths"]), 5)
        self.assertTrue(set(map(json.dumps, first["paths"])).isdisjoint(set(map(json.dumps, second["paths"]))))
        self.assertEqual(beyond["total"], 52)
        self.assertEqual((beyond["paths"], beyond["nodes"], beyond["edges"]), ([], {}, {}))

    def test_stats_and_sample_graph_optional_build_id_pinning(self):
        client = TestClient(app)
        active_build = services.application()["build_id"]
        for path in ("/api/v1/stats", "/api/v1/graph/sample"):
            ok = client.get(path, params={"build_id": active_build})
            self.assertEqual(ok.status_code, 200, path)
            self.assertEqual(ok.json()["build_id"], active_build)

            bad = client.get(path, params={"build_id": "abc"})
            self.assertEqual(bad.status_code, 422, path)
            self.assertEqual(bad.json()["error"]["code"], "invalid_query")

            with patch.object(services.psycopg2, "connect", side_effect=AssertionError("Must not query DB on 409")), \
                    patch.object(services, "graph", side_effect=AssertionError("Must not query Neo4j on 409")):
                stale = client.get(path, params={"build_id": "0" * 64})
            self.assertEqual(stale.status_code, 409, path)
            self.assertEqual(stale.json()["error"]["code"], "snapshot_changed")


if __name__ == "__main__":
    unittest.main()

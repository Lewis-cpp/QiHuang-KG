"""Offline HTTP/ASGI contract, middleware security, query helper, and graph algorithm tests.

Runs completely offline without PostgreSQL, Neo4j, or billed LLM calls:
    python -m unittest -v tests.test_api_offline_contracts
"""

import json
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import graph, model_client, queries, services, vocab
from backend.app import app

BUILD_ID = "c" * 64
FORMULA_ID = "bencaodian:formula:liu_wei_di_huang_wan"
HERB_ID = "bencaodian:herb:shu_di_huang"
EVIDENCE_ID = "evidence:" + "d" * 64


class MiddlewareAndValidationContractTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_live_probe_and_security_headers(self):
        resp = self.client.get("/api/v1/health/live")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "alive"})
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(resp.headers.get("x-frame-options"), "DENY")
        self.assertEqual(resp.headers.get("referrer-policy"), "same-origin")
        self.assertEqual(resp.headers.get("cache-control"), "no-store")

    def test_ai_endpoints_enforce_same_origin_and_block_cross_site(self):
        # Cross-site Sec-Fetch-Site header is rejected with 403 origin_denied
        r1 = self.client.post(
            "/api/v1/ai/query",
            json={"question": "含甘草的补益剂"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(r1.status_code, 403)
        self.assertEqual(r1.json()["error"]["code"], "origin_denied")

        # Foreign Origin header is rejected with 403 origin_denied
        r2 = self.client.post(
            "/api/v1/ai/explain",
            json={"entity_id": FORMULA_ID},
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertEqual(r2.status_code, 403)
        self.assertEqual(r2.json()["error"]["code"], "origin_denied")

        # Same-origin local request passes middleware (reaches downstream handler/validation)
        r3 = self.client.post(
            "/api/v1/ai/explain",
            json={"entity_id": "invalid-id"},
            headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
        )
        self.assertEqual(r3.status_code, 422)
        self.assertEqual(r3.json()["error"]["code"], "invalid_query")

    def test_health_composition_matrix(self):
        db_ready = {"status": "ready", "engine": "vastbase", "version": "Vastbase G100", "build_id": BUILD_ID}
        db_down = services.ServiceError("database_unavailable", "关系数据库暂时不可用")
        neo_full = {"status": "ready", "version": "5.26.0", "projection": "full", "build_id": BUILD_ID}
        neo_sample = {"status": "ready", "version": "5.26.0", "projection": "sample", "build_id": BUILD_ID}
        neo_mismatch = {"status": "ready", "version": "5.26.0", "projection": "full", "build_id": "0" * 64}
        model_ok = {"status": "verified", "model": "deepseek-flash"}
        model_none = {"status": "not_configured", "code": "model_not_configured", "message": "未配置"}

        # 1. All green -> 200 ready, queryable=True
        with patch.object(services, "database_health", return_value=db_ready), \
                patch.object(services, "graph_health", return_value=neo_full), \
                patch.object(model_client, "status", return_value=model_ok):
            r = self.client.get("/api/v1/health")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["status"], "ready")
            self.assertTrue(body["services"]["neo4j"]["queryable"])

        # 2. DB ready + Neo4j full + model unconfigured -> 200 degraded, queryable=True
        with patch.object(services, "database_health", return_value=db_ready), \
                patch.object(services, "graph_health", return_value=neo_full), \
                patch.object(model_client, "status", return_value=model_none):
            r = self.client.get("/api/v1/health")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["status"], "degraded")
            self.assertTrue(body["services"]["neo4j"]["queryable"])

        # 3. DB ready + Neo4j build mismatch -> 200 degraded, queryable=False
        with patch.object(services, "database_health", return_value=db_ready), \
                patch.object(services, "graph_health", return_value=neo_mismatch), \
                patch.object(model_client, "status", return_value=model_ok):
            r = self.client.get("/api/v1/health")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["status"], "degraded")
            self.assertFalse(r.json()["services"]["neo4j"]["queryable"])

        # 4. DB ready + Neo4j only sample projection -> queryable=False
        with patch.object(services, "database_health", return_value=db_ready), \
                patch.object(services, "graph_health", return_value=neo_sample), \
                patch.object(model_client, "status", return_value=model_ok):
            r = self.client.get("/api/v1/health")
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json()["services"]["neo4j"]["queryable"])

        # 5. DB unavailable -> 503 unavailable, queryable=False
        with patch.object(services, "database_health", side_effect=db_down), \
                patch.object(services, "graph_health", return_value=neo_full), \
                patch.object(model_client, "status", return_value=model_ok):
            r = self.client.get("/api/v1/health")
            self.assertEqual(r.status_code, 503)
            body = r.json()
            self.assertEqual(body["status"], "unavailable")
            self.assertFalse(body["services"]["neo4j"]["queryable"])

    def test_parameter_validation_and_error_redaction(self):
        # Entity search validation boundaries
        self.assertEqual(self.client.get("/api/v1/entities", params={"type": "bad_type"}).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/entities", params={"type": "bad_type"}).json()["error"]["code"], "invalid_type")
        for params in (
            {"limit": 0},
            {"limit": 51},
            {"offset": -1},
            {"offset": 50001},
            {"q": "药" * 101},
            {"dataset": "unknown_source"},
            {"build_id": "not-a-hex-hash"},
        ):
            r = self.client.get("/api/v1/entities", params=params)
            self.assertEqual(r.status_code, 422, params)
            self.assertEqual(r.json()["error"]["code"], "invalid_query")

        # Entity ID & Evidence ID regex guards
        self.assertEqual(self.client.get("/api/v1/entities/bad:format:1").status_code, 422)
        self.assertEqual(self.client.get("/api/v1/evidence/evidence:short").status_code, 422)
        self.assertEqual(self.client.get("/api/v1/graph", params={"center": "bad:id"}).status_code, 422)
        self.assertEqual(
            self.client.get("/api/v1/graph/paths", params={"template": "unknown", "entity_id": HERB_ID}).status_code,
            422,
        )

        # Unhandled exception hides sensitive DSN/password details
        with patch.object(services, "stats", side_effect=RuntimeError("postgres://stu04:SecretPass@8.138.15.150/db04")):
            r = self.client.get("/api/v1/stats")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json()["error"]["code"], "internal_error")
        self.assertNotIn("SecretPass", r.text)
        self.assertNotIn("8.138.15.150", r.text)


class QueryPureHelperTests(unittest.TestCase):
    def test_romanization_strips_tones_spaces_and_rejects_short_or_cjk(self):
        self.assertEqual(queries.romanization("shú dì huáng"), "py:shudihuang\n%")
        self.assertEqual(queries.romanization("si-jun-zi tang"), "py:sijunzitang\n%")
        self.assertEqual(queries.romanization("xi'an"), "py:xian\n%")
        self.assertIsNone(queries.romanization("a"))
        self.assertIsNone(queries.romanization("熟地黄"))
        self.assertIsNone(queries.romanization("123"))

    def test_like_escape_protects_wildcards_and_backslash(self):
        self.assertEqual(queries.like_escape(r"100%_a\b"), r"100\%\_a\\b")

    def test_traditional_to_simplified_table_maps_common_tcm_chars(self):
        for trad, simp in (("當歸", "当归"), ("黃芪", "黄芪"), ("藥", "药"), ("補益劑", "补益剂")):
            self.assertEqual(trad.translate(queries.SIMPLIFIED), simp)

    def test_source_content_truncation_boundary(self):
        exact = "a" * (64 * 1024)
        content, truncated = queries.source_content(exact, {"k": 1})
        self.assertEqual(content, {"k": 1})
        self.assertFalse(truncated)

        over = "a" * (64 * 1024 + 1)
        content_over, truncated_over = queries.source_content(over, {"k": 1})
        self.assertIsNone(content_over)
        self.assertTrue(truncated_over)

    def test_composition_order_key_places_none_last(self):
        items = [
            (None, "甘草", "id:3"),
            (1, "白术", "id:2"),
            (0, "人参", "id:1"),
            (None, "茯苓", "id:4"),
        ]
        ordered = sorted(items, key=lambda x: queries.composition_order_key(*x))
        self.assertEqual([x[1] for x in ordered], ["人参", "白术", "甘草", "茯苓"])

    def test_path_sql_and_order_for_all_query_templates(self):
        for name, (expected_type, hops) in vocab.QUERY_TEMPLATES.items():
            self.assertIn(expected_type, vocab.TYPES)
            clause, params = queries.path_sql(hops)
            order = queries.path_order(hops)
            self.assertIn("edge e0 JOIN entity n0", clause, name)
            self.assertEqual(len(params), len(hops) - 1, name)
            self.assertIn('COLLATE "C"', order, name)
            if len(hops) == 2:
                self.assertIn("JOIN edge e1", clause)
                self.assertIn("n1.label", order)


class GraphAlgorithmOfflineTests(unittest.TestCase):
    def test_id_digest_is_deterministic_and_order_independent(self):
        d1 = graph.id_digest(["n2", "n1"], ["e2", "e1"])
        d2 = graph.id_digest(["n1", "n2"], ["e1", "e2"])
        d3 = graph.id_digest(["n1", "n2"], ["e1"])
        self.assertEqual(d1, d2)
        self.assertNotEqual(d1, d3)

    def test_candidate_key_sorts_by_role_then_usage_desc_then_label(self):
        def row(role, usage, label, nid, eid):
            return {
                "edge": {"id": eid, "role": role},
                "node": {"id": nid, "label": label, "usage": usage},
            }

        rows = [
            row("shi", 50, "甘草", "h4", "e4"),
            row(None, 99, "阴虚证", "p1", "e5"),
            row("jun", 10, "熟地黄", "h1", "e1"),
            row("chen", 5, "山药", "h3", "e3"),
            row("chen", 20, "山茱萸", "h2", "e2"),
        ]
        ordered = sorted(rows, key=graph.candidate_key)
        self.assertEqual([r["node"]["label"] for r in ordered], ["熟地黄", "山茱萸", "山药", "甘草", "阴虚证"])

    def test_neighborhood_prioritizes_smaller_relation_groups_and_truncates_at_limit(self):
        center_node = {"id": FORMULA_ID, "type": "formula", "label": "六味地黄丸", "category": "补益剂", "usage": 1}
        # Small group (1 edge) + large group (60 edges > LIMITS['nodes']=50)
        small_row = {
            "edge": {
                "id": "e:cited",
                "relation": "CITED_IN",
                "quality_state": "consistent",
                "evidence_ids": [EVIDENCE_ID],
                "role": None,
                "position": None,
                "dosage_raw": None,
            },
            "outgoing": True,
            "node": {"id": "bencaodian:text:xiao_er", "type": "text", "label": "小儿药证直诀", "category": None, "usage": 5},
        }
        large_rows = [
            {
                "edge": {
                    "id": f"e:h{i}",
                    "relation": "CONTAINS",
                    "quality_state": "consistent",
                    "evidence_ids": [EVIDENCE_ID],
                    "role": None,
                    "position": i,
                    "dosage_raw": "9g",
                },
                "outgoing": True,
                "node": {"id": f"bencaodian:herb:h{i:03d}", "type": "herb", "label": f"药{i:03d}", "category": None, "usage": 100 - i},
            }
            for i in range(60)
        ]

        fake_session = MagicMock()
        fake_session.run.side_effect = [
            MagicMock(single=lambda: {"complete": True, "generation": BUILD_ID}),
            MagicMock(single=lambda: {"node": center_node}),
            MagicMock(data=lambda: [
                {"relation": "CONTAINS", "total": 60, "rows": large_rows},
                {"relation": "CITED_IN", "total": 1, "rows": [small_row]},
            ]),
        ]

        @contextmanager
        def fake_graph(readonly=False):
            self.assertTrue(readonly)
            yield fake_session

        @contextmanager
        def fake_rel(build_id=None, *, _settings=None):
            yield MagicMock()

        rel_summary = [
            {"relation": "CITED_IN", "direction": "out", "count": 1},
            {"relation": "CONTAINS", "direction": "out", "count": 60},
        ]
        with patch.object(services, "selected", return_value={"build_id": BUILD_ID, "database_engine": "vastbase"}), \
                patch.object(services, "graph", side_effect=fake_graph), \
                patch.object(services, "relational", side_effect=fake_rel), \
                patch.object(queries, "relation_summary", return_value=rel_summary):
            res = graph.neighborhood(FORMULA_ID)

        self.assertTrue(res["truncated"])
        self.assertEqual(len(res["nodes"]), graph.LIMITS["nodes"])
        # Smaller relation CITED_IN must NOT be crowded out by the 60-edge CONTAINS group
        self.assertEqual(res["edges"][0]["relation"], "CITED_IN")
        self.assertEqual(res["relation_counts_source"], "vastbase")
        self.assertEqual(res["graph_source"], "neo4j")

    def test_graph_paths_rejects_wrong_entity_type_and_formats_two_hop_result(self):
        fake_session = MagicMock()
        fake_session.run.side_effect = [
            MagicMock(single=lambda: {"complete": True, "generation": BUILD_ID}),
            MagicMock(single=lambda: {"node": {"id": FORMULA_ID, "type": "formula", "label": "六味地黄丸", "category": None, "usage": 1}}),
        ]

        @contextmanager
        def fake_graph(readonly=False):
            yield fake_session

        with patch.object(services, "selected", return_value={"build_id": BUILD_ID, "database_engine": "vastbase"}), \
                patch.object(services, "graph", side_effect=fake_graph):
            with self.assertRaises(services.ServiceError) as ctx:
                graph.paths("herb_patterns_via_formula", FORMULA_ID, 20, 0)
        self.assertEqual(ctx.exception.code, "unsupported_entity_type")

        # Valid herb entity returns structured 2-hop paths
        fake_session2 = MagicMock()
        fake_session2.run.side_effect = [
            MagicMock(single=lambda: {"complete": True, "generation": BUILD_ID}),
            MagicMock(single=lambda: {"node": {"id": HERB_ID, "type": "herb", "label": "熟地黄", "category": None, "usage": 8}}),
            MagicMock(single=lambda: {
                "total": 1,
                "pattern_count": 1,
                "rows": [
                    {
                        "a": {"id": "e:1", "relation": "CONTAINS", "quality_state": "consistent", "evidence_ids": [EVIDENCE_ID], "role": "jun", "position": 0, "dosage_raw": "24g"},
                        "b": {"id": "e:2", "relation": "ASSOCIATED_WITH_PATTERN", "quality_state": "consistent", "evidence_ids": [EVIDENCE_ID], "role": None, "position": None, "dosage_raw": None},
                        "f": {"id": FORMULA_ID, "type": "formula", "label": "六味地黄丸"},
                        "p": {"id": "bencaodian:pattern:yin_xu", "type": "pattern", "label": "阴虚证"},
                    }
                ],
            }),
        ]

        @contextmanager
        def fake_graph2(readonly=False):
            yield fake_session2

        with patch.object(services, "selected", return_value={"build_id": BUILD_ID, "database_engine": "vastbase"}), \
                patch.object(services, "graph", side_effect=fake_graph2):
            page = graph.paths("herb_patterns_via_formula", HERB_ID, 20, 0)

        self.assertEqual(page["total"], 1)
        self.assertEqual(page["pattern_count"], 1)
        self.assertEqual(page["paths"][0]["node_ids"], [HERB_ID, FORMULA_ID, "bencaodian:pattern:yin_xu"])
        self.assertEqual(page["edges"]["e:1"]["source_id"], FORMULA_ID)
        self.assertEqual(page["edges"]["e:1"]["target_id"], HERB_ID)


if __name__ == "__main__":
    unittest.main()

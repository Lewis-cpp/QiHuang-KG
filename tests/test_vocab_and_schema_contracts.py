"""Offline unit tests for backend.vocab SSOT, backend.schemas validation, and relational DDL constraints.

Runs completely offline without PostgreSQL, Neo4j, or billed LLM calls:
    python -m unittest -v tests.test_vocab_and_schema_contracts
"""

import json
import os
import re
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import schemas, vocab

DDL_PATH = ROOT / "scripts" / "schema-vastbase.sql"


class VocabSSOTTests(unittest.TestCase):
    def test_config_dir_and_path_honor_environment_override(self):
        with patch.dict(os.environ, {"QIHUANG_CONFIG_DIR": "/tmp/custom-qihuang-cfg"}):
            self.assertEqual(vocab.config_dir(), Path("/tmp/custom-qihuang-cfg"))
            self.assertEqual(vocab.config_path("app.json"), Path("/tmp/custom-qihuang-cfg/app.json"))

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QIHUANG_CONFIG_DIR", None)
            self.assertEqual(vocab.config_dir(), ROOT / "config")

    def test_dynasty_and_enum_roundtrips(self):
        self.assertEqual(vocab.dynasty("汉"), ("汉", "东汉", "战国至汉"))
        self.assertEqual(vocab.dynasty("东汉"), ("东汉",))
        self.assertEqual(vocab.dynasty("现代"), ("现代（中华人民共和国）",))
        self.assertIsNone(vocab.dynasty("魏晋"))

        for zh, en in vocab.NATURE_V1.items():
            self.assertEqual(vocab.enum(vocab.NATURE_V1, zh), en)
            self.assertEqual(vocab.enum(vocab.NATURE_V1, en.upper()), en)
            self.assertEqual(vocab.chinese(vocab.NATURE_V1, en), zh)
        self.assertIsNone(vocab.enum(vocab.NATURE_V1, "剧毒"))

        for zh, en in vocab.ROUTE_V1.items():
            self.assertEqual(vocab.enum(vocab.ROUTE_V1, zh), en)
            self.assertEqual(vocab.enum(vocab.ROUTE_V1, en.lower()), en)
            self.assertEqual(vocab.chinese(vocab.ROUTE_V1, en), zh)
        self.assertIsNone(vocab.enum(vocab.ROUTE_V1, "吸入"))

    def test_rfc6901_json_pointer_edge_cases(self):
        doc = {
            "herbs": [{"name": "熟地黄", "dosage": "24g"}],
            "a/b": {"c~d": {"~01": "escaped"}},
            "": "empty-key",
        }
        self.assertEqual(vocab.resolve_json_pointer(doc, ""), doc)
        self.assertEqual(vocab.resolve_json_pointer(doc, "/herbs/0/dosage"), "24g")
        self.assertEqual(vocab.resolve_json_pointer(doc, "/a~1b/c~0d/~001"), "escaped")
        self.assertEqual(vocab.resolve_json_pointer(doc, "/"), "empty-key")

        for bad in (
            None,
            123,
            "herbs/0",        # missing leading slash
            "/herbs/01",      # leading zero array index
            "/herbs/-1",      # negative index
            "/herbs/5",       # out of range
            "/herbs/0/name/x",# traverse scalar
            "/a~2b",          # invalid escape
            "/missing",       # missing key
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                vocab.resolve_json_pointer(doc, bad)

    def test_normalize_text_nfkc_and_casefold(self):
        self.assertEqual(vocab.normalize_text("  ＬｉｕＷｅｉ　地黄丸 "), "liuwei 地黄丸")
        self.assertEqual(vocab.normalize_text("\u3000Oral\t"), "oral")

    def test_regex_patterns_match_canonical_ids_and_reject_malformed(self):
        self.assertRegex("bencaodian:formula:liu_wei_di_huang_wan", vocab.ENTITY_PATTERN)
        self.assertRegex("tcm-mkg:patent_medicine:CPM0001.A-1", vocab.ENTITY_PATTERN)
        self.assertIsNone(re.fullmatch(vocab.ENTITY_PATTERN, "bencaodian:formula:../etc/passwd"))
        self.assertIsNone(re.fullmatch(vocab.ENTITY_PATTERN, "unknown:herb:ren_shen"))

        self.assertRegex("a" * 64, vocab.BUILD_ID_PATTERN)
        self.assertIsNone(re.fullmatch(vocab.BUILD_ID_PATTERN, "A" * 64))
        self.assertRegex("qihuang_" + "0" * 24, vocab.SCHEMA_PATTERN)
        self.assertRegex("evidence:" + "f" * 64, vocab.EVIDENCE_ID_PATTERN)


class PydanticSchemaContractTests(unittest.TestCase):
    def test_ai_query_request_enforces_exclusive_modes_and_forbids_extra(self):
        q = schemas.AIQueryRequest(question="  含甘草的补益剂  ")
        self.assertEqual(q.question, "含甘草的补益剂")

        c = schemas.AIQueryRequest(
            target_type="formula",
            conditions=[schemas.AICondition(field="includes_herb", value="甘草")],
        )
        self.assertEqual(len(c.conditions), 1)

        with self.assertRaises(ValidationError):
            schemas.AIQueryRequest(question="含甘草", target_type="formula")
        with self.assertRaises(ValidationError):
            schemas.AIQueryRequest(question="含甘草", unknown_field=1)
        with self.assertRaises(ValidationError):
            schemas.AIQueryRequest(target_type="formula", conditions=[])

    def test_ai_explain_request_validates_entity_and_build_id(self):
        req = schemas.AIExplainRequest(
            entity_id="bencaodian:formula:liu_wei_di_huang_wan",
            build_id="a" * 64,
        )
        self.assertEqual(req.entity_id, "bencaodian:formula:liu_wei_di_huang_wan")

        with self.assertRaises(ValidationError):
            schemas.AIExplainRequest(entity_id="invalid:id")
        with self.assertRaises(ValidationError):
            schemas.AIExplainRequest(entity_id="bencaodian:formula:si_jun_zi_tang", build_id="short")


class RelationalDDLBusinessScenarioTests(unittest.TestCase):
    """Verify schema-vastbase.sql enforces the core TCM domain invariants in SQLite."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(DDL_PATH.read_text(encoding="utf-8"))
        self.db.execute(
            "INSERT INTO build VALUES (?,?,?,?,?)",
            ("a" * 64, 2, "v2", "2026-12-24T00:00:00Z", "{}"),
        )
        self.db.execute(
            "INSERT INTO dataset VALUES (?,?,?,?,?,?)",
            ("bencaodian", "本草典", "v1", "https://example.org", "CC BY-SA 4.0", "Bencaodian Editorial"),
        )
        self.db.execute(
            "INSERT INTO source_record VALUES (?,?,?,?,?,?,?)",
            ("sr:f1", "bencaodian", "formulas.json", "1" * 64, "liu_wei_di_huang_wan", "/0", "{}"),
        )
        self.db.execute(
            "INSERT INTO source_record VALUES (?,?,?,?,?,?,?)",
            ("sr:f2", "bencaodian", "formulas.json", "1" * 64, "huo_xiang_zheng_qi_san", "/1", "{}"),
        )
        self.db.execute(
            "INSERT INTO source_record VALUES (?,?,?,?,?,?,?)",
            ("sr:h1", "bencaodian", "herbs.json", "2" * 64, "fu_ling", "/0", "{}"),
        )

    def tearDown(self):
        self.db.close()

    def test_many_to_many_dosage_and_conflict_edge_storage(self):
        # One herb (茯苓) shared by two formulas with different dosages (9g vs 6g)
        for eid, kind, key, label, sr in (
            ("bencaodian:formula:liu_wei_di_huang_wan", "formula", "liu_wei_di_huang_wan", "六味地黄丸", "sr:f1"),
            ("bencaodian:formula:huo_xiang_zheng_qi_san", "formula", "huo_xiang_zheng_qi_san", "藿香正气散", "sr:f2"),
            ("bencaodian:herb:fu_ling", "herb", "fu_ling", "茯苓", "sr:h1"),
        ):
            self.db.execute(
                "INSERT INTO entity VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (eid, "bencaodian", kind, key, label, key, None, label, label, "{}", sr, None, "editor_reviewed"),
            )

        self.db.execute(
            "INSERT INTO edge VALUES (?,?,?,?,?,?)",
            (
                "edge:1",
                "bencaodian:formula:liu_wei_di_huang_wan",
                "CONTAINS",
                "bencaodian:herb:fu_ling",
                json.dumps({"dosage_raw": "9g", "role": "zuo", "position": 3}),
                "consistent",
            ),
        )
        self.db.execute(
            "INSERT INTO edge VALUES (?,?,?,?,?,?)",
            (
                "edge:2",
                "bencaodian:formula:huo_xiang_zheng_qi_san",
                "CONTAINS",
                "bencaodian:herb:fu_ling",
                json.dumps({"dosage_raw": "6g", "role": "zuo", "position": 4}),
                "consistent",
            ),
        )
        # Multiple evidence rows can attach to the same edge (e.g. formulas.json + relationships.json)
        self.db.execute("INSERT INTO evidence VALUES ('ev:1',NULL,'edge:1','sr:f1','/composition/3','curated',NULL)")
        self.db.execute(
            "INSERT INTO evidence VALUES ('ev:2',NULL,'edge:1','sr:f1','/relationships/10','source_quote','茯苓 9g')"
        )

        rows = self.db.execute(
            "SELECT source_id, properties_json FROM edge WHERE target_id='bencaodian:herb:fu_ling' ORDER BY id"
        ).fetchall()
        self.assertEqual([json.loads(r[1])["dosage_raw"] for r in rows], ["9g", "6g"])

        ev_count = self.db.execute("SELECT count(*) FROM evidence WHERE edge_id='edge:1'").fetchone()[0]
        self.assertEqual(ev_count, 2)

    def test_ddl_rejects_invalid_build_version_blank_label_and_bad_sha(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO build VALUES (?,?,?,?,?)", ("b" * 64, 1, "v1", "now", "{}"))

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "INSERT INTO source_record VALUES (?,?,?,?,?,?,?)",
                ("sr:badsha", "bencaodian", "x.json", "short", "k1", "/0", "{}"),
            )

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "INSERT INTO entity VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("bencaodian:herb:blank", "bencaodian", "herb", "blank", "   ", "blank", None, "", "", "{}", "sr:h1", None, "unknown"),
            )


if __name__ == "__main__":
    unittest.main()

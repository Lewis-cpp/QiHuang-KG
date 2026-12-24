"""Offline contract tests for Vastbase G100 runtime connection reuse, health probe, and explain_v2 prompt.

Runs completely offline without config/app.json, PostgreSQL, Vastbase, Neo4j, or billed LLM calls:
    python -m unittest -v tests.test_vastbase_runtime_contracts
"""

import queue
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import explain, services, vocab

BUILD_ID = "d" * 64
SCHEMA = "qihuang_" + "d" * 24


def make_settings(engine="vastbase"):
    return {"database_engine": engine, "schema": SCHEMA, "build_id": BUILD_ID}


def make_fake_db(*, build_rows=None, closed=False):
    db = MagicMock()
    db.closed = closed
    cursor = db.cursor.return_value.__enter__.return_value
    if build_rows is None:
        build_rows = [{"id": BUILD_ID, "read_only": "on"}]
    cursor.fetchall.return_value = build_rows
    return db


class VastbaseRuntimeContractTests(unittest.TestCase):
    def test_database_health_uses_vb_version_for_vastbase_and_version_for_postgresql(self):
        executed = []

        @contextmanager
        def fake_relational(build_id=None, *, _settings=None):
            cursor = MagicMock()

            def exec_side_effect(stmt, params=None):
                executed.append(stmt)
                if "vb_version" in stmt:
                    cursor.fetchone.return_value = {"version": "Vastbase G100 V2.2"}
                elif "version()" in stmt:
                    cursor.fetchone.return_value = {"version": "PostgreSQL 16.4"}
                else:
                    cursor.fetchone.return_value = {"id": BUILD_ID}

            cursor.execute.side_effect = exec_side_effect
            yield cursor

        with patch.object(services, "selected", return_value=make_settings("vastbase")), \
                patch.object(services, "relational", side_effect=fake_relational):
            vb = services.database_health()
        self.assertEqual(vb["engine"], "vastbase")
        self.assertEqual(vb["version"], "Vastbase G100 V2.2")
        self.assertTrue(any("pg_catalog.vb_version()" in s for s in executed))

        executed.clear()
        with patch.object(services, "selected", return_value=make_settings("postgresql")), \
                patch.object(services, "relational", side_effect=fake_relational):
            pg = services.database_health()
        self.assertEqual(pg["engine"], "postgresql")
        self.assertEqual(pg["version"], "PostgreSQL 16.4")
        self.assertTrue(any("SELECT version() AS version" in s for s in executed))

    def test_take_idle_discards_closed_or_mismatched_params_and_closes_them(self):
        params_a = {"host": "8.138.15.150", "port": 5432, "dbname": "db04", "user": "stu04", "connect_timeout": 3}
        params_b = {**params_a, "dbname": "db05"}

        closed_db = make_fake_db(closed=True)
        wrong_params_db = make_fake_db(closed=False)
        good_db = make_fake_db(closed=False)

        pool = queue.LifoQueue(maxsize=5)
        pool.put((params_a, good_db))
        pool.put((params_b, wrong_params_db))
        pool.put((params_a, closed_db))

        with patch.object(services, "_VASTBASE_IDLE", pool):
            self.assertIsNone(services._take_idle(params_a))
            closed_db.close.assert_called_once()

            self.assertIsNone(services._take_idle(params_a))
            wrong_params_db.close.assert_called_once()

            self.assertIs(services._take_idle(params_a), good_db)
            good_db.close.assert_not_called()

    def test_begin_read_rejects_build_mismatch_and_non_readonly_session(self):
        settings = make_settings("vastbase")
        for bad_rows in ([], [{"id": "0" * 64, "read_only": "on"}], [{"id": BUILD_ID, "read_only": "on"}] * 2):
            db = make_fake_db(build_rows=bad_rows)
            with self.assertRaises(services.ServiceError) as ctx:
                services._begin_read(db, settings)
            self.assertEqual(ctx.exception.code, "build_mismatch")

        writable_db = make_fake_db(build_rows=[{"id": BUILD_ID, "read_only": "off"}])
        with self.assertRaises(services.ServiceError) as ctx:
            services._begin_read(writable_db, settings)
        self.assertEqual(ctx.exception.code, "database_unavailable")

    def test_vastbase_does_not_retry_pgcode_errors_and_postgresql_does_not_pool(self):
        vb_settings = make_settings("vastbase")
        pg_settings = make_settings("postgresql")
        reader_cfg = {"host": "8.138.15.150", "port": 5432, "dbname": "db04", "user": "stu04", "require_auth": "sha256"}

        # OperationalError carrying a SQL pgcode must NOT be retried
        class CodedOpError(services.psycopg2.OperationalError):
            pgcode = "28P01"

        pool = queue.LifoQueue(maxsize=5)
        with patch.object(services, "_VASTBASE_IDLE", pool), \
                patch.object(services, "config", return_value=reader_cfg), \
                patch.object(services.psycopg2, "connect", side_effect=CodedOpError("auth failed")) as connect:
            with self.assertRaises(services.ServiceError) as ctx:
                with services.relational(_settings=vb_settings):
                    pass
            self.assertEqual(ctx.exception.code, "database_unavailable")
            self.assertEqual(connect.call_count, 1)

        # PostgreSQL engine closes connection immediately instead of returning it to _VASTBASE_IDLE
        pg_db = make_fake_db()
        with patch.object(services, "_VASTBASE_IDLE", pool), \
                patch.object(services, "config", return_value=reader_cfg), \
                patch.object(services.psycopg2, "connect", return_value=pg_db):
            with services.relational(_settings=pg_settings):
                pass
        self.assertTrue(pool.empty())
        pg_db.close.assert_called_once()

    def test_connect_keys_allows_require_auth_and_explain_v2_prompt_active(self):
        self.assertIn("require_auth", vocab.CONNECT_KEYS)
        self.assertEqual(explain.EXPLAIN_PROMPT, "explain_v2")
        self.assertIn("逐味分句", explain.EXPLAIN_SYSTEM)
        self.assertIn("省略制法、服法", explain.EXPLAIN_SYSTEM)
        self.assertTrue((ROOT / "backend" / "prompts" / "explain_v2.md").is_file())


if __name__ == "__main__":
    unittest.main()

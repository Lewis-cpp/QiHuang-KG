"""Governance tests for scripts/, config resolution, secret redaction, and Vastbase portability."""

import ast
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "scripts"), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import import_vastbase
import project_graph
import setup_postgres
from private_files import is_private
import setup_reader
import setup_services
import verify_environment
from backend import services

RELEASE = json.loads((ROOT / "tests/fixtures/release.json").read_text(encoding="utf-8"))
EXPECTED_EXAMPLE_BUILD = RELEASE["build_id"]
FROZEN_SCRIPT_SHA256 = RELEASE["scripts_sha256"]


class PipelineGovernanceTests(unittest.TestCase):
    def test_qihuang_config_dir_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "isolated-config"
            cfg_dir.mkdir()
            var_dir = Path(tmp) / "var"
            with patch.dict(os.environ, {"QIHUANG_CONFIG_DIR": str(cfg_dir)}, clear=False):
                self.assertEqual(import_vastbase.config_dir(), cfg_dir)
                self.assertEqual(import_vastbase.config_path("postgresql.json"), cfg_dir / "postgresql.json")
                self.assertEqual(setup_postgres.config_dir(), cfg_dir)

                with patch.object(setup_postgres, "ROOT", Path(tmp)), \
                        patch.object(setup_services, "ROOT", Path(tmp)), redirect_stdout(io.StringIO()):
                    setup_services.main()
                self.assertTrue((cfg_dir / "postgresql.json").is_file())
                self.assertTrue((cfg_dir / "postgresql_reader.json").is_file())
                self.assertTrue((cfg_dir / "neo4j.json").is_file())
                self.assertTrue((cfg_dir / "neo4j.env").is_file())
                self.assertTrue((var_dir / "postgres-password").is_file())
                self.assertFalse((Path(tmp) / "config").exists())

                app_cfg = {"database_engine": "postgresql", "schema": "qihuang_" + "a" * 24, "build_id": "a" * 64}
                (cfg_dir / "app.json").write_text(json.dumps(app_cfg), encoding="utf-8")

                seen_paths = []
                def fake_conn(path, engine="vastbase"):
                    seen_paths.append((Path(path), engine))
                    raise ValueError("stop-after-path-check")

                with patch.object(project_graph, "connection", side_effect=fake_conn):
                    with self.assertRaisesRegex(ValueError, "stop-after-path-check"):
                        project_graph.project(False)
                with patch.object(verify_environment, "connection", side_effect=fake_conn):
                    with self.assertRaisesRegex(ValueError, "stop-after-path-check"):
                        verify_environment.check_postgres()
                self.assertEqual(seen_paths, [
                    (cfg_dir / "postgresql.json", "postgresql"),
                    (cfg_dir / "postgresql.json", "postgresql"),
                ])

    def test_unrelated_roles_never_modified(self):
        db = MagicMock()
        plan = dict(role="other", database="demo", action="reuse", managed=False, conflicts=False)
        with patch.object(setup_reader, "plan_reader", return_value=plan):
            with self.assertRaisesRegex(ValueError, "Unmanaged role"):
                setup_reader.grant(db, {"user": "other"}, [], adopt=True)
            plan["conflicts"] = True
            with self.assertRaisesRegex(ValueError, "ownership"):
                setup_reader.grant(db, {"user": "other"}, [])
        db.cursor.return_value.__enter__.return_value.execute.assert_not_called()
        db.commit.assert_not_called()

    def test_connect_keys_whitelist_and_reader_guards(self):
        self.assertIs(setup_reader.CONNECT_KEYS, import_vastbase.CONNECT_KEYS)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp)
            bad_admin = {
                "host": "127.0.0.1", "port": 15432, "dbname": "qihuang",
                "user": "qihuang_import", "password": "valid-password", "ssl_mode": "disable",
            }
            admin_file = cfg / "postgresql.json"
            admin_file.write_text(json.dumps(bad_admin), encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("POSTGRES_DSN", None)
                with self.assertRaisesRegex(ValueError, "Unknown connection config keys"):
                    import_vastbase.connection(admin_file, "postgresql")

            reader_file = cfg / "postgresql_reader.json"
            bad_reader = {
                "host": "127.0.0.1", "port": 15432, "dbname": "qihuang",
                "user": "qihuang_reader", "password": "reader-password", "extra_key": 1,
            }
            reader_file.write_text(json.dumps(bad_reader), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unknown reader config keys"):
                setup_reader.reader_settings(reader_file, {"user": "qihuang_import"})

            placeholder_reader = dict(bad_reader, password="REPLACE_IN_PRIVATE_CONFIG")
            placeholder_reader.pop("extra_key")
            reader_file.write_text(json.dumps(placeholder_reader), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Reader config requires a password"):
                setup_reader.reader_settings(reader_file, {"user": "qihuang_import"})

            valid_reader = dict(placeholder_reader, password="distinct-reader-password")
            reader_file.write_text(json.dumps(valid_reader), encoding="utf-8")
            admin_file.unlink()
            with patch.dict(os.environ, {"QIHUANG_CONFIG_DIR": str(cfg)}, clear=False):
                with patch.object(sys, "argv", ["setup_reader.py", "--engine", "postgresql"]):
                    with self.assertRaisesRegex(ValueError, "Missing app.json"):
                        setup_reader.main()

                (cfg / "app.json").write_text(
                    json.dumps({"database_engine": "postgresql", "schema": "qihuang_" + "b" * 24, "build_id": "b" * 64}),
                    encoding="utf-8",
                )
                fake_db = MagicMock()
                fake_cursor = fake_db.cursor.return_value.__enter__.return_value
                fake_cursor.fetchone.return_value = ("qihuang_reader",)
                with patch.object(setup_reader, "connection", return_value=fake_db), \
                        patch.object(sys, "argv", ["setup_reader.py", "--engine", "postgresql"]):
                    with self.assertRaisesRegex(ValueError, "different role from the connected import account"):
                        setup_reader.main()

    def test_cli_help_zero_side_effects_and_atomic_private_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "empty-config"
            cfg_dir.mkdir()
            env = {k: v for k, v in os.environ.items() if k not in ("POSTGRES_DSN", "VASTBASE_DSN")}
            env["QIHUANG_CONFIG_DIR"] = str(cfg_dir)
            for script in sorted((ROOT / "scripts").glob("*.py")):
                proc = subprocess.run(
                    [sys.executable, str(script), "--help"],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(proc.returncode, 0, f"{script.name} --help failed: {proc.stderr}")
                self.assertIn("usage:", proc.stdout.lower(), script.name)
            self.assertEqual(list(cfg_dir.iterdir()), [], "--help created unexpected config files")

            target = Path(tmp) / "secret.json"
            setup_postgres.private_write(target, '{"ok": true}\n')
            self.assertTrue(is_private(target))
            with patch("os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    setup_postgres.private_write(target, '{"corrupted": true}\n')
            self.assertEqual(target.read_text(encoding="utf-8"), '{"ok": true}\n')
            leftovers = [p.name for p in Path(tmp).iterdir() if p.name.startswith(".secret.json.")]
            self.assertEqual(leftovers, [])

        for stdlib_script in ("setup_postgres.py", "setup_services.py"):
            tree = ast.parse((ROOT / "scripts" / stdlib_script).read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[0])
            allowed = set(sys.stdlib_module_names) | {"setup_postgres", "private_files"}
            self.assertTrue(imported <= allowed, f"{stdlib_script} imports non-stdlib modules: {imported - allowed}")

    def test_cli_secret_redaction_and_diagnostic_preservation(self):
        secret = "SUPER_SECRET_PASSWORD_99182"
        op_err = psycopg2.OperationalError(f"connection failed: password={secret} host=10.0.0.8")
        self.assertNotIn(secret, setup_reader.format_cli_error(op_err))
        self.assertIn("OperationalError", setup_reader.format_cli_error(op_err))

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            imp_report = base / "pg-report.json"
            with patch.object(import_vastbase, "connection", side_effect=op_err), \
                    patch.object(sys, "argv", ["import_vastbase.py", "--engine", "postgresql", "--report", str(imp_report)]), \
                    redirect_stdout(io.StringIO()) as out:
                rc = import_vastbase.main()
            self.assertEqual(rc, 1)
            self.assertNotIn(secret, out.getvalue())
            self.assertNotIn(secret, imp_report.read_text(encoding="utf-8"))

            proj_report = base / "proj-report.json"
            with patch.object(project_graph, "project", side_effect=op_err), \
                    patch.object(sys, "argv", ["project_graph.py", "--report", str(proj_report)]), \
                    redirect_stdout(io.StringIO()) as out:
                rc = project_graph.main()
            self.assertEqual(rc, 1)
            self.assertNotIn(secret, out.getvalue())
            saved_proj = json.loads(proj_report.read_text(encoding="utf-8"))
            self.assertEqual(saved_proj["status"], "failed")
            self.assertNotIn(secret, saved_proj["error"])

            with patch.object(project_graph, "project", side_effect=ValueError("Existing projection differs")), \
                    patch.object(sys, "argv", ["project_graph.py", "--report", str(proj_report)]), \
                    redirect_stdout(io.StringIO()):
                rc = project_graph.main()
            self.assertEqual(rc, 1)
            saved_val = json.loads(proj_report.read_text(encoding="utf-8"))
            self.assertEqual(saved_val["status"], "blocked")
            self.assertIn("Existing projection differs", saved_val["error"])

            env_report = base / "custom-env" / "env.json"
            with patch.object(verify_environment, "check_postgres", side_effect=ValueError("Index not used in probe plan")), \
                    patch.object(verify_environment, "check_neo4j", side_effect=op_err), \
                    patch.object(verify_environment, "check_model",
                                 side_effect=services.ServiceError("model_not_configured", "未配置")), \
                    patch.object(sys, "argv", ["verify_environment.py", "--check-model", "--report", str(env_report)]), \
                    redirect_stdout(io.StringIO()) as out:
                rc = verify_environment.main()
            self.assertEqual(rc, 1)
            self.assertNotIn(secret, out.getvalue())
            env_data = json.loads(env_report.read_text(encoding="utf-8"))
            self.assertEqual(env_data["services"]["postgresql"]["error"], "Index not used in probe plan")
            self.assertEqual(env_data["services"]["neo4j"]["error"], "OperationalError")
            self.assertTrue((env_report.parent / "model-verification.json").is_file())

    def test_search_path_identifier_and_bootstrap_subset(self):
        nodes = [
            {"id": services.SAMPLE_FORMULA, "label": "四君子汤", "type": "formula", "category": "补益剂"},
            {"id": "bencaodian:herb:ren_shen", "label": "人参", "type": "herb", "category": "补虚药"},
            {"id": "bencaodian:herb:other", "label": "无关药", "type": "herb", "category": None},
        ]
        edges = [
            {"id": "edge:1", "source_id": services.SAMPLE_FORMULA, "target_id": "bencaodian:herb:ren_shen",
             "relation": "CONTAINS", "evidence_ids": ["ev:1"]},
            {"id": "edge:2", "source_id": services.SAMPLE_FORMULA, "target_id": "bencaodian:herb:other",
             "relation": "CITED_IN", "evidence_ids": ["ev:2"]},
        ]
        sample_nodes, sample_edges = project_graph.bootstrap_subset(nodes, edges)
        self.assertEqual([n["id"] for n in sample_nodes], [services.SAMPLE_FORMULA, "bencaodian:herb:ren_shen"])
        self.assertEqual([e["id"] for e in sample_edges], ["edge:1"])

        from psycopg2 import sql
        statements = []
        cursor = MagicMock()
        cursor.execute.side_effect = lambda stmt, *args: statements.append(stmt)
        cursor.fetchall.side_effect = [[("b" * 64,)], [], [], []]
        db = MagicMock()
        db.cursor.return_value.__enter__.return_value = cursor
        project_graph.relational_rows(db, "qihuang_" + "b" * 24, "b" * 64)
        self.assertIsInstance(statements[0], sql.Composed)

        executed = []
        tx = MagicMock()
        tx.run.side_effect = lambda cypher, **kw: executed.append((cypher, kw)) or MagicMock()
        session = MagicMock()
        session.execute_write.side_effect = lambda fn: fn(tx)
        project_graph.write_bootstrap(session, "a" * 64, sample_nodes, sample_edges)
        self.assertIn("ON CREATE SET", executed[0][0])

    def test_vastbase_lock_timeout_and_varchar_precheck(self):
        calls = []
        class FallbackCursor:
            def execute(self, stmt):
                calls.append(stmt)
                if "lock_timeout" in stmt:
                    raise psycopg2.ProgrammingError("unrecognized configuration parameter lock_timeout")
        chosen = import_vastbase.set_lock_timeout(FallbackCursor())
        self.assertEqual(chosen, "lockwait_timeout")
        self.assertIn("ROLLBACK TO SAVEPOINT lock_wait_cfg", calls)
        self.assertIn("SET LOCAL lockwait_timeout = 2000", calls)

        class ManagedCursor:
            def execute(self, stmt):
                if stmt.startswith("SET LOCAL lock"):
                    raise psycopg2.ProgrammingError("permission denied")
        self.assertEqual(import_vastbase.set_lock_timeout(ManagedCursor()), "statement_timeout")

        class BrokenCursor:
            def execute(self, stmt):
                if stmt.startswith("SET LOCAL"):
                    raise psycopg2.ProgrammingError("unsupported")
        with self.assertRaisesRegex(ValueError, "supports neither lock_timeout nor lockwait_timeout"):
            import_vastbase.set_lock_timeout(BrokenCursor())

        limits = import_vastbase.varchar_limits()
        self.assertEqual(set(limits), {"build", "dataset", "source_record", "entity", "alias", "edge", "evidence"})
        with closing(sqlite3.connect(":memory:")) as stage:
            stage.executescript(import_vastbase.DDL.read_text())
            import_vastbase.check_varchar_limits(stage)
            stage.execute("INSERT INTO dataset VALUES (?,?,?,?,?,?)", ("d" * 81, "t", "v", "u", "l", "a"))
            with self.assertRaisesRegex(ValueError, r"Column exceeds VARCHAR\(80\): dataset\.id"):
                import_vastbase.check_varchar_limits(stage)

        example = json.loads((ROOT / "config/app.example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["build_id"], EXPECTED_EXAMPLE_BUILD)
        self.assertEqual(example["schema"], "qihuang_" + EXPECTED_EXAMPLE_BUILD[:24])

        for rel, expected_sha in FROZEN_SCRIPT_SHA256.items():
            actual_sha = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
            self.assertEqual(actual_sha, expected_sha, f"Frozen build_id input modified: {rel}")


if __name__ == "__main__":
    unittest.main()

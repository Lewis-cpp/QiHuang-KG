"""Check private credential reuse and isolation between development/final targets."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import import_vastbase
import setup_postgres
from private_files import is_private
import setup_services


def main():
    with patch.dict(os.environ, {"QIHUANG_CONFIG_DIR": ""}), tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        with patch.object(setup_postgres, "ROOT", base), redirect_stdout(StringIO()):
            setup_postgres.main()
            config = base / "config/postgresql.json"
            secret = base / "var/postgres-password"
            before = (config.read_bytes(), secret.read_bytes())
            setup_postgres.main()
            assert (config.read_bytes(), secret.read_bytes()) == before
            assert is_private(config) and is_private(secret)
            settings = json.loads(config.read_text())
            assert settings["password"] == secret.read_text().strip()
            reader = base / "config/postgresql_reader.json"
            reader_before = reader.read_bytes()
            assert is_private(reader)
            reader_settings = json.loads(reader_before)
            assert reader_settings["user"] == "qihuang_reader" and reader_settings["password"] != settings["password"]
            assert {k: reader_settings[k] for k in ("host", "port", "dbname")} == \
                {k: settings[k] for k in ("host", "port", "dbname")}
            setup_postgres.main()
            assert reader.read_bytes() == reader_before
            reader.write_text(json.dumps(dict(reader_settings, password=settings["password"])))
            try:
                setup_postgres.main()
            except ValueError as error:
                assert "own nonempty password" in str(error)
            else:
                raise AssertionError("Reader shared the import account password")
            reader.write_bytes(reader_before)
            secret.write_text("different-password\n")
            try:
                setup_postgres.main()
            except ValueError as error:
                assert "differ" in str(error)
            else:
                raise AssertionError("Changed existing mismatched credentials")
            assert config.read_bytes() == before[0]
            assert secret.read_text() == "different-password\n"
        with patch.dict(os.environ, {"POSTGRES_DSN": "development", "VASTBASE_DSN": "final"}, clear=True):
            with patch("psycopg2.connect") as connect:
                import_vastbase.connection(config, "postgresql")
                connect.assert_called_once_with("development", connect_timeout=10)
            with patch("psycopg2.connect") as connect:
                import_vastbase.connection(config)
                connect.assert_called_once_with("final", connect_timeout=10)
        with patch.dict(os.environ, {"VASTBASE_DSN": "final"}, clear=True):
            with patch("psycopg2.connect") as connect:
                import_vastbase.connection(config, "postgresql")
                connect.assert_called_once_with(**settings)
        # The final-target gate must remain strict even after adding development mode.
        with patch("psycopg2.connect") as connect:
            db = connect.return_value
            cursor = db.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = ("PostgreSQL 18.6",)
            try:
                import_vastbase.identify(db)
            except ValueError as error:
                assert "not identified as Vastbase" in str(error)
            else:
                raise AssertionError("PostgreSQL passed the Vastbase identity gate")

            cursor.fetchone.side_effect = [("PostgreSQL 9.2.4",), (True,), ("Vastbase G100",), ("PG",), ("UTF8",)]
            assert import_vastbase.identify(db)["version"] == "Vastbase G100"
    with patch.dict(os.environ, {"QIHUANG_CONFIG_DIR": ""}), tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        with patch.object(setup_postgres, "ROOT", base), patch.object(setup_services, "ROOT", base), redirect_stdout(StringIO()):
            setup_services.main()  # First boot must prepare Compose before the SQL import exists.
            config = base / "config/neo4j.json"
            auth = base / "config/neo4j.env"
            app = base / "config/app.json"
            before = (config.read_bytes(), auth.read_bytes())
            assert not app.exists()
            setup_services.main()
            assert (config.read_bytes(), auth.read_bytes()) == before
            assert is_private(config) and is_private(auth)
            report = {"status": "passed", "import_result": {
                "status": "imported", "schema": "qihuang_" + "a" * 24, "build_id": "a" * 64}}
            (base / "var/postgresql-report.json").write_text(json.dumps(report))
            setup_services.main()
            assert json.loads(app.read_text())["build_id"] == "a" * 64
            assert is_private(app)
            auth.write_text("NEO4J_AUTH=neo4j/different-password\n")
            try:
                setup_services.main()
            except ValueError as error:
                assert "differ" in str(error)
            else:
                raise AssertionError("Changed mismatched Neo4j credentials")
            assert config.read_bytes() == before[0]
    print("PASS: private credential permissions/reuse, separate reader credentials, first boot, mismatch protection, engine-specific connections, Vastbase gate")


class DatabaseConfigTests(unittest.TestCase):
    def test_credentials_and_engine_gates(self):
        main()


if __name__ == "__main__":
    main()

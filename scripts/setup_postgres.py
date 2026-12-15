"""Create/reuse private credentials for the project-local Docker Compose database and its read-only role."""

import argparse
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from private_files import protect

READER = "qihuang_reader"


def config_dir(root=None):
    return Path(os.environ.get("QIHUANG_CONFIG_DIR") or ((root or ROOT) / "config"))


def private_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            protect(tmp_path)
            f.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def main():
    config = config_dir() / "postgresql.json"
    password_file = ROOT / "var/postgres-password"
    settings = dict(host="127.0.0.1", port=15432, dbname="qihuang", user="qihuang_import",
                    connect_timeout=10, sslmode="disable")
    if config.exists():
        existing = json.loads(config.read_text(encoding="utf-8"))
        if any(existing.get(k) != settings[k] for k in ("host", "port", "dbname", "user")):
            raise ValueError("Existing config does not match compose.yaml; keep it and configure Compose manually")
        password = existing.get("password")
        if not isinstance(password, str) or not password.strip():
            raise ValueError("Existing config requires a nonempty password")
        if password_file.exists() and password_file.read_text(encoding="utf-8").strip() != password:
            raise ValueError("Private config and Compose secret differ; refusing to change existing credentials")
        settings = existing
    else:
        password = password_file.read_text(encoding="utf-8").strip() if password_file.exists() else secrets.token_urlsafe(32)
        if not password:
            raise ValueError("Existing Compose password file is empty")
        settings["password"] = password
        private_write(config, json.dumps(settings, indent=2) + "\n")
    private_write(password_file, password + "\n")
    protect(config)
    reader_config(settings)
    print("Ready: config/postgresql.json, config/postgresql_reader.json and var/postgres-password "
          "(private, reused on rerun)")


def reader_config(settings):
    """The application connects as a separate role; scripts/setup_reader.py creates it in the database."""
    path = config_dir() / "postgresql_reader.json"
    expected = dict(host=settings["host"], port=settings["port"], dbname=settings["dbname"], user=READER)
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if any(existing.get(k) != v for k, v in expected.items()):
            raise ValueError("Existing reader config differs from the import connection; configure it manually")
        password = existing.get("password")
        if not isinstance(password, str) or not password.strip() or password == settings["password"]:
            raise ValueError("Reader config requires its own nonempty password")
    else:
        private_write(path, json.dumps(dict(expected, password=secrets.token_urlsafe(32), connect_timeout=10,
                                            sslmode=settings.get("sslmode", "disable")), indent=2) + "\n")
    protect(path)


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        main()
    except ValueError as error:
        sys.exit(f"Blocked: {error}")


if __name__ == "__main__":
    cli()

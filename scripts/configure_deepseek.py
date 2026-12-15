"""Configure an encrypted, per-user DeepSeek key on Windows without using command-line secrets."""
import argparse
import base64
from getpass import getpass
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_postgres import config_dir, private_write
from private_files import deepseek_key_file, dpapi


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace", action="store_true", help="Replace the existing local credential")
    parser.add_argument("--model", default="deepseek-flash", help="DeepSeek model name")
    args = parser.parse_args()
    path = deepseek_key_file()
    config = config_dir() / "model.json"
    if (path.exists() or config.exists()) and not args.replace:
        parser.error("Existing configuration found. Use --replace for an intentional rotation.")
    if not sys.stdin.isatty():
        parser.error("Use an interactive console for the hidden prompt.")
    key = getpass("DeepSeek API key (hidden): ").strip()
    if not re.fullmatch(r"sk-[a-zA-Z0-9_-]{20,128}", key):
        parser.error("Invalid key format.")
    protected = dpapi(key.encode("ascii"))
    if dpapi(protected, decrypt=True) != key.encode("ascii"):
        parser.error("Credential round-trip verification failed.")
    private_write(path, base64.b64encode(protected).decode("ascii") + "\n")
    private_write(config, json.dumps(dict(base_url="https://api.deepseek.com", model=args.model,
                                           credential_store="windows_dpapi", timeout_seconds=45,
                                           max_completion_tokens=2048), indent=2) + "\n")
    print("Encrypted configuration saved. Run verify_environment.py --check-model before use.")


if __name__ == "__main__":
    main()

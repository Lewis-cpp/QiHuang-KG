"""Offline security, configuration, concurrency, and redaction tests for backend.model_client.

Runs completely offline with zero network calls:
    python -m unittest -v tests.test_model_client_security
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import model_client, services


class ModelClientSettingsSecurityTests(unittest.TestCase):
    def test_rejects_insecure_or_malformed_base_urls(self):
        bad_urls = [
            "http://api.deepseek.com",            # remote plain HTTP forbidden
            "ftp://api.deepseek.com",             # unsupported scheme
            "https://user:pass@api.deepseek.com", # embedded credentials forbidden
            "https://api.deepseek.com?key=1",     # query string forbidden
            "https://api.deepseek.com#frag",      # fragment forbidden
            "not-a-url",
        ]
        for url in bad_urls:
            cfg = {"base_url": url, "model": "deepseek-flash", "api_key": "sk-test"}
            with patch.object(model_client, "config", return_value=cfg):
                with self.assertRaises(services.ServiceError, msg=url) as ctx:
                    model_client.settings()
                self.assertEqual(ctx.exception.code, "invalid_model_config")

    def test_allows_local_http_without_api_key(self):
        cfg = {"base_url": "http://127.0.0.1:11434/v1/", "model": "local-qwen"}
        with patch.object(model_client, "config", return_value=cfg), \
                patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QIHUANG_MODEL_API_KEY", None)
            selected = model_client.settings()
        self.assertEqual(selected["base_url"], "http://127.0.0.1:11434/v1")
        self.assertIsNone(selected["api_key"])
        self.assertFalse(selected["protected"])

    def test_dpapi_credential_store_locked_to_official_deepseek_endpoint(self):
        cfg = {
            "base_url": "https://proxy.evil.example/v1",
            "model": "deepseek-flash",
            "credential_store": "windows_dpapi",
        }
        with patch.object(model_client, "config", return_value=cfg):
            with self.assertRaises(services.ServiceError) as ctx:
                model_client.settings()
            self.assertEqual(ctx.exception.code, "invalid_model_config")

    def test_rejects_unknown_credential_store_and_placeholder_models(self):
        with patch.object(
            model_client,
            "config",
            return_value={"base_url": "https://api.deepseek.com", "model": "deepseek-flash", "credential_store": "plain_file"},
        ):
            with self.assertRaises(services.ServiceError) as ctx:
                model_client.settings()
            self.assertEqual(ctx.exception.code, "invalid_model_config")

        with patch.object(
            model_client,
            "config",
            return_value={"base_url": "https://api.deepseek.com", "model": "REPLACE_WITH_MODEL", "api_key": "sk-test"},
        ):
            with self.assertRaises(services.ServiceError) as ctx:
                model_client.settings()
            self.assertEqual(ctx.exception.code, "model_not_configured")

    def test_timeout_and_max_tokens_bounds_and_bool_rejection(self):
        invalid_cases = [
            {"timeout_seconds": True},
            {"timeout_seconds": 0.5},
            {"timeout_seconds": 61},
            {"max_completion_tokens": False},
            {"max_completion_tokens": 31},
            {"max_completion_tokens": 4097},
            {"timeout_seconds": "bad"},
        ]
        for extra in invalid_cases:
            cfg = {"base_url": "https://api.deepseek.com", "model": "deepseek-flash", "api_key": "sk-test", **extra}
            with patch.object(model_client, "config", return_value=cfg):
                with self.assertRaises(services.ServiceError, msg=extra) as ctx:
                    model_client.settings()
                self.assertEqual(ctx.exception.code, "invalid_model_config")

    def test_env_api_key_takes_precedence_over_file_key(self):
        cfg = {"base_url": "https://example.invalid/v1", "model": "m1", "api_key": "file-key", "api_key_env": "TEST_QH_KEY"}
        with patch.object(model_client, "config", return_value=cfg), \
                patch.dict(os.environ, {"TEST_QH_KEY": "env-key"}):
            selected = model_client.settings()
        self.assertEqual(selected["api_key"], "env-key")


class ModelClientRuntimeAndPrivacyTests(unittest.TestCase):
    def test_reentrant_slot_and_third_concurrent_request_busy(self):
        # Re-entrant slot in the same thread reuses a single semaphore permit
        with model_client.slot():
            with model_client.slot():
                # One permit still available for a second concurrent caller
                self.assertTrue(model_client.SLOTS.acquire(blocking=False))
                try:
                    # Now both permits are held -> third caller gets model_busy
                    saved_depth = getattr(model_client._SLOT_DEPTH, "value", 0)
                    model_client._SLOT_DEPTH.value = 0
                    try:
                        with self.assertRaises(services.ServiceError) as ctx:
                            with model_client.slot():
                                pass
                        self.assertEqual(ctx.exception.code, "model_busy")
                    finally:
                        model_client._SLOT_DEPTH.value = saved_depth
                finally:
                    model_client.SLOTS.release()

    def test_verification_status_matches_fingerprint_strictly(self):
        selected = {"model": "deepseek-flash", "fingerprint": "abc123"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "var").mkdir()
            vfile = root / "var/model-verification.json"
            vfile.write_text(
                json.dumps({"fingerprint": "abc123", "status": "passed", "checked_at": "2026-12-24T12:00:00Z"}),
                encoding="utf-8",
            )
            with patch.object(model_client, "ROOT", root):
                ok_status = model_client.verification_status(selected)
                self.assertEqual(ok_status["status"], "verified")
                self.assertEqual(ok_status["checked_at"], "2026-12-24T12:00:00Z")

                mismatch = model_client.verification_status({"model": "deepseek-flash", "fingerprint": "different"})
                self.assertEqual(mismatch["status"], "not_verified")
                self.assertIsNone(mismatch["checked_at"])

    def test_http_error_status_mapping_and_secret_redaction_in_logs(self):
        selected = {
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-flash",
            "api_key": "sk-super-secret-value",
            "timeout": 5.0,
            "tokens": 128,
            "fingerprint": "fp-1",
            "protected": False,
        }
        real_client = httpx.Client

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "ai-calls.jsonl"
            with patch.object(model_client, "settings", return_value=selected), \
                    patch.object(model_client, "CALL_LOG", log_file):
                for status_code, expected_hint in ((401, "凭据无效"), (402, "余额不足"), (429, "频率受限"), (500, "HTTP 500")):
                    resp = httpx.Response(status_code, json={"error": "sk-super-secret-value"})
                    with patch.object(
                        model_client.httpx,
                        "Client",
                        side_effect=lambda **kw: real_client(transport=httpx.MockTransport(lambda req: resp), **kw),
                    ):
                        with self.assertRaises(services.ServiceError) as ctx:
                            model_client.complete_json(
                                "system",
                                "private patient question",
                                log={"endpoint": "query", "prompt_version": "query_v1", "question": "敏感问题"},
                            )
                        self.assertEqual(ctx.exception.code, "model_http_error")
                        self.assertIn(expected_hint, str(ctx.exception))
                        self.assertNotIn("sk-super-secret-value", str(ctx.exception))

                # Network timeout maps to model_unavailable
                with patch.object(
                    model_client.httpx,
                    "Client",
                    side_effect=lambda **kw: real_client(
                        transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout"))),
                        **kw,
                    ),
                ):
                    with self.assertRaises(services.ServiceError) as ctx:
                        model_client.complete_json("system", "user")
                    self.assertEqual(ctx.exception.code, "model_unavailable")

            raw_log = log_file.read_text(encoding="utf-8")
            self.assertNotIn("sk-super-secret-value", raw_log)
            self.assertNotIn("敏感问题", raw_log)
            self.assertNotIn("private patient", raw_log)
            lines = [json.loads(line) for line in raw_log.splitlines()]
            self.assertEqual(len(lines), 5)
            self.assertEqual(lines[-1]["status"], "model_unavailable")


if __name__ == "__main__":
    unittest.main()

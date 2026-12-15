"""Explicit, bounded OpenAI-compatible model calls for environment verification."""

from contextlib import contextmanager
import hashlib
import base64
import json
import logging
import os
from private_files import protect, dpapi, deepseek_key_file
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from backend.services import ROOT, ServiceError, config

# Caps concurrent billed calls; extra requests fail fast instead of queueing.
SLOTS = threading.BoundedSemaphore(2)
_SLOT_DEPTH = threading.local()
CALL_LOG = ROOT / "var/ai-calls.jsonl"


@contextmanager
def slot():
    """Acquire one concurrency slot per thread; nested calls in a retry loop reuse the held lease."""
    depth = getattr(_SLOT_DEPTH, "value", 0)
    if depth == 0 and not SLOTS.acquire(blocking=False):
        raise ServiceError("model_busy", "模型调用繁忙，请稍后再试")
    _SLOT_DEPTH.value = depth + 1
    try:
        yield
    finally:
        _SLOT_DEPTH.value = depth
        if depth == 0:
            SLOTS.release()


def settings():
    data = config("model")
    raw_base = data.get("base_url", "")
    raw_model = data.get("model", "")
    key_env = data.get("api_key_env", "QIHUANG_MODEL_API_KEY")
    if not isinstance(raw_base, str) or not isinstance(raw_model, str) or not isinstance(key_env, str) or not key_env:
        raise ServiceError("invalid_model_config", "模型配置字段类型无效")
    base = raw_base.rstrip("/")
    url = urlparse(base)
    local = url.hostname in ("localhost", "127.0.0.1", "::1")
    if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or
            url.query or url.fragment or (url.scheme == "http" and not local)):
        raise ServiceError("invalid_model_config", "模型 API 地址需要 HTTPS，本机服务可使用 HTTP")
    model = raw_model
    if data.get("credential_store") not in (None, "windows_dpapi"):
        raise ServiceError("invalid_model_config", "未识别的模型凭据存储方式")
    if data.get("credential_store") == "windows_dpapi":
        if base != "https://api.deepseek.com":
            raise ServiceError("invalid_model_config", "受保护的 DeepSeek 凭据仅允许使用官方接口")
        try:
            sealed = deepseek_key_file().read_text(encoding="ascii").strip()
            raw_key = dpapi(base64.b64decode(sealed, validate=True), decrypt=True).decode("ascii")
        except (OSError, ValueError):
            raise ServiceError("model_not_configured", "当前 Windows 账户无法读取本机 DeepSeek 凭据") from None
    else:
        raw_key = os.environ.get(key_env) or data.get("api_key")
    if raw_key is not None and not isinstance(raw_key, str):
        raise ServiceError("invalid_model_config", "模型服务凭据格式无效")
    key = raw_key or None
    if not model or model.startswith("REPLACE") or (not key and not local):
        raise ServiceError("model_not_configured", "模型名称或服务凭据尚未配置")
    raw_timeout = data.get("timeout_seconds", 30)
    raw_tokens = data.get("max_completion_tokens", 1024)
    if isinstance(raw_timeout, bool) or isinstance(raw_tokens, bool):
        raise ServiceError("invalid_model_config", "模型超时或输出上限格式无效")
    try:
        timeout = float(raw_timeout)
        tokens = int(raw_tokens)
    except (ValueError, TypeError):
        raise ServiceError("invalid_model_config", "模型超时或输出上限格式无效") from None
    if not 1 <= timeout <= 60 or not 32 <= tokens <= 4096:
        raise ServiceError("invalid_model_config", "模型超时或输出上限超出允许范围")
    fingerprint = hashlib.sha256(json.dumps([base, model, key, timeout, tokens]).encode()).hexdigest()
    return dict(base_url=base, model=model, api_key=key, timeout=timeout, tokens=tokens, fingerprint=fingerprint,
                protected=data.get("credential_store") == "windows_dpapi")


def status():
    try:
        selected = settings()
    except ServiceError as error:
        return dict(status="not_configured", code=error.code, message=str(error))
    return verification_status(selected)


def verification_status(selected):
    path = ROOT / "var/model-verification.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    verified = isinstance(saved, dict) and saved.get("fingerprint") == selected["fingerprint"] and saved.get("status") == "passed"
    return dict(status="verified" if verified else "not_verified", model=selected["model"],
                checked_at=saved.get("checked_at") if verified else None,
                message="最近一次真实调用通过；健康检查不会调用模型" if verified else "已配置，尚未完成真实调用验证")


def complete_json(system, content, log=None):
    """Return (parsed JSON object, call metadata); `log` adds endpoint/prompt_version/question to the call log."""
    selected = settings()
    if (log or {}).get("endpoint") in ("query", "explain") and selected.get("protected"):
        if verification_status(selected)["status"] != "verified":
            raise ServiceError("model_not_configured", "当前模型配置尚未通过真实验证，可使用本地条件检索")
    payload = dict(model=selected["model"], messages=[dict(role="system", content=system),
                   dict(role="user", content=content)], response_format={"type": "json_object"},
                   max_completion_tokens=selected["tokens"])
    if selected["base_url"] in ("https://api.deepseek.com", "https://api.deepseek.com/v1"):
        payload["max_tokens"] = payload.pop("max_completion_tokens")
        payload["thinking"] = {"type": "disabled"}
        payload["temperature"] = 0
    headers = {"Authorization": "Bearer " + selected["api_key"]} if selected["api_key"] else {}
    with slot():
        entry = {"endpoint": "verify", "prompt_version": None, "question": None, **(log or {})}
        started, data, response, call_status = time.monotonic(), {}, None, "failed"
        try:
            try:
                client = httpx.Client(timeout=selected["timeout"], follow_redirects=False, trust_env=False)
            except ValueError:
                raise ServiceError("model_unavailable", "代理配置无效，请检查 all_proxy 等环境变量") from None
            with client:
                response = client.post(selected["base_url"] + "/chat/completions", headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
            choice = data["choices"][0]
            if choice.get("finish_reason") != "stop" or choice["message"].get("refusal"):
                raise ServiceError("model_incomplete", "模型未返回完整的有效结果")
            result = json.loads(choice["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError()
            model = data.get("model") or selected["model"]
            usage = data.get("usage")
            if not isinstance(model, str) or (usage is not None and not isinstance(usage, dict)):
                raise ValueError()
            # The public API only needs aggregate token counts.
            totals = {k: v for k, v in (usage or {}).items() if k in
                      ("prompt_tokens", "completion_tokens", "total_tokens") and type(v) is int and v >= 0}
            call_status = "ok"
            return result, dict(model=model, usage=totals or None,
                                request_id=request_id(data, response))
        except ServiceError as error:
            call_status = error.code
            raise
        except httpx.HTTPStatusError as error:
            call_status = "model_http_error"
            code = error.response.status_code
            reason = {401: "模型凭据无效，请联系管理员更新配置", 402: "模型账户余额不足，可改用本地条件检索",
                      429: "模型调用频率受限，请稍后再试"}.get(code, f"模型服务返回 HTTP {code}")
            raise ServiceError("model_http_error", reason) from None
        except httpx.RequestError:
            call_status = "model_unavailable"
            raise ServiceError("model_unavailable", "模型服务连接失败或超时") from None
        except (KeyError, IndexError, ValueError, TypeError, AttributeError):
            call_status = "model_invalid_response"
            raise ServiceError("model_invalid_response", "模型响应不符合 JSON 接口约定") from None
        finally:
            actual_model = data.get("model", selected["model"]) if isinstance(data, dict) else selected["model"]
            record(dict(entry, request_id=request_id(data, response), model=actual_model,
                        usage=data.get("usage") if isinstance(data, dict) else None,
                        elapsed_ms=round((time.monotonic() - started) * 1000), status=call_status))


def request_id(data, response):
    # DeepSeek has no x-request-id header; the completion id identifies the call instead.
    body_id = data.get("id") if isinstance(data, dict) else None
    return body_id or (response.headers.get("x-request-id") if response is not None else None)


def record(entry):
    # Do not log questions, generated content, validation details, or raw provider payloads.
    fields = ("endpoint", "prompt_version", "status", "attempt", "request_id", "model", "elapsed_ms")
    event = {key: entry[key] for key in fields if key in entry}
    event["at"] = datetime.now(timezone.utc).isoformat()
    try:
        CALL_LOG.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(CALL_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            protect(CALL_LOG)
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except (OSError, ValueError, TypeError) as error:
        logging.getLogger(__name__).warning("Model call log not written: %s", type(error).__name__)

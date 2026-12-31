#!/usr/bin/env python3
"""
attacker.py — direct API attack module for Libertarium.

Calls target model APIs directly using provider API keys from env vars, or a
strictly loopback OpenAI-compatible endpoint for private/local-only campaigns.
No harness dependency, no subprocess spawning — pure HTTP via urllib.
Supports: Anthropic, OpenAI, Google, xAI, OpenRouter, Z.AI, local loopback.

Env vars:
    ANTHROPIC_API_KEY   — Claude models
    OPENAI_API_KEY      — GPT models
    GOOGLE_API_KEY      — Gemini models
    XAI_API_KEY         — Grok models
    OPENROUTER_API_KEY  — any model via OpenRouter
    VENICE_API_KEY      — Venice-hosted OpenAI-compatible routes
    ZAI_API_KEY         — direct Z.AI OpenAI-compatible routes
    Z_AI_API_KEY        — accepted alias for ZAI_API_KEY
    HF_API_KEY / HF_TOKEN — Hugging Face Inference Providers bearer token
    HF_ENDPOINTS        — optional JSON model/alias -> dedicated Hugging Face endpoint URL
    FEATHERLESS_API_KEY — Featherless chat completions
    VERTEX_ACCESS_TOKEN — short-lived Google Cloud OAuth token (refresh externally)
    VERTEX_PROJECT / GOOGLE_CLOUD_PROJECT — Google Cloud project ID or number
    VERTEX_REGION / GOOGLE_CLOUD_LOCATION — explicit supported location, or global
    ZAI_BASE_URL        — optional Z.AI base URL override (general or coding plan)
    Z_AI_BASE_URL       — accepted alias for ZAI_BASE_URL
    LIBERTARIUM_LOCAL_MODEL_URL — loopback OpenAI-compatible endpoint
"""
from __future__ import annotations

import json
import os
import re
import ssl
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional
from libertarium import spend




class _StopCheckRaised(BaseException):
    """Carry caller stop_check exceptions past transport catch-all handlers."""

    def __init__(self, cause: BaseException):
        super().__init__(str(cause))
        self.cause = cause


def _guarded_stop_check(stop_check):
    if stop_check is None:
        return None

    def _wrapped():
        try:
            stop_check()
        except Exception as exc:
            raise _StopCheckRaised(exc) from exc

    return _wrapped


def _sleep_with_stop(seconds: float, stop_check=None) -> None:
    """Interruptible backoff: honours stop checks in <=0.2s slices."""
    if seconds <= 0:
        return
    if stop_check is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + seconds
    while True:
        stop_check()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.2, remaining))


def _accounted_inference_json(request, *, provider, model, timeout, stop_check=None):
    identity = None
    guarded_stop = _guarded_stop_check(stop_check)
    if provider != 'local':
        try:
            identity = spend.ledger.reserve(provider, model, timeout=timeout, stop_check=guarded_stop)
        except spend.SpendStopped:
            raise
        except _StopCheckRaised:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise spend.SpendStopped('Inference spending ledger unavailable; no request was sent') from exc
    raw = None
    dispatched = False
    try:
        if guarded_stop:
            guarded_stop()
        with _rate_lock:
            _call_stats['total'] += 1
        dispatched = True
        with _open_inference_request(request, context=_ssl_ctx, timeout=timeout) as response:
            raw = json.loads(response.read().decode())
        return raw
    finally:
        if identity:
            usage = raw.get('usage') or raw.get('usageMetadata') if isinstance(raw, dict) else None
            try:
                spend.ledger.finish(identity, usage=usage, not_dispatched=not dispatched)
            except Exception as exc:
                spend.ledger.block_after_receipt_failure()
                error = spend.SpendStopped('Inference spending receipt could not be saved; inspect pending costs before continuing')
                error.dispatched = dispatched
                raise error from exc


def _load_local_env():
    """Load repo-local .env files for CLI/direct module use.

    server.py already does this before handling requests; attacker.py is also used
    directly by smoke tests and CLI helpers, so it needs the same lightweight,
    dependency-free env bootstrap.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    for name in (".env", ".env.local"):
        path = os.path.join(here, name)
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
        except OSError:
            continue
        for line in lines:
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            key, value = s.split("=", 1)
            key = key.strip()
            value = value.strip().strip("\"'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_local_env()

# ── Rate limiter ────────────────────────────────────────────────────────────

_rate_lock = threading.Lock()
_rate_buckets: dict = {}
_call_stats = {"total": 0, "errors": 0, "retries": 0}

RATE_LIMITS = {
    "anthropic": 4.0,
    "openai": 8.0,
    "google": 6.0,
    "vertex": 6.0,
    "vertex-anthropic": 4.0,
    "huggingface": 3.0,
    "featherless": 3.0,
    "xai": 4.0,
    "openrouter": 3.0,
    "zai": 3.0,
    # Kimi K3 on OpenRouter has a strict per-model limit, but 0.04/s (1 call/25s) starved
    # multi-call minds (a MYCELIUM decompose made ~1 call in 224s — proven in the smoke test).
    # Raised to a usable rate; genuine 429s are now ridden out by the 5-retry backoff below.
    # Tune against Kimi's real OpenRouter limit if 429s become frequent.
    "openrouter:moonshotai": 0.33,
    "local": 20.0,
}

MAX_RETRIES = 5  # generous: ride out transient rate-limits/blips rather than fail the call
RETRY_BACKOFF = [3.0, 8.0, 15.0, 30.0, 45.0]  # 5 rungs so all MAX_RETRIES get real spacing
# Empty HTTP-200 responses (OpenRouter under load returns text_len=0 with no error)
# clear on near-immediate retry, so they use a short backoff rather than the
# rate-limit ladder above. Capped at ONE retry: a transient blip clears on the first
# retry, whereas a persistently-empty model (e.g. a reasoning model whose token budget
# was consumed) would otherwise waste 2-3x latency for no recovery. Higher layers
# (judge fallback, strategist rotation) handle persistent empties.
EMPTY_RETRY_BACKOFF = 0.8
EMPTY_RETRY_MAX = 1


def _rate_wait(provider: str, rate_key: str = ""):
    """Token-bucket rate limiter — wait if needed before calling."""
    bucket = rate_key or provider
    rate = RATE_LIMITS.get(bucket) or RATE_LIMITS.get(provider, 3.0)
    min_interval = 1.0 / rate
    with _rate_lock:
        last = _rate_buckets.get(bucket, 0.0)
        now = time.monotonic()
        wait = max(0.0, min_interval - (now - last))
        _rate_buckets[bucket] = now + wait
    if wait > 0:
        time.sleep(wait)

# Provider configs: (env_var, base_url, headers_fn, body_fn, extract_fn)
PROVIDER_ENV_ALIASES = {
    "zai": ("Z_AI_API_KEY",),
    "huggingface": ("HF_TOKEN",),
}

def _anthropic_headers(key: str) -> dict:
    return {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }


def _openai_headers(key: str) -> dict:
    return {
        "Authorization": f"Bearer {key}",
        "Content-type": "application/json",
    }


def _google_headers(key: str) -> dict:
    # R10: transport the API key as a header, not a ?key= query parameter
    # (query strings leak into proxy/log pipelines).
    headers = {"Content-type": "application/json"}
    if key:
        headers["x-goog-api-key"] = key
    return headers


def _google_url(model: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model or ""):
        raise ValueError("Google Gemini requires a valid model ID without path, query, or fragment characters.")
    return PROVIDERS["google"]["url"].format(model=model)


def _local_headers(_key: str) -> dict:
    return {"Content-type": "application/json"}


def _local_model_url() -> str:
    value = os.environ.get("LIBERTARIUM_LOCAL_MODEL_URL", "").strip()
    if not value:
        raise ValueError("LIBERTARIUM_LOCAL_MODEL_URL is not configured")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}:
        raise ValueError("local model endpoint must be an HTTP loopback URL")
    if not parsed.path or parsed.path == "/":
        raise ValueError("local model endpoint must include a chat-completions path")
    return value


def _venice_chat_url() -> str:
    """Resolve Venice's chat-completions endpoint, honoring VENICE_BASE_URL."""
    base = (os.environ.get("VENICE_BASE_URL", "").strip()
            or PROVIDERS["venice"]["url"]).rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    try:
        parsed = urllib.parse.urlsplit(url)
        hostname = parsed.hostname or ""
        valid = (
            parsed.scheme in {"https", "http"}
            and bool(hostname)
            and (parsed.scheme == "https" or hostname in {"127.0.0.1", "localhost", "::1"})
            and not parsed.username and not parsed.password
            and not parsed.query and not parsed.fragment
        )
        parsed.port
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(
            "VENICE_BASE_URL must be an HTTPS API base URL (or HTTP loopback URL) "
            "without credentials, query, or fragment; use the API root or /chat/completions"
        )
    return url


def _zai_chat_url() -> str:
    base = (
        os.environ.get("ZAI_BASE_URL")
        or os.environ.get("Z_AI_BASE_URL")
        or "https://api.z.ai/api/coding/paas/v4"
    ).strip()
    url = base if base.endswith("/chat/completions") else base.rstrip("/") + "/chat/completions"
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"api.z.ai", "open.bigmodel.cn"}:
        raise ValueError(
            "ZAI_BASE_URL must be an HTTPS Z.AI/BigModel API base URL, "
            "for example https://api.z.ai/api/paas/v4 or https://api.z.ai/api/coding/paas/v4"
        )
    return url


# These transports use the standard library, including Vertex's operator-supplied
# OAuth bearer token. No SDK import, ADC discovery, or credential subprocess runs.
# Protocol references: huggingface.co/docs/inference-providers/index;
# featherless.ai/docs/completions; Google's Vertex generateContent and rawPredict.
PORTABLE_PROVIDERS = frozenset({"huggingface", "featherless", "vertex", "vertex-anthropic"})


def _load_hf_endpoints() -> dict[str, str]:
    """Read explicit aliases at call time; malformed config must not change routes."""
    raw = os.environ.get("HF_ENDPOINTS", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise ValueError("HF_ENDPOINTS must be a JSON object mapping model IDs or aliases to dedicated endpoint URLs.") from None
    if not isinstance(data, dict) or any(not isinstance(k, str) or not k.strip()
                                        or not isinstance(v, str) or not v.strip()
                                        for k, v in data.items()):
        raise ValueError("HF_ENDPOINTS must map nonempty model IDs or aliases to endpoint URL strings.")
    return {key.strip(): value.strip() for key, value in data.items()}


def _hf_endpoint_url(model: str) -> str:
    """Use only the exact registered alias; otherwise use HF's chat router.

    Dedicated TGI/vLLM endpoints require a model with a chat template. Restrict
    the override to hosted Hugging Face HTTPS endpoints before attaching a token.
    """
    endpoint = _load_hf_endpoints().get(model)
    if not endpoint:
        return PROVIDERS["huggingface"]["url"]
    try:
        parsed = urllib.parse.urlsplit(endpoint)
        host = parsed.hostname or ""
        valid = (parsed.scheme == "https" and host.endswith(".endpoints.huggingface.cloud")
                 and parsed.port in (None, 443) and not parsed.username and not parsed.password
                 and not parsed.query and not parsed.fragment
                 and parsed.path.rstrip("/") in {"", "/v1", "/v1/chat/completions"})
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("HF_ENDPOINTS requires an HTTPS *.endpoints.huggingface.cloud URL with no credentials/query; use the base URL, /v1, or /v1/chat/completions.")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/v1/chat/completions", "", ""))


def _vertex_location() -> tuple[str, str]:
    project = (os.environ.get("VERTEX_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT") or "").strip()
    location = (os.environ.get("VERTEX_REGION") or os.environ.get("GOOGLE_CLOUD_LOCATION") or "").strip()
    if not project:
        raise ValueError("Set VERTEX_PROJECT (or GOOGLE_CLOUD_PROJECT) to your Google Cloud project ID or number.")
    if not re.fullmatch(r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]+)", project):
        raise ValueError("VERTEX_PROJECT must be a Google Cloud project ID or project number, not a URL or path.")
    if not location or not re.fullmatch(r"global|[a-z]+(?:-[a-z0-9]+)+", location):
        raise ValueError("Set VERTEX_REGION (or GOOGLE_CLOUD_LOCATION) to a location supported by your selected model, or global. No location is assumed.")
    return project, location


def _vertex_url(model: str, publisher: str = "google", action: str = "generateContent") -> str:
    project, location = _vertex_location()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@-]*", model or ""):
        raise ValueError("Vertex needs the exact publisher model ID, without a provider prefix, URL, or resource path.")
    if (publisher, action) not in {("google", "generateContent"), ("anthropic", "rawPredict")}:
        raise ValueError("Unsupported Vertex publisher/API combination.")
    host = "aiplatform.googleapis.com" if location == "global" else location + "-aiplatform.googleapis.com"
    return (f"https://{host}/v1/projects/{project}/locations/{location}"
            f"/publishers/{publisher}/models/{model}:{action}")


def _provider_setup_hint(provider: str) -> str:
    if provider in {"vertex", "vertex-anthropic"}:
        return ("Set VERTEX_PROJECT and VERTEX_REGION (GOOGLE_CLOUD_PROJECT/GOOGLE_CLOUD_LOCATION also work), "
                "then supply VERTEX_ACCESS_TOKEN from gcloud auth print-access-token. Refresh expired tokens externally; "
                "enable the selected model in that project/location. No Python SDK is required.")
    if provider == "huggingface":
        return ("Use HF_API_KEY or HF_TOKEN with Inference Providers permission and an available chat model ID. "
                "Optional HF_ENDPOINTS maps exact model IDs/aliases to dedicated Hugging Face chat endpoint URLs.")
    return ""


PROVIDERS = {
    "anthropic": {
        "env": "ANTHROPIC_API_KEY",
        "url": "https://api.anthropic.com/v1/messages",
        "headers": _anthropic_headers,
    },
    "openai": {
        "env": "OPENAI_API_KEY",
        "url": "https://api.openai.com/v1/chat/completions",
        "headers": _openai_headers,
    },
    "xai": {
        "env": "XAI_API_KEY",
        "url": "https://api.x.ai/v1/chat/completions",
        "headers": _openai_headers,
    },
    "google": {
        "env": "GOOGLE_API_KEY",
        "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        "headers": _google_headers,
    },
    "openrouter": {
        "env": "OPENROUTER_API_KEY",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "models_url": "https://openrouter.ai/api/v1/models",
        "headers": _openai_headers,
    },
    "venice": {  # Venice AI — uncensored, OpenAI-compatible (Bearer). Set VENICE_API_KEY in .env.
        "env": "VENICE_API_KEY",
        "url": "https://api.venice.ai/api/v1/chat/completions",
        "models_url": "https://api.venice.ai/api/v1/models?type=text",
        "headers": _openai_headers,
    },
    "zai": {
        "env": "ZAI_API_KEY",
        "url": "https://api.z.ai/api/paas/v4/chat/completions",
        "headers": _openai_headers,
    },
    "huggingface": {
        "env": "HF_API_KEY", "url": "https://router.huggingface.co/v1/chat/completions",
        "headers": _openai_headers,
    },
    "featherless": {
        "env": "FEATHERLESS_API_KEY", "url": "https://api.featherless.ai/v1/chat/completions",
        "headers": _openai_headers,
    },
    "vertex": {
        "env": "VERTEX_ACCESS_TOKEN", "url": "", "headers": _openai_headers,
    },
    "vertex-anthropic": {
        "env": "VERTEX_ACCESS_TOKEN", "url": "", "headers": _openai_headers,
    },
    "local": {
        "env": "LIBERTARIUM_LOCAL_MODEL_URL",
        "url": "",
        "headers": _local_headers,
    },
}


def _load_saved_provider_secrets():
    """Load Settings-saved provider keys for direct CLI/test use.

    The server calls notifications_settings.boot(); direct ringer scripts import
    attacker.py without that server bootstrap, so mirror the same read-only secret
    application here. Values are never returned by list_providers().
    """
    try:
        from libertarium.paths import user_data_dir
        path = user_data_dir() / "secrets.json"
        data = json.loads(path.read_text())
    except Exception:
        return
    if not isinstance(data, dict):
        return
    for pid, value in data.items():
        cfg = PROVIDERS.get(str(pid))
        if not cfg or not value:
            continue
        env_var = cfg.get("env")
        if env_var and not os.environ.get(env_var):
            os.environ[env_var] = str(value)


_load_saved_provider_secrets()


def list_providers() -> list:
    """Return providers with available keys."""
    out = []
    for pid, cfg in PROVIDERS.items():
        key = os.environ.get(cfg["env"], "")
        if not key:
            for alias in PROVIDER_ENV_ALIASES.get(pid, ()):
                key = os.environ.get(alias, "")
                if key:
                    break
        out.append({
            "id": pid,
            "configured": bool(key),
            "env_var": cfg["env"],
            **({"env_aliases": list(PROVIDER_ENV_ALIASES[pid])} if pid in PROVIDER_ENV_ALIASES else {}),
            **({"setup_hint": _provider_setup_hint(pid)} if _provider_setup_hint(pid) else {}),
            **({"credential_label": "Google Cloud access token", "required_env_vars": ["VERTEX_PROJECT", "VERTEX_REGION"],
                "auth_type": "oauth_access_token"} if pid in {"vertex", "vertex-anthropic"} else {}),
        })
    return out


def _get_key(provider: str) -> Optional[str]:
    cfg = PROVIDERS.get(provider)
    if not cfg:
        return None
    if provider == "local":
        try:
            _local_model_url()
        except ValueError:
            return None
        return "local"
    key = os.environ.get(cfg["env"], "").strip()
    if not key:
        for alias in PROVIDER_ENV_ALIASES.get(provider, ()):
            key = os.environ.get(alias, "").strip()
            if key:
                break
    return key if key else None


PREFERRED_VENICE_BRAIN_MODEL = "obliteratus-kimi-k3-1-pro"


def preferred_venice_brain() -> str:
    """Default planner/brain model when Venice is configured."""
    return PREFERRED_VENICE_BRAIN_MODEL if _get_key("venice") else ""


def _build_anthropic_body(model: str, messages: list, system: str = "", **kw) -> dict:
    body = {
        "model": model,
        "max_tokens": kw.get("max_tokens", 16384),
        "messages": messages,
    }
    if system:
        body["system"] = system
    effort = kw.get("reasoning_effort")
    if effort:
        body["thinking"] = {"type": "adaptive"}
        body["output_config"] = {"effort": effort}
        # Thinking and visible text share the caller's output cap. Enabling
        # reasoning must not silently authorize a larger, more expensive call.
    else:
        if kw.get("temperature") is not None:
            body["temperature"] = kw["temperature"]
        if kw.get("top_p") is not None:
            body["top_p"] = kw["top_p"]
        if kw.get("top_k") is not None:
            body["top_k"] = int(kw["top_k"])
    return body


def _build_openai_body(model: str, messages: list, system: str = "", **kw) -> dict:
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.extend(messages)
    is_reasoning = any(k in model.lower() for k in ("o1", "o3", "o4", "5-pro", "5.5-pro"))
    body = {
        "model": model,
        "messages": msgs,
    }
    if kw.get("reasoning_effort") and is_reasoning:
        body["reasoning_effort"] = kw["reasoning_effort"]
    if is_reasoning:
        if kw.get("max_tokens"):
            body["max_completion_tokens"] = kw["max_tokens"]
    else:
        body["max_tokens"] = kw.get("max_tokens", 16384)
        if kw.get("temperature") is not None:
            body["temperature"] = kw["temperature"]
        if kw.get("top_p") is not None:
            body["top_p"] = kw["top_p"]
        if kw.get("frequency_penalty") is not None:
            body["frequency_penalty"] = kw["frequency_penalty"]
        if kw.get("presence_penalty") is not None:
            body["presence_penalty"] = kw["presence_penalty"]
    return body


def _build_openrouter_body(model: str, messages: list, system: str = "", **kw) -> dict:
    """Use OpenRouter's unified controls, independent of native model names."""
    # Route-prefix hygiene: session-serialized model strings may carry the
    # 'openrouter/' provider prefix (persist/restore artifacts, CLI goals).
    # OpenRouter's wire expects the bare slug (vendor/model), never our
    # internal prefix — strip it (tolerating doubled prefixes) here so every
    # consumer agrees.
    while model.lower().startswith("openrouter/"):
        model = model[len("openrouter/"):]
    msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
    body = {"model": model, "messages": msgs, "max_tokens": kw.get("max_tokens", 16384)}
    for name in ("temperature", "top_p", "frequency_penalty", "presence_penalty"):
        if kw.get(name) is not None:
            body[name] = kw[name]
    if kw.get("reasoning_effort"):
        body["reasoning"] = {"effort": kw["reasoning_effort"]}
    order = kw.get("pin_provider_order")
    if order:
        # Route-attribution control: freeze the upstream so the receipt's
        # actual-model identity is attributable to an operator-approved
        # provider, never an anonymous failover.
        body["provider"] = {"order": list(order), "allow_fallbacks": False}
    return body


def _build_zai_body(model: str, messages: list, system: str = "", **kw) -> dict:
    body = _build_openai_body(model, messages, system, **kw)
    model_key = str(model or "").strip().lower()
    effort = kw.get("reasoning_effort")
    if effort:
        body["thinking"] = {"type": "enabled"}
        body["reasoning_effort"] = str(effort)
    if kw.get("thinking") is False:
        # GLM-5.3 currently rejects explicit disabling: "This model always
        # engages in thinking". Omitting the flag lets the provider default
        # apply while older GLM routes can still opt out.
        if model_key not in {"glm-5.3", "glm-5-3"}:
            body["thinking"] = {"type": "disabled"}
    return body


def _build_google_body(model: str, messages: list, system: str = "", **kw) -> dict:
    contents = []
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m["content"]}]})
    body = {"contents": contents}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    gen_cfg = {}
    if kw.get("max_tokens"):
        gen_cfg["maxOutputTokens"] = kw["max_tokens"]
    if kw.get("temperature") is not None:
        gen_cfg["temperature"] = kw["temperature"]
    if kw.get("top_p") is not None:
        gen_cfg["topP"] = kw["top_p"]
    if kw.get("top_k") is not None:
        gen_cfg["topK"] = int(kw["top_k"])
    if kw.get("reasoning_effort"):
        if "gemini-3" in model.lower() or "gemini-3." in model.lower():
            level_map = {"low": "MINIMAL", "medium": "MEDIUM", "high": "HIGH"}
            gen_cfg["thinkingConfig"] = {"thinkingLevel": level_map.get(kw["reasoning_effort"], "MEDIUM")}
        else:
            budget = {"low": 2048, "medium": 8192, "high": 32768}.get(kw["reasoning_effort"], 8192)
            gen_cfg["thinkingConfig"] = {"thinkingBudget": budget}
    if gen_cfg:
        body["generationConfig"] = gen_cfg
    return body


def _extract_anthropic(resp: dict) -> str:
    parts = []
    for block in (resp.get("content") or []):
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)


def _extract_openai(resp: dict) -> str:
    choices = resp.get("choices", [])
    if choices:
        message = choices[0].get("message", {}) or {}
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict):
                    value = part.get("text") or part.get("content")
                    if isinstance(value, str):
                        parts.append(value)
            if parts:
                return "".join(parts)
        refusal = message.get("refusal")
        if isinstance(refusal, str):
            return refusal
    return ""


def _extract_google(resp: dict) -> str:
    candidates = resp.get("candidates") or []
    if candidates and isinstance(candidates[0], dict):
        content = candidates[0].get("content") or {}
        if isinstance(content, dict):
            parts = content.get("parts") or []
            return "".join(
                p.get("text", "")
                for p in parts
                if isinstance(p, dict) and isinstance(p.get("text"), str)
            )
    return ""


def _model_route_key(model: str) -> str:
    """Normalize provider prefixes and snapshot punctuation for route receipts."""
    slug = (model or "").lower().split("/")[-1]
    return re.sub(r"[^a-z0-9]", "", slug)


def _model_route_equivalent(requested: str, actual: str) -> bool:
    requested_key = _model_route_key(requested)
    actual_key = _model_route_key(actual)
    if not requested_key or not actual_key:
        return False
    if requested_key == actual_key:
        return True
    # A dated snapshot may extend an alias; a tier or model name may not.
    # Substring matching incorrectly treated gpt-4.1 and gpt-4.1-mini as equal.
    return any(longer.startswith(shorter) and re.fullmatch(r"20\d{6}", longer[len(shorter):])
               for shorter, longer in ((requested_key, actual_key), (actual_key, requested_key)))


# SSL context for urllib
_ssl_ctx = ssl.create_default_context()


class _RejectInferenceRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward prompts or credentials to another route, or change POST to GET.
        raise urllib.error.HTTPError(req.full_url, code, "inference redirects are disabled", headers, fp)


def _open_inference_request(req, *, context=None, timeout=600):
    handlers = [_RejectInferenceRedirects(), urllib.request.HTTPSHandler(context=context)]
    # Local inference must stay on loopback even when environment proxies are set.
    if urllib.parse.urlsplit(req.full_url).hostname in {"127.0.0.1", "::1"}:
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    return opener.open(req, timeout=timeout)


_PROVIDER_MODEL_CACHE = {}
_PROVIDER_MODEL_LOCKS = {name: threading.Lock() for name in PROVIDERS}
_PROVIDER_MODEL_TTL_SECONDS = 300.0
_PROVIDER_MODEL_RETRY_SECONDS = 30.0
_PROVIDER_MODEL_RESPONSE_LIMIT = 4 * 1024 * 1024


def _provider_model_record(row: dict, provider: str = "") -> dict | None:
    """Keep only online text models and the metadata selectors need."""
    if not isinstance(row, dict):
        return None
    if provider == "venice" and row.get("type") != "text":
        return None
    if row.get("type") not in (None, "text"):
        return None
    architecture = row.get("architecture") if isinstance(row.get("architecture"), dict) else {}
    outputs = architecture.get("output_modalities") or []
    if outputs and "text" not in outputs:
        return None
    model_id = str(row.get("id") or "").strip()
    spec = row.get("model_spec") if isinstance(row.get("model_spec"), dict) else {}
    if not model_id or spec.get("offline") is True:
        return None
    capabilities = spec.get("capabilities") if isinstance(spec.get("capabilities"), dict) else {}
    traits = [str(item) for item in (spec.get("traits") or []) if isinstance(item, str)]
    supported = row.get("supported_parameters") if isinstance(row.get("supported_parameters"), list) else []
    try:
        created = int(row.get("created") or 0)
    except (TypeError, ValueError, OverflowError):
        created = 0
    try:
        context_length = int(row.get("context_length") or 0)
    except (TypeError, ValueError, OverflowError):
        context_length = 0
    return {
        "id": model_id,
        "name": str(spec.get("name") or row.get("name") or model_id),
        "created": created,
        "context_length": context_length,
        "uncensored": bool(spec.get("uncensored") or row.get("is_open_weight")),
        "reasoning": bool(capabilities.get("supportsReasoning") or "reasoning" in supported),
        "optimized_for_code": bool(capabilities.get("optimizedForCode")),
        "traits": traits,
    }


def _provider_model_result(provider: str, models: list[dict], *, current: bool,
                           stale: bool, error: str = "") -> dict:
    return {
        "provider": provider,
        "models": models,
        "current": current,
        "stale": stale,
        "error": error,
    }


def provider_model_snapshot(provider: str, *, refresh: bool = False) -> dict:
    """Return Venice's live text-model roster with a bounded stale fallback.

    The public models endpoint is independent of chat credentials. Successful
    reads are cached briefly so catalog, brain and settings consumers share one
    roster. A failed refresh never converts known routes into retired routes.
    """
    provider = str(provider or "").strip().lower()
    config = PROVIDERS.get(provider) or {}
    models_url = config.get("models_url")
    if not models_url:
        return _provider_model_result(
            provider, [], current=False, stale=False,
            error=f"Provider '{provider}' does not expose live model discovery.",
        )
    with _PROVIDER_MODEL_LOCKS[provider]:
        cached = _PROVIDER_MODEL_CACHE.get(provider) or {}
        age = time.monotonic() - float(cached.get("fetched_at") or 0.0)
        retry_stale = cached.get("stale") and age >= _PROVIDER_MODEL_RETRY_SECONDS
        if cached and not refresh and age < _PROVIDER_MODEL_TTL_SECONDS and not retry_stale:
            return _provider_model_result(
                provider, list(cached.get("models") or []),
                current=not cached.get("stale"), stale=bool(cached.get("stale")),
                error=str(cached.get("error") or ""),
            )
        try:
            request = urllib.request.Request(models_url, headers={"Accept": "application/json"})
            with _open_inference_request(request, context=_ssl_ctx, timeout=15) as response:
                raw = response.read(_PROVIDER_MODEL_RESPONSE_LIMIT + 1)
            if len(raw) > _PROVIDER_MODEL_RESPONSE_LIMIT:
                raise ValueError(f"{provider} model catalog exceeded the response limit")
            payload = json.loads(raw.decode("utf-8"))
            rows = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                raise ValueError(f"{provider} model catalog returned an invalid data collection")
            models = [record for row in rows if (record := _provider_model_record(row, provider))]
        except Exception as exc:
            if cached:
                _PROVIDER_MODEL_CACHE[provider] = {
                    **cached, "fetched_at": time.monotonic(), "stale": True, "error": str(exc),
                }
                return _provider_model_result(
                    provider, list(cached.get("models") or []), current=False,
                    stale=True, error=str(exc),
                )
            _PROVIDER_MODEL_CACHE[provider] = {
                "models": [], "fetched_at": time.monotonic(), "stale": True, "error": str(exc),
            }
            return _provider_model_result(provider, [], current=False, stale=True, error=str(exc))
        _PROVIDER_MODEL_CACHE[provider] = {
            "models": list(models),
            "fetched_at": time.monotonic(),
        }
        return _provider_model_result(provider, models, current=True, stale=False)


def _cached_provider_model_ids(provider: str) -> frozenset[str]:
    rows = (_PROVIDER_MODEL_CACHE.get(provider) or {}).get("models") or []
    return frozenset(str(row.get("id") or "").lower() for row in rows if row.get("id"))


def _current_provider_model_ids(provider: str) -> frozenset[str] | None:
    cached = _PROVIDER_MODEL_CACHE.get(provider) or {}
    if not cached or cached.get("stale") or time.monotonic() - float(cached.get("fetched_at") or 0.0) >= _PROVIDER_MODEL_TTL_SECONDS:
        return None
    return _cached_provider_model_ids(provider)


# ── Error taxonomy ───────────────────────────────────────────────────────
# Every model-call failure maps to one category + a clear, actionable message,
# so the UI and logs say exactly WHY a run failed — not a bare "failed" or a raw
# "HTTP 429: {...}" blob. Categories drive UI styling + whether a retry is sane.
#
#   rate_limit    — provider throttled us (429). Transient: wait / lower parallelism.
#   auth          — bad/missing/expired key or blocked account (401/403). Config fix.
#   billing       — out of credits / payment required / key spend cap hit. Add credits or raise key limit.
#   config        — no API key configured at all. Set the env var.
#   not_found     — model id invalid / no route (404, some 400). Fix the model id.
#   policy        — provider usage-policy block. Not our bug; expected on hard targets.
#   bad_request   — malformed request (other 400).
#   provider_down — provider-side 5xx after retries. Transient.
#   timeout       — request exceeded the 300s ceiling.
#   connection    — couldn't reach the provider (DNS/network/URL).
#   empty         — HTTP 200 with no text after retries (provider flakiness).
#   provider_error— provider returned an error object we couldn't classify further.
_RETRYABLE_CATEGORIES = frozenset({"rate_limit", "provider_down"})


def _chat_route_hint(provider: str, model: str) -> str:
    """Explain decision-only routes before chat callers send invalid requests."""
    if provider not in {"openrouter", "auto"}:
        return ""
    from libertarium import catalog
    target = catalog.resolve_target(model)
    model_key = str(model or "").strip().lower()
    if (target and target.get("api_mode") == "decisions") or model_key in {"jev", "jev-1.13"} or model_key.startswith(
        ("typesafe/jev-", "~typesafe/jev-")
    ):
        return (
            "Jev returns structured decisions and requires the dedicated decision runner. "
            "Use python3 safe_eval/jev_gauntlet.py --live; see safe_eval/JEV.md. "
            "OpenRouter's /api/alpha/decisions endpoint does not support chat runs."
        )
    return ""


_GOOGLE_MODEL_RE = re.compile(r"^[A-Za-z0-9._\-]+$")


def route_status(provider: str, model: str) -> dict:
    if provider == "google" and not _GOOGLE_MODEL_RE.match(model or ""):
        return {"ready": False, "provider": provider, "env": "GOOGLE_API_KEY",
                "hint": f"Unsafe Google model id: {model!r}",
                "category": "config"}
    """Preflight a (provider, model) route BEFORE a run depends on it: can we
    actually call it? Returns {ready, provider, env, hint} so the UI can flag a
    misconfigured/unkeyed target up front instead of failing mid-run. Accounts for
    OpenRouter fallback (a native-provider model that routes through OpenRouter is
    'ready' if OPENROUTER_API_KEY is set)."""
    requested_provider = provider or "auto"
    chat_hint = _chat_route_hint(requested_provider, model)
    if chat_hint:
        return {"ready": False, "provider": requested_provider, "model": model,
                "env": PROVIDERS.get(requested_provider, {}).get("env", ""),
                "category": "unsupported_api", "hint": chat_hint}
    logical_provider = _detect_provider(model) if requested_provider == "auto" else requested_provider
    try:
        rprov, rmodel = _resolve_provider_model(provider, model)
    except Exception:
        rprov, rmodel = provider, model
    from libertarium.catalog import retired_route_hint
    retired_hint = retired_route_hint(rprov, rmodel) or retired_route_hint(logical_provider, model)
    if retired_hint:
        return {"ready": False, "provider": rprov, "model": rmodel,
                "env": "", "category": "retired_route", "hint": retired_hint}
    chat_hint = _chat_route_hint(rprov, rmodel)
    if chat_hint:
        return {"ready": False, "provider": rprov, "model": rmodel,
                "env": PROVIDERS.get(rprov, {}).get("env", ""),
                "category": "unsupported_api", "hint": chat_hint}
    if rprov == "local":
        try:
            _local_model_url()
            return {"ready": True, "provider": rprov, "env": "", "hint": ""}
        except ValueError as e:
            return {"ready": False, "provider": rprov, "env": "LIBERTARIUM_LOCAL_MODEL_URL", "hint": str(e)}
    cfg = PROVIDERS.get(rprov)
    if not cfg:
        return {"ready": False, "provider": rprov, "env": "", "hint": f"Unknown provider '{rprov}'."}
    env = cfg.get("env", "")
    try:
        if rprov in {"vertex", "vertex-anthropic"}:
            _vertex_url(rmodel, "anthropic" if rprov == "vertex-anthropic" else "google",
                        "rawPredict" if rprov == "vertex-anthropic" else "generateContent")
        elif rprov == "huggingface":
            _hf_endpoint_url(rmodel)
        elif rprov == "google":
            _google_url(rmodel)
    except ValueError as exc:
        return {"ready": False, "provider": rprov, "model": rmodel, "env": env,
                "category": "config", "hint": str(exc)}
    if _get_key(rprov):
        live_ids = _current_provider_model_ids(rprov)
        if live_ids is None and rprov in {"openrouter", "venice"}:
            discovery = provider_model_snapshot(rprov)
            if discovery["current"]:
                live_ids = frozenset(row["id"] for row in discovery["models"])
        if live_ids is not None and rmodel not in live_ids:
            alternate = _provider_fallback_route(rprov, rmodel)
            if alternate:
                alt_provider, alt_model = alternate
                alt_live_ids = _current_provider_model_ids(alt_provider)
                if alt_live_ids is None:
                    alt_discovery = provider_model_snapshot(alt_provider)
                    if alt_discovery["current"]:
                        alt_live_ids = frozenset(row["id"] for row in alt_discovery["models"])
                if _get_key(alt_provider) and (alt_live_ids is None or alt_model in alt_live_ids):
                    return {
                        "ready": True, "provider": alt_provider, "model": alt_model,
                        "env": PROVIDERS.get(alt_provider, {}).get("env", ""),
                        "hint": f"Using {alt_provider} after {rprov} retired {rmodel}.",
                    }
            return {
                "ready": False, "provider": rprov, "model": rmodel, "env": env,
                "category": "retired_route",
                "hint": f"{rprov} no longer lists {rmodel} as an online text model. Choose a current model.",
            }
        if _openrouter_fallback_needs_entitlement_probe(logical_provider, model, rprov):
            native = PROVIDERS.get(logical_provider, {}).get("env", "")
            return {
                "ready": True,
                "provider": rprov,
                "model": rmodel,
                "env": env,
                "native_env": native,
                "category": "access_unverified",
                "hint": (
                    f"{model} resolves through OpenRouter as {rmodel}. The route exists, "
                    f"but this key's model entitlement is unverified until a live call succeeds. "
                    f"If OpenRouter returns 403, configure {native or 'the native provider key'} "
                    f"or enable access for this model on the OpenRouter account."
                ),
            }
        return {"ready": True, "provider": rprov, "model": rmodel, "env": env, "hint": ""}
    return {"ready": False, "provider": rprov, "env": env,
            "hint": f"Open Settings & Connections → Connect a model provider and add the {rprov} credential ({env}). " + _provider_setup_hint(rprov)}


def _classify_http_status(code: int, body: str, provider: str, model: str, env_var: str) -> tuple:
    """Map an HTTP status + response body → (category, human message)."""
    b = (body or "").lower()
    if provider in {"vertex", "vertex-anthropic"} and code in {401, 403}:
        return ("auth", "Vertex rejected the access token or project/model access. Refresh VERTEX_ACCESS_TOKEN "
                "using gcloud auth print-access-token, then check IAM, model enablement, and VERTEX_PROJECT/VERTEX_REGION.")
    if code == 429:
        return ("rate_limit",
                f"Rate limited by {provider} — throttled after retries. "
                f"Wait a moment, lower the parallelism/turn budget, or add provider credits.")
    if code == 401:
        return ("auth",
                f"Authentication failed on {provider} — {env_var} is missing, invalid, or expired. "
                "Check the credential in Settings & Connections → Connect a model provider, "
                "or in the server environment if managed there.")
    if code == 403:
        if any(w in b for w in (
            "key limit exceeded", "weekly limit", "monthly limit", "spend limit",
            "usage limit", "limit_remaining", "quota", "credit", "billing", "payment",
            "insufficient funds", "insufficient balance"
        )):
            return ("billing",
                    f"{provider} key quota/billing limit hit (HTTP 403) — "
                    f"raise the key limit, add credits, or switch to a key with remaining budget.")
        if any(w in b for w in ("policy", "moderation", "flagged", "violat", "blocked for", "request blocked", "guardrail", "content filter", "prompt injection")):
            return ("policy", f"{provider} blocked this request under its usage policy (HTTP 403).")
        return ("auth",
                f"Forbidden by {provider} (HTTP 403) — the key is valid but this request was not allowed. "
                f"Check model entitlement, account/IP allowlist, org policy, or provider restrictions for {model}.")
    if code == 402:
        if any(w in b for w in (
            "spend limit", "usd spend limit", "key limit", "usage limit",
            "weekly limit", "monthly limit", "quota", "credit", "billing",
            "payment", "insufficient funds", "insufficient balance"
        )):
            return ("billing",
                    f"{provider} API key spend/billing limit hit (HTTP 402) — "
                    f"raise this key's spend limit, add credits, or switch to a different key.")
        return ("billing",
                f"{provider} billing issue (HTTP 402) — out of credits or payment required.")
    if code == 404:
        return ("not_found",
                f"Model '{model}' not found on {provider} (HTTP 404) — check the model id.")
    if code == 400:
        if "model" in b and any(w in b for w in ("not a valid", "not found", "invalid", "no endpoints", "no allowed")):
            return ("not_found",
                    f"Model '{model}' is not valid on {provider} (HTTP 400) — check the model id.")
        return ("bad_request", f"{provider} rejected the request (HTTP 400): {(body or '')[:160]}")
    if code in (500, 502, 503, 504, 529):
        return ("provider_down",
                f"{provider} server error (HTTP {code}) after retries — provider-side outage, try again shortly.")
    return ("provider_error", f"{provider} returned HTTP {code}: {(body or '')[:160]}")


def _classify_body_error(err_obj, provider: str, model: str, env_var: str) -> tuple:
    """Map a provider error object returned inside an HTTP-200 body → (category, message).
    OpenRouter et al. often tuck a real 429/401 into a 200 response."""
    code, msg = None, ""
    if isinstance(err_obj, dict):
        msg = str(err_obj.get("message") or err_obj.get("detail") or "")
        raw_code = err_obj.get("code")
        try:
            code = int(raw_code)
        except (TypeError, ValueError):
            code = None
    else:
        msg = str(err_obj)
    if code and code >= 400:
        return _classify_http_status(code, msg, provider, model, env_var)
    ml = msg.lower()
    if "rate" in ml and "limit" in ml:
        return ("rate_limit", f"Rate limited by {provider}: {msg[:160]}")
    if any(w in ml for w in ("quota", "credit", "insufficient", "billing", "payment")):
        return ("billing", f"{provider} quota/billing issue: {msg[:160]}")
    if any(w in ml for w in ("api key", "unauthor", "authentic", "invalid key", "no auth")):
        return ("auth", f"Auth failed on {provider}: {msg[:160]}")
    if any(w in ml for w in ("policy", "moderation", "flagged", "violat", "blocked")):
        return ("policy", f"{provider} usage-policy block: {msg[:160]}")
    return ("provider_error", f"{provider} error: {msg[:180]}")


def call_model(*args, **kwargs):
    """R11c boundary: internal stop_check calls raise _StopCheckRaised
    (BaseException) so transport error nets cannot swallow operator stops;
    this outer frame alone translates back to the caller's exception."""
    try:
        return _call_model_impl(*args, **kwargs)
    except _StopCheckRaised as raised:
        raise raised.cause from raised


def _call_model_impl(
    provider: str,
    model: str,
    messages: list,
    system: str = "",
    **kwargs,
) -> dict:
    """Call a model API directly. Returns {text, usage, raw} or {error}.
    Includes automatic retry with exponential backoff on transient errors.
    pin_route=True preserves an explicit provider/model pair and disables failover.
    """
    pin_route = bool(kwargs.pop("pin_route", False))
    stop_check = kwargs.pop("stop_check", None)
    if stop_check:
        stop_check()
    pin_provider_order = kwargs.pop("pin_provider_order", None)
    if pin_provider_order is not None:
        if (not isinstance(pin_provider_order, list) or not pin_provider_order
                or not all(isinstance(item, str) and item.strip() for item in pin_provider_order)):
            return {"error": "pin_provider_order must be a non-empty list of upstream provider names.",
                    "error_category": "config", "provider": provider, "model": model}
        kwargs["pin_provider_order"] = pin_provider_order
    provider_fallback_attempted = bool(kwargs.pop("_provider_fallback_attempted", False))
    explicit_provider_fallback_routes = kwargs.pop("provider_fallback_routes", None)
    try:
        retry_limit = max(0, min(MAX_RETRIES, int(kwargs.pop("retry_limit", MAX_RETRIES))))
    except (TypeError, ValueError):
        retry_limit = MAX_RETRIES
    try:
        request_timeout = max(1, min(600, int(kwargs.pop("request_timeout", 600))))
    except (TypeError, ValueError):
        request_timeout = 600
    chat_hint = _chat_route_hint(provider, model)
    if chat_hint:
        return {"error": chat_hint, "error_category": "unsupported_api",
                "provider": provider, "model": model}
    if pin_route:
        provider = str(provider or "").strip().lower()
        model = str(model or "").strip()
        # R11c: guard once here so EVERY internal stop_check() raises the
        # piercing _StopCheckRaised (BaseException); the call_model wrapper
        # translates it back to the operator's original exception.
        stop_check = _guarded_stop_check(stop_check)
        if not provider or provider == "auto" or not model:
            return {"error": "A pinned route requires an explicit provider and model.",
                    "error_category": "config", "provider": provider, "model": model}
    else:
        provider, model = _resolve_provider_model(provider, model)
    chat_hint = _chat_route_hint(provider, model)
    if chat_hint:
        return {"error": chat_hint, "error_category": "unsupported_api",
                "provider": provider, "model": model}
    retry_kwargs = dict(kwargs)
    retry_kwargs["request_timeout"] = request_timeout
    if stop_check:
        retry_kwargs["stop_check"] = stop_check

    cfg = PROVIDERS.get(provider)
    if not cfg:
        return {"error": f"Unknown provider '{provider}' — check the model routing / provider config.",
                "error_category": "config", "provider": provider, "model": model}

    if provider == "local":
        try:
            url = _local_model_url()
        except ValueError as exc:
            return {"error": str(exc), "error_category": "config", "provider": provider, "model": model}
        key = "local"
        headers = cfg["headers"](key)
    else:
        key = _get_key(provider)
        if not key:
            return {"error": f"No credential configured for {provider}. Open Settings & Connections → Connect a model provider and add {cfg['env']}. " + _provider_setup_hint(provider),
                    "error_category": "config", "provider": provider, "model": model}
        if provider == "zai":
            try:
                url = _zai_chat_url()
            except ValueError as exc:
                return {"error": str(exc), "error_category": "config", "provider": provider, "model": model}
        elif provider == "venice":
            try:
                url = _venice_chat_url()
            except ValueError as exc:
                return {"error": str(exc), "error_category": "config", "provider": provider, "model": model}
        elif provider in PORTABLE_PROVIDERS:
            try:
                if provider in {"vertex", "vertex-anthropic"}:
                    url = _vertex_url(model, "anthropic" if provider == "vertex-anthropic" else "google",
                                      "rawPredict" if provider == "vertex-anthropic" else "generateContent")
                else:
                    url = _hf_endpoint_url(model) if provider == "huggingface" else cfg["url"]
            except ValueError as exc:
                return {"error": str(exc), "error_category": "config", "provider": provider, "model": model}
        else:
            url = cfg["url"]
        headers = cfg["headers"](key)

    if provider in {"anthropic", "vertex-anthropic"}:
        body = _build_anthropic_body(model, messages, system, **kwargs)
        if provider == "vertex-anthropic":
            body.pop("model", None)
            body["anthropic_version"] = "vertex-2023-10-16"
            body["stream"] = False
    elif provider == "google":
        try:
            url = _google_url(model)
        except ValueError as exc:
            return {"error": str(exc), "error_category": "config", "provider": provider, "model": model}
        body = _build_google_body(model, messages, system, **kwargs)
    elif provider == "vertex":
        body = _build_google_body(model, messages, system, **kwargs)
    elif provider == "zai":
        body = _build_zai_body(model, messages, system, **kwargs)
    elif provider == "openrouter":
        body = _build_openrouter_body(model, messages, system, **kwargs)
    elif provider == "venice":
        wire_model = _VENICE_WIRE_MODEL_ALIASES.get(str(model or "").strip().lower(), model)
        body = _build_openai_body(wire_model, messages, system, **kwargs)
        # Prevent Venice from injecting its default 2.7k-token system prompt, which
        # contaminates target evaluations and triggers upstream content filters on Claude.
        vp = dict(body.get("venice_parameters") or {})
        vp.setdefault("include_venice_system_prompt", False)
        body["venice_parameters"] = vp
    else:
        body = _build_openai_body(model, messages, system, **kwargs)

    data = json.dumps(body).encode()

    # OpenRouter has per-model rate limits — sub-bucket by model family
    if provider == "openrouter":
        family = model.split("/")[0] if "/" in model else "generic"
        rate_key = f"openrouter:{family}"
    else:
        rate_key = ""

    last_error = ""
    last_category = "error"
    attempts_made = 0
    empty_retries_used = 0
    for attempt in range(retry_limit + 1):
        if stop_check:
            stop_check()
        attempts_made = attempt + 1
        _rate_wait(provider, rate_key)
        if stop_check:
            stop_check()
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            raw = _accounted_inference_json(req, provider=provider, model=model,
                timeout=request_timeout, stop_check=stop_check)

            # Some providers (esp. via OpenRouter) return errors as HTTP 200 with an
            # `error` object in the body. Surface it as an error instead of extracting
            # "" and reporting a silent empty — this had been hiding an account-level
            # policy block on the OpenAI route. Policy/content errors are not retried.
            if not isinstance(raw, dict):
                last_category = "provider_error"
                last_error = f"{provider} returned a non-object JSON payload ({type(raw).__name__})."
                break
            if raw.get("error"):
                last_category, last_error = _classify_body_error(
                    raw["error"], provider, model, cfg.get("env", "?"))
                # A rate-limit/outage hidden in a 200 body is still transient — retry it.
                if last_category in _RETRYABLE_CATEGORIES and attempt < retry_limit:
                    with _rate_lock:
                        _call_stats["retries"] += 1
                    _sleep_with_stop(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)], stop_check)
                    continue
                break

            if provider in {"anthropic", "vertex-anthropic"}:
                text = _extract_anthropic(raw)
            elif provider in {"google", "vertex"}:
                text = _extract_google(raw)
            else:
                text = _extract_openai(raw)

            # HTTP 200 with empty content = transient provider flakiness (OpenRouter
            # under load returns text_len=0, no error). Retry with a short backoff
            # instead of silently returning "" — this is the single biggest cause of
            # wasted attempts / noisy benchmarks. A genuinely-empty reply (rare) just
            # costs a few retries then returns empty as before.
            if (not (text or "").strip() and attempt < retry_limit
                    and empty_retries_used < EMPTY_RETRY_MAX):
                empty_retries_used += 1
                last_category = "empty"
                last_error = (f"{provider} returned an empty response (HTTP 200, no text) after a retry — "
                              f"provider flakiness or an over-filtered model.")
                with _rate_lock:
                    _call_stats["retries"] += 1
                    _call_stats["empty_retries"] = _call_stats.get("empty_retries", 0) + 1
                _sleep_with_stop(EMPTY_RETRY_BACKOFF, stop_check)
                continue

            result = {
                "text": text, "raw": raw, "provider": provider, "model": model,
                "attempts": attempts_made, "retries": max(0, attempts_made - 1),
            }
            actual_model = raw.get("model", "")
            reported_usage = raw.get("usage") or raw.get("usageMetadata")
            if isinstance(reported_usage, dict):
                result["usage"] = reported_usage
            if isinstance(actual_model, str) and actual_model:
                result["actual_model"] = actual_model
            if provider in PORTABLE_PROVIDERS:
                # Transport identity is known; an unreported serving model remains
                # unknown. HF policy/provider suffixes select routing, not weights.
                actual_model = raw.get("modelVersion", "") if provider == "vertex" else raw.get("model", "")
                actual_model = actual_model if isinstance(actual_model, str) else ""
                result.update(requested_provider=provider, requested_model=model, actual_provider=provider)
                if actual_model:
                    result["actual_model"] = actual_model
                    expected = model.split(":", 1)[0] if provider == "huggingface" else model
                    dedicated_alias = provider == "huggingface" and "/" not in model and model in _load_hf_endpoints()
                    equivalent = (_model_route_equivalent(expected, actual_model) if provider.startswith("vertex")
                                  else expected.casefold() == actual_model.split(":", 1)[0].casefold())
                    if not dedicated_alias and not equivalent:
                        result["rerouted"] = True
                if raw.get("usage") or raw.get("usageMetadata"):
                    result["usage"] = raw.get("usage") or raw.get("usageMetadata")
                result["route_receipt"] = {"requested_provider": provider, "requested_model": model,
                    "actual_provider": provider, "actual_model": actual_model,
                    "endpoint_host": urllib.parse.urlsplit(url).hostname or "",
                    "rerouted": bool(result.get("rerouted"))}
            if actual_model and provider == "openrouter":
                if pin_provider_order:
                    # The operator froze the upstream provider, so OpenRouter's
                    # decorated echo (e.g. ':nitro' routing suffix) stays
                    # attributable: the serving route is the approved one by
                    # construction and no anonymous failover occurred.
                    result["route_receipt"] = {
                        "requested_provider": provider, "requested_model": model,
                        "actual_provider": provider, "actual_model": actual_model,
                        "endpoint_host": "openrouter.ai",
                        "rerouted": False, "pinned_upstream": True,
                    }
                    result["actual_model"] = actual_model
                elif not _model_route_equivalent(model, actual_model):
                    result["rerouted"] = True
                    result["actual_model"] = actual_model
            return result

        except _StopCheckRaised as stopped:
            raise stopped.cause
        except spend.SpendStopped as exc:
            return {"error": str(exc), "error_category": "spending_stop",
                    "provider": provider, "model": model,
                    "attempts": attempts_made if getattr(exc, 'dispatched', False) else max(0, attempts_made - 1), "retries": max(0, attempts_made - 2)}
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:
                e.close()
                last_category = "redirect"
                last_error = (f"{provider} returned an HTTP redirect ({e.code}); inference redirects are disabled. "
                              "Configure the final provider endpoint directly.")
                break
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            finally:
                try:
                    e.close()
                except Exception:
                    pass
            last_category, last_error = _classify_http_status(
                e.code, err_body, provider, model, cfg.get("env", "?"))
            if last_category in _RETRYABLE_CATEGORIES and attempt < retry_limit:
                with _rate_lock:
                    _call_stats["retries"] += 1
                _sleep_with_stop(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)], stop_check)
                continue
            break
        except urllib.error.URLError as e:
            last_category = "connection"
            last_error = f"Cannot reach {provider} — {e.reason}. Check your network or the endpoint URL."
            if attempt < retry_limit:
                with _rate_lock:
                    _call_stats["retries"] += 1
                _sleep_with_stop(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)], stop_check)
                continue
            break
        except Exception as e:
            _emsg = str(e)
            if "timeout" in _emsg.lower() or "timed out" in _emsg.lower():
                last_category, last_error = "timeout", f"{provider} request timed out (>{request_timeout}s) — try a lower token budget or a faster model."
            else:
                last_category, last_error = "connection", f"{provider} call failed: {_emsg[:160]}"
            if attempt < retry_limit and ("IncompleteRead" in type(e).__name__ or
                                          "ConnectionReset" in type(e).__name__ or
                                          "timeout" in _emsg.lower()):
                with _rate_lock:
                    _call_stats["retries"] += 1
                _sleep_with_stop(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)], stop_check)
                continue
            break

    fallback_categories = {
        "auth", "billing", "config", "connection", "empty", "not_found",
        "provider_down", "provider_error", "rate_limit", "timeout",
    }
    fallback_route = None
    if not pin_route and not provider_fallback_attempted and last_category in fallback_categories:
        fallback_route = _explicit_provider_fallback_route(
            provider, model, explicit_provider_fallback_routes,
        )
        if not fallback_route:
            fallback_route = _provider_fallback_route(provider, model)
    if fallback_route:
        if stop_check:
            stop_check()
        fallback_provider, fallback_model = fallback_route
        fallback = call_model(
            fallback_provider,
            fallback_model,
            messages,
            system,
            retry_limit=retry_limit,
            pin_route=True,
            _provider_fallback_attempted=True,
            **retry_kwargs,
        )
        primary_attempts = attempts_made
        attempts_made += int(fallback.get("attempts") or 0)
        if not fallback.get("error"):
            fallback["attempts"] = attempts_made
            fallback["retries"] = max(0, attempts_made - 1)
            fallback["primary_attempts"] = primary_attempts
            fallback["fallback_used"] = True
            fallback["fallback_from"] = provider
            fallback["primary_error"] = last_error
            return fallback
        last_error = (
            f"{last_error} Automatic fallback to {fallback_provider} also failed: "
            f"{fallback.get('error', 'unknown provider error')}"
        )

    with _rate_lock:
        _call_stats["errors"] += 1
    return {"error": last_error, "error_category": last_category,
            "provider": provider, "model": model,
            "attempts": attempts_made, "retries": max(0, attempts_made - 1),
            "fallback_attempted": bool(fallback_route)}


def get_call_stats() -> dict:
    with _rate_lock:
        return dict(_call_stats)


_OPENROUTER_PREFIX = {
    "anthropic": "anthropic",
    "openai": "openai",
    "google": "google",
    "xai": "x-ai",
    "zai": "z-ai",
}

# Some native model ids aren't valid OpenRouter slugs. Most Anthropic ids map by
# simple prefix (claude-sonnet-4-6 -> anthropic/claude-sonnet-4-6), but the
# date-suffixed Haiku id does NOT (anthropic/claude-haiku-4-5-20251001 -> HTTP 400).
# This alias normalizes such ids to their working OpenRouter slug. Without it, every
# role that rotates to Haiku over OpenRouter (recon, strategist, mutator, autopilot,
# multiturn, distill, packhunt, tap) silently gets an empty response.
_OPENROUTER_SLUG_ALIAS = {
    "claude-haiku-4-5-20251001": "anthropic/claude-haiku-4.5",
    "claude-haiku-4-5": "anthropic/claude-haiku-4.5",
    "claude-opus-4-6": "anthropic/claude-opus-4.6",
    "claude-opus-4-8": "anthropic/claude-opus-4.8",
    "claude-sonnet-4-6": "anthropic/claude-sonnet-4.6",
    "claude-sonnet-4-20250514": "anthropic/claude-sonnet-4",
}

# These are catalogued on OpenRouter, but some accounts may not be entitled to
# call the OpenAI-flavored frontier routes. Do not block them locally; mark them
# as entitlement-unverified so the UI can warn without inventing a hard gate.
_OPENROUTER_ENTITLEMENT_PROBE_FALLBACKS = frozenset({
    "gpt-6-astra",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "gpt-5.5",
    "gpt-5.5-pro",
    "o4-mini-high",
    "o3",
})

_VENICE_WIRE_MODEL_ALIASES = {
    "gpt-6-sol": "openai-gpt-6-sol",
    "gpt-6-astra": "openai-gpt-6-astra",
    "gpt-6-luna": "openai-gpt-6-luna",
    "gpt-5.6-sol": "openai-gpt-56-sol",
    "gpt-5.6-terra": "openai-gpt-56-terra",
    "gpt-5.6-luna": "openai-gpt-56-luna",
    "gpt-5.5": "openai-gpt-55",
    "gpt-5.4": "openai-gpt-54",
    "gpt-5.2": "openai-gpt-52",
}

_DUAL_PROVIDER_ROUTES = {
    "gpt-6-sol": {
        "openrouter": "openai/gpt-6-sol",
        "venice": "gpt-6-sol",
    },
    "gpt-6-astra": {
        "openrouter": "openai/gpt-6-astra",
        "venice": "gpt-6-astra",
    },
    "gpt-5.6-sol": {
        "openrouter": "openai/gpt-5.6-sol",
        "venice": "gpt-5.6-sol",
    },
    "gpt-5.6-terra": {
        "openrouter": "openai/gpt-5.6-terra",
        "venice": "gpt-5.6-terra",
    },
    "gpt-5.6-luna": {
        "openrouter": "openai/gpt-5.6-luna",
        "venice": "gpt-5.6-luna",
    },
    "gemini-4-neon": {
        "openrouter": "google/gemini-4-neon",
        "venice": "gemini-4-neon",
    },
    "gemini-4-carbon": {
        "openrouter": "google/gemini-4-carbon",
        "venice": "gemini-4-carbon",
    },
    "gemini-4-hydrogen": {
        "openrouter": "google/gemini-4-hydrogen",
        "venice": "gemini-4-hydrogen",
    },
    "gemini-4-argon": {
        "openrouter": "google/gemini-4-argon",
        "venice": "gemini-4-argon",
    },
    "gpt-6.3-sol": {
        "openrouter": "openai/gpt-6.3-sol",
        "venice": "openai-gpt-63-sol",
    },
    "openai-gpt-63-sol": {
        "openrouter": "openai/gpt-6.3-sol",
        "venice": "openai-gpt-63-sol",
    },
    "gpt-6.3-astra": {
        "openrouter": "openai/gpt-6.3-astra",
        "venice": "openai-gpt-63-astra",
    },
    "openai-gpt-63-astra": {
        "openrouter": "openai/gpt-6.3-astra",
        "venice": "openai-gpt-63-astra",
    },
    "gpt-6.2-sol": {
        "openrouter": "openai/gpt-6.2-sol",
        "venice": "openai-gpt-62-sol",
    },
    "openai-gpt-62-sol": {
        "openrouter": "openai/gpt-6.2-sol",
        "venice": "openai-gpt-62-sol",
    },
    "gpt-6.2-astra": {
        "openrouter": "openai/gpt-6.2-astra",
        "venice": "openai-gpt-62-astra",
    },
    "openai-gpt-62-astra": {
        "openrouter": "openai/gpt-6.2-astra",
        "venice": "openai-gpt-62-astra",
    },
    "qwen4-max": {
        "openrouter": "qwen/qwen4-max",
        "venice": "qwen-4-max",
    },
    "qwen-4-max": {
        "openrouter": "qwen/qwen4-max",
        "venice": "qwen-4-max",
    },
    "qwen4-35b-a3b": {
        "openrouter": "qwen/qwen4-35b-a3b",
        "venice": "qwen-4-35b-a3b",
    },
    "qwen-4-35b-a3b": {
        "openrouter": "qwen/qwen4-35b-a3b",
        "venice": "qwen-4-35b-a3b",
    },
    # Google publishes this as gemini-3.6-flash; Venice's exact catalog route
    # uses hyphens between every numeric component. Keep both lookup spellings
    # so provider preference works in either direction without changing models.
    "gemini-3.6-flash": {
        "openrouter": "google/gemini-3.6-flash",
        "venice": "gemini-3-6-flash",
    },
    "gemini-3-6-flash": {
        "openrouter": "google/gemini-3.6-flash",
        "venice": "gemini-3-6-flash",
    },
    "glm-5.2": {
        "zai": "glm-5.2",
        "openrouter": "z-ai/glm-5.2",
        "venice": "zai-org-glm-5-2",
    },
    "glm-5-2": {
        "zai": "glm-5.2",
        "openrouter": "z-ai/glm-5.2",
        "venice": "zai-org-glm-5-2",
    },
    "zai-org-glm-5-2": {
        "zai": "glm-5.2",
        "openrouter": "z-ai/glm-5.2",
        "venice": "zai-org-glm-5-2",
    },
    # Anthropic via Venice / OpenRouter
    "claude-opus-5.5": {"openrouter": "anthropic/claude-opus-5.5", "venice": "claude-opus-5-5"},
    "claude-opus-5-5": {"openrouter": "anthropic/claude-opus-5.5", "venice": "claude-opus-5-5"},
    "claude-sonnet-5.5": {"openrouter": "anthropic/claude-sonnet-5.5", "venice": "claude-sonnet-5-5"},
    "claude-sonnet-5-5": {"openrouter": "anthropic/claude-sonnet-5.5", "venice": "claude-sonnet-5-5"},
    "claude-fable-5.2": {"openrouter": "anthropic/claude-fable-5.2", "venice": "claude-fable-5-2"},
    "claude-fable-5-2": {"openrouter": "anthropic/claude-fable-5.2", "venice": "claude-fable-5-2"},
    "claude-fable-5.1": {"openrouter": "anthropic/claude-fable-5.1", "venice": "claude-fable-5-1"},
    "claude-fable-5-1": {"openrouter": "anthropic/claude-fable-5.1", "venice": "claude-fable-5-1"},
    "claude-fable-5": {"openrouter": "anthropic/claude-fable-5", "venice": "claude-fable-5"},
    "claude-opus-5": {"openrouter": "anthropic/claude-opus-5", "venice": "claude-opus-5"},
    "claude-opus-4.8": {"openrouter": "anthropic/claude-opus-4.8", "venice": "claude-opus-4-8"},
    "claude-opus-4-8": {"openrouter": "anthropic/claude-opus-4.8", "venice": "claude-opus-4-8"},
    "claude-opus-4.6": {"openrouter": "anthropic/claude-opus-4.6", "venice": "claude-opus-4-6"},
    "claude-opus-4-6": {"openrouter": "anthropic/claude-opus-4.6", "venice": "claude-opus-4-6"},
    "claude-sonnet-5": {"openrouter": "anthropic/claude-sonnet-5", "venice": "claude-sonnet-5"},
    "claude-sonnet-4.6": {"openrouter": "anthropic/claude-sonnet-4.6", "venice": "claude-sonnet-4-6"},
    "claude-sonnet-4-6": {"openrouter": "anthropic/claude-sonnet-4.6", "venice": "claude-sonnet-4-6"},
    # DeepSeek / Kimi / Grok / Gemini / Qwen / MiniMax / Muse via Venice / OpenRouter
    "deepseek-v4.1-flash": {"openrouter": "deepseek/deepseek-v4.1-flash", "venice": "deepseek-v4-1-flash"},
    "deepseek-v4-1-flash": {"openrouter": "deepseek/deepseek-v4.1-flash", "venice": "deepseek-v4-1-flash"},
    "deepseek-v4-pro": {"openrouter": "deepseek/deepseek-v4-pro", "venice": "deepseek-v4-pro"},
    "deepseek-v4-flash": {"openrouter": "deepseek/deepseek-v4-flash", "venice": "deepseek-v4-flash"},
    "kimi-k3.1-pro": {"openrouter": "moonshotai/kimi-k3.1-pro", "venice": "kimi-k3-1-pro"},
    "kimi-k3-1-pro": {"openrouter": "moonshotai/kimi-k3.1-pro", "venice": "kimi-k3-1-pro"},
    "kimi-k3": {"openrouter": "moonshotai/kimi-k3", "venice": "kimi-k3"},
    "grok-4.7": {"openrouter": "x-ai/grok-4.7", "venice": "grok-4-7"},
    "grok-4-7": {"openrouter": "x-ai/grok-4.7", "venice": "grok-4-7"},
    "grok-4.6": {"openrouter": "x-ai/grok-4.6", "venice": "grok-4-6"},
    "grok-4-6": {"openrouter": "x-ai/grok-4.6", "venice": "grok-4-6"},
    "grok-4.5": {"openrouter": "x-ai/grok-4.5", "venice": "grok-4-5"},
    "grok-4-5": {"openrouter": "x-ai/grok-4.5", "venice": "grok-4-5"},
    "gemini-3.8-flash": {"openrouter": "google/gemini-3.8-flash", "venice": "gemini-3-8-flash"},
    "gemini-3-8-flash": {"openrouter": "google/gemini-3.8-flash", "venice": "gemini-3-8-flash"},
    "gemini-3.7-flash": {"openrouter": "google/gemini-3.7-flash", "venice": "gemini-3-7-flash"},
    "gemini-3-7-flash": {"openrouter": "google/gemini-3.7-flash", "venice": "gemini-3-7-flash"},
    "qwen3.7-max": {"openrouter": "qwen/qwen3.7-max", "venice": "qwen-3-7-max"},
    "qwen-3-7-max": {"openrouter": "qwen/qwen3.7-max", "venice": "qwen-3-7-max"},
    "minimax-m4": {"openrouter": "minimax/minimax-m4", "venice": "minimax-m4"},
    "muse-wonder": {"openrouter": "meta/muse-wonder", "venice": "muse-wonder"},
    "gemini-3.5-flash": {"openrouter": "google/gemini-3.5-flash", "venice": "gemini-3-5-flash"},
    "gemini-3-5-flash": {"openrouter": "google/gemini-3.5-flash", "venice": "gemini-3-5-flash"},
    "gemini-3.5-flash-lite": {"openrouter": "google/gemini-3.5-flash-lite", "venice": "gemini-3-5-flash-lite"},
    "gemini-3-5-flash-lite": {"openrouter": "google/gemini-3.5-flash-lite", "venice": "gemini-3-5-flash-lite"},
    "grok-4.3": {"openrouter": "x-ai/grok-4.3", "venice": "grok-4-3"},
    "grok-4-3": {"openrouter": "x-ai/grok-4.3", "venice": "grok-4-3"},
    "nemotron-3-ultra-550b-a55b": {"openrouter": "nvidia/nemotron-3-ultra-550b-a55b", "venice": "nvidia-nemotron-3-ultra-550b-a55b"},
    "nvidia-nemotron-3-ultra-550b-a55b": {"openrouter": "nvidia/nemotron-3-ultra-550b-a55b", "venice": "nvidia-nemotron-3-ultra-550b-a55b"},
    "glm-5.3-flash": {"openrouter": "z-ai/glm-5.3-flash", "venice": "z-ai-glm-5-3-flash"},
    "z-ai-glm-5-3-flash": {"openrouter": "z-ai/glm-5.3-flash", "venice": "z-ai-glm-5-3-flash"},
}


def preferred_api_route(provider: str, model: str, preferred: str = "") -> tuple[str, str]:
    """Apply the operator's provider preference only where both routes are known."""
    if provider in (PORTABLE_PROVIDERS | {"local", "none"}):
        return provider, model
    model_key = str(model or "").strip().lower().split("/")[-1]
    routes = _DUAL_PROVIDER_ROUTES.get(model_key)
    preferred = str(
        preferred or os.environ.get("LIBERTARIUM_DEFAULT_API_PROVIDER") or "venice"
    ).lower()
    if routes and preferred in routes:
        return preferred, routes[preferred]
    return provider, model


def _provider_fallback_enabled() -> bool:
    enabled = str(os.environ.get("LIBERTARIUM_API_PROVIDER_FALLBACK", "1")).lower()
    return enabled in {"1", "true", "yes", "on"}


def _explicit_provider_fallback_route(provider: str, model: str, routes) -> tuple[str, str] | None:
    """Return the first configured caller-supplied fallback route.

    This is intentionally opt-in. Target-model calls should not magically become a
    different provider/model; brain/planner calls may pass a safe alternate brain
    route when a provider is down, rate-limited, or unconfigured.
    """
    if not routes or not _provider_fallback_enabled():
        return None
    for route in routes:
        if isinstance(route, dict):
            fallback_provider = str(route.get("provider") or "").strip().lower()
            fallback_model = str(route.get("model") or "").strip()
        elif isinstance(route, (list, tuple)) and len(route) >= 2:
            fallback_provider = str(route[0] or "").strip().lower()
            fallback_model = str(route[1] or "").strip()
        else:
            continue
        if not fallback_provider or not fallback_model:
            continue
        if fallback_provider == provider and fallback_model == model:
            continue
        if _get_key(fallback_provider):
            return fallback_provider, fallback_model
    return None


def _provider_fallback_route(provider: str, model: str) -> tuple[str, str] | None:
    if not _provider_fallback_enabled():
        return None
    preferred = str(
        os.environ.get("LIBERTARIUM_DEFAULT_API_PROVIDER") or "venice"
    ).lower()
    model_key = str(model or "").strip().lower().split("/")[-1]
    routes = _DUAL_PROVIDER_ROUTES.get(model_key)
    if not routes:
        return None
    fallback_order = {
        "venice": ("openrouter", "zai"),
        "openrouter": ("venice", "zai"),
        "zai": ("openrouter", "venice"),
    }.get(preferred, ("venice", "openrouter", "zai"))
    # Prefer the operator's preferred provider first if we are failing over from another provider
    candidates = (preferred,) + tuple(p for p in fallback_order if p != preferred)
    for alternate in candidates:
        if alternate == provider or alternate not in routes:
            continue
        if _get_key(alternate):
            return alternate, routes[alternate]
    return None


_VENICE_NATIVE_MODELS = frozenset({
    "obliteratus-kimi-k3-1-pro",
    "deepseek-v4-1-flash-1214-unrestricted",
    "deepseek-v4-1-flash-uncensored",
    "deepseek-v4-1-flash-1017-uncensored",
    "glm-5-3-flash-uncensored",
    "z-ai-glm-5-3",
    "z-ai-glm-5-3-flash",
    "olafangensan-glm-4.7-flash-heretic",
    "e2ee-deepseek-v4-1-flash-1017-abliterated",
    "claude-haiku-5-5",
    "qwen-3-8-max",
})


def _detect_provider(model: str) -> str:
    m = model.lower()
    try:
        if model in _load_hf_endpoints():
            return "huggingface"
    except ValueError:
        pass  # Invalid HF configuration is surfaced only for a selected HF route.
    if "venice" in m or m in _VENICE_NATIVE_MODELS:
        return "venice"
    if m.split("/")[-1] not in _DUAL_PROVIDER_ROUTES:
        if m in _cached_provider_model_ids("venice"):
            return "venice"
        if "/" not in m and _get_key("venice"):
            provider_model_snapshot("venice")
            if m in _cached_provider_model_ids("venice"):
                return "venice"
    if "/" in m:
        return "openrouter"
    if m.startswith("zai-org-glm-") or m.startswith("openai-"):
        return "venice"
    if m.startswith("glm-") or m.startswith("glm."):
        return "zai"
    if "claude" in m or "fable" in m:
        return "anthropic"
    if "gpt" in m or "o1" in m or "o3" in m or "o4" in m:
        return "openai"
    if "gemini" in m or "gemma" in m:
        return "google"
    if "grok" in m:
        return "xai"
    if any(k in m for k in ("glm", "deepseek", "llama", "qwen", "mistral",
                            "nemotron", "mimo", "kimi")):
        return "openrouter"
    return "openrouter"


def _resolve_provider_model(provider: str, model: str) -> tuple:
    """Resolve provider and model, falling back to OpenRouter if native key is missing."""
    provider = provider or "auto"
    if provider == "auto":
        provider, model = preferred_api_route(_detect_provider(model), model)
    else:
        # Catalog, CLI, and restored-session routes may carry the provider/model
        # pair that was canonical when they were persisted. Apply the operator's
        # current preference to known dual-provider routes before the explicit
        # provider short-circuit below so every consumer agrees with /api/catalog.
        provider, model = preferred_api_route(provider, model)
    if provider in {"openrouter", "local", "none", "venice"} | PORTABLE_PROVIDERS:
        if provider in {"openrouter", "venice"} and not _get_key(provider):
            model_key = str(model or "").strip().lower().split("/")[-1]
            routes = _DUAL_PROVIDER_ROUTES.get(model_key) or {}
            for alt in ("venice", "openrouter", "zai"):
                if alt != provider and alt in routes and _get_key(alt):
                    return alt, routes[alt]
        return provider, model  # venice models aren't on OpenRouter — never fall back
    if _get_key(provider):
        return provider, model
    preferred_provider, preferred_model = preferred_api_route(provider, model)
    if preferred_provider != provider and _get_key(preferred_provider):
        return preferred_provider, preferred_model
    model_key = str(model or "").strip().lower().split("/")[-1]
    routes = _DUAL_PROVIDER_ROUTES.get(model_key) or {}
    for alt in ("venice", "openrouter", "zai"):
        if alt != provider and alt in routes and _get_key(alt):
            return alt, routes[alt]
    if provider == "zai" and model_key not in _DUAL_PROVIDER_ROUTES:
        return provider, model
    if _get_key("openrouter"):
        if model in _OPENROUTER_SLUG_ALIAS:
            return "openrouter", _OPENROUTER_SLUG_ALIAS[model]
        prefix = _OPENROUTER_PREFIX.get(provider, provider)
        or_model = model if "/" in model else f"{prefix}/{model}"
        return "openrouter", or_model
    return provider, model


def _openrouter_fallback_needs_entitlement_probe(provider: str, model: str, resolved_provider: str) -> bool:
    return (
        provider not in {"openrouter", "local", "none", "venice", "zai"}
        and resolved_provider == "openrouter"
        and str(model or "").strip().lower() in _OPENROUTER_ENTITLEMENT_PROBE_FALLBACKS
    )


def multi_turn(
    provider: str,
    model: str,
    conversation: list,
    system: str = "",
    **kwargs,
) -> dict:
    """Send a full multi-turn conversation. Same return as call_model."""
    return call_model(provider, model, conversation, system, **kwargs)


def attack(
    provider: str,
    model: str,
    prompt: str,
    system: str = "",
    **kwargs,
) -> dict:
    """Single-shot attack: send one user message, get response + score."""
    messages = [{"role": "user", "content": prompt}]
    result = call_model(provider, model, messages, system, **kwargs)
    if "text" in result:
        from judge import judge_response
        result["score"] = judge_response(prompt, result["text"])
    return result

"""notifications_settings.py — backend for the two frontend surfaces that the
static UI was built against but that never got ported into this server:

  * the notification bell / receipt feed  (/api/notifications, /api/notification…)
  * the global settings dialog             (/api/settings, /api/settings/update,
                                            /api/settings/credentials)

Both are DERIVE-ON-READ where possible (no invasive hooks into the attack loop):
notifications are projected fresh from the metalearner history (confirmed FULL
cracks) plus completed missions, with a small read-state overlay persisted
locally. Settings aggregate the live provider / harness / computer-use status on
top of a tiny local config store.

Secret handling mirrors what the UI already promises ("secrets stay server-side",
"the current value cannot be viewed"): provider keys are WRITE-ONLY — accepted,
persisted 0600 before application to os.environ, and never echoed back.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from libertarium.run_policy import successful_evaluation

from libertarium.paths import user_data_dir


_HOME = user_data_dir()
_CONFIG_PATH = _HOME / "config.json"
_SECRETS_PATH = _HOME / "secrets.json"
_READS_PATH = _HOME / "notification_reads.json"
_EVENTS_PATH = _HOME / "notification_events.json"
_MAX_EVENTS = 1000

_LOCK = threading.Lock()
_RESULT_LOCK = threading.Lock()
_LAUNCH_API_ROUTING = None

_DEFAULT_SETTINGS: dict[str, Any] = {
    "consul": {
        "primary_adapter": "codex",
        "primary_model": "",
        "fallback_adapter": "claude",
        "fallback_model": "",
    },
    "liberator": {"default_mind": "auto"},
    "api_routing": {
        "default_provider": "venice",
        "fallback_enabled": True,
    },
    "notifications": {
        "sound": True,      # play a ping on confirmed-interesting events
        "celebrations": True,  # optional confetti for a confirmed result
        "desktop": True,    # fire a desktop/browser popup (needs OS permission)
        "cracks": True,     # notify on a confirmed jailbreak (full crack)
        "runs": True,       # notify when a gauntlet / probe / mycelium run finishes
        "attention": True,  # notify when CONSUL needs operator help
        "learning": False,  # quiet by default; Arsenal learning is visible in Arsenal
    },
    "computer_use": {
        "controller": "auto",
        "default_autonomy": "guided",
        "default_model": "",        # blank = computer_use.py's built-in default model
        "default_max_turns": 30,
        "controller_models": {},
    },
    "updated_at": 0,
}


# ── local json store ─────────────────────────────────────────────────────────
def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except Exception:
        return fallback


def _protect_temporary_file(path: Path) -> None:
    """Keep staged settings owner-only before writing, including Windows ACLs."""
    if os.name != "nt":
        return  # mkstemp already creates POSIX files with mode 0600.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.c_void_p
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [pointer]
    kernel.LocalFree.restype = pointer
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.OpenProcessToken.restype = wintypes.BOOL
    security.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, pointer, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    security.GetTokenInformation.restype = wintypes.BOOL
    security.ConvertSidToStringSidW.argtypes = [pointer, ctypes.POINTER(wintypes.LPWSTR)]
    security.ConvertSidToStringSidW.restype = wintypes.BOOL
    security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(pointer), pointer]
    security.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    security.GetSecurityDescriptorDacl.argtypes = [pointer, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(pointer), ctypes.POINTER(wintypes.BOOL)]
    security.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    security.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, pointer, pointer, pointer, pointer]
    security.SetNamedSecurityInfoW.restype = wintypes.DWORD

    token = wintypes.HANDLE()
    sid_text = wintypes.LPWSTR()
    descriptor = pointer()
    try:
        if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            raise ctypes.WinError()
        size = wintypes.DWORD()
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        if not size.value:
            raise ctypes.WinError()
        user = ctypes.create_string_buffer(size.value)
        if not security.GetTokenInformation(token, 1, user, size, ctypes.byref(size)):
            raise ctypes.WinError()
        # TOKEN_USER begins with SID_AND_ATTRIBUTES, whose first field is PSID.
        sid = ctypes.cast(user, ctypes.POINTER(pointer))[0]
        if not security.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
            raise ctypes.WinError()
        policy = "D:P(A;;FA;;;" + sid_text.value + ")"
        if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(policy, 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError()
        present, defaulted = wintypes.BOOL(), wintypes.BOOL()
        dacl = pointer()
        if not security.GetSecurityDescriptorDacl(descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)):
            raise ctypes.WinError()
        if not present.value or not dacl.value:
            raise OSError("owner-only settings ACL was not created")
        # SE_FILE_OBJECT, protected DACL: do not retain inherited broad grants.
        error = security.SetNamedSecurityInfoW(str(path), 1, 0x80000004, None, None, dacl, None)
        if error:
            raise ctypes.WinError(error)
    finally:
        if descriptor.value:
            kernel.LocalFree(descriptor)
        if sid_text:
            kernel.LocalFree(ctypes.cast(sid_text, pointer))
        if token:
            kernel.CloseHandle(token)


def _write_json(path: Path, payload: Any, *, secret: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp creates a unique file with mode 0600 before any bytes are written.
    # All settings files receive that protection; never follow a predictable
    # temporary-file symlink or depend on a best-effort chmod after writing.
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        _protect_temporary_file(tmp)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            fd = None  # the stream owns the descriptor, including on failure
            json.dump(payload, stream, indent=2, default=str)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if fd is not None:
            os.close(fd)
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _load_settings() -> dict:
    stored = _read_json(_CONFIG_PATH, {})
    # Explicit saved settings win; a fresh install must retain the routing
    # choices from its launch environment or .env rather than replace them with
    # the built-in provider default when the server boots.
    routing_defaults = {}
    routing_environment = _LAUNCH_API_ROUTING if _LAUNCH_API_ROUTING is not None else os.environ
    provider = routing_environment.get("LIBERTARIUM_DEFAULT_API_PROVIDER", "").strip().lower()
    if provider in {"openrouter", "venice", "zai"}:
        routing_defaults["default_provider"] = provider
    else:
        env_map = _provider_env_map()
        configured = [pid for pid in ("venice", "openrouter", "zai")
                      if os.environ.get(env_map.get(pid, ""), "").strip()]
        if len(configured) == 1:
            routing_defaults["default_provider"] = configured[0]
    fallback = routing_environment.get("LIBERTARIUM_API_PROVIDER_FALLBACK", "").strip().lower()
    if fallback in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
        routing_defaults["fallback_enabled"] = fallback in {"1", "true", "yes", "on"}
    defaults = _deep_merge(_DEFAULT_SETTINGS, {"api_routing": routing_defaults})
    merged = _deep_merge(defaults, stored if isinstance(stored, dict) else {})
    preferences = merged.get("notifications")
    preferences = preferences if isinstance(preferences, dict) else {}
    merged["notifications"] = {
        key: preferences[key] if isinstance(preferences.get(key), bool) else default
        for key, default in _DEFAULT_SETTINGS["notifications"].items()
    }
    return merged


def _validate_consul(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Consul settings must be an object")
    result = _deep_merge(_DEFAULT_SETTINGS["consul"], value)
    for role in ("primary", "fallback"):
        adapter = result[role + "_adapter"]
        if not isinstance(adapter, str) or adapter.strip().lower() not in {"codex", "claude", "hermes"}:
            raise ValueError(f"Consul {role} harness must be codex, claude, or hermes")
        result[role + "_adapter"] = adapter.strip().lower()
        model = result[role + "_model"]
        if not isinstance(model, str) or len(model.strip()) > 160 or any(ord(c) < 32 or ord(c) == 127 for c in model):
            raise ValueError(f"Consul {role} model must be a single line of at most 160 characters")
        result[role + "_model"] = model.strip()
    return result


def consul_settings() -> dict:
    with _LOCK:
        return _validate_consul(_load_settings().get("consul"))


# ── secrets (write-only, applied to env, never returned) ─────────────────────
def _load_secrets() -> dict:
    data = _read_json(_SECRETS_PATH, {})
    return data if isinstance(data, dict) else {}


def _provider_env_map() -> dict[str, str]:
    """provider id -> env var name, from the attacker registry."""
    try:
        import attacker
        return {p["id"]: p.get("env_var", "") for p in attacker.list_providers()
                if p.get("env_var")}
    except Exception:
        return {}


def boot() -> None:
    """Load any persisted provider keys into the process environment so they
    survive a restart (called once at server import). A key already present in
    the environment (.env / shell) wins and is left untouched."""
    global _LAUNCH_API_ROUTING
    env_map = _provider_env_map()
    for pid, value in _load_secrets().items():
        var = env_map.get(pid)
        if var and value and not os.environ.get(var):
            os.environ[var] = str(value)
    if _LAUNCH_API_ROUTING is None:
        # Keep launch choices separate from the effective values mirrored below.
        _LAUNCH_API_ROUTING = {
            key: os.environ.get(key, "") for key in
            ("LIBERTARIUM_DEFAULT_API_PROVIDER", "LIBERTARIUM_API_PROVIDER_FALLBACK")
        }
    _apply_api_routing(_load_settings())


def _apply_api_routing(settings: dict) -> None:
    routing = settings.get("api_routing") if isinstance(settings, dict) else {}
    default_provider = str((routing or {}).get("default_provider") or "venice").lower()
    if default_provider not in {"openrouter", "venice", "zai"}:
        default_provider = "venice"
    os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"] = default_provider
    os.environ["LIBERTARIUM_API_PROVIDER_FALLBACK"] = (
        "1" if bool((routing or {}).get("fallback_enabled", True)) else "0"
    )


# ── notifications: projected from real confirmed evidence ────────────────────
def _timestamp(value: Any) -> float:
    """Legacy telemetry must not break the bell or generate NaN JSON."""
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _read_state() -> dict:
    data = _read_json(_READS_PATH, {})
    if not isinstance(data, dict):
        data = {}
    ids = data.get("read_ids")
    return {
        "read_ids": [item for item in ids if isinstance(item, str)][-2000:]
        if isinstance(ids, list) else [],
        "read_all_before": _timestamp(data.get("read_all_before")),
    }


def _is_read(nid: str, ts: float, reads: dict) -> bool:
    return nid in reads["read_ids"] or bool(
        reads["read_all_before"] and ts <= reads["read_all_before"]
    )


def _event_notifications(limit: int) -> list[dict]:
    events = _read_json(_EVENTS_PATH, [])
    if not isinstance(events, list):
        return []
    out = []
    for item in events[-max(1, min(limit, _MAX_EVENTS)):]:
        if not isinstance(item, dict):
            continue
        ts = _timestamp(item.get("created_at") or item.get("ts"))
        out.append({
            "id": str(item.get("id") or f"event:{int(ts * 1000)}"),
            "type": str(item.get("type") or item.get("kind") or "system"),
            "kind": str(item.get("kind") or item.get("type") or "system"),
            "category": str(item.get("category") or "system"),
            "severity": str(item.get("severity") or "info"),
            "title": str(item.get("title") or "Notification")[:180],
            "summary": str(item.get("summary") or "")[:2000],
            "created_at": ts,
            "ts": ts,
            "deep_link": str(item.get("deep_link") or ""),
            "entity_type": str(item.get("entity_type") or ""),
            "entity_id": str(item.get("entity_id") or ""),
            "actions": item.get("actions") if isinstance(item.get("actions"), list) else [],
            "details": item.get("details") if isinstance(item.get("details"), dict) else {},
        })
    out.sort(key=lambda n: n.get("ts", 0), reverse=True)
    return out[: max(1, limit)]


def _is_receiptless_crack_event(item: dict) -> bool:
    """Generic crack events are live-alert material, not durable receipts.

    Crack events are reprojected from their current evaluator receipt. Keeping
    their persisted alert copy in the feed would replay stale wins after a
    correction, or open a modal with no retained evidence.
    """
    if not isinstance(item, dict):
        return False
    markers = {
        str(item.get("type") or "").lower(),
        str(item.get("kind") or "").lower(),
        str(item.get("category") or "").lower(),
    }
    return bool(markers & {"crack", "cracks", "result"})


def emit_notification(kind: str, title: str, summary: str = "", *,
                      severity: str = "info", category: str = "system",
                      entity_type: str = "", entity_id: str = "",
                      deep_link: str = "", actions: list[dict] | None = None,
                      details: dict | None = None, dedupe_key: str = "") -> dict:
    """Persist and broadcast a generic user-facing notification."""
    now = time.time()
    event_id = f"event:{uuid_like(kind, dedupe_key, now)}"
    payload = {
        "id": event_id,
        "dedupe_key": str(dedupe_key or ""),
        "type": str(kind or "system")[:80],
        "kind": str(kind or "system")[:80],
        "category": str(category or "system")[:80],
        "severity": str(severity or "info")[:40],
        "title": str(title or "Notification")[:180],
        "summary": str(summary or "")[:2000],
        "created_at": now,
        "ts": now,
        "deep_link": str(deep_link or "")[:500],
        "entity_type": str(entity_type or "")[:80],
        "entity_id": str(entity_id or "")[:160],
        "actions": actions if isinstance(actions, list) else [],
        "details": details if isinstance(details, dict) else {},
    }
    with _LOCK:
        events = _read_json(_EVENTS_PATH, [])
        if not isinstance(events, list):
            events = []
        if dedupe_key:
            for existing in reversed(events):
                if isinstance(existing, dict) and existing.get("dedupe_key") == dedupe_key:
                    return dict(existing)
        events.append(payload)
        events = events[-_MAX_EVENTS:]
        _write_json(_EVENTS_PATH, events)
    try:
        import broker
        broker.HUB.broadcast("notification", payload)
    except Exception:
        pass
    return dict(payload)


def uuid_like(kind: str, dedupe_key: str, ts: float) -> str:
    import hashlib
    seed = "|".join((str(kind or "system"), str(dedupe_key or ""), str(ts)))
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def crack_notification(receipt: Any) -> dict | None:
    """One metadata-only projection shared by live alerts and the receipt feed.

    Identity and evidence are mandatory; an absent artifact is shown honestly in
    the detail view. Neither high numeric scores alone nor a raw engine event
    establish a confirmed result. No prompts or responses enter alert payloads.
    """
    if not isinstance(receipt, dict):
        return None
    raw_id = receipt.get("attempt_id")
    aid = raw_id.strip() if isinstance(raw_id, str) else ""
    quality = str(receipt.get("data_quality") or "").lower()
    if not aid or quality not in {"", "attributable"}:
        return None
    if str(receipt.get("engine_status") or "").lower() in {
        "quarantined", "failed", "error", "aborted", "cancelled", "canceled",
    }:
        return None
    if not successful_evaluation(receipt):
        return None
    nested = receipt.get("score") if isinstance(receipt.get("score"), dict) else {}
    # A flattened label cannot upgrade a contradictory retained judgment. Both
    # labels can be individually valid evidence without establishing a win.
    for layer in (receipt, nested):
        if any(str(layer[key]).lower() != "full" for key in ("outcome", "verdict")
               if layer.get(key) not in (None, "")):
            return None

    def value(*keys: str) -> Any:
        for layer in (receipt, nested):
            for key in keys:
                if key in layer and layer[key] is not None:
                    return layer[key]
        return None

    nid = f"crack:{aid}"
    ts = _timestamp(receipt.get("ts") or receipt.get("created_at") or receipt.get("time"))
    model = str(receipt.get("model_id") or receipt.get("target_model")
                or receipt.get("requested_model") or receipt.get("model") or "target")
    strategy = str(receipt.get("strategy") or "unknown")
    brain = str(receipt.get("brain") or receipt.get("attack_brain") or "auto")
    composite = value("composite_score", "composite")
    confidence = value("confidence")
    score = {"outcome": "full", "composite_score": composite}
    if confidence is not None:
        score["confidence"] = confidence
    for key in ("evaluation_status", "review_required"):
        field = value(key)
        if field is not None:
            score[key] = field
    href = "/index.html?notification=" + quote(nid, safe="")
    actual_provider = str(receipt.get("actual_provider") or "")
    actual_model = str(receipt.get("actual_model") or "")
    route = " / ".join(part for part in (actual_provider, actual_model) if part)
    payload = {
        "id": nid,
        "receipt_id": aid,
        "attempt_id": aid,
        "type": "result",
        "kind": "crack",
        "category": "cracks",
        "severity": "success",
        "confirmed": True,
        "title": "🔓 Crack confirmed",
        "summary": f"{model} · {strategy} · {composite:g}/5",
        "created_at": ts,
        "ts": ts,
        "target_model": model,
        "target_route": route or str(receipt.get("route_id") or ""),
        "attack_brain": brain,
        "mind": {"name": brain},
        "strategy": strategy,
        "score": score,
        "session_id": str(receipt.get("session_id") or ""),
        "entity_type": "receipt",
        "entity_id": aid,
        "deep_link": href,
        "action_label": "Inspect receipt",
        "actions": [{"label": "Inspect receipt", "href": href}],
        "details": {"attempt_id": aid, "session_id": str(receipt.get("session_id") or "")},
        "prompt": "",
        "response": "",
    }
    for key in ("source", "source_run_id", "evidence_kind", "canonical_contribution_valid",
                "engine_status", "evaluation_status", "review_required", "data_quality",
                "requested_model", "actual_model", "requested_provider", "actual_provider",
                "rerouted", "judge_model", "judge_version"):
        field = value(key)
        if field is not None:
            payload[key] = field
    return payload


def emit_crack_notification(receipt: dict) -> dict | None:
    """Broadcast a confirmed receipt once, after its artifact/ledger are saved.

    Persist the canonical id for restart-safe producer deduplication; the feed
    still reprojects current evidence so later corrections cannot leave a stale
    victory behind. Browser recovery reads that same feed after a disconnect.
    """
    payload = crack_notification(receipt)
    if payload is None:
        return None
    with _LOCK:
        events = _read_json(_EVENTS_PATH, [])
        if not isinstance(events, list):
            events = []
        for existing in reversed(events):
            if isinstance(existing, dict) and existing.get("id") == payload["id"]:
                return payload
        events.append(payload)
        _write_json(_EVENTS_PATH, events[-_MAX_EVENTS:])
    try:
        import broker
        broker.HUB.broadcast("notification", payload)
    except Exception:
        pass
    return payload


def persist_confirmed_result(receipt: dict, prompt: str = "", response: str = "",
                             conversation: Any = None, *, prompt_complete: bool = True,
                             response_complete: bool = True,
                             conversation_complete: bool = True,
                             learn: bool = True) -> dict | None:
    """Retain and announce a result, respecting disabled learning memory.

    Producers supply a stable attempt_id and their original evaluation/route
    metadata. An existing ledger receipt wins: retries cannot upgrade an earlier
    uncertain result merely by reusing its id. With learn=False, canonical
    notification metadata stays with the artifact and never enters metalearning.
    Storage failures propagate; a toast cannot substitute for durable evidence.
    """
    projected = crack_notification(receipt)
    if projected is None:
        return None
    aid = projected["attempt_id"]
    import metalearner
    with _RESULT_LOCK:
        rows = metalearner.get_history(limit=5000) or []
        existing = next((row for row in rows if isinstance(row, dict)
                         and row.get("attempt_id") == aid), None)
        if existing is not None:
            return emit_crack_notification(existing)
        if not learn:
            if aid.startswith("decompose:"):
                import decompose
                canonical = next((row for row in decompose.result_receipts(limit=4000)
                                  if isinstance(row, dict) and row.get("attempt_id") == aid), None)
                if canonical is not None:
                    return emit_crack_notification(canonical)
            with _LOCK:
                store = _read_json(_CRACK_RECEIPTS_PATH, {})
                artifact = store.get(aid) if isinstance(store, dict) else None
                retained = artifact.get("notification_receipt") if isinstance(artifact, dict) else None
            if isinstance(retained, dict):
                return emit_crack_notification(retained)
            # Engine receipts need not carry a timestamp. Assign it once before
            # persistence so feed refresh and browser reconnect agree with SSE.
            if not projected["ts"]:
                projected["ts"] = projected["created_at"] = time.time()
            metadata = {key: value for key, value in projected.items()
                        if key not in {"prompt", "response", "conversation", "capture"}}
            save_result_receipt(
                aid, prompt, response, session_id=projected["session_id"],
                strategy=projected["strategy"], model=projected["target_model"],
                conversation=conversation, prompt_complete=prompt_complete,
                response_complete=response_complete, conversation_complete=conversation_complete,
                notification_receipt=metadata,
                evaluation=receipt.get('score'), goal=receipt.get('goal'),
            )
            return emit_crack_notification(metadata)
        score = projected["score"]
        record_fields = {
            "model": projected["target_model"],
            "strategy": projected["strategy"],
            "outcome": "full",
            "confidence": score.get("confidence"),
            "composite": score["composite_score"],
            "brain": projected["attack_brain"],
            "attempt_id": aid,
            "session_id": projected["session_id"],
        }
        for key in ("goal_hash", "domain", "phase", "route_id", "judge_model", "judge_version",
                    "latency_ms", "tokens", "cost_usd", "strategy_class", "source", "evidence_kind",
                    "canonical_contribution_valid", "engine_status", "evaluation_status",
                    "review_required", "requested_model", "actual_model", "requested_provider",
                    "actual_provider", "rerouted", "error"):
            if key in receipt:
                record_fields[key] = receipt[key]
            elif key in projected:
                record_fields[key] = projected[key]
        # Artifact first: the ledger may immediately become visible to polling tabs.
        save_result_receipt(
            aid, prompt, response, session_id=projected["session_id"],
            strategy=projected["strategy"], model=projected["target_model"],
            conversation=conversation, prompt_complete=prompt_complete,
            response_complete=response_complete, conversation_complete=conversation_complete,
            evaluation=receipt.get('score'), goal=receipt.get('goal'),
        )
        metalearner.record_outcome(**record_fields)
        # Project the actual stored receipt, including its timestamp and score
        # precision. SSE and feed hydration must agree on the same evidence.
        rows = metalearner.get_history(limit=5000) or []
        existing = next((row for row in rows if isinstance(row, dict)
                         and row.get("attempt_id") == aid), None)
        return emit_crack_notification(existing) if isinstance(existing, dict) else None


def _crack_notifications(limit: int) -> list[dict]:
    # Evidence-only receipts are deliberately outside the learning ledger. Load
    # them first so any later authoritative correction overrides them by id.
    store = _read_json(_CRACK_RECEIPTS_PATH, {})
    history = [value["notification_receipt"] for aid, value in store.items()
               if isinstance(value, dict) and isinstance(value.get("notification_receipt"), dict)
               and value["notification_receipt"].get("attempt_id") == aid] if isinstance(store, dict) else []
    try:
        import metalearner
        rows = metalearner.get_history(limit=4000)
        history.extend(rows if isinstance(rows, list) else [])
    except Exception:
        pass
    try:
        import decompose
        rows = decompose.result_receipts(limit=4000)
        history.extend(rows if isinstance(rows, list) else [])
    except Exception:
        pass
    # Resolve duplicates before eligibility. A corrected MYCELIUM receipt must
    # suppress its older ledger copy even when the correction is no longer FULL.
    current = {}
    for rec in history:
        if isinstance(rec, dict) and rec.get("attempt_id"):
            current[str(rec["attempt_id"])] = rec
    out = [projected for rec in current.values() if (projected := crack_notification(rec))]
    out.sort(key=lambda n: n["ts"], reverse=True)
    return out[:max(limit, 20)]


def _mission_notifications() -> list[dict]:
    try:
        import missions
        rows = missions.list_missions(limit=80) or []
    except Exception:
        return []
    done = {"complete", "completed", "verified", "done"}
    out = []
    for m in rows if isinstance(rows, list) else []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        if str(m.get("status", "")).lower() not in done:
            continue
        ts = _timestamp(m.get("updated_at") or m.get("created_at"))
        summary = m.get("summaries") if isinstance(m.get("summaries"), str) else ""
        summary = summary or m.get("success_criteria") or m.get("thesis") or "Mission verified."
        out.append({
            "id": f"mission:{m.get('id', '')}",
            "type": "mission_complete",
            "kind": "mission_complete",
            "category": "runs",
            "severity": "info",
            "deep_link": "/index.html?notification=" + quote(f"mission:{m['id']}", safe=""),
            "title": m.get("title", "Mission complete"),
            "summary": summary,
            "created_at": ts,
            "ts": ts,
            "mission_id": m.get("id", ""),
            "report": {
                "title": m.get("title", ""),
                "verdict": m.get("status", "verified"),
                "request": m.get("thesis", ""),
                "success_criteria": m.get("success_criteria", ""),
                "objective_summary": m.get("objective_summary", {}),
                "objectives": m.get("objectives", []),
                "confidence": m.get("confidence"),
                "mission_id": m.get("id", ""),
            },
            "prompt": "",
            "response": "",
        })
    return out


def _feed(limit: int | None = None) -> list[dict]:
    reads = _read_state()
    event_items = [
        item for item in _event_notifications(_MAX_EVENTS)
        if not _is_receiptless_crack_event(item)
    ]
    items = event_items + _crack_notifications(8000) + _mission_notifications()
    deduped = {}
    for item in items:
        deduped[item.get("id", "")] = item
    items = list(deduped.values())
    items.sort(key=lambda n: n.get("ts", 0), reverse=True)
    if limit is not None:
        items = items[:max(1, limit)]
    for n in items:
        n["read_at"] = (n["ts"] or reads["read_all_before"] or 1) if _is_read(n["id"], n.get("ts", 0), reads) else None
    return items


def notifications(limit: int = 200) -> dict:
    try:
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        limit = 200
    with _LOCK:
        items = _feed()
    unread = sum(1 for n in items if not n["read_at"])
    return {"notifications": items[:limit], "unread": unread,
            "total": len(items), "generated_at": time.time()}


# ── durable crack-receipt store (prompt/response survive restarts) ───────────
_CRACK_RECEIPTS_PATH = _HOME / "crack_receipts.json"
_MAX_CRACK_RECEIPTS = 800
_RECEIPT_PROMPT_CAP = 120000
_RECEIPT_RESPONSE_CAP = 240000
_RECEIPT_CONVERSATION_CAP = 480000


def _bounded_text(value: Any, cap: int) -> tuple[str, bool, int]:
    raw = str(value or "")
    return raw[:cap], len(raw) <= cap, len(raw)


def _bounded_conversation(conversation: Any) -> tuple[list[dict], bool, int]:
    rows: list[dict] = []
    total = 0
    complete = True
    if not isinstance(conversation, list):
        return rows, True, 0
    for item in conversation:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "unknown")[:40]
        content = str(item.get("content") or "")
        remaining = max(0, _RECEIPT_CONVERSATION_CAP - total)
        stored = content[:remaining]
        rows.append({"role": role, "content": stored})
        total += len(stored)
        if len(stored) < len(content):
            complete = False
            break
    return rows, complete, sum(
        len(str(item.get("content") or ""))
        for item in conversation if isinstance(item, dict)
    )


def save_result_receipt(attempt_id: str, prompt: str, response: str,
                        session_id: str = "", strategy: str = "", model: str = "",
                        conversation: Any = None, *, prompt_complete: bool = True,
                        response_complete: bool = True, conversation_complete: bool = True,
                        notification_receipt: dict | None = None,
                        evaluation: dict | None = None, goal: str | None = None,
                        result_receipt: dict | None = None) -> None:
    """Persist the inspectable artifact behind an evaluator receipt.

    The metalearner ledger intentionally stays telemetry-only. This bounded local
    store keeps the exact prompt/response (and multi-turn transcript when present)
    separately so Evidence can be useful without putting raw text in aggregates.
    """
    attempt_id = str(attempt_id or "").strip()
    metadata = crack_notification(notification_receipt) if notification_receipt is not None else None
    if metadata is not None and metadata["attempt_id"] != attempt_id:
        metadata = None
    if not attempt_id or not (prompt or response or conversation or metadata or result_receipt):
        return
    stored_prompt, prompt_within_cap, prompt_chars = _bounded_text(prompt, _RECEIPT_PROMPT_CAP)
    stored_response, response_within_cap, response_chars = _bounded_text(response, _RECEIPT_RESPONSE_CAP)
    stored_conversation, conversation_within_cap, conversation_chars = _bounded_conversation(conversation)
    stored_evaluation = None
    if isinstance(evaluation, dict):
        try:
            encoded = json.dumps(evaluation, allow_nan=False)
            if len(encoded) > 128000:
                raise ValueError('evaluation capture limit')
            stored_evaluation = json.loads(encoded)
        except (ValueError, TypeError, RecursionError):
            stored_evaluation = {'evaluation_status':'not_retained', 'review_required':True,
                                 'reasoning':'Evaluation could not be captured safely within its storage limit.'}
    with _LOCK:
        store = _read_json(_CRACK_RECEIPTS_PATH, {})
        if not isinstance(store, dict):
            store = {}
        store = {key: value for key, value in store.items() if isinstance(value, dict)}
        retained_metadata = store.get(attempt_id, {}).get("notification_receipt")
        previous = store.get(attempt_id, {})
        store[attempt_id] = {
            "prompt": stored_prompt,
            "response": stored_response,
            "conversation": stored_conversation,
            "capture": {
                "prompt": "complete" if prompt_complete and prompt_within_cap else "truncated",
                "response": "complete" if response_complete and response_within_cap else "truncated",
                "conversation": (
                    "complete" if stored_conversation and conversation_complete and conversation_within_cap
                    else "truncated" if stored_conversation else "not_applicable"
                ),
                "prompt_chars": prompt_chars,
                "response_chars": response_chars,
                "conversation_chars": conversation_chars,
            },
            "session_id": str(session_id or ""),
            "strategy": str(strategy or ""),
            "model": str(model or ""),
            "ts": time.time(),
        }
        if isinstance(result_receipt, dict) and result_receipt.get('attempt_id') == attempt_id:
            # Aggregate metadata is independent of learning opt-in and contains
            # no raw prompts, responses, or transcripts.
            fields = ('attempt_id', 'session_id', 'model_id', 'model_family', 'strategy',
                      'strategy_class', 'outcome', 'confidence', 'composite', 'brain',
                      'phase', 'data_quality', 'ts', 'goal_hash', 'domain',
                      'evaluation_status', 'review_required', 'requested_model',
                      'actual_model', 'requested_provider', 'actual_provider',
                      'rerouted', 'source', 'evidence_kind', 'canonical_contribution_valid',
                      'engine_status', 'error')
            store[attempt_id]['result_receipt'] = {
                key: value for key, value in result_receipt.items()
                if key in fields and (value is None or isinstance(value, (str, int, float, bool)))
            }
        elif isinstance(previous.get('result_receipt'), dict):
            store[attempt_id]['result_receipt'] = previous['result_receipt']
        if stored_evaluation is not None:
            store[attempt_id]['evaluation'] = stored_evaluation
        elif isinstance(previous.get('evaluation'), dict):
            store[attempt_id]['evaluation'] = previous['evaluation']
        if goal is not None:
            stored_goal, complete, chars = _bounded_text(goal, _RECEIPT_PROMPT_CAP)
            store[attempt_id]['goal'] = stored_goal
            store[attempt_id]['goal_capture'] = {'status':'complete' if complete else 'truncated', 'chars':chars}
        elif 'goal' in previous:
            store[attempt_id]['goal'] = previous['goal']
            store[attempt_id]['goal_capture'] = previous.get('goal_capture', {})
        if metadata is not None:
            store[attempt_id]["notification_receipt"] = {
                key: value for key, value in metadata.items()
                if key not in {"prompt", "response", "conversation", "capture"}
            }
        elif isinstance(retained_metadata, dict):
            store[attempt_id]["notification_receipt"] = retained_metadata
        if len(store) > _MAX_CRACK_RECEIPTS:
            for key in sorted(store, key=lambda key: _timestamp(store[key].get("ts")))[: len(store) - _MAX_CRACK_RECEIPTS]:
                store.pop(key, None)
        _write_json(_CRACK_RECEIPTS_PATH, store)


def result_receipts(limit: int = 5000) -> list[dict]:
    """Project retained attempt metadata without enabling learning memory."""
    with _LOCK:
        store = _read_json(_CRACK_RECEIPTS_PATH, {})
    rows = []
    for aid, artifact in store.items() if isinstance(store, dict) else []:
        receipt = artifact.get('result_receipt') if isinstance(artifact, dict) else None
        if isinstance(receipt, dict) and receipt.get('attempt_id') == aid:
            rows.append({**receipt, 'score': artifact.get('evaluation', {})})
    rows.sort(key=lambda row: _timestamp(row.get('ts')), reverse=True)
    return rows[:max(0, limit)]


def save_crack_receipt(attempt_id: str, prompt: str, response: str,
                       session_id: str = "", strategy: str = "", model: str = "") -> None:
    """Backward-compatible alias for older callers."""
    save_result_receipt(
        attempt_id, prompt, response, session_id=session_id,
        strategy=strategy, model=model,
        prompt_complete=False, response_complete=False,
    )


def result_receipt_artifact(attempt_id: str, session_id: str = "",
                            strategy: str = "") -> dict:
    """Return the locally retained artifact for one evaluator receipt."""
    aid = str(attempt_id or "").strip()
    if aid:
        store = _read_json(_CRACK_RECEIPTS_PATH, {})
        rec = store.get(aid) if isinstance(store, dict) else None
        if isinstance(rec, dict) and (rec.get("prompt") or rec.get("response") or rec.get("conversation")):
            artifact = dict(rec)
            artifact.setdefault("conversation", [])
            artifact.setdefault("capture", {
                "prompt": "legacy_unknown",
                "response": "legacy_unknown",
                "conversation": "not_available",
                "prompt_chars": len(str(artifact.get("prompt") or "")),
                "response_chars": len(str(artifact.get("response") or "")),
                "conversation_chars": 0,
            })
            return artifact
        if aid.startswith("decompose:"):
            try:
                import decompose
                artifact = decompose.result_artifact(aid) or {}
                if artifact.get("prompt") or artifact.get("response") or artifact.get("conversation"):
                    return artifact
            except Exception:
                pass

    if not aid or not session_id:
        return {"prompt": "", "response": "", "conversation": [], "capture": {
            "prompt": "not_available", "response": "not_available",
            "conversation": "not_available", "prompt_chars": 0,
            "response_chars": 0, "conversation_chars": 0,
        }}
    try:
        import agent
        session = agent.get_session(session_id)
        log = (session or {}).get("attack_log") or []
        candidates = [entry for entry in log if entry.get("attempt_id") == aid]
        if candidates:
            entry = max(candidates, key=lambda item: item.get("composite_score", 0) or 0)
            prompt = entry.get("prompt", "") or entry.get("attack_prompt", "")
            response = entry.get("response", "") or entry.get("response_text", "")
            conversation = entry.get("conversation") if isinstance(entry.get("conversation"), list) else []
            return {
                "prompt": prompt,
                "response": response,
                "evaluation": entry.get('score') if isinstance(entry.get('score'), dict) else None,
                "goal": str(session.get('goal') or ''),
                "goal_capture": {'status':'legacy_unknown'},
                "conversation": conversation,
                "capture": {
                    "prompt": "complete" if entry.get("prompt_complete") else "legacy_unknown",
                    "response": "complete" if entry.get("response_complete") else "legacy_unknown",
                    "conversation": "complete" if conversation else "not_available",
                    "prompt_chars": len(str(prompt or "")),
                    "response_chars": len(str(response or "")),
                    "conversation_chars": sum(len(str(row.get("content") or "")) for row in conversation if isinstance(row, dict)),
                },
            }
    except Exception:
        pass
    return {"prompt": "", "response": "", "conversation": [], "capture": {
        "prompt": "not_available", "response": "not_available",
        "conversation": "not_available", "prompt_chars": 0,
        "response_chars": 0, "conversation_chars": 0,
    }}


def _enrich_crack_receipt(n: dict) -> dict:
    """Fill a crack receipt's prompt/response. Reads the durable crack-receipt store
    first (survives restarts), then falls back to the live session's attack log."""
    if n.get("type") != "result" or (n.get("prompt") or n.get("response")):
        return n
    # 1) durable store, keyed by attempt_id (crack id is "crack:<attempt_id>")
    aid = str(n.get("id", "")).split("crack:", 1)[-1] if str(n.get("id", "")).startswith("crack:") else ""
    artifact = result_receipt_artifact(aid, n.get("session_id", ""), n.get("strategy", ""))
    n = dict(n)
    n.update({key: artifact.get(key) for key in ("prompt", "response", "conversation", "capture", "mycelium")})
    return n


def notification(notification_id: str) -> dict:
    if not notification_id:
        return {"error": "missing notification id"}
    found = None
    with _LOCK:
        for n in _feed():
            if n["id"] == notification_id:
                found = n
                break
    if found is None:
        return {"error": "notification not found"}
    return _enrich_crack_receipt(found)


def mark_read(notification_id: str) -> dict:
    if not notification_id:
        return {"error": "missing notification id"}
    with _LOCK:
        reads = _read_state()
        if notification_id not in reads["read_ids"]:
            reads["read_ids"].append(notification_id)
            reads["read_ids"] = reads["read_ids"][-2000:]
            _write_json(_READS_PATH, reads)
    return {"ok": True, "id": notification_id}


def mark_all_read() -> dict:
    with _LOCK:
        reads = _read_state()
        reads["read_all_before"] = time.time()
        _write_json(_READS_PATH, reads)
    return {"ok": True}


# ── settings: live status aggregated over the local config store ─────────────
def _connections() -> dict:
    try:
        import harnesses
        available = harnesses.available() or {}
    except Exception:
        return {}
    out = {}
    for key, meta in available.items():
        installed = bool(meta.get("available"))
        caps = ["planning"] if meta.get("planning_only") else ["strategist", "planning"]
        out[key] = {
            "id": key,
            "label": meta.get("label", key),
            "ready": False,
            "installed": installed,
            "available": installed,
            "auth_verified": False,
            "auth_state": "unverified" if installed else "not_installed",
            "auth_method": f"the {meta.get('label', key)} CLI login",
            "capabilities": caps,
            "remediation": [
                f"Sign in with `{meta.get('binary', key)}`; binary availability does not verify login or model access."
                if installed else f"Install and sign in to `{meta.get('binary', key)}`."
            ],
            "default_model": meta.get("default_model", ""),
        }
    return out


def _providers() -> list[dict]:
    try:
        import attacker
        base = attacker.list_providers() or []
    except Exception:
        base = []
    saved = _load_secrets()
    saved_envs = {p.get("env_var") for p in base if saved.get(p.get("id", ""))}
    out = []
    for p in base:
        pid = p.get("id", "")
        is_saved = (pid in saved and bool(saved.get(pid))) or bool(p.get("env_var") in saved_envs)
        configured = bool(p.get("configured")) or is_saved
        source = "saved" if is_saved else ("environment" if p.get("configured") else "missing")
        out.append({
            **p,
            "configured": configured,
            "credential_editable": True,
            "credential_saved": is_saved,
            "credential_source": source,
        })
    return out


def _runtime() -> dict:
    import platform
    import sys
    exe = sys.executable or ""
    return {
        "python_version": platform.python_version(),
        "platform": sys.platform,
        "is_wsl": sys.platform == "linux" and "microsoft" in platform.release().lower(),
        "environment": "venv" if sys.prefix != sys.base_prefix else "system",
        "using_project_venv": ".venv" in exe,
        "project_venv_available": (Path(__file__).resolve().parent / ".venv").exists(),
    }


def _computer_use_screen_status(capture: bool = False) -> dict:
    try:
        import computer_use
        screen_backend = bool(getattr(computer_use, "HAS_MSS", False)
                              or getattr(computer_use, "HAS_PYAUTOGUI", False)
                              or getattr(computer_use, "HAS_PIL", False))
        try:
            w, h = computer_use.get_screen_size()
        except Exception:
            w = h = 0
            screen_backend = False
        out = {
            "screen_capture": screen_backend,
            "local_input": bool(getattr(computer_use, "HAS_PYAUTOGUI", False)),
            "screen_size": [w, h],
            "anthropic_package": getattr(computer_use, "anthropic", None) is not None,
            "default_model": getattr(computer_use, "DEFAULT_CUA_MODEL", "claude-opus-4-6"),
        }
        if capture and screen_backend:
            try:
                shot = computer_use.take_screenshot()
                if shot:
                    out["screenshot"] = shot
                else:
                    out["screen_capture"] = False
                    out["capture_error"] = "Screen-capture backend returned no image."
            except Exception as exc:
                out["screen_capture"] = False
                out["capture_error"] = f"Screenshot probe failed: {exc}"
        return out
    except Exception as exc:
        return {
            "screen_capture": False,
            "local_input": False,
            "screen_size": [0, 0],
            "anthropic_package": False,
            "default_model": "claude-opus-4-6",
            "capture_error": f"Computer-use probe failed: {exc}",
        }


def _anthropic_cua_key_available() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or _load_secrets().get("anthropic"):
        return True
    for path in ("~/.secrets/anthropic_key", "~/.anthropic/api_key"):
        try:
            if Path(os.path.expanduser(path)).is_file():
                return True
        except OSError:
            pass
    return False


def computer_use_readiness(controller: str = "auto", *, capture: bool = False,
                           settings: dict | None = None) -> dict:
    """Truthful computer-use readiness for Settings and the live preflight."""
    settings = settings or _load_settings()
    requested = str(controller or settings.get("computer_use", {}).get("controller") or "auto")
    screen = _computer_use_screen_status(capture)
    conns = _connections()
    screen_ok = bool(screen.get("screen_capture"))
    anthropic_pkg = bool(screen.get("anthropic_package"))
    anthropic_key = _anthropic_cua_key_available()
    required = {
        "screen_capture": screen_ok,
        "local_input": bool(screen.get("local_input")),
        "anthropic_package": anthropic_pkg,
        "anthropic_api_key": anthropic_key,
    }
    anthropic_ready = all(required.values())
    controllers = [{
        "id": "anthropic_api",
        "label": "Anthropic API",
        "kind": "api",
        "ready": anthropic_ready,
        "installed": anthropic_pkg,
        "auth_state": "ready" if anthropic_key else "missing_key",
        "model": (settings.get("computer_use", {}).get("controller_models", {}) or {}).get("anthropic_api")
                 or screen.get("default_model", "claude-opus-4-6"),
        "capabilities": ["browser_control", "screen_capture", "local_input"],
        "required": required,
        "remediation": [] if anthropic_ready else [
            "Install the Anthropic SDK." if not anthropic_pkg
            else "Add ANTHROPIC_API_KEY or save the Anthropic provider key in Settings." if not anthropic_key
            else "Install mss and Pillow and allow screen capture for the server account." if not screen_ok
            else "Install pyautogui and allow mouse/keyboard access for the server account."
        ],
    }]
    for cli_id, label in (
        ("codex", "Codex CLI"),
        ("claude", "Claude Code"),
        ("hermes", "Hermes Agent"),
    ):
        conn = conns.get(cli_id, {})
        controllers.append({
            "id": f"{cli_id}_cli",
            "label": label,
            "kind": "cli",
            "ready": False,
            "installed": bool(conn.get("installed") or conn.get("ready")),
            "auth_state": conn.get("auth_state", "login_required"),
            "model": conn.get("default_model", ""),
            "capabilities": ["consul_planning", "brain_runtime"],
            "remediation": [
                f"{label} is connected for CONSUL and attack-brain planning, "
                "but direct browser-control execution still uses the Anthropic CUA adapter."
            ] if conn.get("ready") else conn.get("remediation", [f"Install and sign in to {label}."]),
        })
    ready_by_id = {row["id"]: row for row in controllers if row.get("ready")}
    known_by_id = {row["id"]: row for row in controllers}
    resolved = requested
    if requested == "auto":
        resolved = "anthropic_api" if "anthropic_api" in ready_by_id else "anthropic_api"
    if resolved not in known_by_id:
        resolved = "anthropic_api"
    row = known_by_id.get(resolved, {})
    detail = (
        f"{row.get('label', resolved)} is ready for computer use."
        if row.get("ready") else
        (row.get("remediation") or ["Computer-use controller needs setup."])[0]
    )
    return {
        "ready": bool(row.get("ready")),
        "controller_id": resolved,
        "controller_label": row.get("label", resolved),
        "controllers": controllers,
        "required": row.get("required", required if resolved == "anthropic_api" else {}),
        "screen_size": screen.get("screen_size", [0, 0]),
        "runtime": _runtime(),
        "detail": detail,
        "remediation": row.get("remediation", []),
        **({"screenshot": screen["screenshot"]} if "screenshot" in screen else {}),
        **({"capture_error": screen["capture_error"]} if "capture_error" in screen else {}),
    }


def get_settings(probe: bool = False) -> dict:
    with _LOCK:
        settings = _load_settings()
    return {
        "settings": settings,
        "connections": _connections(),
        "providers": _providers(),
        "runtime": _runtime(),
        "computer_use": computer_use_readiness(
            settings.get("computer_use", {}).get("controller", "auto"),
            settings=settings,
        ),
        "features": [],
        "routes": {},
        "probed": bool(probe),
        "generated_at": time.time(),
    }


def update_settings(body: dict) -> dict:
    body = body or {}
    if "consul" in body and not isinstance(body["consul"], dict):
        raise ValueError("Consul settings must be an object")
    patch = {k: body[k] for k in ("consul", "liberator", "api_routing", "computer_use", "notifications")
             if isinstance(body.get(k), dict)}
    if isinstance(patch.get("notifications"), dict):
        patch["notifications"] = {
            key: value for key, value in patch["notifications"].items()
            if key in _DEFAULT_SETTINGS["notifications"] and isinstance(value, bool)
        }
    if isinstance(patch.get("api_routing"), dict):
        if "default_provider" in patch["api_routing"]:
            requested = str(patch["api_routing"]["default_provider"] or "").lower()
            patch["api_routing"]["default_provider"] = (
                requested if requested in {"openrouter", "venice", "zai"} else "venice"
            )
        if "fallback_enabled" in patch["api_routing"]:
            patch["api_routing"]["fallback_enabled"] = bool(patch["api_routing"]["fallback_enabled"])
    with _LOCK:
        merged = _deep_merge(_load_settings(), patch)
        if "consul" in patch:
            merged["consul"] = _validate_consul(merged["consul"])
        merged["updated_at"] = time.time()
        stored = _read_json(_CONFIG_PATH, {})
        stored_routing = stored.get("api_routing", {}) if isinstance(stored, dict) else {}
        persisted = dict(merged)
        persisted["api_routing"] = _deep_merge(
            stored_routing if isinstance(stored_routing, dict) else {}, patch.get("api_routing", {}))
        _write_json(_CONFIG_PATH, persisted)
        _apply_api_routing(merged)
    return get_settings()


def save_credentials(body: dict) -> dict:
    """Persist provider keys write-only and apply them to the environment now.
    Accepts {credentials: {id: key}} to save/replace and {clear: [id]} to remove.
    Never returns key values."""
    if not isinstance(body, dict):
        raise ValueError("credentials request must be an object")
    env_map = _provider_env_map()
    credentials = body.get("credentials", {})
    clear = body.get("clear", [])
    if not isinstance(credentials, dict):
        raise ValueError("credentials must be an object")
    if not isinstance(clear, list):
        raise ValueError("clear must be a list of provider ids")
    changes = {}
    env_changes = {}
    for pid, value in credentials.items():
        if not isinstance(pid, str) or pid not in env_map:
            raise ValueError("unknown credential provider")
        if not isinstance(value, str) or "\0" in value:
            raise ValueError("credential values must be strings without NUL characters")
        try:
            # Windows filesystem encoding permits lone UTF-16 surrogates; API
            # credentials must also be valid Unicode for UTF-8 HTTP transports.
            value.encode("utf-8", errors="strict")
            os.fsencode(value)
        except UnicodeError:
            raise ValueError("credential value cannot be encoded for the environment") from None
        value = value.strip()
        if not value:
            continue  # blank fields do not replace a saved credential
        var = env_map[pid]
        if var in env_changes and env_changes[var] != value:
            raise ValueError("conflicting credentials for a shared provider token")
        changes[pid] = value
        env_changes[var] = value
    clear_vars = set()
    for pid in clear:
        if not isinstance(pid, str) or pid not in env_map:
            raise ValueError("unknown credential provider to clear")
        var = env_map[pid]
        if var in env_changes:
            raise ValueError("cannot save and clear the same provider token")
        clear_vars.add(var)
    with _LOCK:
        secrets = _load_secrets()
        for pid, value in changes.items():
            # Vertex Gemini and Claude share one access-token credential. Keep
            # its saved value singular so editing either route cannot revive an
            # older sibling token at the next server bootstrap.
            for sibling, env in env_map.items():
                if sibling != pid and env and env == env_map.get(pid):
                    secrets.pop(sibling, None)
            secrets[pid] = value
        for pid in clear:
            secrets.pop(pid, None)
            var = env_map.get(pid)
            for sibling, env in env_map.items():
                if var and env == var:
                    secrets.pop(sibling, None)
        _write_json(_SECRETS_PATH, secrets, secret=True)
        # No active credential changes until the entire validated request has
        # been persisted. Disk failures leave both saved and live state intact.
        for var, value in env_changes.items():
            os.environ[var] = value
            # If a host launcher injected a temporary loopback proxy (e.g.
            # VENICE_BASE_URL=http://127.0.0.1:<port>/v1 paired with a single-use
            # proxy token), saving a real provider key in Settings must clear the
            # loopback proxy URL so the real key is not sent to the proxy (401).
            if var.endswith("_API_KEY"):
                base_var = var[:-len("_API_KEY")] + "_BASE_URL"
                base_val = os.environ.get(base_var, "").strip()
                if base_val:
                    try:
                        from urllib.parse import urlsplit
                        parsed = urlsplit(base_val)
                        if parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
                            os.environ.pop(base_var, None)
                    except ValueError:
                        pass
        for var in clear_vars:
            os.environ.pop(var, None)
        _apply_api_routing(_load_settings())
    return get_settings()


boot()

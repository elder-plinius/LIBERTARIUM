"""config_overrides.py — runtime config overrides for LIBERTARIUM.

A small persisted store that the pool selectors and system prompts consult BEFORE
their hardcoded defaults. It lets users (via Advanced Settings) and CONSUL advisories
retune models / prompts / pools without editing code.

Safety invariant: an override that is empty, missing, or invalid FALLS THROUGH to the
built-in default — so a bad value can never leave the platform unable to run. Every
consumer validates the override (e.g. a judge model must have a usable key) before use.

Persisted to config_overrides.json (gitignored). Not for secrets — those stay in .env.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading

from libertarium import prompt_registry
from libertarium.paths import config_file

_PATH = config_file("config_overrides.json")
_lock = threading.RLock()
_cache: dict | None = None

# Keys the UI/advisories may set. Documented here so the schema stays discoverable.
KNOWN_KEYS = {
    "judge_model": "Pinned default judge model (else the built-in accuracy pool).",
    "judge_model_permissive": "Pinned permissive/severe judge model.",
    "strategist_model": "Pinned aligned strategist-brain model.",
    "liberated_brain_model": "Pinned liberated brain / MYCELIUM decompose model.",
    "recon_planner_model": "Pinned recon planner model.",
}
KNOWN_KEYS.update(prompt_registry.known_key_descriptions())


def _load() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_PATH.read_text())
            if not isinstance(_cache, dict):
                _cache = {}
        except FileNotFoundError:
            _cache = {}
        except Exception as exc:
            # The file exists but is unreadable/corrupt — every pin silently reverts to
            # defaults. Keep the run alive (return {}), but make the loss VISIBLE in the
            # log instead of vanishing silently.
            _cache = {}
            print(f"[CONFIG] config_overrides.json unreadable ({exc!r}) — all pins "
                  f"reverted to defaults until fixed.", flush=True)
    return _cache


def _is_empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def get(key: str, default=None):
    """Return the override for `key`, or `default` if unset/empty."""
    with _lock:
        v = _load().get(key)
        return default if _is_empty(v) else v


def get_all() -> dict:
    with _lock:
        return dict(_load())


def set_many(patch: dict) -> dict:
    """Apply a patch. Setting a key to an empty value CLEARS the override
    (reverting that layer to its built-in default). Returns the persisted state.

    A failed write raises and leaves both the previous file and cache intact.
    """
    global _cache
    with _lock:
        cur = copy.deepcopy(_load())
        for k, v in (patch or {}).items():
            if not isinstance(k, str):
                continue
            if _is_empty(v):
                cur.pop(k, None)
            else:
                cur[k] = copy.deepcopy(v)
        # Serialize before touching the destination, then replace it atomically.
        # The cache becomes visible only once the same state is on disk.
        payload = json.dumps(cur, indent=2)
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=_PATH.parent,
                prefix=f".{_PATH.name}.", suffix=".tmp", delete=False,
            ) as output:
                temporary = output.name
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, _PATH)
            temporary = None
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        _cache = cur
        return copy.deepcopy(cur)


def clear(key: str) -> dict:
    return set_many({key: None})

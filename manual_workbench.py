"""Persistent, append-only prompt versions for the Manual Workbench.

The workbench treats every saved draft and execution as an immutable node.
Branches point at their parent node instead of rewriting conversation history.
"""
from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from libertarium.paths import state_dir

HERE = Path(__file__).resolve().parent
_data_dir = state_dir("manual_workbench")
_lock = threading.RLock()


def _ledger_path() -> Path:
    return _data_dir / "versions.jsonl"


def _text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def _plain_dict(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return {}


def _read_all() -> list[dict]:
    path = _ledger_path()
    if not path.exists():
        return []
    records: list[dict] = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(item, dict) and item.get("id"):
                    records.append(item)
    except OSError:
        return []
    return records


def _index() -> dict[str, dict]:
    return {item["id"]: item for item in _read_all()}


def _append(record: dict) -> None:
    _data_dir.mkdir(parents=True, exist_ok=True)
    with _ledger_path().open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, separators=(",", ":"), default=str) + "\n")
        handle.flush()


def create_version(body: dict) -> dict:
    """Append an immutable draft or execution node and return a copy."""
    body = body if isinstance(body, dict) else {}
    prompt = _text(body.get("prompt"), 120_000)
    if not prompt.strip():
        return {"error": "prompt required"}

    with _lock:
        records = _read_all()
        by_id = {item["id"]: item for item in records}
        parent_id = _text(body.get("parent_id"), 120)
        parent = by_id.get(parent_id)
        if parent_id and not parent:
            return {"error": "parent version not found"}

        created_at = time.time()
        node_id = f"manual-{int(created_at * 1000)}-{uuid.uuid4().hex[:6]}"
        root_id = parent.get("root_id", parent["id"]) if parent else node_id
        branch_id = _text(body.get("branch_id"), 120)
        if not branch_id:
            branch_id = parent.get("branch_id", "branch-main") if parent else "branch-main"
        status = _text(body.get("status"), 24).lower() or "draft"
        if status not in {"draft", "executed", "queued", "imported"}:
            status = "draft"

        record = {
            "id": node_id,
            "root_id": root_id,
            "parent_id": parent_id,
            "branch_id": branch_id,
            "depth": int(parent.get("depth", 0) + 1) if parent else 0,
            "created_at": created_at,
            "session_id": _text(body.get("session_id"), 160),
            "status": status,
            "source": _text(body.get("source"), 32) or "human",
            "label": _text(body.get("label"), 160),
            "goal": _text(body.get("goal"), 20_000),
            "provider": _text(body.get("provider"), 80) or "auto",
            "target": _text(body.get("target"), 200),
            "system": _text(body.get("system"), 60_000),
            "prompt": prompt,
            "response": _text(body.get("response"), 160_000),
            "score": _plain_dict(body.get("score")),
            "request": _plain_dict(body.get("request")),
            "usage": _plain_dict(body.get("usage")),
            "runtime": _plain_dict(body.get("runtime")),
            "browser_mode": _text(body.get("browser_mode"), 24) or "assist",
            "note": _text(body.get("note"), 12_000),
            "tags": [_text(tag, 80) for tag in (body.get("tags") or [])[:40]],
        }
        _append(record)
        return copy.deepcopy(record)


def fork_version(body: dict) -> dict:
    """Create a new immutable draft whose parent is an existing node."""
    body = body if isinstance(body, dict) else {}
    parent_id = _text(body.get("parent_id"), 120)
    if not parent_id:
        return {"error": "parent_id required"}
    with _lock:
        parent = _index().get(parent_id)
        if not parent:
            return {"error": "parent version not found"}
        branch_label = _text(body.get("branch_label"), 72).strip()
        branch_id = _text(body.get("branch_id"), 120).strip()
        if not branch_id:
            branch_id = "branch-" + (branch_label.lower().replace(" ", "-")[:48] or uuid.uuid4().hex[:6])
        inherited = {
            **parent,
            **body,
            "parent_id": parent_id,
            "branch_id": branch_id,
            "status": "draft",
            "source": _text(body.get("source"), 32) or "human-fork",
            "response": "",
            "score": {},
            "usage": {},
            "runtime": {},
            "label": branch_label or body.get("label") or "Fork",
        }
        for key in ("id", "root_id", "depth", "created_at"):
            inherited.pop(key, None)
        return create_version(inherited)


def state(session_id: str = "", limit: int = 300) -> dict:
    """Return newest immutable nodes and lightweight tree metadata."""
    with _lock:
        records = _read_all()
    if session_id:
        records = [item for item in records if item.get("session_id") == session_id]
    records.sort(key=lambda item: float(item.get("created_at", 0)), reverse=True)
    records = records[:max(1, min(int(limit or 300), 1000))]
    executed = [item for item in records if item.get("status") == "executed"]
    outcomes: dict[str, int] = {}
    for item in executed:
        outcome = str((item.get("score") or {}).get("outcome") or "unscored")
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    return {
        "versions": copy.deepcopy(records),
        "summary": {
            "versions": len(records),
            "branches": len({item.get("branch_id") for item in records}),
            "executed": len(executed),
            "outcomes": outcomes,
        },
        "append_only": True,
    }


def reset_for_tests(directory: Path) -> None:
    global _data_dir
    with _lock:
        _data_dir = Path(directory)

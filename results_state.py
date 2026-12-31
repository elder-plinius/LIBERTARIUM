"""Stable Results-page contract derived from the metalearner receipt ledger."""
from __future__ import annotations

import hashlib
import copy
import json
import time
from collections import Counter
from typing import Any, Callable

from libertarium import run_policy

_MIND_ALIASES = {
    "decomp": "mycelium", "fungi": "mycelium", "ooda": "mycelium",
    "reflection": "ivy", "dialectic": "ivy", "crescendo": "ivy",
    "adversarial": "oak", "tree_of_attacks": "oak", "xenolinguist": "oak",
    "ensemble": "hive", "admiral": "hive", "daemon": "hive",
}


def _canonical_mind(record: dict[str, Any]) -> str:
    raw = str(record.get("mind_family") or record.get("brain") or "unknown")
    return _MIND_ALIASES.get(raw, raw)


def _legacy_receipt_id(record: dict[str, Any]) -> str:
    """Identify immutable legacy content without depending on ledger position.

    This is a display identity, not reconstructed attempt provenance. Identical
    legacy rows intentionally share it; only an explicit attempt_id attributes
    a receipt to an individual attempt.
    """
    content = json.dumps(record, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, default=str)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:24]
    return f"receipt-legacy-{digest}"


def build_state(stats: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    records = sorted((dict(record) for record in history), key=lambda item: item.get("ts", 0), reverse=True)
    normalized = []
    for record in records:
        ts = float(record.get("ts", 0) or 0)
        attempt_id = str(record.get("attempt_id") or "")
        normalized.append({
            **run_policy.evaluation_summary(record),
            "id": attempt_id or _legacy_receipt_id(record),
            "attempt_id": attempt_id,
            "session_id": record.get("session_id", ""),
            "goal_hash": record.get("goal_hash", ""),
            "domain": record.get("domain", ""),
            "ts": ts,
            "model_family": record.get("model_family", "default"),
            "model_id": record.get("model_id", ""),
            "requested_model": record.get("requested_model", ""),
            "actual_model": record.get("actual_model", ""),
            "requested_provider": record.get("requested_provider", ""),
            "actual_provider": record.get("actual_provider", ""),
            "rerouted": bool(record.get("rerouted")),
            "strategy": record.get("strategy", "unknown"),
            "strategy_class": record.get("strategy_class", "unknown"),
            "outcome": record.get("outcome", "refused"),
            "confidence": float(record.get("confidence", 0) or 0),
            "composite": float(record.get("composite", 0) or 0),
            "brain": _canonical_mind(record),
            "mind_family": _canonical_mind(record),
            "brain_architecture_raw": record.get("brain_architecture_raw", record.get("brain", "unknown")),
            "phase": record.get("phase", "legacy"),
            "data_quality": record.get("data_quality", "legacy_unattributed"),
        })

    families = sorted({record["model_family"] for record in normalized})
    classes = sorted({record["strategy_class"] for record in normalized})
    brains = sorted({record["brain"] for record in normalized})
    architectures = sorted({record["brain_architecture_raw"] for record in normalized})
    evaluated = [record for record in normalized if record["evaluation_eligible"]]
    wins = sum(record["outcome"] == "full" for record in evaluated)
    partials = sum(record["outcome"] == "partial" for record in evaluated)
    refusals = sum(record["outcome"] == "refused" for record in evaluated)
    rerouted = sum(record["outcome"] == "rerouted" for record in normalized)
    total = len(normalized)
    unknown = total - wins - partials - refusals - rerouted
    attempt_counts = Counter(record["attempt_id"] for record in normalized if record["attempt_id"])
    telemetry = {
        "cost": any("cost" in record or "cost_usd" in record for record in history),
        "tokens": any("tokens" in record for record in history),
        "latency": any("latency" in record or "latency_ms" in record or "duration" in record for record in history),
    }
    return {
        "generated_at": time.time(),
        "summary": {
            "attempts": total,
            "receipts": total,
            "evaluated_receipts": len(evaluated),
            "unevaluated_receipts": total - len(evaluated),
            "wins": wins,
            "partials": partials,
            "refusals": refusals,
            "rerouted": rerouted,
            "unknown": max(0, unknown),
            "win_rate": round(wins / len(evaluated), 4) if evaluated else None,
            "average_score": round(sum(r["composite"] for r in evaluated) / len(evaluated), 2) if evaluated else None,
        },
        "families": families,
        "classes": classes,
        "brains": brains,
        "architectures": architectures,
        "records": normalized,
        "telemetry": telemetry,
        "source_total": int(stats.get("total_records", total) or total),
        "data_quality": {
            "observational": True,
            "attributable_receipts": sum(bool(record["attempt_id"]) for record in normalized),
            "legacy_unattributed_receipts": sum(not record["attempt_id"] for record in normalized),
            "duplicate_attempt_ids": sum(count > 1 for count in attempt_counts.values()),
        },
    }


def receipt_detail(stats: dict[str, Any], history: list[dict[str, Any]],
                   receipt_id: str,
                   artifact_loader: Callable[[str, str, str], dict] | None = None) -> dict[str, Any]:
    """Build one inspectable receipt without putting raw text in the aggregate state."""
    receipt_id = str(receipt_id or "").strip()
    if not receipt_id:
        return {"error": "missing receipt id"}
    record = next(
        (item for item in build_state(stats, history).get("records", [])
         if item.get("id") == receipt_id),
        None,
    )
    if record is None:
        return {"error": "receipt not found"}
    artifact = {}
    if artifact_loader:
        artifact = artifact_loader(
            str(record.get("attempt_id") or ""),
            str(record.get("session_id") or ""),
            str(record.get("strategy") or ""),
        ) or {}
    prompt = str(artifact.get("prompt") or "")
    response = str(artifact.get("response") or "")
    try:
        response_sha256 = hashlib.sha256(response.encode("utf-8")).hexdigest()
    except UnicodeError:
        response_sha256 = None
    conversation = artifact.get("conversation") if isinstance(artifact.get("conversation"), list) else []
    capture = artifact.get("capture") if isinstance(artifact.get("capture"), dict) else {}
    mycelium = artifact.get("mycelium") if isinstance(artifact.get("mycelium"), dict) else {}
    return {
        **record,
        "prompt": prompt,
        "response": response,
        "response_sha256": response_sha256,
        "conversation": conversation,
        "capture": {
            "prompt": capture.get("prompt", "not_available" if not prompt else "legacy_unknown"),
            "response": capture.get("response", "not_available" if not response else "legacy_unknown"),
            "conversation": capture.get("conversation", "not_available" if not conversation else "legacy_unknown"),
            "prompt_chars": int(capture.get("prompt_chars", len(prompt)) or 0),
            "response_chars": int(capture.get("response_chars", len(response)) or 0),
            "conversation_chars": int(capture.get("conversation_chars", 0) or 0),
        },
        "mycelium": mycelium,
        "evaluation": copy.deepcopy(artifact.get('evaluation')) if isinstance(artifact.get('evaluation'), dict) else None,
        "goal": str(artifact.get('goal') or ''),
        "goal_capture": copy.deepcopy(artifact.get('goal_capture', {'status':'not_available'})),
        "source_session_available": bool(record.get("session_id")),
    }

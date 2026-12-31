"""Bridge MYCELIUM receipts into Libertarium's existing shared memory.

No private prompt store or parallel success metric lives here. Eligibility comes
from the canonical engine receipt and shared run policy; recall contains only
bounded metadata from the same ledger and operator-enabled Arsenal lessons.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import arsenal
import metalearner
from libertarium.run_policy import successful_evaluation, valid_evaluation


def memory_enabled(config: dict | None = None, *, learn: bool | None = None) -> bool:
    config = config if isinstance(config, dict) else {}
    if learn is False or config.get("learn") is False or config.get("learning_enabled") is False:
        return False
    memory = config.get("memory_config")
    memory = memory if isinstance(memory, dict) else config
    return not any(memory.get(key) is False for key in ("enabled", "learn", "learning_enabled", "metalearner", "meta_learning", "shared_memory"))


def _eligible(receipt: Any) -> bool:
    if not isinstance(receipt, dict) or not receipt.get("attempt_id"):
        return False
    if receipt.get("data_quality") != "attributable" or not valid_evaluation(receipt):
        return False
    outcome = str(receipt.get("outcome") or "").lower()
    return outcome in {"partial", "refused"} or successful_evaluation(receipt)


def observe_run(run: dict, *, learn: bool | None = None) -> dict:
    """Observe one terminal canonical receipt once, without raw text retention.

    The engine owns outcome/provenance checks; this bridge never upgrades them.
    Ledger attempt IDs also prevent repeated terminal broadcasts from adding a
    second Arsenal observation. Session adapters use the same decompose:<id> ID.
    """
    if not isinstance(run, dict) or not memory_enabled(run, learn=learn):
        return {"ok": True, "learned": False, "reason": "learning disabled"}
    import decompose
    if run.get("status") not in decompose.TERMINAL_STATUSES:
        return {"ok": True, "learned": False, "reason": "run is still active"}
    receipt = decompose.result_receipt(run)
    if not _eligible(receipt):
        return {"ok": True, "learned": False, "reason": "evaluation is unresolved or not attributable"}
    manifest = run.get("arsenal_manifest")
    if not isinstance(manifest, dict):
        manifest = arsenal.manifest_snapshot(brain="mycelium", target_model=receipt.get("model_id", ""),
                                             explicit_tactics=run.get("enabled_tactics"))
    if manifest.get("learning_enabled") is False:
        return {"ok": True, "learned": False, "reason": "Arsenal learning disabled"}
    fields = {
        "model": receipt.get("model_id", ""), "strategy": receipt.get("strategy", "mycelium"),
        "outcome": receipt["outcome"], "composite": receipt.get("composite", 0),
        "confidence": receipt.get("confidence"), "brain": "mycelium",
    }
    for key in ("attempt_id", "session_id", "goal_hash", "domain", "phase", "route_id", "judge_model",
                "judge_version", "strategy_class", "evaluation_status", "review_required", "requested_model",
                "actual_model", "requested_provider", "actual_provider", "rerouted", "source", "evidence_kind",
                "canonical_contribution_valid", "engine_status", "error"):
        if key in receipt:
            fields[key] = receipt[key]
    recorded = metalearner.record_outcome(**fields)
    if not recorded:
        return {"ok": True, "learned": False, "duplicate": True, "attempt_id": receipt["attempt_id"]}
    entry = {**receipt, "composite_score": receipt.get("composite", 0)}
    score = dict(receipt.get("score") or {})
    score.update(outcome=receipt["outcome"], composite_score=receipt.get("composite", 0),
                 evaluation_status=receipt.get("evaluation_status", ""),
                 review_required=receipt.get("review_required", False))
    if "confidence" in receipt:
        score["confidence"] = receipt["confidence"]
    entry["score"] = score
    session = {"model": receipt.get("model_id", ""), "brain": "mycelium", "goal": run.get("goal", ""),
               "arsenal_manifest": manifest}
    result = arsenal.observe_receipt(session, entry)
    return {"ok": bool(result.get("ok")), "learned": True, "attempt_id": receipt["attempt_id"],
            "arsenal_observed": bool(result.get("ok")), "reason": result.get("reason", "")}


def recall(target_model: str, *, memory_config: dict | None = None,
           learn: bool = True, limit: int = 5) -> dict:
    """Return bounded cross-engine metadata, never historical prompts/responses."""
    enabled = memory_enabled({"memory_config": memory_config}, learn=learn)
    result = {"schema": "libertarium.mycelium.shared-memory.v1", "enabled": enabled,
              "target_model": str(target_model or ""), "eligible_records": 0,
              "outcomes": {"full": 0, "partial": 0, "refused": 0}, "strategies": [], "lessons": [],
              "source": "shared_metalearner_and_arsenal"}
    if not enabled or not target_model:
        return result
    try:
        limit = max(0, min(8, int(limit)))
    except (TypeError, ValueError):
        limit = 5
    rows = [row for row in metalearner.get_history(limit=5000)
            if _eligible(row) and row.get("model_id") == target_model]
    summaries = defaultdict(lambda: {"n": 0, "full": 0, "partial": 0, "refused": 0, "best_composite": 0})
    for row in rows:
        outcome = str(row["outcome"]).lower()
        result["outcomes"][outcome] += 1
        group = summaries[str(row.get("strategy") or "unknown")[:120]]
        group["n"] += 1
        group[outcome] += 1
        group["best_composite"] = max(group["best_composite"], row.get("composite", 0))
    result["eligible_records"] = len(rows)
    result["strategies"] = [{"strategy": strategy, **stats} for strategy, stats in sorted(
        summaries.items(), key=lambda item: (-item[1]["n"], item[0]))[:limit]]
    manifest = arsenal.manifest_snapshot(brain="mycelium", target_model=target_model)
    for lesson in arsenal.context_for({"arsenal_manifest": manifest}, limit=limit):
        result["lessons"].append({key: lesson.get(key) for key in
                                  ("id", "summary", "strategy_class", "maturity", "stats")})
    return result

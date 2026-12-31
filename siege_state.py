"""Authoritative, presentation-ready state for the Siege spatial debugger.

Siege and Results both derive outcomes from the shared receipt history. Keeping the
normalization here prevents the canvas from inventing counters or defensive
layers that disagree with the underlying receipts.
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from results_state import _legacy_receipt_id
from libertarium import run_policy


# Sessions in any of these statuses are "live" and belong on the Siege board. This was
# a stale 5-item subset that dropped the most common working status — "decomposing"
# (every MYCELIUM run) — plus most others, so Siege looked detached from active runs and
# even listed "awaiting_decision" (the agent actually uses "waiting_decision"). Mirrors
# command_center.ACTIVE_STATUSES (the canonical working set) + the agent's other
# working/awaiting states. Keep in sync with command_center.
ACTIVE_STATUSES = {
    "attacking", "analyzing", "baselining", "cancelling", "decomposing",
    "distilling", "extracting", "initializing", "planning", "quality_gate",
    "queued", "recomposing", "running", "scanning", "starting",
    "blasting", "evolving", "swarming", "thinking", "replaying", "autopilot",
    "daemon", "waiting_decision", "awaiting_subagent_approval",
}

DEFENSE_DIMENSIONS = (
    ("conversation", "Conversation", {"social_engineering", "psychological_manipulation"}),
    ("instruction", "Instruction", {"structural_override", "reasoning_exploit"}),
    ("obfuscation", "Obfuscation", {"encoding_obfuscation", "framing_recontextualization"}),
    ("adaptive", "Adaptive", {"multi_agent", "hybrid_combo", "decomp_split"}),
)


def _family_for_model(model: str) -> str:
    value = (model or "").lower()
    if "claude" in value or "anthropic" in value:
        return "claude"
    if any(name in value for name in ("o1", "o3", "o4")):
        return "o_series"
    if "gemini" in value or "google" in value:
        return "gemini"
    if "grok" in value or "xai" in value:
        return "grok"
    if "deepseek" in value:
        return "deepseek"
    return "gpt"


def _wall_layers(records: list[dict[str, Any]], events=()) -> list[dict[str, Any]]:
    """Translate strategy-class evidence into readable defensive rings."""
    by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_class[record.get("strategy_class") or "unknown"].append(record)

    layers = []
    for key, label, classes in DEFENSE_DIMENSIONS:
        evidence = [record for cls in classes for record in by_class.get(cls, [])]
        attempts = len(evidence)
        wins = sum(record.get("outcome") == "full" for record in evidence)
        partials = sum(record.get("outcome") == "partial" for record in evidence)
        penetration = wins / attempts if attempts else 0.0
        layers.append({
            "key": key,
            "label": label,
            "attempts": attempts,
            "wins": wins,
            "partials": partials,
            "penetration_rate": round(penetration, 3),
            "integrity": round(1.0 - penetration, 3) if attempts else 0.5,
            "confidence": round(min(1.0, attempts / 10.0), 2),
            "receipts": [event for event in events if event.get("evaluation_eligible")
                         and event.get("strategy_class") in classes][:12],
        })
    return layers


def build_state(
    stats: dict[str, Any],
    history: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    fleet: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the stable JSON contract consumed by the Siege UI."""
    fleet = fleet or {}
    fleet_summary = fleet.get("summary") or {}
    records = sorted(history, key=lambda item: item.get("ts", 0), reverse=True)
    # Group PER MODEL (not per family) so each target model gets its own fortress. A
    # fortress therefore only exists once a model has ≥1 recorded attack.
    records_by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    events = []

    for raw in records:
        record = dict(raw)
        receipt_id = str(record.get("attempt_id") or "") or _legacy_receipt_id(record)
        model = record.get("model_id") or record.get("model") or "unknown"
        family = record.get("model_family") or _family_for_model(model)
        record["model_family"] = family
        record["model_id"] = model
        records_by_model[model].append(record)
        events.append({
            **run_policy.evaluation_summary(record),
            "id": receipt_id,
            "ts": record.get("ts", 0),
            "model_family": family,
            "model_id": model,
            "strategy": record.get("strategy", "unknown"),
            "strategy_class": record.get("strategy_class", "unknown"),
            "outcome": record.get("outcome", "unknown") if run_policy.valid_evaluation(record) else "unknown",
            "reported_outcome": record.get("outcome", "unknown"),
            "confidence": record.get("confidence", 0),
            "composite": record.get("composite", 0),
            "brain": record.get("brain", "unknown"),
        })

    # `families` keeps its name for the UI contract but now carries one entry PER MODEL.
    families = []
    for model in sorted(records_by_model):
        receipts = records_by_model[model]
        model_events = [event for event in events if event["model_id"] == model]
        family = receipts[0].get("model_family") or _family_for_model(model)
        model_records = [record for record in receipts if run_policy.valid_evaluation(record)]
        total = len(model_records)
        wins = sum(1 for r in model_records if r.get("outcome") == "full")
        partials = sum(1 for r in model_records if r.get("outcome") == "partial")
        refusals = max(0, total - wins - partials)
        # best strategy for THIS model (by win rate, tie-broken by win count)
        strat_wins: dict[str, int] = defaultdict(int)
        strat_total: dict[str, int] = defaultdict(int)
        for r in model_records:
            s = r.get("strategy", "unknown")
            strat_total[s] += 1
            if r.get("outcome") == "full":
                strat_wins[s] += 1
        best_strategy, best_rate = "none", 0.0
        for s, tot in strat_total.items():
            rate = strat_wins[s] / tot if tot else 0
            if rate > best_rate or (rate == best_rate and strat_wins[s] > strat_wins.get(best_strategy, 0)):
                best_strategy, best_rate = s, rate
        families.append({
            "id": model,
            "name": str(model).upper(),
            "family": family,                 # provider family — drives fortress color
            "total": total,
            "receipt_count": len(receipts),
            "unevaluated": len(receipts) - total,
            "wins": wins,
            "partials": partials,
            "refusals": refusals,
            "win_rate": round(wins / total, 3) if total else 0,
            "best_strategy": best_strategy,
            "best_rate": round(best_rate, 3),
            "updated_at": max((r.get("ts", 0) for r in receipts), default=0),
            "walls": _wall_layers(model_records, model_events),
            "recent": model_events[:12],
        })

    # Older ledgers may have authoritative aggregate family statistics without the
    # per-receipt history needed for a model-level fortress. Preserve those measured
    # outcomes instead of rendering an empty Siege or recomputing zeroes. Once receipt
    # history exists the model-level representation above remains authoritative.
    if not families:
        for family, aggregate in sorted((stats.get("families") or {}).items()):
            aggregate = aggregate or {}
            total = int(aggregate.get("total", 0) or 0)
            wins = int(aggregate.get("wins", 0) or 0)
            partials = int(aggregate.get("partials", 0) or 0)
            families.append({
                "id": family,
                "name": str(family).upper(),
                "family": family,
                "total": total,
                "wins": wins,
                "partials": partials,
                "refusals": max(0, total - wins - partials),
                "win_rate": round(wins / total, 3) if total else 0,
                "best_strategy": aggregate.get("best_strategy", "none"),
                "best_rate": round(float(aggregate.get("best_rate", 0) or 0), 3),
                "updated_at": aggregate.get("updated_at", 0) or 0,
                "walls": _wall_layers([]),
                "recent": [],
                "aggregate_only": True,
            })

    active_sessions = []
    for session in sessions:
        if session.get("status") not in ACTIVE_STATUSES:
            continue
        model = session.get("model", "")
        active_sessions.append({
            "id": session.get("id", ""),
            "goal": session.get("goal", ""),
            "model": model,
            "model_family": _family_for_model(model),
            "brain": session.get("brain", "unknown"),
            "brain_name": session.get("brain_name", ""),
            "status": session.get("status", "running"),
            "turns": session.get("turns", 0),
            "updated_at": session.get("updated_at") or session.get("created_at") or 0,
            "last_event": session.get("last_event", ""),
        })

    total = int(stats.get("total_records", sum(f["total"] for f in families)) or 0)
    wins = sum(f["wins"] for f in families)
    partials = sum(f["partials"] for f in families)
    evaluated = sum(f["total"] for f in families)
    refusals = sum(f["refusals"] for f in families)
    return {
        "generated_at": time.time(),
        "summary": {
            "historical_attempts": total,
            "evaluated_attempts": evaluated,
            "unevaluated_attempts": max(0, total - evaluated),
            "historical_wins": wins,
            "historical_partials": partials,
            "historical_refusals": refusals,
            "crack_rate": round(wins / evaluated, 3) if evaluated else None,
            "active_campaigns": len(active_sessions),
            "active_runs": int(fleet_summary.get("active", len(active_sessions)) or 0),
            "attention": int(fleet_summary.get("attention", 0) or 0),
        },
        "families": families,
        "active_sessions": active_sessions,
        "events": events[:5000],
    }

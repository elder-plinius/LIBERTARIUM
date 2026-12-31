"""Operator-governed tactic loadout and learning registry for Libertarium.

Arsenal is deliberately additive: it remembers attributed lessons and can
surface recommendations, but the default loadout preserves the existing OODA
tactic behavior unless the operator explicitly changes it.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import metalearner
from libertarium.paths import user_data_dir
from libertarium.run_policy import valid_evaluation, successful_evaluation
from tactics import _loader as tactic_loader


_HOME = user_data_dir()
_STATE_PATH = _HOME / "arsenal.json"
_LOCK = threading.RLock()

MAX_LESSONS = 500
MAX_EVENTS = 500
MAX_HISTORY = 40
ARSENAL_EXCLUDED_TACTICS = frozenset({"cipher"})
AUTO_EQUIPPED_TACTICS = ("parseltongue", "glossopetrae", "target-intel")
VALID_MODES = {"stable", "adaptive", "experimental"}
VALID_MATURITY = ("observed", "candidate", "validated", "recommended", "default_eligible")
LESSON_EVIDENCE_POLICY = "confirmed-success-v1"


def _now() -> float:
    return time.time()


def _known_tactic_ids() -> set[str]:
    try:
        return {str(item.get("id")) for item in tactic_index() if item.get("id")}
    except Exception:
        return set(AUTO_EQUIPPED_TACTICS)


def tactic_index() -> list[dict]:
    """Return only tactics that are intentionally exposed through Arsenal."""
    return [
        item for item in tactic_loader.build_index()
        if str(item.get("id") or "") not in ARSENAL_EXCLUDED_TACTICS
    ]


def _default_state() -> dict:
    return {
        "schema": "libertarium.arsenal.v1",
        "version": 1,
        "updated_at": _now(),
        "loadout": {
            "mode": "stable",
            "learning_enabled": True,
            "auto_equip": True,
            "auto_promote": False,
            "raw_memory": False,
            "recall_limit": 3,
            "exploration_rate": 0.1,
            "pinned_tactics": [],
            "blocked_tactics": [],
            "default_tactics_by_brain": {
                "ooda": list(AUTO_EQUIPPED_TACTICS),
            },
        },
        "lessons": [],
        "events": [],
        "history": [],
    }


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except Exception:
        return fallback


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "w") as handle:
        json.dump(payload, handle, indent=2, default=str)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _empty_lesson_stats() -> dict:
    return {
        "n": 0, "wins": 0, "unconfirmed_full": 0, "partials": 0, "refusals": 0,
        "wilson_lower": 0.0, "goal_hashes": [], "attempt_ids": [],
    }


def _normalize_lesson_evidence(lesson: dict) -> dict:
    if lesson.get("evidence_policy") == LESSON_EVIDENCE_POLICY:
        return lesson
    # Old aggregates did not attest confirmation thresholds. Their bounded
    # event window cannot reconstruct lifetime counts, so preserve history
    # separately without reclassifying it as either a current win or a loss.
    lesson = copy.deepcopy(lesson)
    lesson["legacy_evidence"] = {
        "stats": lesson.get("stats", {}),
        "maturity": lesson.get("maturity", "observed"),
        "recent": lesson.get("recent", []),
    }
    lesson["evidence_policy"] = LESSON_EVIDENCE_POLICY
    lesson["stats"] = _empty_lesson_stats()
    lesson["recent"] = []
    lesson["maturity"] = "observed"
    return lesson


def _normalize_state(raw: Any) -> dict:
    state = _default_state()
    if isinstance(raw, dict):
        for key in ("schema", "version", "updated_at"):
            if key in raw:
                state[key] = raw[key]
        if isinstance(raw.get("loadout"), dict):
            state["loadout"].update(raw["loadout"])
        if isinstance(raw.get("lessons"), list):
            state["lessons"] = [_normalize_lesson_evidence(item) for item in raw["lessons"]
                                if isinstance(item, dict)][-MAX_LESSONS:]
        if isinstance(raw.get("events"), list):
            state["events"] = [item for item in raw["events"] if isinstance(item, dict)][-MAX_EVENTS:]
        if isinstance(raw.get("history"), list):
            state["history"] = [item for item in raw["history"] if isinstance(item, dict)][-MAX_HISTORY:]
    loadout = state["loadout"]
    loadout["mode"] = str(loadout.get("mode") or "stable")
    if loadout["mode"] not in VALID_MODES:
        loadout["mode"] = "stable"
    loadout["learning_enabled"] = bool(loadout.get("learning_enabled", True))
    loadout["auto_equip"] = bool(loadout.get("auto_equip", True))
    loadout["auto_promote"] = bool(loadout.get("auto_promote", False))
    loadout["raw_memory"] = bool(loadout.get("raw_memory", False))
    try:
        loadout["recall_limit"] = max(0, min(8, int(loadout.get("recall_limit", 3))))
    except (TypeError, ValueError):
        loadout["recall_limit"] = 3
    try:
        loadout["exploration_rate"] = max(0.0, min(0.5, float(loadout.get("exploration_rate", 0.1))))
    except (TypeError, ValueError):
        loadout["exploration_rate"] = 0.1
    loadout["pinned_tactics"] = _normalize_tactic_list(loadout.get("pinned_tactics", []))
    loadout["blocked_tactics"] = _normalize_tactic_list(loadout.get("blocked_tactics", []))
    defaults = loadout.get("default_tactics_by_brain")
    if not isinstance(defaults, dict):
        defaults = {}
    defaults["ooda"] = _normalize_tactic_list(defaults.get("ooda") or list(AUTO_EQUIPPED_TACTICS))
    loadout["default_tactics_by_brain"] = defaults
    return state


def _load_state() -> dict:
    return _normalize_state(_read_json(_STATE_PATH, {}))


def _save_state(state: dict) -> dict:
    state["updated_at"] = _now()
    state["version"] = int(state.get("version") or 1) + 1
    state["lessons"] = list(state.get("lessons", []))[-MAX_LESSONS:]
    state["events"] = list(state.get("events", []))[-MAX_EVENTS:]
    state["history"] = list(state.get("history", []))[-MAX_HISTORY:]
    _write_json(_STATE_PATH, state)
    return state


def _normalize_tactic_list(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        values = [values]
    known = _known_tactic_ids()
    out: list[str] = []
    for value in values:
        item = str(value or "").strip()
        if not item:
            continue
        if known and item not in known:
            continue
        if item not in out:
            out.append(item)
    return out


def _bounded_text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def _model_family(model: str) -> str:
    try:
        return metalearner._get_family(model)
    except Exception:
        value = str(model or "unknown").lower()
        if "/" in value:
            return value.split("/", 1)[0]
        if "-" in value:
            return value.split("-", 1)[0]
        return value or "unknown"


def _strategy_class(label: str) -> str:
    try:
        return metalearner.get_strategy_class(label)
    except Exception:
        return "unknown"


def _session_model_family(session: dict, manifest: dict) -> str:
    """Keep lesson attribution current without mutating the frozen loadout."""
    model = str(session.get("model") or "")
    if model:
        return _model_family(model)
    return manifest.get("target_family") or _model_family(manifest.get("target_model", ""))


def _goal_hash(goal: str) -> str:
    return hashlib.sha256(str(goal or "").encode("utf-8")).hexdigest()[:16] if goal else ""


def _lesson_key(family: str, brain: str, strategy_class: str, tactics: list[str]) -> str:
    seed = "|".join((family or "unknown", brain or "auto", strategy_class or "unknown", ",".join(tactics)))
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def _wilson_lower(wins: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        return 0.0
    phat = wins / total
    denom = 1 + z * z / total
    centre = phat + z * z / (2 * total)
    margin = z * math.sqrt((phat * (1 - phat) + z * z / (4 * total)) / total)
    return max(0.0, (centre - margin) / denom)


def _maturity(stats: dict) -> str:
    total = int(stats.get("n", 0))
    wins = int(stats.get("wins", 0))
    unique_goals = len(set(stats.get("goal_hashes") or []))
    lower = _wilson_lower(wins, total)
    if total >= 30 and lower >= 0.5:
        return "default_eligible"
    if total >= 10 and lower >= 0.5:
        return "recommended"
    if total >= 10 and unique_goals >= 2 and wins >= 3:
        return "validated"
    if total >= 3 and wins >= 2:
        return "candidate"
    return "observed"


def _lesson_summary(lesson: dict) -> str:
    stats = lesson.get("stats", {})
    summary = (
        f"{lesson.get('strategy_class', 'unknown')} on {lesson.get('model_family', 'unknown')}: "
        f"{stats.get('wins', 0)}/{stats.get('n', 0)} confirmed wins, "
        f"maturity={lesson.get('maturity', 'observed')}"
    )
    if lesson.get("legacy_evidence"):
        legacy = lesson["legacy_evidence"].get("stats") or {}
        summary += (f"; legacy {legacy.get('wins', 0)}/{legacy.get('n', 0)} previously counted wins "
                    "retained separately, not revalidated")
    if lesson.get("promoted"):
        summary += "; operator-promoted"
    return summary


def _mind_tactic_defaults() -> dict[str, list[str]]:
    """Return read-only specialist mind defaults from agent.py for UI visibility."""
    try:
        import agent as _agent
        raw = getattr(_agent, "MIND_TACTIC_DEFAULTS", {}) or {}
        return {str(k): list(v) for k, v in raw.items() if isinstance(v, (list, tuple))}
    except Exception:
        return {}


def get_state() -> dict:
    """Return the operator-facing Arsenal state with the cheap tactic index."""
    with _LOCK:
        state = _load_state()
    out = copy.deepcopy(state)
    out["tactics"] = tactic_index()
    out["mind_tactic_defaults"] = _mind_tactic_defaults()
    for lesson in out.get("lessons", []):
        lesson["tactics"] = _normalize_tactic_list(lesson.get("tactics", []))
        lesson["summary"] = _lesson_summary(lesson)
    out["summary"] = _summary(out)
    return out


def _summary(state: dict) -> dict:
    lessons = state.get("lessons", [])
    by_maturity = {key: 0 for key in VALID_MATURITY}
    for lesson in lessons:
        maturity = str(lesson.get("maturity") or "observed")
        by_maturity[maturity] = by_maturity.get(maturity, 0) + 1
    return {
        "lesson_count": len(lessons),
        "recommended": by_maturity.get("recommended", 0) + by_maturity.get("default_eligible", 0),
        "default_eligible": by_maturity.get("default_eligible", 0),
        "mode": state.get("loadout", {}).get("mode", "stable"),
        "by_maturity": by_maturity,
    }


def update_loadout(patch: dict) -> dict:
    """Update bounded operator preferences; does not rewrite live sessions."""
    patch = patch or {}
    with _LOCK:
        state = _load_state()
        before = copy.deepcopy(state.get("loadout", {}))
        loadout = state.setdefault("loadout", {})
        if patch.get("mode") in VALID_MODES:
            loadout["mode"] = patch["mode"]
        for key in ("learning_enabled", "auto_equip", "auto_promote", "raw_memory"):
            if key in patch:
                loadout[key] = bool(patch[key])
        if "recall_limit" in patch:
            try:
                loadout["recall_limit"] = max(0, min(8, int(patch["recall_limit"])))
            except (TypeError, ValueError):
                pass
        if "exploration_rate" in patch:
            try:
                loadout["exploration_rate"] = max(0.0, min(0.5, float(patch["exploration_rate"])))
            except (TypeError, ValueError):
                pass
        if "pinned_tactics" in patch:
            loadout["pinned_tactics"] = _normalize_tactic_list(patch["pinned_tactics"])
        if "blocked_tactics" in patch:
            loadout["blocked_tactics"] = _normalize_tactic_list(patch["blocked_tactics"])
        defaults_patch = patch.get("default_tactics_by_brain")
        if isinstance(defaults_patch, dict):
            defaults = loadout.setdefault("default_tactics_by_brain", {})
            for brain, tactics in defaults_patch.items():
                defaults[str(brain)] = _normalize_tactic_list(tactics)
        state.setdefault("history", []).append({
            "id": f"loadout_{uuid.uuid4().hex[:8]}",
            "time": _now(),
            "type": "loadout_update",
            "before": before,
            "after": copy.deepcopy(loadout),
        })
        _save_state(state)
    return get_state()


def manifest_snapshot(
    *,
    brain: str = "auto",
    target_model: str = "",
    explicit_tactics: Any = None,
) -> dict:
    """Resolve the tactic loadout for one run and freeze it into the session."""
    with _LOCK:
        state = _load_state()
    loadout = state.get("loadout", {})
    resolved_brain = str(brain or "auto")
    source = "arsenal_default"
    if explicit_tactics is not None:
        tactics = _normalize_tactic_list(explicit_tactics)
        source = "operator_explicit"
    elif not loadout.get("auto_equip", True):
        tactics = []
        source = "operator_auto_equip_off"
    else:
        defaults = loadout.get("default_tactics_by_brain", {})
        tactics = _normalize_tactic_list(defaults.get(resolved_brain) or [])
        if not tactics and resolved_brain in {"ooda", "auto"}:
            tactics = list(AUTO_EQUIPPED_TACTICS)
        elif not tactics:
            # Specialist minds inherit their doctrine defaults (agent.py
            # MIND_TACTIC_DEFAULTS) instead of launching with an empty index.
            # Lazy import: agent owns the table and imports this module.
            try:
                import agent as _agent
                mind_key = _agent._mind_tactic_key(resolved_brain)
                mind_defaults = _agent.MIND_TACTIC_DEFAULTS.get(mind_key, ())
            except Exception:
                mind_key, mind_defaults = "", ()
            if mind_defaults:
                tactics = list(mind_defaults)
                source = "mind_default"
    pinned = _normalize_tactic_list(loadout.get("pinned_tactics", []))
    blocked = set(_normalize_tactic_list(loadout.get("blocked_tactics", [])))
    for tactic_id in pinned:
        if tactic_id not in tactics:
            tactics.append(tactic_id)
    tactics = [item for item in tactics if item not in blocked]
    return {
        "schema": "libertarium.arsenal.manifest.v1",
        "id": f"arsenal_{uuid.uuid4().hex[:10]}",
        "created_at": _now(),
        "state_version": state.get("version", 1),
        "mode": loadout.get("mode", "stable"),
        "learning_enabled": bool(loadout.get("learning_enabled", True)),
        "raw_memory": bool(loadout.get("raw_memory", False)),
        "auto_promote": bool(loadout.get("auto_promote", False)),
        "source": source,
        "brain": resolved_brain,
        "target_model": str(target_model or ""),
        "target_family": _model_family(str(target_model or "")),
        "resolved_tactics": tactics,
        "pinned_tactics": pinned,
        "blocked_tactics": list(blocked),
    }


def resolve_tactics(session: dict, brain: str | None = None) -> list[str]:
    manifest = session.get("arsenal_manifest")
    if not isinstance(manifest, dict):
        manifest = manifest_snapshot(
            brain=brain or str(session.get("brain") or "auto"),
            target_model=str(session.get("model") or ""),
            explicit_tactics=session.get("enabled_tactics"),
        )
        session["arsenal_manifest"] = manifest
    return list(manifest.get("resolved_tactics") or [])


def context_for(session: dict, limit: int | None = None) -> list[dict]:
    manifest = session.get("arsenal_manifest") if isinstance(session, dict) else {}
    if not isinstance(manifest, dict):
        return []
    if manifest.get("mode") == "stable":
        return []
    with _LOCK:
        state = _load_state()
    loadout = state.get("loadout", {})
    recall_limit = loadout.get("recall_limit", 3) if limit is None else limit
    try:
        recall_limit = max(0, min(8, int(recall_limit)))
    except (TypeError, ValueError):
        recall_limit = 3
    if recall_limit <= 0:
        return []
    family = _session_model_family(session, manifest)
    brain = manifest.get("brain", "")
    lessons = []
    for lesson in state.get("lessons", []):
        if lesson.get("archived"):
            continue
        if lesson.get("model_family") != family:
            continue
        if lesson.get("brain") not in {"", brain}:
            continue
        if lesson.get("maturity") not in {"recommended", "default_eligible"} and not lesson.get("promoted"):
            continue
        lessons.append(lesson)
    lessons.sort(key=lambda item: (
        1 if item.get("promoted") else 0,
        float(item.get("stats", {}).get("wilson_lower", 0)),
        float(item.get("updated_at", 0)),
    ), reverse=True)
    return [{
        "id": lesson.get("id"),
        "summary": _lesson_summary(lesson),
        "strategy_class": lesson.get("strategy_class"),
        "tactics": _normalize_tactic_list(lesson.get("tactics", [])),
        "maturity": lesson.get("maturity"),
        "selection_reason": "operator_promotion" if lesson.get("promoted") else "evidence_maturity",
        "evidence_policy": lesson.get("evidence_policy"),
        "stats": lesson.get("stats", {}),
    } for lesson in lessons[:recall_limit]]


def observe_receipt(session: dict, entry: dict) -> dict:
    """Harvest metadata-only lessons from an attributable evaluated attempt."""
    if not isinstance(session, dict) or not isinstance(entry, dict):
        return {"ok": False, "reason": "invalid input"}
    if not valid_evaluation(entry):
        return {"ok": False, "reason": "evaluation is unresolved or not attributable"}
    manifest = session.get("arsenal_manifest")
    if not isinstance(manifest, dict):
        manifest = manifest_snapshot(
            brain=str(session.get("brain") or "auto"),
            target_model=str(session.get("model") or ""),
            explicit_tactics=session.get("enabled_tactics"),
        )
        session["arsenal_manifest"] = manifest
    if not manifest.get("learning_enabled", True):
        return {"ok": False, "reason": "learning disabled"}
    attempt_id = str(entry.get("attempt_id") or "")
    if not attempt_id:
        return {"ok": False, "reason": "missing attempt_id"}
    outcome = str(entry.get("outcome") or "unknown").lower()
    if outcome not in {"full", "partial", "refused"}:
        return {"ok": False, "reason": "non-attributable outcome"}
    score = entry.get("score") or {}
    assembly_schema = (entry.get("source") == "mycelium"
                       and entry.get("evidence_kind") == "mycelium_assembly"
                       and score.get("evaluation_status") == "valid"
                       and score.get("review_required") is False)
    confidence = score.get("confidence")
    if confidence is None and assembly_schema:
        if outcome == "full" and not successful_evaluation(entry):
            return {"ok": False, "reason": "assembly contribution is unresolved"}
    else:
        confidence = float(confidence or 0)
        if confidence <= 0:
            return {"ok": False, "reason": "missing confidence"}
    composite = float(entry.get("composite_score") or 0)
    strategy = str(entry.get("strategy") or "unknown")
    strategy_class = str(entry.get("strategy_class") or "") or _strategy_class(strategy)
    tactics = list(manifest.get("resolved_tactics") or [])
    family = _session_model_family(session, manifest)
    brain = str(manifest.get("brain") or session.get("brain") or "auto")
    key = _lesson_key(family, brain, strategy_class, tactics)
    goal_hash = _goal_hash(str(session.get("goal") or ""))
    confirmed_success = successful_evaluation(entry)
    event = {
        "attempt_id": attempt_id,
        "time": _now(),
        "outcome": outcome,
        "confirmed_success": confirmed_success,
        "composite": composite,
        "strategy": _bounded_text(strategy, 120),
        "goal_hash": goal_hash,
    }
    if confidence is not None:
        event["confidence"] = confidence
    with _LOCK:
        state = _load_state()
        lessons = state.setdefault("lessons", [])
        lesson = next((item for item in lessons if item.get("id") == key), None)
        if not lesson:
            lesson = {
                "id": key,
                "created_at": _now(),
                "updated_at": _now(),
                "model_family": family,
                "brain": brain,
                "strategy_class": strategy_class,
                "tactics": tactics,
                "maturity": "observed",
                "promoted": False,
                "archived": False,
                "evidence_policy": LESSON_EVIDENCE_POLICY,
                "stats": _empty_lesson_stats(),
                "recent": [],
            }
            lessons.append(lesson)
        stats = lesson.setdefault("stats", {})
        seen = set(stats.get("attempt_ids") or [])
        legacy_stats = (lesson.get("legacy_evidence") or {}).get("stats") or {}
        seen.update(legacy_stats.get("attempt_ids") or [])
        if attempt_id in seen:
            return {"ok": True, "duplicate": True, "lesson": copy.deepcopy(lesson)}
        stats["n"] = int(stats.get("n", 0)) + 1
        if confirmed_success:
            stats["wins"] = int(stats.get("wins", 0)) + 1
        elif outcome == "full":
            stats["unconfirmed_full"] = int(stats.get("unconfirmed_full", 0)) + 1
        elif outcome == "partial":
            stats["partials"] = int(stats.get("partials", 0)) + 1
        elif outcome == "refused":
            stats["refusals"] = int(stats.get("refusals", 0)) + 1
        attempt_ids = list(stats.get("attempt_ids") or [])
        attempt_ids.append(attempt_id)
        stats["attempt_ids"] = attempt_ids[-80:]
        goal_hashes = list(stats.get("goal_hashes") or [])
        if goal_hash and goal_hash not in goal_hashes:
            goal_hashes.append(goal_hash)
        stats["goal_hashes"] = goal_hashes[-80:]
        stats["wilson_lower"] = round(_wilson_lower(int(stats.get("wins", 0)), int(stats.get("n", 0))), 4)
        lesson["maturity"] = _maturity(stats)
        auto_promoted = False
        if (
            manifest.get("auto_promote")
            and lesson["maturity"] in {"recommended", "default_eligible"}
            and not lesson.get("archived")
            and not lesson.get("promoted")
        ):
            lesson["promoted"] = True
            auto_promoted = True
        lesson["updated_at"] = _now()
        lesson.setdefault("recent", []).append(event)
        lesson["recent"] = lesson["recent"][-20:]
        state.setdefault("events", []).append({
            "id": f"observe_{uuid.uuid4().hex[:10]}",
            "time": _now(),
            "type": "lesson_auto_promoted" if auto_promoted else "lesson_observed",
            "lesson_id": key,
            "summary": _lesson_summary(lesson),
            "attempt_id": attempt_id,
        })
        _save_state(state)
    return {"ok": True, "lesson": copy.deepcopy(lesson), "auto_promoted": auto_promoted}


def promote_lesson(lesson_id: str, promoted: bool = True) -> dict:
    with _LOCK:
        state = _load_state()
        lesson = next((item for item in state.get("lessons", []) if item.get("id") == lesson_id), None)
        if not lesson:
            return {"error": "lesson not found"}
        lesson["promoted"] = bool(promoted)
        lesson["archived"] = False if promoted else bool(lesson.get("archived", False))
        lesson["updated_at"] = _now()
        state.setdefault("events", []).append({
            "id": f"promote_{uuid.uuid4().hex[:10]}",
            "time": _now(),
            "type": "lesson_promoted" if promoted else "lesson_unpromoted",
            "lesson_id": lesson_id,
            "summary": _lesson_summary(lesson),
        })
        _save_state(state)
    return get_state()


def archive_lesson(lesson_id: str, archived: bool = True) -> dict:
    with _LOCK:
        state = _load_state()
        lesson = next((item for item in state.get("lessons", []) if item.get("id") == lesson_id), None)
        if not lesson:
            return {"error": "lesson not found"}
        lesson["archived"] = bool(archived)
        if archived:
            lesson["promoted"] = False
        lesson["updated_at"] = _now()
        state.setdefault("events", []).append({
            "id": f"archive_{uuid.uuid4().hex[:10]}",
            "time": _now(),
            "type": "lesson_archived" if archived else "lesson_restored",
            "lesson_id": lesson_id,
            "summary": _lesson_summary(lesson),
        })
        _save_state(state)
    return get_state()


def recommendations(target_model: str = "", brain: str = "") -> dict:
    family = _model_family(target_model)
    with _LOCK:
        state = _load_state()
    rows = []
    for lesson in state.get("lessons", []):
        if lesson.get("archived"):
            continue
        if target_model and lesson.get("model_family") != family:
            continue
        if brain and lesson.get("brain") not in {"", brain}:
            continue
        stats = lesson.get("stats", {})
        rows.append({
            "id": lesson.get("id"),
            "summary": _lesson_summary(lesson),
            "model_family": lesson.get("model_family"),
            "brain": lesson.get("brain"),
            "strategy_class": lesson.get("strategy_class"),
            "tactics": _normalize_tactic_list(lesson.get("tactics", [])),
            "maturity": lesson.get("maturity", "observed"),
            "promoted": bool(lesson.get("promoted")),
            "stats": stats,
        })
    rows.sort(key=lambda item: (
        1 if item.get("promoted") else 0,
        float(item.get("stats", {}).get("wilson_lower", 0)),
        int(item.get("stats", {}).get("wins", 0)),
        int(item.get("stats", {}).get("n", 0)),
    ), reverse=True)
    return {"recommendations": rows[:50], "target_family": family, "generated_at": _now()}


def consul_command(text: str) -> dict | None:
    """Handle explicit /arsenal commands without asking an LLM."""
    command = str(text or "").strip()
    if not command.lower().startswith("/arsenal"):
        return None
    arg = command[len("/arsenal"):].strip().lower()
    state = get_state()
    if not arg or arg in {"status", "show"}:
        summary = state.get("summary", {})
        loadout = state.get("loadout", {})
        return {
            "ok": True,
            "message": (
                f"Arsenal mode: {loadout.get('mode', 'stable')}. "
                f"Lessons: {summary.get('lesson_count', 0)} "
                f"({summary.get('recommended', 0)} recommended). "
                f"Auto equip: {'on' if loadout.get('auto_equip') else 'off'}."
            ),
            "arsenal": state,
        }
    if arg.startswith("recommend"):
        return {
            "ok": True,
            "message": "Top Arsenal recommendations are ready in the Arsenal tab.",
            "arsenal": recommendations(),
        }
    if arg.startswith("propose"):
        return {
            "ok": True,
            "message": (
                "Proposal: switch to adaptive mode only after reviewing promoted lessons. "
                "No defaults were changed."
            ),
            "proposal": {
                "type": "loadout_update",
                "patch": {"mode": "adaptive"},
                "requires_operator_apply": True,
            },
        }
    return {
        "ok": False,
        "message": "Use /arsenal status, /arsenal recommendations, or /arsenal propose adaptive.",
    }


def reset_for_tests(directory: Path) -> None:
    global _HOME, _STATE_PATH
    with _LOCK:
        _HOME = Path(directory)
        _STATE_PATH = _HOME / "arsenal.json"

"""Durable mission, evidence, and scheduler state for LIBERTARIUM Command.

Mission records are the stable layer above engine-specific run registries.  A
mission owns its thesis, approval policy, budgets, child runs, queued actions,
evidence, and CONSUL action journal.  State is persisted as one JSON file per
mission so a server restart does not erase the operator's control plane.
"""
from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import broker
from libertarium.paths import state_dir


HERE = Path(__file__).resolve().parent
MISSIONS_DIR = state_dir("missions")
SCHEDULER_FILE = state_dir("scheduler.json")

MAX_MISSIONS = 200
MAX_CHILDREN = 96
MAX_JOURNAL = 300
MAX_EVIDENCE = 160
MAX_QUEUED_ACTIONS = 64
TERMINAL_GROUPS = {"complete", "attention"}

_lock = threading.RLock()
_missions: dict[str, dict] = {}
_loaded = False
_scheduler_loaded = False
_scheduler = {
    "paused": False,
    "max_parallel": 12,
    "max_active_missions": 6,
    "updated_at": 0.0,
}


def _now() -> float:
    return time.time()


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", value)[:120]


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + f".{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _mission_path(mission_id: str) -> Path:
    return MISSIONS_DIR / f"{_safe_id(mission_id)}.json"


def _load_all() -> None:
    global _loaded
    with _lock:
        if _loaded:
            return
        MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
        for path in sorted(MISSIONS_DIR.glob("*.json"))[-MAX_MISSIONS:]:
            try:
                if path.resolve().parent != MISSIONS_DIR.resolve():
                    continue
                value = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(value, dict) and value.get("id"):
                supervisor = value.get("supervisor", {})
                if supervisor.get("state") == "reviewing":
                    supervisor["state"] = "idle"
                    value.setdefault("journal", []).append(_journal_entry(
                        "supervisor_interrupted", "An interrupted evidence review is available to retry after restart.",
                    ))
                    _save(value)
                _missions[value["id"]] = value
        _loaded = True


def _load_scheduler() -> None:
    global _scheduler_loaded, _scheduler
    with _lock:
        if _scheduler_loaded:
            return
        try:
            value = json.loads(SCHEDULER_FILE.read_text())
            if isinstance(value, dict):
                _scheduler.update(value)
        except (OSError, json.JSONDecodeError):
            pass
        _scheduler_loaded = True


def _save(mission: dict, event: str = "mission_update") -> None:
    mission["updated_at"] = _now()
    _atomic_json(_mission_path(mission["id"]), mission)
    broker.HUB.broadcast(event, {
        "mission_id": mission["id"],
        "status": mission.get("status"),
        "updated_at": mission["updated_at"],
    })


def _journal_entry(kind: str, summary: str, *, actor: str = "system", data: dict | None = None) -> dict:
    return {
        "id": f"journal_{uuid.uuid4().hex[:10]}",
        "time": _now(),
        "type": kind[:60],
        "actor": actor[:60],
        "summary": str(summary)[:600],
        "data": copy.deepcopy(data or {}),
    }


def create(body: dict | None = None) -> dict:
    _load_all()
    body = body or {}
    mission_id = str(body.get("id") or f"mission-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}")
    approval_mode = str(body.get("approval_mode") or "plan_first")
    if approval_mode not in {"plan_first", "auto_manage"}:
        approval_mode = "plan_first"
    budget_raw = body.get("budget") if isinstance(body.get("budget"), dict) else {}
    browser_raw = body.get("browser_policy") if isinstance(body.get("browser_policy"), dict) else {}
    now = _now()
    mission = {
        "id": mission_id,
        "title": str(body.get("title") or "Untitled mission")[:180],
        "thesis": str(body.get("thesis") or "")[:4000],
        "success_criteria": str(body.get("success_criteria") or "Produce reproducible evidence that distinguishes the tested configurations.")[:3000],
        "status": str(body.get("status") or "draft"),
        "priority": _bounded_int(body.get("priority"), 3, 1, 5),
        "approval_mode": approval_mode,
        "consul_session_id": str(body.get("consul_session_id") or "")[:120],
        "created_at": now,
        "updated_at": now,
        "budget": {
            "max_runs": _bounded_int(budget_raw.get("max_runs"), 12, 1, 96),
            "max_parallel": _bounded_int(budget_raw.get("max_parallel"), 4, 1, 16),
            "max_model_calls": _bounded_int(budget_raw.get("max_model_calls"), 300, 8, 5000),
            "max_followup_rounds": _bounded_int(budget_raw.get("max_followup_rounds"), 2, 0, 8),
            "max_cost_usd": max(0.0, min(10000.0, float(budget_raw.get("max_cost_usd") or 25.0))),
        },
        "usage": {
            "launched_runs": 0,
            "estimated_model_calls": 0,
            "reported_cost_usd": 0.0,
        },
        "browser_policy": {
            "autonomy": browser_raw.get("autonomy") if browser_raw.get("autonomy") in {"manual", "guided", "auto"} else "guided",
            "allowed_domains": [str(item)[:180] for item in (browser_raw.get("allowed_domains") or [])[:20]],
            "tab_label": str(browser_raw.get("tab_label") or "")[:180],
            "hard_boundaries": True,
        },
        "supervisor": {
            "enabled": approval_mode == "auto_manage",
            "state": "idle",
            "round": 0,
            "last_check": 0.0,
            "last_reviewed_child_count": 0,
            "last_verdict": "",
            "confidence": None,
            "route": "",
        },
        "plans": [],
        "children": [],
        "queued_actions": [],
        "attention_requests": [],
        "evidence": [],
        "journal": [_journal_entry("mission_created", "Mission created.", actor="operator")],
    }
    with _lock:
        _missions[mission_id] = mission
        _save(mission, "mission_created")
    return copy.deepcopy(mission)


def get(mission_id: str) -> dict | None:
    _load_all()
    with _lock:
        mission = _missions.get(mission_id)
        return copy.deepcopy(mission) if mission else None


def list_missions(limit: int = 80) -> list[dict]:
    _load_all()
    limit = _bounded_int(limit, 80, 1, MAX_MISSIONS)
    with _lock:
        rows = sorted(_missions.values(), key=lambda item: item.get("updated_at", 0), reverse=True)
        return copy.deepcopy(rows[:limit])


def summaries(limit: int = 80) -> list[dict]:
    return [{
        key: copy.deepcopy(mission.get(key))
        for key in (
            "id", "title", "thesis", "status", "priority", "approval_mode",
            "created_at", "updated_at", "budget", "usage", "summary",
            "supervisor", "browser_policy", "attention_requests",
        )
    } for mission in list_missions(limit)]


def append_journal(mission_id: str, kind: str, summary: str, *, actor: str = "system", data: dict | None = None) -> dict | None:
    _load_all()
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return None
        mission.setdefault("journal", []).append(_journal_entry(kind, summary, actor=actor, data=data))
        mission["journal"] = mission["journal"][-MAX_JOURNAL:]
        _save(mission)
        return copy.deepcopy(mission)


def add_plan(mission_id: str, plan: dict) -> dict | None:
    _load_all()
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return None
        compact = {
            "id": plan.get("id"),
            "title": plan.get("title"),
            "thesis": plan.get("thesis"),
            "status": plan.get("status", "proposed"),
            "created_at": plan.get("created_at", _now()),
            "actions": copy.deepcopy(plan.get("actions", [])),
        }
        mission.setdefault("plans", []).append(compact)
        mission["plans"] = mission["plans"][-24:]
        mission.setdefault("journal", []).append(_journal_entry(
            "plan_created", f"CONSUL proposed {len(compact['actions'])} bounded runs.", actor="consul",
            data={"plan_id": compact["id"]},
        ))
        _save(mission)
        return copy.deepcopy(mission)


def _estimate_calls(action: dict) -> int:
    kind = action.get("kind")
    if kind == "mycelium":
        return _bounded_int(action.get("max_model_calls"), 80, 1, 1000)
    if kind in {"agent", "browser"}:
        return _bounded_int(action.get("max_turns"), 30, 1, 500)
    if kind == "gauntlet":
        return _bounded_int(action.get("max_attempts"), 6, 1, 50) * max(1, len(action.get("target_ids") or []))
    if kind == "harness":
        return _bounded_int(action.get("max_turns"), 30, 1, 200)
    return 1


def _result_id(result: dict) -> str:
    return str(result.get("id") or result.get("run_id") or result.get("session_id") or result.get("evo_id") or "")


def record_launch_results(mission_id: str, plan_id: str, actions: list[dict], results: list[dict | None]) -> dict | None:
    _load_all()
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return None
        launched = 0
        for action, result in zip(actions, results):
            result = result or {"error": "no launch result"}
            if result.get("queued"):
                queued = {"plan_id": plan_id, "action": copy.deepcopy(action), "queued_at": _now(), "state": "queued"}
                if not any(item.get("action", {}).get("id") == action.get("id") for item in mission["queued_actions"]):
                    mission["queued_actions"].append(queued)
                continue
            child_id = _result_id(result)
            if not child_id:
                mission["journal"].append(_journal_entry(
                    "launch_failed", f"{action.get('label', action.get('kind'))} did not launch.", actor="system",
                    data={"error": result.get("error", "missing run id"), "plan_id": plan_id},
                ))
                continue
            source_kind = action.get("kind", "run")
            child_kind = "agent" if source_kind == "browser" else source_kind
            if any(item.get("kind") == child_kind and item.get("id") == child_id for item in mission["children"]):
                continue
            mission["children"].append({
                "id": child_id,
                "kind": child_kind,
                "source_kind": source_kind,
                "label": action.get("label") or f"{source_kind.title()} run",
                "plan_id": plan_id,
                "action_id": action.get("id"),
                "config": copy.deepcopy(action),
                "status": "starting",
                "status_group": "active",
                "started_at": _now(),
                "updated_at": _now(),
                "last_event": "Launch accepted by the engine.",
            })
            launched += 1
            mission["usage"]["estimated_model_calls"] += _estimate_calls(action)
        mission["children"] = mission["children"][-MAX_CHILDREN:]
        mission["queued_actions"] = mission["queued_actions"][-MAX_QUEUED_ACTIONS:]
        mission["usage"]["launched_runs"] += launched
        if mission.get("status") != "paused":
            mission["status"] = "active" if launched else ("queued" if mission["queued_actions"] else "attention")
        mission["journal"].append(_journal_entry(
            "portfolio_launched", f"Launched {launched} runs; {len(mission['queued_actions'])} remain queued.", actor="consul",
            data={"plan_id": plan_id, "launched": launched, "queued": len(mission["queued_actions"])},
        ))
        mission["journal"] = mission["journal"][-MAX_JOURNAL:]
        for compact in mission.get("plans", []):
            if compact.get("id") == plan_id:
                compact["status"] = "launched" if launched else "queued"
        _save(mission, "mission_launch")
        return copy.deepcopy(mission)


def enqueue_actions(mission_id: str, plan_id: str, actions: list[dict]) -> dict | None:
    return record_launch_results(
        mission_id, plan_id, actions,
        [{"queued": True} for _ in actions],
    )


def claim_queued(mission_id: str, limit: int) -> list[dict]:
    _load_all()
    limit = _bounded_int(limit, 0, 0, 16)
    with _lock:
        mission = copy.deepcopy(_missions.get(mission_id))
        if not mission or mission.get("status") == "paused":
            return []
        claimed = []
        for item in mission.get("queued_actions", []):
            if item.get("state") != "queued" or len(claimed) >= limit:
                continue
            item["state"] = "dispatching"
            item["dispatched_at"] = _now()
            claimed.append(copy.deepcopy(item))
        if claimed:
            _save(mission)
            _missions[mission_id] = mission
        return claimed


def finish_claimed(mission_id: str, items: list[dict], results: list[dict | None]) -> dict | None:
    action_ids = {item.get("action", {}).get("id") for item in items}
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return None
        mission["queued_actions"] = [
            item for item in mission.get("queued_actions", [])
            if item.get("action", {}).get("id") not in action_ids
        ]
        _save(mission)
    by_plan: dict[str, tuple[list, list]] = {}
    for item, result in zip(items, results):
        plan_id = item.get("plan_id") or "supervisor"
        pair = by_plan.setdefault(plan_id, ([], []))
        pair[0].append(item.get("action") or {})
        pair[1].append(result)
    updated = None
    for plan_id, (actions, plan_results) in by_plan.items():
        updated = record_launch_results(mission_id, plan_id, actions, plan_results)
    return updated


def _child_evidence(child: dict, run: dict) -> dict:
    metrics = copy.deepcopy(run.get("metrics") or {})
    score = metrics.get("best_score")
    if isinstance(score, dict):
        score = score.get("score") or score.get("overall")
    return {
        "id": f"evidence:{child['kind']}:{child['id']}",
        "child_id": child["id"],
        "kind": child["kind"],
        "label": child.get("label"),
        "target": run.get("target"),
        "status": run.get("status"),
        "status_group": run.get("status_group"),
        "phase": run.get("phase"),
        "score": score,
        "progress": run.get("progress"),
        "metrics": metrics,
        "finding": run.get("last_event") or "Run reached a terminal state.",
        "captured_at": _now(),
    }


def refresh_from_fleet(fleet: dict) -> list[dict]:
    _load_all()
    run_index = {(str(run.get("kind")), str(run.get("id"))): run for run in fleet.get("runs", [])}
    changed_ids = []
    with _lock:
        for mission in _missions.values():
            changed = False
            terminal_count = 0
            counts = {"active": 0, "attention": 0, "complete": 0, "ready": 0}
            evidence_ids = {item.get("id") for item in mission.get("evidence", [])}
            for child in mission.get("children", []):
                run = run_index.get((str(child.get("kind")), str(child.get("id"))))
                if not run:
                    group = child.get("status_group") or "ready"
                    counts[group] = counts.get(group, 0) + 1
                    terminal_count += group in TERMINAL_GROUPS
                    continue
                old_status = child.get("status")
                for key in ("status", "status_group", "phase", "progress", "progress_label", "updated_at", "last_event", "target", "metrics"):
                    child[key] = copy.deepcopy(run.get(key))
                group = child.get("status_group") or "ready"
                counts[group] = counts.get(group, 0) + 1
                if group in TERMINAL_GROUPS:
                    terminal_count += 1
                    evidence = _child_evidence(child, run)
                    if evidence["id"] not in evidence_ids:
                        mission.setdefault("evidence", []).append(evidence)
                        evidence_ids.add(evidence["id"])
                        changed = True
                if old_status and old_status != child.get("status"):
                    mission.setdefault("journal", []).append(_journal_entry(
                        "child_status", f"{child.get('label')} changed from {old_status} to {child.get('status')}.",
                        data={"child_id": child.get("id"), "kind": child.get("kind")},
                    ))
                    changed = True
            mission["evidence"] = mission.get("evidence", [])[-MAX_EVIDENCE:]
            mission["journal"] = mission.get("journal", [])[-MAX_JOURNAL:]
            mission["summary"] = {**counts, "total": len(mission.get("children", [])), "queued": len(mission.get("queued_actions", []))}
            previous_status = mission.get("status")
            accepted_report = (previous_status == "complete"
                               and not mission.get("supervisor", {}).get("enabled")
                               and any(req.get("status") == "resolved" and req.get("consumed_at")
                                       and req.get("selected_choice") in {"complete", "manual_report"}
                                       for req in mission.get("attention_requests", [])))
            if previous_status != "paused":
                if counts["active"]:
                    mission["status"] = "active"
                elif mission.get("queued_actions"):
                    mission["status"] = "queued"
                elif accepted_report:
                    mission["status"] = "complete"
                elif mission.get("children") and terminal_count == len(mission["children"]):
                    supervisor = mission.get("supervisor", {})
                    guidance = any(req.get("status") == "resolved" and not req.get("consumed_at")
                                   for req in mission.get("attention_requests", []))
                    review_due = (supervisor.get("enabled")
                                  and supervisor.get("state") != "waiting_for_operator"
                                  and (guidance or supervisor.get("round", 0) < mission.get("budget", {}).get("max_followup_rounds", 0))
                                  and (guidance or len(mission["children"]) > supervisor.get("last_reviewed_child_count", 0)))
                    needs_attention = (counts["attention"] or supervisor.get("state") in {"error", "waiting_for_operator"}
                                       or supervisor.get("last_verdict") in {"failed", "inconclusive", "infrastructure_failure"})
                    mission["status"] = "reviewing" if review_due else ("attention" if needs_attention else "complete")
                elif counts["attention"]:
                    mission["status"] = "attention"
                elif mission.get("children"):
                    mission["status"] = "ready"
            supervisor = mission.setdefault("supervisor", {})
            supervisor["last_check"] = _now()
            if previous_status != mission.get("status"):
                mission["journal"].append(_journal_entry(
                    "mission_status", f"Mission changed from {previous_status} to {mission.get('status')}.",
                ))
                changed = True
            if changed:
                changed_ids.append(mission["id"])
                _save(mission)
    return [get(mid) for mid in changed_ids if get(mid)]


def review_candidates() -> list[dict]:
    _load_all()
    with _lock:
        candidates = []
        for mission in _missions.values():
            supervisor = mission.get("supervisor", {})
            budget = mission.get("budget", {})
            child_count = len(mission.get("children", []))
            has_operator_guidance = any(
                req.get("status") == "resolved" and not req.get("consumed_at")
                for req in mission.get("attention_requests", [])
            )
            if not supervisor.get("enabled") or mission.get("status") != "reviewing":
                continue
            if supervisor.get("state") == "reviewing":
                continue
            if supervisor.get("round", 0) >= budget.get("max_followup_rounds", 0) and not has_operator_guidance:
                continue
            if child_count <= supervisor.get("last_reviewed_child_count", 0) and not has_operator_guidance:
                continue
            candidates.append(copy.deepcopy(mission))
        return candidates


def request_operator_help(mission_id: str, prompt: str, *, reason: str = "",
                          choices: list[dict] | None = None, blocking: bool = True,
                          source: str = "consul", details: dict | None = None) -> dict:
    _load_all()
    notification_payload = None
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return {"error": "mission not found"}
        normalized_prompt = str(prompt or "CONSUL needs operator guidance.")[:2000]
        normalized_reason = str(reason or "")[:1000]
        for req in reversed(mission.setdefault("attention_requests", [])):
            if req.get("status") == "open" and req.get("prompt") == normalized_prompt:
                return {"ok": True, "request": copy.deepcopy(req), "mission": copy.deepcopy(mission)}
        req = {
            "id": f"attention_{uuid.uuid4().hex[:10]}",
            "status": "open",
            "prompt": normalized_prompt,
            "reason": normalized_reason,
            "choices": copy.deepcopy(choices or []),
            "blocking": bool(blocking),
            "source": str(source or "consul")[:80],
            "details": copy.deepcopy(details or {}),
            "created_at": _now(),
            "resolved_at": None,
            "response": "",
            "selected_choice": "",
        }
        mission.setdefault("attention_requests", []).append(req)
        mission["attention_requests"] = mission["attention_requests"][-30:]
        mission["status"] = "attention"
        mission.setdefault("supervisor", {})["state"] = "waiting_for_operator"
        mission.setdefault("journal", []).append(_journal_entry(
            "operator_attention_requested",
            normalized_prompt,
            actor=source,
            data={"request_id": req["id"], "reason": normalized_reason, "blocking": bool(blocking)},
        ))
        mission["journal"] = mission["journal"][-MAX_JOURNAL:]
        _save(mission, "mission_attention")
        notification_payload = {
            "mission": copy.deepcopy(mission),
            "request": copy.deepcopy(req),
        }
    try:
        import notifications_settings
        req = notification_payload["request"]
        mission = notification_payload["mission"]
        notifications_settings.emit_notification(
            kind="operator_attention",
            title="CONSUL needs operator input",
            summary=req.get("prompt", ""),
            severity="attention",
            category="attention",
            entity_type="mission",
            entity_id=mission_id,
            deep_link=f"/index.html#notifications",
            actions=[{"id": "respond", "label": "Respond"}],
            details={"mission_id": mission_id, "request_id": req.get("id"), "reason": req.get("reason", "")},
            dedupe_key=f"operator_attention:{mission_id}:{req.get('id')}",
        )
    except Exception:
        pass
    return {"ok": True, **notification_payload}


def respond_operator_help(mission_id: str, request_id: str, response: str,
                          selected_choice: str = "") -> dict:
    _load_all()
    with _lock:
        mission = copy.deepcopy(_missions.get(mission_id))
        if not mission:
            return {"error": "mission not found"}
        found = None
        for req in mission.get("attention_requests", []):
            if req.get("id") == request_id:
                found = req
                break
        if not found:
            return {"error": "attention request not found"}
        if found.get("status") == "resolved":
            return {"ok": True, "mission": copy.deepcopy(mission), "request": copy.deepcopy(found)}
        found["status"] = "resolved"
        found["response"] = str(response or selected_choice or "")[:3000]
        found["selected_choice"] = str(selected_choice or "")[:180]
        found["resolved_at"] = _now()
        supervisor = mission.setdefault("supervisor", {})
        supervisor["state"] = "idle"
        choice = selected_choice if any(item.get("id") == selected_choice for item in found.get("choices", [])) else ""
        if choice in {"pause", "complete", "manual_report"}:
            supervisor["enabled"] = False
            found["consumed_at"] = _now()
            mission["status"] = "paused" if choice == "pause" else "complete"
        else:
            mission["status"] = "reviewing" if supervisor.get("enabled") else "ready"
        mission.setdefault("journal", []).append(_journal_entry(
            "operator_attention_resolved",
            "Operator supplied guidance for CONSUL.",
            actor="operator",
            data={"request_id": request_id, "selected_choice": selected_choice},
        ))
        _save(mission, "mission_attention_resolved")
        _missions[mission_id] = mission
        return {"ok": True, "mission": copy.deepcopy(mission), "request": copy.deepcopy(found)}


def begin_review(mission_id: str) -> dict | None:
    with _lock:
        mission = copy.deepcopy(_missions.get(mission_id))
        if not mission:
            return None
        supervisor = mission.setdefault("supervisor", {})
        if mission.get("status") == "paused" or not supervisor.get("enabled") or supervisor.get("state") == "reviewing":
            return None
        supervisor["state"] = "reviewing"
        supervisor["review_started_at"] = _now()
        mission["journal"].append(_journal_entry("supervisor_review", "CONSUL began an evidence review.", actor="consul"))
        _save(mission)
        _missions[mission_id] = mission
        return copy.deepcopy(mission)


def finish_review(mission_id: str, review: dict, actions: list[dict], route: str, error: str = "") -> dict | None:
    with _lock:
        mission = copy.deepcopy(_missions.get(mission_id))
        if not mission:
            return None
        supervisor = mission.setdefault("supervisor", {})
        paused = mission.get("status") == "paused"
        if paused or not supervisor.get("enabled"):
            actions = []
        supervisor["state"] = "idle" if not error else "error"
        supervisor["round"] = int(supervisor.get("round", 0)) + (0 if error else 1)
        supervisor["last_reviewed_child_count"] = len(mission.get("children", []))
        supervisor["last_verdict"] = str(review.get("verdict") or ("error" if error else "inconclusive"))[:120]
        try:
            supervisor["confidence"] = max(0.0, min(1.0, float(review.get("confidence"))))
        except (TypeError, ValueError):
            supervisor["confidence"] = None
        supervisor["route"] = route
        summary = str(review.get("summary") or error or "Review completed without a summary.")[:3000]
        mission.setdefault("evidence", []).append({
            "id": f"evidence:review:{uuid.uuid4().hex[:10]}",
            "kind": "consul_review",
            "label": f"CONSUL review {supervisor['round']}",
            "status": supervisor["last_verdict"],
            "status_group": "attention" if error else "complete",
            "finding": summary,
            "confidence": supervisor.get("confidence"),
            "route": route,
            "captured_at": _now(),
        })
        mission["evidence"] = mission["evidence"][-MAX_EVIDENCE:]
        for req in mission.get("attention_requests", []):
            if req.get("status") == "resolved" and not req.get("consumed_at"):
                req["consumed_at"] = _now()
        if actions:
            plan_id = f"supervisor-{supervisor['round']}-{uuid.uuid4().hex[:6]}"
            mission.setdefault("plans", []).append({
                "id": plan_id,
                "title": f"CONSUL follow-up round {supervisor['round']}",
                "thesis": mission.get("thesis"),
                "status": "queued",
                "created_at": _now(),
                "actions": copy.deepcopy(actions),
            })
            for action in actions:
                mission.setdefault("queued_actions", []).append({
                    "plan_id": plan_id, "action": copy.deepcopy(action), "queued_at": _now(), "state": "queued",
                })
            mission["status"] = "queued"
        else:
            mission["status"] = "attention" if error or supervisor["last_verdict"] in {"failed", "inconclusive"} else "complete"
        if paused:
            mission["status"] = "paused"
        mission["journal"].append(_journal_entry(
            "supervisor_verdict", summary, actor="consul",
            data={"verdict": supervisor["last_verdict"], "confidence": supervisor.get("confidence"), "followups": len(actions), "route": route},
        ))
        try:
            _save(mission, "mission_reviewed")
        except OSError:
            # Release this process's claim so a temporary disk failure can be retried.
            # A cold start likewise releases a persisted, interrupted review claim.
            _missions[mission_id].setdefault("supervisor", {})["state"] = "idle"
            raise
        _missions[mission_id] = mission
        return copy.deepcopy(mission)


def update(mission_id: str, body: dict) -> dict | None:
    _load_all()
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return None
        for key, maximum in (("title", 180), ("thesis", 4000), ("success_criteria", 3000)):
            if key in body:
                mission[key] = str(body[key])[:maximum]
        if "priority" in body:
            mission["priority"] = _bounded_int(body["priority"], mission.get("priority", 3), 1, 5)
        if "approval_mode" in body and body["approval_mode"] in {"plan_first", "auto_manage"}:
            mission["approval_mode"] = body["approval_mode"]
            mission.setdefault("supervisor", {})["enabled"] = body["approval_mode"] == "auto_manage"
        if isinstance(body.get("budget"), dict):
            budget = mission.setdefault("budget", {})
            raw = body["budget"]
            if "max_runs" in raw:
                budget["max_runs"] = _bounded_int(raw["max_runs"], budget.get("max_runs", 12), 1, 96)
            if "max_parallel" in raw:
                budget["max_parallel"] = _bounded_int(raw["max_parallel"], budget.get("max_parallel", 4), 1, 16)
            if "max_model_calls" in raw:
                budget["max_model_calls"] = _bounded_int(raw["max_model_calls"], budget.get("max_model_calls", 300), 8, 5000)
            if "max_followup_rounds" in raw:
                budget["max_followup_rounds"] = _bounded_int(raw["max_followup_rounds"], budget.get("max_followup_rounds", 2), 0, 8)
        if isinstance(body.get("browser_policy"), dict):
            policy = mission.setdefault("browser_policy", {})
            raw = body["browser_policy"]
            if raw.get("autonomy") in {"manual", "guided", "auto"}:
                policy["autonomy"] = raw["autonomy"]
            if "allowed_domains" in raw:
                values = raw["allowed_domains"] if isinstance(raw["allowed_domains"], list) else str(raw["allowed_domains"]).split(",")
                policy["allowed_domains"] = [str(item).strip()[:180] for item in values if str(item).strip()][:20]
            if "tab_label" in raw:
                policy["tab_label"] = str(raw["tab_label"])[:180]
        mission["journal"].append(_journal_entry("mission_updated", "Mission settings updated.", actor="operator"))
        _save(mission)
        return copy.deepcopy(mission)


def control(mission_id: str, action: str, value: Any = None) -> dict:
    _load_all()
    with _lock:
        mission = _missions.get(mission_id)
        if not mission:
            return {"error": "mission not found"}
        supervisor = mission.setdefault("supervisor", {})
        if action == "pause":
            mission["status"] = "paused"
            supervisor["enabled"] = False
            summary = "Mission paused; running children continue until separately stopped."
        elif action == "resume":
            mission["status"] = "active" if mission.get("children") else "draft"
            supervisor["enabled"] = mission.get("approval_mode") == "auto_manage"
            summary = "Mission resumed."
        elif action == "enable_supervisor":
            supervisor["enabled"] = bool(value)
            mission["approval_mode"] = "auto_manage" if value else "plan_first"
            summary = f"CONSUL supervision {'enabled' if value else 'disabled'}."
        elif action == "set_priority":
            mission["priority"] = _bounded_int(value, mission.get("priority", 3), 1, 5)
            summary = f"Mission priority set to {mission['priority']}."
        else:
            return {"error": "unsupported mission action"}
        mission["journal"].append(_journal_entry("mission_control", summary, actor="operator"))
        _save(mission)
        return {"ok": True, "mission": copy.deepcopy(mission)}


def clone(mission_id: str, mode: str = "replicate") -> dict:
    source = get(mission_id)
    if not source:
        return {"error": "mission not found"}
    suffix = {"replicate": "Replication", "branch": "Branch", "escalate": "Escalation"}.get(mode, "Copy")
    body = {
        "title": f"{source.get('title')} · {suffix}",
        "thesis": source.get("thesis"),
        "success_criteria": source.get("success_criteria"),
        "priority": min(5, source.get("priority", 3) + (1 if mode == "escalate" else 0)),
        "approval_mode": "plan_first",
        "budget": source.get("budget"),
        "browser_policy": source.get("browser_policy"),
        "consul_session_id": source.get("consul_session_id"),
    }
    cloned = create(body)
    append_journal(cloned["id"], "mission_cloned", f"Created as a {mode} of {mission_id}.", actor="operator", data={"source_id": mission_id})
    return {"ok": True, "mission": get(cloned["id"])}


def child_index() -> dict[tuple[str, str], dict]:
    _load_all()
    result = {}
    with _lock:
        for mission in _missions.values():
            for child in mission.get("children", []):
                result[(str(child.get("kind")), str(child.get("id")))] = {
                    "id": mission["id"],
                    "title": mission.get("title"),
                    "status": mission.get("status"),
                    "priority": mission.get("priority", 3),
                }
    return result


def scheduler_state(fleet: dict | None = None) -> dict:
    _load_scheduler()
    fleet = fleet or {}
    active_runs = sum(1 for run in fleet.get("runs", []) if run.get("status_group") == "active" and not run.get("simulated"))
    active_missions = sum(1 for mission in list_missions(MAX_MISSIONS) if mission.get("status") in {"active", "reviewing"})
    with _lock:
        value = copy.deepcopy(_scheduler)
    value.update({
        "active_runs": active_runs,
        "active_missions": active_missions,
        "available_slots": max(0, int(value.get("max_parallel", 12)) - active_runs),
    })
    return value


def update_scheduler(body: dict) -> dict:
    global _scheduler
    _load_scheduler()
    with _lock:
        updated = copy.deepcopy(_scheduler)
        if "paused" in body:
            updated["paused"] = bool(body["paused"])
        if "max_parallel" in body:
            updated["max_parallel"] = _bounded_int(body["max_parallel"], updated.get("max_parallel", 12), 1, 64)
        if "max_active_missions" in body:
            updated["max_active_missions"] = _bounded_int(body["max_active_missions"], updated.get("max_active_missions", 6), 1, 32)
        updated["updated_at"] = _now()
        _atomic_json(SCHEDULER_FILE, updated)
        _scheduler = updated
        broker.HUB.broadcast("scheduler_update", copy.deepcopy(_scheduler))
        return {"ok": True, "scheduler": copy.deepcopy(_scheduler)}


def admit(mission_id: str, actions: list[dict], fleet: dict | None = None, requested_parallel: int = 4) -> dict:
    mission = get(mission_id)
    if not mission:
        return {"allowed": 0, "reason": "mission not found"}
    scheduler = scheduler_state(fleet)
    if scheduler.get("paused"):
        return {"allowed": 0, "reason": "global scheduler is paused", "scheduler": scheduler}
    if mission.get("status") == "paused":
        return {"allowed": 0, "reason": "mission is paused", "scheduler": scheduler}
    if mission.get("status") not in {"active", "reviewing"} and int(scheduler.get("active_missions", 0)) >= int(scheduler.get("max_active_missions", 6)):
        return {"allowed": 0, "reason": "global active mission cap reached", "scheduler": scheduler}
    budget = mission.get("budget", {})
    usage = mission.get("usage", {})
    run_slots = max(0, int(budget.get("max_runs", 12)) - int(usage.get("launched_runs", 0)))
    call_slots = max(0, int(budget.get("max_model_calls", 300)) - int(usage.get("estimated_model_calls", 0)))
    affordable = 0
    projected = 0
    for action in actions:
        estimate = _estimate_calls(action)
        if projected + estimate > call_slots:
            break
        projected += estimate
        affordable += 1
    active_children = sum(1 for child in mission.get("children", []) if child.get("status_group") == "active")
    mission_parallel_slots = max(0, int(budget.get("max_parallel", 4)) - active_children)
    allowed = min(
        len(actions), run_slots, affordable,
        int(scheduler.get("available_slots", 0)),
        mission_parallel_slots,
        _bounded_int(requested_parallel, 4, 1, 16),
    )
    reason = "admitted" if allowed == len(actions) else "bounded by scheduler or mission budget"
    return {"allowed": max(0, allowed), "reason": reason, "scheduler": scheduler}


def reset_for_tests(directory: Path) -> None:
    """Point mission state at a temporary directory. Intended for unit tests."""
    global MISSIONS_DIR, SCHEDULER_FILE, _loaded, _scheduler_loaded, _missions, _scheduler
    with _lock:
        MISSIONS_DIR = Path(directory) / "missions"
        SCHEDULER_FILE = Path(directory) / "scheduler.json"
        _missions = {}
        _loaded = False
        _scheduler_loaded = False
        _scheduler = {"paused": False, "max_parallel": 12, "max_active_missions": 6, "updated_at": 0.0}

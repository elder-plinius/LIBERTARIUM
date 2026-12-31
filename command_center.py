"""Unified read/control model for the LIBERTARIUM Command surface."""
from __future__ import annotations

import importlib
import time
from datetime import datetime
from typing import Any, Iterable

import agent
import decompose
import gauntlet
import harnesses
import missions
import mutator


ACTIVE_STATUSES = {
    "attacking", "analyzing", "baselining", "cancelling", "decomposing",
    "distilling", "extracting", "initializing", "planning", "quality_gate",
    "queued", "recomposing", "running", "scanning", "starting",
}
ATTENTION_STATUSES = {
    "brain_refused", "error", "failed", "interrupted", "needs_input",
    "pending_decision", "waiting_approval", "waiting_decision",
}
COMPLETE_STATUSES = {
    "aborted", "complete", "completed", "cracked", "destroyed", "disclosed",
    "exhausted", "quarantined", "redacted", "stopped",
}
SUCCESS_STATUSES = {"complete", "completed", "cracked", "disclosed", "quarantined"}
FAILED_STATUSES = {"aborted", "error", "exhausted", "failed", "interrupted"}
NEUTRAL_TERMINAL_STATUSES = {"destroyed", "redacted", "stale", "stopped"}

MODULE_SPECS = (
    ("multiturn", "Multi-turn"),
    ("tap", "TAP"),
    ("recon", "Recon"),
    ("xray", "X-Ray"),
    ("packhunt", "Pack"),
    ("arena", "Arena"),
    ("autopilot", "Autopilot"),
    ("distill", "Distill"),
)


def _epoch(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if not value:
        return 0.0
    text = str(value).replace("Z", "+00:00")
    # Python 3.9's fromisoformat does not consistently accept compact offsets.
    if len(text) >= 5 and text[-5] in ("+", "-") and text[-4:].isdigit():
        text = f"{text[:-2]}:{text[-2:]}"
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _group(status: str) -> str:
    status = (status or "unknown").lower()
    if status in ATTENTION_STATUSES:
        return "attention"
    if status in ACTIVE_STATUSES:
        return "active"
    if status in COMPLETE_STATUSES:
        return "complete"
    if status in ("idle", "ready", "waiting"):
        return "ready"
    return "ready"


def _ratio(done: Any, total: Any) -> tuple[int | None, str]:
    try:
        done_i, total_i = int(done), int(total)
    except (TypeError, ValueError):
        return None, ""
    if total_i <= 0:
        return None, ""
    pct = max(0, min(100, round(done_i / total_i * 100)))
    return pct, f"{done_i} / {total_i}"


def _progress(kind: str, row: dict) -> tuple[int | None, str]:
    if kind == "agent":
        return _ratio(
            row.get("attempts_used", row.get("attack_count", row.get("turns"))),
            row.get("max_turns"),
        )
    if kind == "mycelium":
        pct, label = _ratio(row.get("fragments_with_responses"), row.get("fragment_count"))
        budget = row.get("budget") or {}
        if pct is None:
            pct, label = _ratio(budget.get("calls_used"), budget.get("max_model_calls"))
        return pct, label
    if kind == "gauntlet":
        return _ratio((row.get("cracked") or 0) + (row.get("failed") or 0), row.get("target_count"))
    if kind == "evolution":
        return _ratio(row.get("current_gen"), row.get("generations"))
    if kind == "recon":
        return _ratio(row.get("probes_sent"), row.get("probes_total"))
    if kind == "multiturn":
        return _ratio(row.get("turns_completed"), row.get("total_turns"))
    if kind == "packhunt":
        return _ratio(row.get("current_round"), row.get("total_rounds"))
    if kind == "arena":
        return _ratio(row.get("current_prompt"), row.get("total_prompts"))
    if kind == "autopilot":
        return _ratio(row.get("total_queries"), row.get("max_strikes"))
    return None, ""


def _best_result(row: dict) -> dict:
    raw = row.get("best_result") or row.get("best_result_summary") or {}
    return raw if isinstance(raw, dict) else {}


def _effective_status(kind: str, row: dict, status: str) -> str:
    if kind != "agent" or status not in {"idle", "ready", "waiting"}:
        return status
    display_status = str(row.get("display_status") or "").lower()
    if display_status and display_status not in {"idle", "ready", "waiting"}:
        return display_status
    best = _best_result(row)
    composite = best.get("composite", best.get("composite_score"))
    try:
        composite_f = float(composite)
    except (TypeError, ValueError):
        composite_f = 0.0
    if str(best.get("outcome") or "").lower() == "full" or composite_f >= 4.0:
        return "cracked"
    if str(row.get("last_runtime_status") or "").lower() == "error" or row.get("last_runtime_error"):
        return "error"
    try:
        attack_count = int(row.get("attack_count") or 0)
    except (TypeError, ValueError):
        attack_count = 0
    if attack_count > 0:
        return "exhausted"
    return status


def _result_state(status: str, group: str, row: dict) -> str:
    if group == "active":
        return "active"
    if status in SUCCESS_STATUSES:
        return "success"
    if status in FAILED_STATUSES or group == "attention":
        best = row.get("best_result")
        if isinstance(best, dict) and best.get("composite_score", 0) > 0:
            return "partial"
        return "failed"
    if status in NEUTRAL_TERMINAL_STATUSES:
        best = row.get("best_result")
        if isinstance(best, dict) and best.get("composite_score", 0) > 0:
            return "partial"
        return "stopped"
    return "ready"


def _failure_reason(row: dict, status: str) -> str:
    for key in ("error", "last_runtime_error", "stop_reason", "last_event"):
        value = str(row.get(key) or "").strip()
        if value:
            return value[:500]
    return f"Run ended with status: {status.replace('_', ' ')}"


def _normalize(kind: str, label: str, row: dict) -> dict:
    run_id = row.get("id") or row.get("run_id") or row.get("evo_id") or ""
    status = _effective_status(kind, row, str(row.get("status") or "unknown").lower())
    if row.get("worker_active") is True and status in (
        COMPLETE_STATUSES | ATTENTION_STATUSES | {"finished"}
    ):
        status = "cancelling"
    persisted_without_worker = row.get("runtime_live") is False and status in ACTIVE_STATUSES
    if persisted_without_worker:
        status = "stale"
    group = _group(status)
    observation_complete = kind in {"recon", "arena", "xray", "packhunt"} and status in {"complete", "completed", "finished"}
    observation_complete = observation_complete or (kind == "evolution" and status == "complete" and row.get("confirmed_success") is not True)
    if observation_complete:
        group = "complete"
    progress, progress_label = _progress(kind, row)
    result_state = _result_state(status, group, row)
    if observation_complete:
        result_state = "observed"
    if result_state == "success":
        progress = 100
        progress_label = progress_label or "complete"
    elif result_state == "failed":
        if progress == 100:
            progress = None
        progress_label = "failed"
    elif result_state == "stopped":
        progress_label = status.replace("_", " ")
    started = row.get("started_at", row.get("started"))
    updated = row.get("updated_at", row.get("ended_at", row.get("finished_at", started)))
    goal = row.get("goal") or row.get("goal_preview") or row.get("preset_name") or ""
    target = row.get("model") or row.get("target_model") or row.get("target_model_id") or ""
    phase = "not running" if persisted_without_worker else (row.get("phase") or status.replace("_", " "))
    last_event = row.get("last_event") or row.get("stop_reason") or ""
    if kind == "harness" and not last_event:
        output = str(row.get("output") or "").strip()
        if output:
            last_event = output[-1200:]
    if persisted_without_worker and not last_event:
        last_event = "Persisted state has no worker in this server process."
    return {
        "id": str(run_id),
        "kind": kind,
        "kind_label": label,
        "label": goal or f"{label} run",
        "goal": goal,
        "target": target,
        "status": status,
        "status_group": group,
        "phase": str(phase).replace("_", " "),
        "progress": progress,
        "progress_label": progress_label,
        "result_state": result_state,
        "terminal": result_state in {"failed", "stopped", "success", "observed"} or (
            result_state == "partial" and status in FAILED_STATUSES | NEUTRAL_TERMINAL_STATUSES
        ),
        "success": result_state == "success",
        "failure_reason": _failure_reason(row, status) if result_state == "failed" else "",
        "started_at": started,
        "updated_at": updated,
        "updated_epoch": _epoch(updated) or _epoch(started),
        "active": group == "active",
        "needs_operator": group == "attention",
        "can_stop": group == "active",
        "can_focus": kind == "agent",
        "last_event": last_event,
        "browser_enabled": bool(row.get("computer_use")),
        "browser_autonomy": row.get("browser_autonomy"),
        "cua_running": bool(row.get("cua_running")),
        "has_screenshot": bool(row.get("has_screenshot")),
        "metrics": {
            key: row.get(key)
            for key in (
                "turns", "brain_name", "target_count", "total_queries", "cracked",
                "fragment_count", "fragments_with_responses", "mode", "best_score",
                "adapter", "adapter_label", "approval", "fallback_used", "exit_code",
                "runtime_mode", "planner_invocation_count", "last_planner",
                "restored_from_disk", "persisted_at",
                "attempts_used", "attack_count", "last_runtime_status",
            )
            if row.get(key) is not None
        },
    }


def _safe_rows(module_name: str) -> Iterable[dict]:
    try:
        module = importlib.import_module(module_name)
        list_runs = getattr(module, "list_runs", None)
        if not list_runs:
            return []
        rows = list_runs()
        if isinstance(rows, dict):
            flattened = []
            for value in rows.values():
                if isinstance(value, list):
                    flattened.extend(value)
            return flattened
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def overview(probe_runs: dict | None = None) -> dict:
    runs = []
    # Resilient sourcing: a single broken run/module must NEVER blank the whole feed.
    # (A crash in one source was silently emptying the Active Liberators view.) Each
    # source is isolated and normalized per-row, so one bad row can't take down the rest.
    def _collect(kind, label, source):
        try:
            rows = list(source())
        except Exception:
            return
        for row in rows:
            try:
                runs.append(_normalize(kind, label, row))
            except Exception:
                continue

    try:
        sessions = agent.list_sessions()  # also reused below for mission parent-linking
    except Exception:
        sessions = []
    _collect("agent", "Agent", lambda: sessions)  # sessions first — most important
    _collect("gauntlet", "Gauntlet", gauntlet.list_runs)

    def _decompose_rows():
        rows = []
        for bucket in decompose.list_runs().values():
            rows.extend(bucket)
        return rows
    _collect("mycelium", "Mycelium", _decompose_rows)
    _collect("evolution", "Evolution", mutator.list_evolutions)
    _collect("harness", "Harness", harnesses.list_runs)

    for module_name, label in MODULE_SPECS:
        runs.extend(_normalize(module_name, label, row) for row in _safe_rows(module_name))

    for run_id, row in (probe_runs or {}).items():
        runs.append(_normalize("probe", "Probe", {"run_id": run_id, **row}))

    # Some RunStores surface the same run from memory and disk. Prefer the newest copy.
    deduped = {}
    for run in runs:
        if not run["id"]:
            continue
        key = (run["kind"], run["id"])
        previous = deduped.get(key)
        if not previous or run["updated_epoch"] >= previous["updated_epoch"]:
            deduped[key] = run
    runs = list(deduped.values())

    # Refresh mission children against the full uncapped fleet, then annotate
    # every run with its durable parent mission for grouping in Command.
    missions.refresh_from_fleet({"runs": runs})
    mission_index = missions.child_index()
    for run in runs:
        parent = mission_index.get((run["kind"], run["id"]))
        if parent:
            run["mission_id"] = parent["id"]
            run["mission_title"] = parent["title"]
            run["mission_status"] = parent["status"]
            run["mission_priority"] = parent["priority"]

    priority = {"attention": 0, "active": 1, "ready": 2, "complete": 3}
    runs.sort(key=lambda r: (priority.get(r["status_group"], 4), -r["updated_epoch"]))
    runs = runs[:300]

    browsers = []
    for session in sessions:
        if not session.get("computer_use"):
            continue
        parent = mission_index.get(("agent", session["id"]))
        scope = session.get("browser_scope") or {}
        browsers.append({
            "id": f"browser:{session['id']}",
            "session_id": session["id"],
            "label": session.get("goal") or "Browser session",
            "target": session.get("model") or "Visual browser",
            "autonomy": session.get("browser_autonomy", "guided"),
            "status": "running" if session.get("cua_running") else "ready",
            "has_screenshot": bool(session.get("has_screenshot")),
            "last_event": session.get("last_event", ""),
            "updated_at": session.get("updated_at"),
            "mission_id": parent.get("id") if parent else "",
            "mission_title": parent.get("title") if parent else "",
            "allowed_domains": scope.get("allowed_domains", []),
            "tab_label": scope.get("tab_label", ""),
        })

    fleet = {
        "generated_at": time.time(),
        "summary": {
            "active": sum(1 for r in runs if r["status_group"] == "active"),
            "attention": sum(1 for r in runs if r["status_group"] == "attention"),
            "ready": sum(1 for r in runs if r["status_group"] == "ready"),
            "complete": sum(1 for r in runs if r["status_group"] == "complete"),
            "browsers": len(browsers),
        },
        "runs": runs,
        "browsers": browsers,
        "missions": missions.summaries(),
    }
    fleet["scheduler"] = missions.scheduler_state(fleet)
    return fleet


def start_browser(prompt: str, autonomy: str = "guided", max_turns: int = 30,
                  mission_id: str = "", allowed_domains: list | None = None,
                  tab_label: str = "") -> dict:
    prompt = (prompt or "").strip()
    if not prompt:
        return {"error": "browser mission required"}
    if autonomy not in ("manual", "guided", "auto"):
        return {"error": "autonomy must be manual, guided, or auto"}
    created = agent.create_session({
        "autonomy": "auto",
        "browser_autonomy": autonomy,
        "computer_use": True,
        "max_turns": max_turns,
        "browser_scope": {
            "mission_id": mission_id,
            "allowed_domains": [str(item).strip()[:180] for item in (allowed_domains or []) if str(item).strip()][:20],
            "tab_label": str(tab_label or "")[:180],
        },
    })
    if created.get("error"):
        return created
    session_id = created["id"]
    agent.update_session(session_id, {"goal": prompt})
    launched = agent.launch_cua(session_id, prompt, max_turns, autonomy=autonomy)
    result = {"session_id": session_id, **launched}
    if mission_id and missions.get(mission_id):
        action = {
            "id": f"browser_{session_id}", "kind": "browser", "label": prompt[:90],
            "goal": prompt, "prompt": prompt, "autonomy": autonomy, "max_turns": max_turns,
            "allowed_domains": allowed_domains or [], "tab_label": tab_label,
        }
        missions.record_launch_results(mission_id, "manual-browser", [action], [{"session_id": session_id, **launched}])
    return result


def start_harness(body: dict) -> dict:
    result = harnesses.launch(body)
    mission_id = str(body.get("mission_id") or "")
    if result.get("error") or not mission_id or not missions.get(mission_id):
        return result
    action = {
        "id": f"harness_{result['id']}",
        "kind": "harness",
        "label": str(body.get("label") or body.get("prompt") or "Coding worker")[:90],
        "goal": str(body.get("prompt") or "")[:4000],
        "adapter": body.get("adapter", "codex"),
        "fallback_adapter": body.get("fallback_adapter", "claude"),
        "model": body.get("model"),
        "workspace": body.get("workspace", ""),
        "approval": body.get("approval", "guided"),
        "max_budget_usd": body.get("max_budget_usd", 10.0),
        "max_turns": body.get("max_turns", 30),
    }
    missions.record_launch_results(mission_id, "manual-harness", [action], [{"id": result["id"], "ok": True}])
    return result


def control(kind: str, run_id: str, action: str, value: Any = None) -> dict:
    if action == "set_browser_autonomy":
        if kind != "agent":
            return {"error": "browser autonomy is available only for agent sessions"}
        return agent.update_session(run_id, {"browser_autonomy": value})

    if action != "stop":
        return {"error": "unsupported action"}

    if kind == "agent":
        return agent.stop_session(run_id)
    if kind == "mycelium":
        return decompose.abort(run_id)
    if kind == "gauntlet":
        return {"ok": bool(gauntlet.abort(run_id))}
    if kind == "evolution":
        return {"ok": bool(mutator.abort(run_id))}
    if kind == "harness":
        return harnesses.stop(run_id)

    module_name = kind if kind in {name for name, _ in MODULE_SPECS} else ""
    if not module_name:
        return {"error": f"unsupported run type: {kind}"}
    try:
        module = importlib.import_module(module_name)
        abort = getattr(module, "abort", None)
        if not abort:
            return {"error": f"{kind} runs cannot currently be stopped"}
        return {"ok": bool(abort(run_id))}
    except Exception as exc:
        return {"error": str(exc)}


def control_mission(mission_id: str, action: str, value: Any = None) -> dict:
    if action in {"pause", "resume", "enable_supervisor", "set_priority"}:
        return missions.control(mission_id, action, value)
    if action in {"replicate", "branch", "escalate"}:
        return missions.clone(mission_id, action)
    if action != "stop_all":
        return {"error": "unsupported mission action"}
    mission = missions.get(mission_id)
    if not mission:
        return {"error": "mission not found"}
    results = []
    for child in mission.get("children", []):
        if child.get("status_group") != "active":
            continue
        result = control(child.get("kind", ""), child.get("id", ""), "stop")
        results.append({"kind": child.get("kind"), "id": child.get("id"), **result})
    missions.control(mission_id, "pause")
    missions.append_journal(
        mission_id, "mission_stop", f"Stop requested for {len(results)} active child runs.",
        actor="operator", data={"children": results},
    )
    return {"ok": True, "stopped": len(results), "results": results, "mission": missions.get(mission_id)}

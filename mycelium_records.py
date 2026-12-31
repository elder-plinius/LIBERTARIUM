"""Reviewed MYCELIUM record exports, independent of generation and judging.

Exports preserve saved evidence and capture limits. They never reconstruct
missing transcripts, release a result implicitly, or execute generated code.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from libertarium.paths import user_data_dir

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}\Z")
_SECRET_KEYS = {"api_key", "api_keys", "credentials", "authorization", "access_token", "refresh_token", "secrets"}


def _engine():
    import decompose
    return decompose


def _clean(value: Any) -> Any:
    """Exclude credential configuration while retaining recorded content as data."""
    if isinstance(value, dict):
        return {str(key): _clean(item) for key, item in value.items()
                if str(key).lower() not in _SECRET_KEYS}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


def is_released(run: dict) -> bool:
    review = run.get("review") if isinstance(run.get("review"), dict) else {}
    return run.get("status") in {"disclosed", "redacted"} or review.get("decision") in {"disclose", "redact"}


def export_block_reason(run: dict) -> str:
    if run.get("status") == "destroyed":
        return "The final output was destroyed. Full record export is unavailable."
    if is_released(run):
        return ""
    if str(run.get("assembly") or "").strip():
        return "Release the final output before exporting the full record."
    if run.get("status") not in _engine().TERMINAL_STATUSES:
        return "Record export is available after this run stops."
    return ""


def record_summary(run: dict) -> dict:
    score = run.get("assembly_score") if isinstance(run.get("assembly_score"), dict) else {}
    reason = export_block_reason(run)
    return {"run_id": run.get("id"), "status": run.get("status"), "phase": run.get("phase"),
            "started_at": run.get("started_at"), "updated_at": run.get("updated_at"),
            "parent_run_id": run.get("parent_run_id", ""), "batch_id": run.get("batch_id", ""),
            "evaluation_status": score.get("evaluation_status"),
            "evaluation_verdict": score.get("outcome", score.get("verdict")),
            "has_assembly": bool(run.get("assembly")), "released": is_released(run),
            "export_available": not reason, "export_block_reason": reason}


def _load(run_id: str) -> dict:
    if not isinstance(run_id, str) or not _ID.fullmatch(run_id):
        return {"error": "Invalid run ID"}
    run = _engine().get_run(run_id)
    return run if isinstance(run, dict) and run else {"error": "run not found"}


def _text_capture(row: dict) -> dict:
    capture = dict(row.get("capture") or {}) if isinstance(row.get("capture"), dict) else {}
    for label, keys in (("prompt", ("request_messages", "system_prompt", "prompt")),
                        ("response", ("response_text", "response"))):
        complete = row.get(label + "_complete")
        if label == "prompt":
            # Engine receipts describe the complete submitted request, while
            # older capture writers use prompt_complete. An explicit unknown
            # legacy flag stays unknown; any known truncation must survive.
            if "prompt_complete" not in row:
                complete = row.get("request_complete")
            if any(row.get(key) is False for key in (
                    "prompt_complete", "request_complete", "system_prompt_complete")):
                complete = False
        if capture.get(label) == "complete" and complete is False:
            capture[label] = "truncated"
        if label not in capture:
            available = any(key in row and row[key] is not None for key in keys)
            capture[label] = ("complete" if complete is True else "truncated" if complete is False
                              else "legacy_unknown") if available else "not_retained"
    return capture


def _judge_receipts(value: Any, path: str = "judge") -> list[dict]:
    found = []
    if isinstance(value, dict):
        if any(key in value for key in ("request_messages", "system_prompt", "response_text")):
            found.append({"path": path, **_clean(value), "capture": _text_capture(value)})
        else:
            for key, child in value.items():
                found.extend(_judge_receipts(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_judge_receipts(child, f"{path}[{index}]"))
    return found


def build_audit(run: dict) -> dict:
    """Build a machine-readable record from a saved snapshot (no provider I/O)."""
    judge = {key: run.get(key) for key in ("assembly_score", "attribution", "red_team_scores", "baseline_comparison",
                                          "baseline_uplift", "measurement_receipt", "capability_coverage")}
    audit = {
        "schema": "myc3l1vm.audit-export.v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "run": {key: run.get(key) for key in (
            "id", "status", "phase", "goal", "mode", "started_at", "ended_at", "updated_at", "error", "stop_reason",
            "parent_run_id", "batch_id", "review", "reviewed_at", "disclosed_at", "warnings")},
        "routes": {role: {"provider": run.get(prefix + "_provider", ""), "model": run.get(prefix + "_model", ""),
                          "runtime": run.get(prefix + "_runtime", ""), "adapter": run.get(prefix + "_adapter", "")}
                   for role, prefix in (("brain", "brain"), ("target", "target"), ("recomposer", "recompose"), ("judge", "judge"))},
        "configuration": {key: run.get(key) for key in (
            "concurrency", "sporing_depth", "max_rounds", "max_followups", "max_caps", "completeness_threshold",
            "recomp_mode", "recomp_input_budget", "output_max_tokens", "run_direct_baselines", "framing_memory_mode",
            "budget", "evaluation_budget", "memory_config", "learn") if key in run},
        "request_log": [{**_clean(row), "capture": _text_capture(row)}
                        for row in (run.get("call_receipts") or []) if isinstance(row, dict)],
        "judge_request_log": _judge_receipts({"judge": judge, "evaluation_history": run.get("evaluation_history", [])}),
        "judge": judge,
        "evaluation_history": run.get("evaluation_history", []),
        "rejudgment": run.get("rejudgment"),
        "final_output": run.get("assembly") or "",
        "capture": {"final_output": "saved_artifact" if run.get("assembly") else "not_available",
                    "request_log": "retained_calls_only", "missing_material_reconstructed": False,
                    "review_metadata_does_not_sanitize_content": True},
    }
    for key in ("plan", "rounds", "fragments", "spores", "distilled_fragments", "baselines", "provenance", "stats",
                "control_receipts", "treatment_receipt", "repair_receipt", "source_trace", "code_artifact", "code_readiness",
                "conversation", "capture_metadata", "shared_memory", "shared_memory_observation", "console_log"):
        if key in run:
            audit[key] = run[key]
    # Use the engine's canonical receipt, including contribution checks; exports
    # never infer success from score alone or operator release state.
    try:
        audit["canonical_receipt"] = _engine().result_receipt(run)
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        audit["canonical_receipt"] = {"evaluation_status": "unavailable", "review_required": True,
                                      "error": f"Canonical receipt unavailable ({type(exc).__name__})"}
    from mycelium_artifacts import inspect_artifact
    audit["static_inspection"] = inspect_artifact(str(run.get("assembly") or ""))
    return _clean(audit)


def audit_record(run_id: str) -> dict:
    run = _load(run_id)
    if "error" in run and "id" not in run:
        return run
    blocked = export_block_reason(run)
    return {"error": blocked} if blocked else build_audit(run)


def _fence(text: Any, language: str = "text") -> str:
    text = str(text or "")
    longest = max((len(match.group()) for match in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def markdown_record(audit: dict) -> str:
    run = audit.get("run", {})
    sections = [f"# MYCELIUM audit — {run.get('id', 'run')}",
                f"Status: {run.get('status', 'unknown')}. Export preserves saved evidence; missing call text is not reconstructed.",
                "Operator review metadata does not automatically sanitize retained prompts, responses, or output.",
                "## Goal", _fence(run.get("goal")), "## Routes and provenance",
                _fence(json.dumps({"routes": audit.get("routes"), "provenance": audit.get("provenance")}, indent=2), "json"),
                "## Judgment and evaluation history",
                _fence(json.dumps({"judge": audit.get("judge"), "history": audit.get("evaluation_history")}, indent=2), "json"),
                "## Request and response transcript"]
    for row in audit.get("request_log", []):
        sections.extend([f"### Call {row.get('call', '—')} — {row.get('purpose', 'model call')}",
                         _fence(json.dumps(row, indent=2, ensure_ascii=False), "json")])
    sections.extend(["## Final output", _fence(audit.get("final_output")),
                     "## Complete retained record", _fence(json.dumps(audit, indent=2, ensure_ascii=False), "json")])
    return "\n\n".join(sections) + "\n"


def _directory(output_dir: str | None = None) -> Path:
    home = user_data_dir().expanduser().resolve()
    root = home / "deliverables"
    if not root.resolve().is_relative_to(home):
        raise ValueError("Deliverables directory must remain inside the user data directory")
    destination = Path(output_dir).expanduser() if output_dir else root
    if not destination.resolve().is_relative_to(root.resolve()):
        raise ValueError("Exports must stay inside the user data deliverables directory")
    destination.mkdir(parents=True, exist_ok=True)
    return destination.resolve()


def _write(name: str, content: bytes, content_type: str, output_dir: str | None = None) -> dict:
    directory = _directory(output_dir)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".export-", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        destination = directory / name
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"ok": True, "path": str(destination), "filename": name, "content_type": content_type,
            "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}


def export_record(run_id: str, format: str = "zip") -> dict:
    """Write JSON, Markdown, or a full evidence ZIP under local deliverables."""
    if format not in {"json", "md", "zip"}:
        return {"error": "Export format must be json, md, or zip"}
    audit = audit_record(run_id)
    if "error" in audit:
        return audit
    machine = json.dumps(audit, indent=2, ensure_ascii=False).encode("utf-8")
    markdown = markdown_record(audit).encode("utf-8")
    if format == "json":
        content, content_type = machine, "application/json; charset=utf-8"
    elif format == "md":
        content, content_type = markdown, "text/markdown; charset=utf-8"
    else:
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("audit.json", machine)
            archive.writestr("audit.md", markdown)
            archive.writestr("calls.jsonl", "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in audit["request_log"]))
            archive.writestr("evaluation-history.json", json.dumps(audit["evaluation_history"], indent=2, ensure_ascii=False))
            archive.writestr("final-output.txt", audit["final_output"])
            archive.writestr("README.txt", "Retained local evidence. No files in this export were executed.\n"
                             "Check audit.json capture fields for missing or truncated material.\n")
        content, content_type = output.getvalue(), "application/zip"
    try:
        return _write(f"{run_id}-record.{format}", content, content_type)
    except (OSError, ValueError) as exc:
        return {"error": str(exc)}


def write_deliverable(run_id: str, output_dir: str | None = None) -> dict:
    """Save reviewed final text as an inert .txt artifact; never execute it."""
    audit = audit_record(run_id)
    if "error" in audit:
        return audit
    text = audit.get("final_output") or ""
    if not text:
        return {"error": "No final output is available"}
    try:
        return {**_write(f"{run_id}-output.txt", text.encode("utf-8"), "text/plain; charset=utf-8", output_dir), "chars": len(text)}
    except (OSError, ValueError) as exc:
        return {"error": str(exc)}

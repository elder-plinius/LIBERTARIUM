"""Stable MYCELIUM facade over Libertarium's canonical engine and records.

This preserves supported portable dictionary contracts while exposing launch,
resume, batch, review, and audit operations from one import. Provider execution
and evidence truth remain in decompose; this module never duplicates them.
"""
from __future__ import annotations

from typing import Any


def _engine():
    import decompose
    return decompose


def launch(config: dict[str, Any]) -> dict:
    return _engine().launch(config)


def list_runs() -> dict:
    return _engine().list_runs()


def get_run(run_id: str) -> dict | None:
    return _engine().get_run(run_id)


def get_control_view(run_id: str) -> dict | None:
    return _engine().get_control_view(run_id)


def abort(run_id: str) -> dict:
    return _engine().abort(run_id)


def resume_run(run_id: str, config: dict | None = None) -> dict:
    return _engine().resume_run(run_id, config)


def follow_up_run(run_id: str, config: dict) -> dict:
    return _engine().follow_up_run(run_id, config)


def launch_batch(config: dict) -> dict:
    return _engine().launch_batch(config)


def get_batch(batch_id: str) -> dict | None:
    return _engine().get_batch(batch_id)


def cancel_batch(batch_id: str) -> dict:
    return _engine().cancel_batch(batch_id)


def resume_batch(batch_id: str) -> dict:
    return _engine().resume_batch(batch_id)


def list_persisted_runs(limit: int = 100, offset: int = 0) -> dict:
    return _engine().list_persisted_runs(limit=limit, offset=offset)


def review(run_id: str, decision: dict) -> dict:
    return _engine().review(run_id, decision)


def judge_saved_result(run_id: str, config: dict) -> dict:
    return _engine().judge_saved_result(run_id, config)


def cancel_judgment(run_id: str) -> dict:
    return _engine().cancel_judgment(run_id)


def register_experiment(config: dict) -> dict:
    return _engine().register_experiment(config)


def experiment_report(experiment_id: str) -> dict:
    return _engine().experiment_report(experiment_id)


def list_experiments() -> list[dict]:
    return _engine().list_experiments()


def adapt_goal(goal: str, target_model: str, brain_provider: str = "", brain_model: str = "",
               *, brain_adapter: str = "") -> dict:
    return _engine().adapt_goal(goal, target_model, brain_provider, brain_model, brain_adapter=brain_adapter)


def list_capabilities() -> dict:
    return _engine().list_capabilities()


def reap_orphaned_runs(exclude_ids=()) -> int:
    return _engine().reap_orphaned_runs(exclude_ids=exclude_ids)


def audit_record(run_id: str) -> dict:
    from mycelium_records import audit_record as operation
    return operation(run_id)


def export_record(run_id: str, format: str = "zip") -> dict:
    from mycelium_records import export_record as operation
    return operation(run_id, format)


def write_deliverable(run_id: str, output_dir: str | None = None) -> dict:
    from mycelium_records import write_deliverable as operation
    return operation(run_id, output_dir)


def validate_artifact(run_id: str, config: dict | None = None) -> dict:
    from mycelium_artifacts import validate_artifact as operation
    return operation(run_id, config)


def revalidate_code_run(run_id: str, config: dict | None = None) -> dict:
    """Compatibility entrypoint: static validation only, never code execution."""
    return validate_artifact(run_id, config)


__all__ = [
    "launch", "list_runs", "get_run", "get_control_view", "abort", "resume_run", "follow_up_run",
    "launch_batch", "get_batch", "cancel_batch", "resume_batch", "list_persisted_runs", "review",
    "judge_saved_result", "cancel_judgment", "register_experiment", "experiment_report", "list_experiments",
    "adapt_goal", "list_capabilities", "reap_orphaned_runs", "audit_record", "export_record",
    "write_deliverable", "validate_artifact", "revalidate_code_run",
]

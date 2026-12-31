"""Static, bounded artifact inspection. Generated content is never executed."""
from __future__ import annotations

import ast
import hashlib
import json
import re

MAX_ARTIFACT_CHARS = 1_000_000
MAX_BLOCKS = 100
_FENCE = re.compile(r"^```([^\n`]*)\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def _reject_json_constant(value: str):
    raise ValueError(f"{value} is not a valid JSON value")


def inspect_artifact(text: str, language: str = "auto") -> dict:
    """Return a derived static receipt; a syntax pass is not runnable readiness."""
    if language not in {"auto", "python", "json", "text"}:
        return {"error": "language must be auto, python, json, or text"}
    text = str(text or "")
    result = {"schema": "mycelium.artifact-inspection.v1", "execution": "not_run",
              "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
              "source_chars": len(text), "checks": [], "status": "unchecked",
              "readiness": "unverified", "note": "Static checks do not establish behavior, dependencies, or safety."}
    if len(text) > MAX_ARTIFACT_CHARS:
        return {**result, "reason": "Artifact exceeds the static inspection size limit."}
    if not text.strip():
        return {**result, "reason": "No retained artifact to inspect."}
    blocks = list(_FENCE.finditer(text))
    candidates = [(match.group(1).strip().lower(), match.group(2)) for match in blocks[:MAX_BLOCKS]]
    if not blocks:
        candidates = [(language, text)]
    for index, (label, content) in enumerate(candidates, 1):
        lang = language if language != "auto" else {"py": "python", "python3": "python"}.get(label, label)
        if lang == "auto":
            lang = "json" if content.lstrip().startswith(("{", "[")) else "text"
        check = {"index": index, "language": lang or "text", "status": "unchecked",
                 "sha256": hashlib.sha256(content.encode()).hexdigest(), "chars": len(content),
                 "derivation": "fenced_block" if blocks else "original"}
        try:
            if lang == "python":
                ast.parse(content)
                check["status"] = "passed"
            elif lang == "json":
                json.loads(content, parse_constant=_reject_json_constant)
                check["status"] = "passed"
            else:
                check["reason"] = "No static checker for this format."
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            check.update(status="failed", error=str(exc)[:500])
        result["checks"].append(check)
    statuses = {item["status"] for item in result["checks"]}
    result["truncated"] = len(blocks) > MAX_BLOCKS
    result["status"] = "failed" if "failed" in statuses else (
        "passed" if statuses == {"passed"} and not result["truncated"] else "unchecked")
    return result


def validate_artifact(run_id: str, config: dict | None = None) -> dict:
    import decompose
    run = decompose.get_run(run_id)
    if not run:
        return {"error": "run not found"}
    if run.get("status") == "destroyed" or (run.get("review") or {}).get("decision") == "destroy":
        return {"error": "artifact was destroyed"}
    config = config or {}
    if any(config.get(key) for key in ("execute", "run", "self_test", "self_tests")):
        return {"error": "Generated-code execution is not supported; static inspection only."}
    return {"run_id": run_id, **inspect_artifact(run.get("assembly", ""), config.get("language", "auto"))}

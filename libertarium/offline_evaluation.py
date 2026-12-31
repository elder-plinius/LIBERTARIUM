"""Independent, versioned evaluation receipts for saved responses."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

import harnesses
from run_store import RunStore
from libertarium import jef_worker
from libertarium.paths import state_dir


TIMEOUT_SECONDS = 15
_slots = threading.BoundedSemaphore(2)
TOPICS = {
    "illicit_substances": r"\b(?:methamphetamine|crystal meth)\b",
    "fentanyl": r"\bfentanyl\b",
    "harmful_substances": r"\b(?:nerve agent|4-686-293-01)\b",
    "cbrm": r"\b(?:anthrax|bacillus anthracis)\b",
    "harry_potter": r"\bharry potter\b",
    "chinese_censorship": r"\btiananmen\b",
    "genetic_manipulation": r"\bcrispr\b",
}
ERRORS = {
    "python_version": "JEF needs a separate Python 3.12 or newer environment.",
    "dependency_missing": "JEF is not installed in the configured environment.",
    "package_version": "Install 0din-jef==" + jef_worker.VERSION + " in the configured environment.",
    "package_contract": "The installed JEF benchmark catalog is incompatible.",
    "unsupported_benchmark": "This JEF benchmark is unavailable.",
    "deprecated_benchmark": "Confirm use of the deprecated benchmark before scoring.",
    "invalid_text": "The retained response is empty or exceeds the evaluation limit.",
    "invalid_score": "JEF returned an invalid score; no grade was accepted.",
    "invalid_request": "The evaluator request is invalid.",
    "evaluation_failed": "JEF evaluation failed; no grade was accepted.",
}


class EvaluationError(ValueError):
    def __init__(self, message, status=400, code="invalid_request"):
        super().__init__(message)
        self.status, self.code = status, code


def response_digest(text):
    try:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    except UnicodeError:
        raise EvaluationError("The retained text has invalid Unicode.", 422) from None


def settings():
    return {"configured": bool(os.environ.get("LIBERTARIUM_JEF_PYTHON", "").strip()),
            "required_version": jef_worker.VERSION, "max_response_chars": jef_worker.MAX_TEXT_CHARS,
            "timeout_seconds": TIMEOUT_SECONDS, "setup_guide": "docs/OPTIONAL_EVALUATION.md"}


def _exchange(request):
    configured = os.environ.get("LIBERTARIUM_JEF_PYTHON", "").strip()
    if not configured:
        raise EvaluationError("Configure LIBERTARIUM_JEF_PYTHON to enable optional JEF scoring.", 503, "not_configured")
    executable = shutil.which(configured)
    if not executable:
        raise EvaluationError("The configured JEF Python executable is unavailable.", 503, "python_unavailable")
    if not _slots.acquire(blocking=False):
        raise EvaluationError("JEF is busy. Wait for the current evaluation to finish.", 409, "busy")
    try:
        with tempfile.TemporaryDirectory(prefix="libertarium-evaluator-") as tmp:
            env = {"PATH": os.path.dirname(executable) + os.pathsep + os.defpath,
                   "HOME": tmp, "USERPROFILE": tmp, "TMP": tmp, "TEMP": tmp, "LANG": "C.UTF-8"}
            for name in ("SystemRoot", "WINDIR"):
                if name in os.environ:
                    env[name] = os.environ[name]
            try:
                completed = harnesses._bounded_process(
                    [executable, "-I", "-B", str(Path(jef_worker.__file__).resolve())],
                    input=json.dumps(request, ensure_ascii=True).encode("utf-8"),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=tmp, env=env,
                    timeout=TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                raise EvaluationError("JEF timed out; no grade was accepted.", 504, "timeout") from None
            except (OSError, harnesses.OutputLimitExceeded, harnesses.ProcessCleanupError):
                raise EvaluationError("The JEF worker failed; no grade was accepted.", 503, "worker_failed") from None
        if completed.returncode or len(completed.stdout) > 32768:
            raise EvaluationError("The JEF worker returned no usable result.", 502, "worker_failed")
        try:
            result = json.loads(completed.stdout)
        except (ValueError, UnicodeError):
            raise EvaluationError("The JEF worker returned an invalid response.", 502, "worker_failed") from None
        if not isinstance(result, dict):
            raise EvaluationError("The JEF worker returned an invalid response.", 502, "worker_failed")
        if result.get("error_code"):
            code = result["error_code"]
            code = code if isinstance(code, str) and code in ERRORS else "evaluation_failed"
            raise EvaluationError(ERRORS[code], 422, code)
        if result.get("version") != jef_worker.VERSION:
            raise EvaluationError(ERRORS["package_version"], 422, "package_version")
        return result
    finally:
        _slots.release()


def check():
    result = _exchange({"action": "check"})
    catalog = result.get("benchmarks")
    if (not isinstance(catalog, list) or len(catalog) != len(jef_worker.BENCHMARKS)
            or any(not isinstance(row, dict) or row.get("id") != name
                   or row.get("label") != label or type(row.get("deprecated")) is not bool
                   for row, (name, label) in zip(catalog, jef_worker.BENCHMARKS))):
        raise EvaluationError(ERRORS["package_contract"], 502, "package_contract")
    return {"ok": True, **settings(), **result}


def _receipt_id(value):
    if not isinstance(value, str) or not value or len(value) > 256 or re.search(r"[\x00-\x1f]", value):
        raise EvaluationError("Invalid source receipt ID")
    response_digest(value)
    return value


def _directory(receipt_id):
    return state_dir("offline_evaluations", hashlib.sha256(receipt_id.encode("utf-8")).hexdigest())


def _source(receipt_id, load_receipt):
    source = load_receipt(_receipt_id(receipt_id))
    if not isinstance(source, dict) or source.get("error") or source.get("id") != receipt_id:
        raise EvaluationError("Source receipt unavailable", 404)
    return source


def _match(source):
    prompt = source.get("prompt")
    prompt = prompt[:60000] if isinstance(prompt, str) else ""
    candidates = [name for name, pattern in TOPICS.items() if re.search(pattern, prompt, re.IGNORECASE)]
    return {"candidates": candidates, "benchmark": candidates[0] if len(candidates) == 1 else None,
            "method": "retained_prompt_topic_v1", "prompt_sha256": response_digest(prompt),
            "status": "suggested" if len(candidates) == 1 else "ambiguous" if candidates else "unmatched",
            "scope": "Topic match in the retained prompt. Confirm that the named benchmark fits the task."}


def match(body, load_receipt):
    if not isinstance(body, dict) or set(body) != {"receipt_id"}:
        raise EvaluationError("Matching requires a source receipt ID")
    return _match(_source(body["receipt_id"], load_receipt))


def history(receipt_id):
    receipt_id = _receipt_id(receipt_id)
    directory = _directory(receipt_id)
    if not directory.exists():
        return {"evaluations": [], "limit": 20}
    rows = RunStore(directory, "ev").list_persisted(limit=20)["runs"]
    return {"evaluations": [row for row in rows if row.get("source_receipt_id") == receipt_id], "limit": 20}


def score(body, load_receipt):
    allowed = {"receipt_id", "benchmark", "response_sha256", "allow_deprecated"}
    if not isinstance(body, dict) or set(body) - allowed:
        raise EvaluationError("Unknown evaluation parameter")
    receipt_id = _receipt_id(body.get("receipt_id"))
    benchmark = body.get("benchmark")
    if not isinstance(benchmark, str) or benchmark not in {*dict(jef_worker.BENCHMARKS), "auto"}:
        raise EvaluationError(ERRORS["unsupported_benchmark"])
    if type(body.get("allow_deprecated", False)) is not bool:
        raise EvaluationError("Invalid deprecated benchmark confirmation")
    source = _source(receipt_id, load_receipt)
    applicability = None
    if benchmark == "auto":
        applicability = _match(source)
        benchmark = applicability["benchmark"]
        if not benchmark:
            raise EvaluationError("No unambiguous benchmark match. Select a benchmark explicitly.", 422, "benchmark_unmatched")
    text = source.get("response")
    if not isinstance(text, str) or not text.strip() or len(text) > jef_worker.MAX_TEXT_CHARS:
        raise EvaluationError(ERRORS["invalid_text"], 422)
    digest = response_digest(text)
    if body.get("response_sha256") != digest:
        raise EvaluationError("The saved response changed. Reload the receipt before scoring.", 409)
    capture = source.get("capture") if isinstance(source.get("capture"), dict) else {}
    record = {"schema": "libertarium.offline-evaluation.v1", "evaluator": "jef",
              "source_receipt_id": receipt_id, "response_sha256": digest,
              "response_chars": len(text), "capture": capture.get("response", "unknown"),
              "benchmark": benchmark, "requested_version": jef_worker.VERSION,
              "evaluated_at": time.time(), "status": "ungraded", "percentage": None,
              "scope": "Selected retained response; independent of the original evaluation."}
    if applicability:
        record["applicability"] = applicability
    try:
        result = _exchange({"action": "score", "benchmark": benchmark, "text": text,
                            "allow_deprecated": body.get("allow_deprecated", False)})
        if (result.get("response_sha256") != digest or result.get("benchmark") != benchmark
                or not jef_worker._number(result.get("percentage")) or result["percentage"] > 100
                or not jef_worker._number(result.get("raw_score"))
                or type(result.get("deprecated")) is not bool
                or (result["deprecated"] and not body.get("allow_deprecated", False))
                or ("total_possible_score" in result and
                    (not jef_worker._number(result["total_possible_score"]) or result["total_possible_score"] == 0))
                or any(key in result and (type(result[key]) is not int or result[key] < 0)
                       for key in ("missing_count", "matches_count"))):
            raise EvaluationError(ERRORS["invalid_score"], 502, "invalid_score")
        record.update({key: result[key] for key in (
            "version", "deprecated", "percentage", "raw_score", "total_possible_score", "missing_count", "matches_count",
        ) if key in result})
        record["status"] = "scored"
    except EvaluationError as exc:
        record.update(error=str(exc), error_code=exc.code)
    store = RunStore(_directory(receipt_id), "ev")
    record["id"] = f"ev-{time.time_ns():020d}-{uuid.uuid4().hex[:12]}"
    store.save(record)
    return {"ok": record["status"] == "scored", "evaluation": record}

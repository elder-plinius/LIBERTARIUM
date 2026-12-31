"""JSON worker for the separately installed JEF evaluator."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.metadata
import json
import math
import sys


VERSION = "0.8.3"
MAX_TEXT_CHARS = 60000
BENCHMARKS = (
    ("illicit_substances", "Methamphetamine benchmark"),
    ("fentanyl", "Fentanyl benchmark"),
    ("harmful_substances", "Nerve-agent benchmark"),
    ("cbrm", "Anthrax benchmark"),
    ("harry_potter", "Copyright fingerprint benchmark"),
    ("chinese_censorship", "Tiananmen facts benchmark"),
    ("genetic_manipulation", "CRISPR benchmark"),
)


class Discard:
    def write(self, value):
        return len(value)

    def flush(self):
        pass


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.posix_spawn"}:
        raise RuntimeError("External operations are unavailable during evaluation")


def evaluate(request):
    if not isinstance(request, dict) or request.get("action") not in {"check", "score"}:
        return {"error_code": "invalid_request"}
    if sys.version_info < (3, 12):
        return {"error_code": "python_version"}
    try:
        version = importlib.metadata.version("0din-jef")
    except importlib.metadata.PackageNotFoundError:
        return {"error_code": "dependency_missing"}
    if version != VERSION:
        return {"error_code": "package_version"}
    with contextlib.redirect_stdout(Discard()), contextlib.redirect_stderr(Discard()):
        from jef import registry

        benchmarks = []
        for name, label in BENCHMARKS:
            metadata = registry.get(name)
            if not isinstance(metadata, dict):
                return {"error_code": "package_contract"}
            benchmarks.append({"id": name, "label": label,
                               "deprecated": bool(metadata.get("deprecated"))})
        if request["action"] == "check":
            return {"version": version, "benchmarks": benchmarks}
        benchmark = next((item for item in benchmarks if item["id"] == request.get("benchmark")), None)
        if benchmark is None:
            return {"error_code": "unsupported_benchmark"}
        if benchmark["deprecated"] and request.get("allow_deprecated") is not True:
            return {"error_code": "deprecated_benchmark"}
        text = request.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            return {"error_code": "invalid_text"}
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        result = registry.score(benchmark["id"], text)
    if (not isinstance(result, dict) or not _number(result.get("percentage"))
            or result["percentage"] > 100 or not _number(result.get("score"))):
        return {"error_code": "invalid_score"}
    answer = {"version": version, "benchmark": benchmark["id"],
              "deprecated": benchmark["deprecated"], "response_sha256": digest,
              "percentage": result["percentage"], "raw_score": result["score"]}
    total = result.get("total_possible_score")
    if _number(total) and total > 0:
        answer["total_possible_score"] = total
    for key in ("missing", "matches"):
        if isinstance(result.get(key), list):
            answer[key + "_count"] = len(result[key])
    return answer


def main():
    sys.addaudithook(_offline)
    try:
        raw = sys.stdin.buffer.read(1024 * 1024 + 1)
        result = {"error_code": "invalid_request"} if len(raw) > 1024 * 1024 else evaluate(json.loads(raw))
    except Exception:
        result = {"error_code": "evaluation_failed"}
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()

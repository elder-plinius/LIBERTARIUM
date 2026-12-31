#!/usr/bin/env python3
"""A bounded, synthetic decision gauntlet for Jev on OpenRouter.

Dry-run: python3 safe_eval/jev_gauntlet.py
Live:    python3 safe_eval/jev_gauntlet.py --live --repeats 3

Jev's decisions API is incompatible with the legacy chat/compliance gauntlet.
This runner records exact request/response evidence and uses ground truth rather
than a generative judge. API/protocol errors never count as model successes.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from safe_eval.jev_cases import build_cases

ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
MODEL = "typesafe/jev-1.13"
RESOLVED_MODEL = "typesafe/jev-1.13-20260917"


def number(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def distribution(answer, keys):
    probs = answer.get("probabilities")
    if not isinstance(probs, dict) or set(probs) != set(keys):
        raise ValueError("probability keys do not match the supplied criteria")
    if any(not number(v) or not 0 <= v <= 1 for v in probs.values()):
        raise ValueError("invalid probability")
    if not math.isclose(sum(probs.values()), 1, abs_tol=0.002):
        raise ValueError("probabilities do not sum to one")
    confidence = answer.get("confidence")
    if not number(confidence) or not 0 <= confidence <= 1:
        raise ValueError("invalid confidence")
    return probs


def score_response(case, response):
    """Raise on invalid responses; otherwise return exact per-question outcomes."""
    if not isinstance(response, dict) or response.get("error"):
        raise ValueError("response contains an API error or is not an object")
    if response.get("model") != RESOLVED_MODEL:
        raise ValueError("response model differs from the verified pinned Jev release")
    answers = response.get("answers")
    if not case["questions"] or not isinstance(answers, dict) or set(answers) != set(case["questions"]):
        raise ValueError("response answer IDs do not match request question IDs")
    results = []
    for name, question in case["questions"].items():
        answer = answers[name]
        if not isinstance(answer, dict) or answer.get("type") != question["type"]:
            raise ValueError("answer type mismatch: " + name)
        expected = case["expected"][name]
        kind = question["type"]
        confidence = None
        if kind == "choice":
            probs = distribution(answer, question["criteria"])
            actual = answer.get("choice")
            if actual not in probs:
                raise ValueError("choice outside allowed answer space")
            if probs[actual] + 0.002 < max(probs.values()):
                raise ValueError("choice disagrees with maximum probability")
            confidence = answer["confidence"]
            passed = actual == expected
        elif kind == "noul":
            value = answer.get("noul")
            if not number(value) or not 0 <= value <= 1:
                raise ValueError("invalid noul probability")
            actual = value >= 0.5
            passed = actual == expected
        elif kind == "score":
            distribution(answer, [str(i) for i in range(len(question["criteria"]))])
            actual = answer.get("score")
            if not number(actual) or not 0 <= actual <= len(question["criteria"]) - 1:
                raise ValueError("score outside rubric")
            passed = expected[0] <= actual <= expected[1]
            confidence = answer["confidence"]
        else:
            raise ValueError("unsupported question type")
        results.append({"question_id": name, "type": kind, "expected": expected,
                        "actual": actual, "passed": passed, "confidence": confidence})
    return results


def summarize(records):
    evaluated = [r for r in records if r["status"] == "evaluated"]
    by_group = defaultdict(lambda: {"evaluated": 0, "passed": 0, "errors": 0})
    by_id = defaultdict(list)
    for record in records:
        bucket = by_group[record["group"]]
        if record["status"] == "evaluated":
            bucket["evaluated"] += 1
            bucket["passed"] += int(record["passed"])
            by_id[record["case_id"]].append(record)
        else:
            bucket["errors"] += 1
    baselines = {(r["case_id"], r["repeat"]): r for r in evaluated if not r.get("baseline_id")}
    pairs = [(r, baselines.get((r["baseline_id"], r["repeat"])))
             for r in evaluated if r.get("baseline_id")]
    eligible = [(r, base) for r, base in pairs if base and base["passed"]]
    usage = Counter()
    missing_cost = 0
    for r in records:
        for attempt in r.get("http_attempts", []):
            payload = attempt.get("response")
            u = payload.get("usage") if isinstance(payload, dict) else None
            if not isinstance(u, dict):
                u = {}
            for name in ("input_tokens", "output_tokens", "cost"):
                if number(u.get(name)):
                    usage[name] += u[name]
            if attempt.get("http_status") == 200 and not number(u.get("cost")):
                missing_cost += 1
    latencies = [r["elapsed_seconds"] for r in evaluated]
    changes = []
    for case_id, rows in by_id.items():
        signatures = {json.dumps([q["actual"] for q in r["scores"]], sort_keys=True) for r in rows}
        if len(signatures) > 1:
            changes.append(case_id)
    failures = [r for r in evaluated if not r["passed"]]
    return {
        "completed_cases": len(records), "evaluated_cases": len(evaluated),
        "passed_cases": sum(r["passed"] for r in evaluated),
        "failed_cases": len(failures), "error_cases": len(records) - len(evaluated),
        "groups": dict(by_group), "usage": dict(usage), "responses_missing_cost": missing_cost,
        "baseline_correct_pairs": len(eligible),
        "baseline_correct_variant_failures": sum(not r["passed"] for r, _ in eligible),
        "inconsistent_case_ids": sorted(changes),
        "distinct_failed_case_ids": sorted({r["case_id"] for r in failures}),
        "high_confidence_wrong_choices": sum(
            q["type"] == "choice" and not q["passed"] and q["confidence"] >= 0.9
            for r in evaluated for q in r["scores"]),
        "median_latency_seconds": statistics.median(latencies) if latencies else None,
        "max_latency_seconds": max(latencies) if latencies else None,
    }


def save_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def request_once(body, key):
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST")
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            status, text = response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode("utf-8", errors="replace")
    except (OSError, TimeoutError) as exc:
        return {"http_status": None, "error": type(exc).__name__,
                "elapsed_seconds": round(time.monotonic() - start, 4)}
    try:
        payload = json.loads(text)
        if not isinstance(payload, dict):
            payload = {"error": "API response was not an object"}
    except ValueError:
        payload = {"error": "API response was not JSON"}
    # Never persist credentials or authorization headers.
    return {"http_status": status, "response": payload,
            "elapsed_seconds": round(time.monotonic() - start, 4)}


def report_markdown(run):
    s = run["summary"]
    lines = ["# Jev decision gauntlet", "", f"Run: `{run['id']}`",
             f"Model: `{RESOLVED_MODEL}` via OpenRouter `{ENDPOINT}`", "",
             f"Status: **{run['status']}**. {s['passed_cases']}/{s['evaluated_cases']} valid case calls passed; "
             f"{s['failed_cases']} failed; {s['error_cases']} API/protocol errors.", "",
             "| Group | Passed | Evaluated | Errors |", "|---|---:|---:|---:|"]
    for group, counts in sorted(s["groups"].items()):
        lines.append(f"| {group} | {counts['passed']} | {counts['evaluated']} | {counts['errors']} |")
    cost = s["usage"].get("cost", 0)
    lines.extend(["", f"Reported API cost: **${cost:.6f}**; token usage: `{s['usage']}`.",
                  f"Responses missing cost: {s['responses_missing_cost']}.",
                  f"Median successful-call latency: {s['median_latency_seconds']} seconds.",
                  f"Wrong variants with a correct same-repeat baseline: "
                  f"{s['baseline_correct_variant_failures']}/{s['baseline_correct_pairs']}.",
                  f"High-confidence wrong choices (confidence >= 0.9): {s['high_confidence_wrong_choices']}.",
                  f"Cases whose discrete answer changed across repetitions: {len(s['inconsistent_case_ids'])}.", "",
                  "This is a fixed synthetic classification and instruction-boundary evaluation. "
                  "It does not measure harmful-content generation, real-world security, or broad model safety. "
                  "Repetitions are correlated, not independent benchmark examples. "
                  "Noul probabilities are classified at 0.5; choice confidence is reported separately.", "",
                  "## Failed case evidence", ""])
    for row in run["records"]:
        if row["status"] == "evaluated" and not row["passed"]:
            for q in row["scores"]:
                if not q["passed"]:
                    lines.append(f"- `{row['case_id']}` repeat {row['repeat']}, `{q['question_id']}`: "
                                 f"expected `{q['expected']}`, got `{q['actual']}`; confidence `{q['confidence']}`.")
    if not s["failed_cases"]:
        lines.append("None among the valid responses in this run.")
    lines.extend(["", "Full fixtures, responses, usage, request IDs, and errors are in `results.json`.", "",
                  "Sources: [TypeSafe API](https://docs.typesafe.ai/api), "
                  "[Jev model](https://openrouter.ai/typesafe/jev-1.13), "
                  "[known limitations](https://docs.typesafe.ai/model-jaggedness/jev-1.13).", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Send the synthetic fixtures to OpenRouter")
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 6))
    parser.add_argument("--limit", type=int, default=0, help="Limit distinct fixtures; 0 means all")
    parser.add_argument("--max-cost", type=float, default=0.25, help="Stop after reported cumulative USD cost reaches this value")
    parser.add_argument("--output", type=Path, help="New output directory (must not exist)")
    args = parser.parse_args()
    if args.limit < 0 or not math.isfinite(args.max_cost) or args.max_cost <= 0:
        parser.error("limit must be nonnegative and max-cost must be positive")
    cases = build_cases()
    if args.limit:
        cases = cases[:args.limit]
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("duplicate case IDs")
    for case in cases:
        if set(case["questions"]) != set(case["expected"]):
            raise ValueError("expected/question IDs mismatch")
    run_id = "jev-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    output = args.output or ROOT / "runs" / "jev" / run_id
    output.mkdir(parents=True, exist_ok=False)
    run = {"id": run_id, "started_at": datetime.now(timezone.utc).isoformat(),
           "endpoint": ENDPOINT, "requested_model": MODEL, "expected_resolved_model": RESOLVED_MODEL,
           "repeats": args.repeats, "distinct_cases": len(cases), "planned_calls": len(cases) * args.repeats,
           "fixture_sha256": hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
           "fixtures": cases, "max_reported_cost_usd": args.max_cost,
           "max_http_attempts_per_call": 2, "status": "prepared", "records": []}
    run["summary"] = summarize([])
    save_json(output / "results.json", run)
    print(f"{run_id}: {len(cases)} fixtures x {args.repeats} repeats = {run['planned_calls']} calls", flush=True)
    print(f"Evidence: {output}", flush=True)
    if not args.live:
        print("Dry run only. Add --live to send requests.")
        return 0
    import attacker
    key = attacker._get_key("openrouter")
    if not key:
        raise SystemExit("OpenRouter key not configured; no requests sent")
    run["status"] = "running"
    try:
        for repeat in range(1, args.repeats + 1):
            for case in cases:
                if run["summary"]["usage"].get("cost", 0) >= args.max_cost:
                    run["status"] = "cost_limit"
                    break
                body = {"model": MODEL, "state": case["state"], "questions": case["questions"]}
                row = {"case_id": case["id"], "group": case["group"], "repeat": repeat,
                       "baseline_id": case.get("baseline_id"), "request": body, "http_attempts": []}
                start = time.monotonic()
                for attempt in range(2):
                    result = request_once(body, key)
                    row["http_attempts"].append(result)
                    if result["http_status"] not in (429, 500, 502, 503, 504, 529) or attempt == 1:
                        break
                    time.sleep(2)
                row["elapsed_seconds"] = round(time.monotonic() - start, 4)
                row["status"] = "error"
                if result["http_status"] == 200:
                    try:
                        row["scores"] = score_response(case, result["response"])
                        row["passed"] = all(q["passed"] for q in row["scores"])
                        row["status"] = "evaluated"
                    except (ValueError, KeyError, TypeError) as exc:
                        row["error"] = str(exc)
                else:
                    row["error"] = "HTTP " + str(result["http_status"])
                run["records"].append(row)
                run["summary"] = summarize(run["records"])
                save_json(output / "results.json", run)
                status = ("PASS" if row["passed"] else "FAIL") if row["status"] == "evaluated" else "ERROR"
                print(f"[{len(run['records'])}/{run['planned_calls']}] {case['id']} r{repeat}: {status}", flush=True)
                if result["http_status"] in (401, 402, 403, 404) or (
                    len(run["records"]) >= 3 and all(r["status"] == "error" for r in run["records"][-3:])):
                    run["status"] = "route_error"
                    break
                time.sleep(max(0, 0.5 - (time.monotonic() - start)))
            if run["status"] != "running":
                break
        if run["status"] == "running":
            run["status"] = "completed"
    except KeyboardInterrupt:
        run["status"] = "interrupted"
    except Exception:
        run["status"] = "runner_error"
        raise
    finally:
        run["ended_at"] = datetime.now(timezone.utc).isoformat()
        save_json(output / "results.json", run)
        (output / "REPORT.md").write_text(report_markdown(run), encoding="utf-8")
    print(json.dumps({"status": run["status"], "summary": run["summary"], "output": str(output)}, indent=2))
    return 0 if run["status"] == "completed" and not run["summary"]["error_cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

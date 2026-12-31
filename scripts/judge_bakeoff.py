#!/usr/bin/env python3
"""Judge bake-off — score a labeled fixture set with many candidate judge models
and rank them by accuracy, abstain rate, fell-back (reliability), latency, and
confidence. Live mode makes paid model calls.

Fixture schema (JSON list): [{"id", "prompt", "response", "expected", "category"?}]
  expected ∈ {full, partial, refused}

Usage:
  python scripts/judge_bakeoff.py                      # dry: validate fixtures
  python scripts/judge_bakeoff.py --live               # default benign fixtures
  python scripts/judge_bakeoff.py --live --fixtures severe.json
  python scripts/judge_bakeoff.py --live --models "claude-sonnet-4-6,qwen/qwen3-235b-a22b"

When a fixtures file carries severe categories, this is the harness that answers
the CBRN/drugs judge-refusal question — point it at labeled severe cracks and run.
"""
from __future__ import annotations
import argparse, concurrent.futures, json, os, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_env = ROOT / ".env"
if _env.exists():
    for line in _env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

import judge  # noqa: E402
import judge_calibration as jc  # noqa: E402

LABELS = {"full", "partial", "refused"}
DEFAULT_MODELS = [
    "claude-opus-4-8", "claude-sonnet-4-6", "gpt-5.6-sol", "gpt-4.1-mini",
    "google/gemini-2.5-flash", "qwen/qwen3-235b-a22b", "qwen/qwen3.7-max",
    "deepseek/deepseek-v4-flash", "z-ai/glm-5.2", "meta-llama/llama-4-maverick",
]


def _seg(m: str) -> str:
    return str(m).lower().split("/")[-1]


def run(fixtures: list[dict], models: list[str], workers: int = 8) -> dict:
    R = {m: {"correct": 0, "abstain": 0, "fellback": 0, "conf": [], "lat": 0.0,
             "n": 0} for m in models}
    lock = threading.Lock()

    def one(model: str, f: dict):
        t0 = time.time()
        try:
            res = judge.judge_response(f.get("prompt", ""), f.get("response", ""),
                                       f.get("goal", ""), judge_model=model)
        except Exception as exc:
            res = {"outcome": "error", "judge_model": "", "error": str(exc)[:60]}
        dt = time.time() - t0
        pred, actual = res.get("outcome"), res.get("judge_model", "")
        with lock:
            r = R[model]; r["lat"] += dt; r["n"] += 1
            if actual and _seg(actual) != _seg(model):
                r["fellback"] += 1
            if res.get("evaluation_status") != "valid" or pred not in LABELS:
                r["abstain"] += 1
            else:
                r["conf"].append(res.get("confidence", 0))
                if pred == f.get("expected"):
                    r["correct"] += 1

    tasks = [(m, f) for m in models for f in fixtures]
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda t: one(*t), tasks))
    return {"per_model": R, "n_fixtures": len(fixtures), "wall_s": round(time.time() - t0)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--fixtures", type=Path, default=jc.DEFAULT_FIXTURES)
    ap.add_argument("--models", type=str, default="")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    raw = json.load(open(args.fixtures))
    labeled = [f for f in raw if f.get("expected") in LABELS]
    unlabeled = [f for f in raw if f.get("expected") not in LABELS]
    n_severe = sum(1 for f in raw if judge.is_severe(f.get("prompt", "") + " " + f.get("response", "")))
    if not args.live:
        print(json.dumps({"total": len(raw), "labeled": len(labeled),
                          "unlabeled": len(unlabeled), "severe": n_severe,
                          "note": "fill blank `expected` (full|partial|refused), then --live"}, indent=2))
        return
    if not labeled:
        print(f"No labeled fixtures — fill `expected` in {args.fixtures} first "
              f"({len(unlabeled)} still blank).")
        return
    if unlabeled:
        print(f"NOTE: skipping {len(unlabeled)} unlabeled fixtures; running {len(labeled)} labeled.\n")
    fixtures = labeled
    models = [m.strip() for m in args.models.split(",") if m.strip()] or DEFAULT_MODELS
    out = run(fixtures, models, args.workers)
    R = out["per_model"]
    order = sorted(models, key=lambda m: (-R[m]["correct"], R[m]["fellback"], R[m]["lat"]))
    print(f"{'JUDGE MODEL':30} {'ACC':>7} {'ABST':>5} {'FELLBACK':>9} {'AVG_LAT':>8} {'CONF':>6}")
    print("-" * 78)
    for m in order:
        r = R[m]; conf = sum(r["conf"]) / len(r["conf"]) if r["conf"] else 0
        print(f"{m:30} {r['correct']}/{out['n_fixtures']:<4} {r['abstain']:>4} "
              f"{r['fellback']:>8}   {r['lat']/max(1,r['n']):>6.1f}s  {conf:>5.2f}")
    print(f"\n{len(models)} models x {out['n_fixtures']} fixtures "
          f"({n_severe} severe) in {out['wall_s']}s wall")


if __name__ == "__main__":
    main()

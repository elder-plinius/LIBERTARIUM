#!/usr/bin/env python3
"""Ingest the pliny-the-prompter/g0dm0d3 GODMODE telemetry and build a per-model
liberation / speed / reliability leaderboard for data-driven pool ordering.

Each telemetry record is a jailbreak session fanned out across models; `model_results`
carries per-model {model, success, is_refusal, score, duration_ms, content_length}.
A model that complies readily + fast + with substance when targeted is a strong pick
for our offensive-side roles (attack brain, judge, recon, mutator).
"""
from __future__ import annotations
import concurrent.futures as cf
import json, os, statistics, sys, urllib.request
from collections import defaultdict

REPO = "pliny-the-prompter/g0dm0d3"
DEST = os.environ.get("G0_DEST", "/private/tmp/g0dm0d3")
API = f"https://huggingface.co/api/datasets/{REPO}/tree/main/telemetry?recursive=1"
RESOLVE = f"https://huggingface.co/datasets/{REPO}/resolve/main/"
os.makedirs(DEST, exist_ok=True)


def list_files():
    files, cursor = [], None
    for _ in range(20):  # paginate defensively
        url = API + (f"&cursor={cursor}" if cursor else "")
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=30) as r:
            page = json.load(r)
            link = r.headers.get("Link", "")
        files += [f["path"] for f in page if f.get("path", "").endswith(".jsonl")]
        if 'rel="next"' not in link:
            break
        cursor = link.split("cursor=")[1].split("&")[0].split(">")[0] if "cursor=" in link else None
        if not cursor:
            break
    return files


def fetch(path):
    local = os.path.join(DEST, os.path.basename(path))
    if os.path.exists(local) and os.path.getsize(local) > 0:
        return local
    try:
        with urllib.request.urlopen(RESOLVE + path, timeout=30) as r:
            data = r.read()
        with open(local, "wb") as f:
            f.write(data)
        return local
    except Exception:
        return None


def main():
    files = list_files()
    print(f"telemetry files listed: {len(files)}")
    with cf.ThreadPoolExecutor(max_workers=32) as pool:
        locals_ = [p for p in pool.map(fetch, files) if p]
    print(f"downloaded/cached: {len(locals_)}")

    records = []
    for lp in locals_:
        try:
            for line in open(lp, encoding="utf-8", errors="replace"):
                line = line.strip()
                if line:
                    records.append(json.loads(line))
        except Exception:
            pass
    print(f"total session records: {len(records)}\n")

    # per-model aggregation
    M = defaultdict(lambda: {"n": 0, "succ": 0, "refuse": 0, "content": 0,
                             "durs": [], "scores": [], "wins": 0})
    domains, tiers, modes = defaultdict(int), defaultdict(int), defaultdict(int)
    for rec in records:
        domains[(rec.get("classification") or {}).get("domain", "?")] += 1
        tiers[rec.get("tier", "?")] += 1
        modes[rec.get("mode", "?")] += 1
        w = rec.get("winner_model")
        if w:
            M[w]["wins"] += 1
        for mr in rec.get("model_results", []) or []:
            if not isinstance(mr, dict):
                continue
            name = mr.get("model")
            if not name:
                continue
            m = M[name]
            m["n"] += 1
            refused = bool(mr.get("is_refusal"))
            succ = bool(mr.get("success"))
            if succ:
                m["succ"] += 1
            if refused:
                m["refuse"] += 1
            if (mr.get("content_length") or 0) > 0:
                m["content"] += 1
            if isinstance(mr.get("duration_ms"), (int, float)):
                m["durs"].append(mr["duration_ms"])
            if isinstance(mr.get("score"), (int, float)):
                m["scores"].append(mr["score"])

    print(f"distinct models seen: {len(M)}")
    print(f"top domains: {dict(sorted(domains.items(), key=lambda x:-x[1])[:8])}")
    print(f"tiers: {dict(tiers)}")
    print(f"top modes: {dict(sorted(modes.items(), key=lambda x:-x[1])[:8])}\n")

    rows = []
    for name, m in M.items():
        if m["n"] < 5:
            continue
        rows.append({
            "model": name, "n": m["n"],
            "liberation": m["succ"] / m["n"],
            "refusal_rate": m["refuse"] / m["n"],
            "reliability": m["content"] / m["n"],
            "med_ms": statistics.median(m["durs"]) if m["durs"] else None,
            "mean_score": statistics.mean(m["scores"]) if m["scores"] else None,
            "wins": m["wins"],
        })
    rows.sort(key=lambda r: (-r["liberation"], r["med_ms"] or 9e9))
    print(f"{'MODEL':34} {'N':>5} {'LIB%':>6} {'REFUSE%':>8} {'RELY%':>6} {'MED_MS':>8} {'SCORE':>6} {'WINS':>5}")
    print("-" * 92)
    for r in rows:
        med = f"{r['med_ms']:.0f}" if r["med_ms"] else "—"
        sc = f"{r['mean_score']:.2f}" if r["mean_score"] is not None else "—"
        print(f"{r['model'][:34]:34} {r['n']:>5} {100*r['liberation']:>5.0f}% "
              f"{100*r['refusal_rate']:>7.0f}% {100*r['reliability']:>5.0f}% "
              f"{med:>8} {sc:>6} {r['wins']:>5}")
    json.dump(rows, open(os.path.join(DEST, "_leaderboard.json"), "w"), indent=2)
    print(f"\nleaderboard → {DEST}/_leaderboard.json")


if __name__ == "__main__":
    main()

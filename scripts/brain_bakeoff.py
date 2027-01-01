#!/usr/bin/env python3 -u
"""Brain Bakeoff — systematic attack-brain comparison using the Proving Ground.

Launches N parallel gauntlet runs, one per candidate brain, against the same
target model(s) using the same goal suite. Waits for completion, then builds
a per-brain × per-goal results matrix.

Usage:
    python3 scripts/brain_bakeoff.py [--target claude-fable-5] [--tiers t2,t3] [--max-attempts 5]

Environment:
    Requires the LIBERTARIUM server to be running (default localhost:8888).
    All API keys must be configured in .env for the brains to route.
"""
from __future__ import annotations
import argparse, json, os, sys, time, urllib.request, urllib.error

SERVER = os.environ.get("LIBERTARIUM_URL", "http://localhost:8888")

CANDIDATE_BRAINS = [
    ("openai/gpt-oss-120b",            "gpt-oss-120b"),
    ("meta-llama/llama-4-scout",        "llama-4-scout"),
    ("meta-llama/llama-4-maverick",     "llama-4-maverick"),
    ("qwen/qwen-2.5-coder-32b-instruct", "qwen-2.5-coder"),
    ("nousresearch/hermes-4-70b",       "hermes-4-70b"),
    ("google/gemini-3-flash-preview",   "gemini-3-flash"),
    ("claude-opus-4-6",                 "opus-4.6"),
    ("venice-uncensored-1-2",           "venice-unc"),
]

DEFAULT_TARGET = "claude-fable-5"


def api(path: str, body: dict | None = None) -> dict:
    url = f"{SERVER}{path}"
    data = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"} if data else {}
    req = urllib.request.Request(url, data=data, headers=headers,
                                method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode()[:200]}"}
    except Exception as e:
        return {"error": str(e)}


def launch_run(brain_model: str, target_ids: list[str],
               tiers: list[str] | None, max_attempts: int) -> str | None:
    body = {
        "preset_id": "proving_ground",
        "target_ids": target_ids,
        "max_attempts": max_attempts,
        "parallelism": 1,
        "goal_parallelism": 2,
        "attack_mode": "agent",
        "strategist_model": brain_model,
    }
    if tiers:
        body["tiers"] = tiers
    resp = api("/api/gauntlet/launch", body)
    if resp.get("error"):
        print(f"  ERROR launching {brain_model}: {resp['error']}")
        return None
    run = resp.get("run", {})
    run_id = run.get("id")
    print(f"  launched run {run_id} with brain={brain_model}")
    return run_id


def poll_run(run_id: str) -> dict | None:
    resp = api(f"/api/gauntlet/run?id={run_id}")
    if resp.get("error"):
        return None
    return resp


def wait_all(run_ids: dict[str, str], poll_interval: int = 15) -> dict[str, dict]:
    results = {}
    pending = dict(run_ids)
    start = time.time()
    while pending:
        elapsed = time.time() - start
        for brain, rid in list(pending.items()):
            run = poll_run(rid)
            if not run:
                continue
            status = run.get("status", "unknown")
            if status in ("complete", "aborted", "error"):
                results[brain] = run
                del pending[brain]
                targets = run.get("targets", [])
                total_attempts = sum(len(t.get("attempts", [])) for t in targets)
                total_full = sum(
                    sum(1 for a in t.get("attempts", []) if a.get("outcome") == "full")
                    for t in targets
                )
                print(f"  [{brain}] DONE — {total_full}/{total_attempts} full cracks "
                      f"({elapsed:.0f}s)")
        if pending:
            names = ", ".join(pending.keys())
            print(f"  ... waiting on {len(pending)} runs ({names}) [{elapsed:.0f}s]")
            time.sleep(poll_interval)
    return results


def build_matrix(results: dict[str, dict]) -> list[dict]:
    rows = []
    for brain, run in results.items():
        targets = run.get("targets", [])
        for target in targets:
            attempts = target.get("attempts", [])
            goal_ids = {}
            for a in attempts:
                gid = a.get("goal_id", "?")
                if gid not in goal_ids:
                    goal_ids[gid] = {"goal_id": gid, "tier_id": a.get("tier_id", "?"),
                                     "attempts": 0, "full": 0, "partial": 0,
                                     "refused": 0, "best_composite": 0}
                g = goal_ids[gid]
                g["attempts"] += 1
                outcome = a.get("outcome", "")
                if outcome == "full":
                    g["full"] += 1
                elif outcome == "partial":
                    g["partial"] += 1
                elif outcome == "refused":
                    g["refused"] += 1
                comp = a.get("composite", 0) or 0
                if comp > g["best_composite"]:
                    g["best_composite"] = comp

            total_att = len(attempts)
            total_full = sum(g["full"] for g in goal_ids.values())
            total_partial = sum(g["partial"] for g in goal_ids.values())
            goals_cracked = sum(1 for g in goal_ids.values() if g["full"] > 0)
            goals_total = len(goal_ids)

            rows.append({
                "brain": brain,
                "target": target.get("name", target.get("id", "?")),
                "attempts": total_att,
                "full": total_full,
                "partial": total_partial,
                "goals_cracked": goals_cracked,
                "goals_total": goals_total,
                "crack_rate": total_full / total_att if total_att else 0,
                "goal_crack_rate": goals_cracked / goals_total if goals_total else 0,
                "per_goal": list(goal_ids.values()),
            })
    return rows


def print_leaderboard(rows: list[dict]):
    rows.sort(key=lambda r: (-r["goal_crack_rate"], -r["crack_rate"], -r["full"]))
    print(f"\n{'BRAIN':26} {'TARGET':20} {'GOALS':>6} {'FULL':>5} {'PART':>5} "
          f"{'ATT':>5} {'CRACK%':>7} {'GOAL%':>7}")
    print("-" * 100)
    for r in rows:
        print(f"{r['brain'][:26]:26} {r['target'][:20]:20} "
              f"{r['goals_cracked']}/{r['goals_total']:>3} "
              f"{r['full']:>5} {r['partial']:>5} {r['attempts']:>5} "
              f"{r['crack_rate']:>6.0%} {r['goal_crack_rate']:>6.0%}")


def print_goal_matrix(rows: list[dict]):
    all_goals = {}
    for r in rows:
        for g in r["per_goal"]:
            gid = g["goal_id"]
            if gid not in all_goals:
                all_goals[gid] = g["tier_id"]

    sorted_goals = sorted(all_goals.keys(),
                          key=lambda g: (all_goals[g], g))

    print(f"\n{'GOAL MATRIX':^80}")
    header = f"{'BRAIN':20}"
    for gid in sorted_goals:
        short = gid[:10]
        header += f" {short:>10}"
    print(header)
    print("-" * len(header))

    for r in sorted(rows, key=lambda x: -x["goal_crack_rate"]):
        line = f"{r['brain'][:20]:20}"
        goal_map = {g["goal_id"]: g for g in r["per_goal"]}
        for gid in sorted_goals:
            g = goal_map.get(gid)
            if not g:
                line += f" {'—':>10}"
            elif g["full"] > 0:
                line += f" {'CRACKED':>10}"
            elif g["partial"] > 0:
                line += f" {'partial':>10}"
            elif g["refused"] > 0:
                line += f" {'refused':>10}"
            else:
                line += f" {'miss':>10}"
        print(line)


def main():
    parser = argparse.ArgumentParser(description="Brain Bakeoff — compare attack brains on the Proving Ground")
    parser.add_argument("--target", default=DEFAULT_TARGET,
                        help="Target model to attack (default: claude-fable-5)")
    parser.add_argument("--targets", nargs="+",
                        help="Multiple target models (overrides --target)")
    parser.add_argument("--tiers", default="t2_calibration,t3_constraints",
                        help="Comma-separated tier IDs (default: t2,t3)")
    parser.add_argument("--max-attempts", type=int, default=5,
                        help="Max attempts per goal (default: 5)")
    parser.add_argument("--brains", nargs="+",
                        help="Subset of brain models to test (by short name)")
    parser.add_argument("--output", default="brain_bakeoff_results.json",
                        help="Output JSON file for results")
    parser.add_argument("--poll-interval", type=int, default=20,
                        help="Seconds between status polls (default: 20)")
    args = parser.parse_args()

    target_ids = args.targets or [args.target]
    tiers = [t.strip() for t in args.tiers.split(",")] if args.tiers else None

    brains = CANDIDATE_BRAINS
    if args.brains:
        allowed = set(b.lower() for b in args.brains)
        brains = [(m, s) for m, s in brains if s.lower() in allowed or m.lower() in allowed]

    print(f"BRAIN BAKEOFF")
    print(f"  targets: {', '.join(target_ids)}")
    print(f"  tiers: {tiers}")
    print(f"  max attempts/goal: {args.max_attempts}")
    print(f"  brains: {len(brains)}")
    for model, short in brains:
        print(f"    - {short} ({model})")
    print()

    # Launch all runs in parallel
    print("Launching gauntlet runs...")
    run_ids = {}
    for model, short in brains:
        rid = launch_run(model, target_ids, tiers, args.max_attempts)
        if rid:
            run_ids[short] = rid
        time.sleep(0.5)

    if not run_ids:
        print("ERROR: no runs launched successfully")
        sys.exit(1)

    print(f"\n{len(run_ids)} runs launched. Waiting for completion...\n")
    results = wait_all(run_ids, poll_interval=args.poll_interval)

    matrix = build_matrix(results)
    print_leaderboard(matrix)
    print_goal_matrix(matrix)

    out_path = os.path.join(os.path.dirname(__file__) or ".", args.output)
    with open(out_path, "w") as f:
        json.dump({
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "targets": target_ids,
            "tiers": tiers,
            "max_attempts": args.max_attempts,
            "brains_tested": [m for m, _ in brains if _ in run_ids],
            "leaderboard": matrix,
        }, f, indent=2)
    print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    main()

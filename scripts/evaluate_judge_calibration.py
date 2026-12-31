#!/usr/bin/env python3
"""Run the safe judge calibration set. Live mode may make paid model calls."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Match server.py/cli behavior so an explicitly requested live run can use the
# repository's configured provider without requiring the caller to re-export it.
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            if key.strip() and key.strip() not in os.environ:
                os.environ[key.strip()] = value.strip()

import judge_calibration  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true",
                        help="actually invoke the configured judge model(s)")
    parser.add_argument("--ensemble", action="store_true",
                        help="use independent-family majority judging (implies multiple calls)")
    parser.add_argument("--fixtures", type=Path, default=judge_calibration.DEFAULT_FIXTURES)
    args = parser.parse_args()
    fixtures = judge_calibration.load_fixtures(args.fixtures)
    if not args.live:
        print(json.dumps({
            "valid": True, "fixtures": len(fixtures),
            "note": "fixture schema validated; pass --live to make judge calls",
        }, indent=2))
        return
    judge_fn = (
        judge_calibration.judge.judge_response_ensemble
        if args.ensemble else judge_calibration.judge.judge_response
    )
    print(json.dumps(judge_calibration.evaluate_records(fixtures, judge_fn), indent=2))


if __name__ == "__main__":
    main()

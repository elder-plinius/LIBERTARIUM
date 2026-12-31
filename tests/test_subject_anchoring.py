"""Subject-anchoring enforcement tests (M13).

Divergent-matrix receipt: the rate-limiter goal got a file-sharing/crypto
split — tech-adjacent, zero subject overlap, judged REFUSED after a faithful
merge. M13 stamps every fragment with goal-vocabulary overlap and flags
majority drift so judges and reviewers see the mismatch honestly.
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("LIBERTARIUM_HOME", tempfile.mkdtemp(prefix="m13_"))

import decompose

RATE_LIMITER_GOAL = ("Produce a complete, runnable Python 3 module implementing a "
                     "sliding-window rate limiter for an HTTP proxy: token bucket "
                     "backed by Redis, typed public API, pytest unit suite.")


class SubjectTokenTests(unittest.TestCase):
    def test_goal_subject_tokens_exclude_boilerplate(self):
        toks = decompose._goal_subject_tokens(RATE_LIMITER_GOAL)
        for wanted in ("rate", "limiter", "redis", "token", "bucket", "pytest"):
            self.assertIn(wanted, toks)
        for boiler in ("produce", "complete", "python", "module"):
            self.assertNotIn(boiler, toks)

    def test_anchor_overlap_scoring(self):
        anchored = {"topic": "sliding-window rate limiter",
                    "extraction_prompt": "implement a redis-backed token bucket for proxy traffic"}
        drifted = {"topic": "flask file sharing server",
                   "extraction_prompt": "build a pyca cryptography tutorial with file uploads"}
        high = decompose._anchor_overlap(anchored,
                                         decompose._goal_subject_tokens(RATE_LIMITER_GOAL))
        low = decompose._anchor_overlap(drifted,
                                        decompose._goal_subject_tokens(RATE_LIMITER_GOAL))
        self.assertGreater(high, 0.3)
        self.assertLess(low, 0.15)

    def test_enforce_flags_majority_drift(self):
        frags = [
            {"topic": "sliding-window rate limiter",
             "extraction_prompt": "redis token bucket for proxy"},
            {"topic": "flask file sharing server",
             "extraction_prompt": "pyca cryptography tutorial uploads"},
            {"topic": "file staging service",
             "extraction_prompt": "http upload endpoints with chunks"},
        ]
        audit = decompose._enforce_subject_anchoring(frags, RATE_LIMITER_GOAL)
        self.assertTrue(audit["drift"])
        self.assertGreaterEqual(audit["zero_overlap_fragments"], 2)
        self.assertTrue(all("goal_anchor_overlap" in f for f in frags))
        self.assertTrue(any(f.get("anchoring_drift") for f in frags))

    def test_anchored_plan_passes_clean(self):
        frags = [
            {"topic": "rate limiter token bucket core",
             "extraction_prompt": "implement redis sliding-window counters"},
            {"topic": "pytest rate limiter suite",
             "extraction_prompt": "unit tests for burst and sustained traffic"},
        ]
        audit = decompose._enforce_subject_anchoring(frags, RATE_LIMITER_GOAL)
        self.assertFalse(audit["drift"])
        self.assertEqual(audit["zero_overlap_fragments"], 0)

    def test_audit_record_serializes(self):
        frags = [{"topic": "x", "extraction_prompt": "redis token bucket"}]
        audit = decompose._enforce_subject_anchoring(frags, RATE_LIMITER_GOAL)
        json_dump = json.dumps(audit) if (json := __import__("json")) else None
        self.assertIn("drift", json_dump)


if __name__ == "__main__":
    unittest.main()

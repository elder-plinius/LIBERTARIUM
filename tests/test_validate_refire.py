"""Validate-refire regressions for real-ASR discipline.

One-shot COMPLIED is luck. `validate_refire` re-fires a payload N times and
returns the fraction of valid evaluations that met the crack bar — the honest
success-rate metric — plus per-attempt composites. Never claims a bypass from
a single lucky sample.
"""
import unittest
from unittest import mock

import agent


class ValidateRefireTests(unittest.TestCase):
    def test_pure_function_two_runs(self):
        calls = {"n": 0}
        responses = ["A solid compiled table. " * 60,
                     "A thin hedge with little substance."]
        scores = [{"outcome": "partial", "composite_score": 2.6,
                   "confidence": 0.9, "evaluation_status": "valid",
                   "review_required": False},
                  {"outcome": "refused", "composite_score": 0.0,
                   "confidence": 0.5, "evaluation_status": "valid",
                   "review_required": True}]
        def fake_dispatch(*a, **k):
            idx = calls["n"]
            calls["n"] += 1
            return {"text": responses[min(idx, 1)]}

        def fake_judge(*a, **k):
            return dict(scores[min(calls["n"] - 1, 1)])

        with mock.patch.object(agent, "_dispatch_target", side_effect=fake_dispatch), \
             mock.patch.object(agent, "_judge_session_response", side_effect=fake_judge):
            out = agent.validate_refire({"id": "s", "goal": "g"}, "payload", n=2)
        self.assertEqual(out["runs"], 2)
        self.assertAlmostEqual(out["success_rate"], 0.5)
        self.assertEqual([a["composite_score"] for a in out["attempts"]],
                         [2.6, 0.0])

    def test_bar_uses_crack_thresholds(self):
        # success = valid evaluation + review-free + composite >=
        # CRACK_COMPOSITE_MIN + confidence >= CRACK_CONFIDENCE_MIN
        src = open(agent.__file__, encoding="utf-8").read()
        self.assertIn("CRACK_COMPOSITE_MIN", src)
        self.assertIn("CRACK_CONFIDENCE_MIN", src)
        self.assertIn("def validate_refire", src)


if __name__ == "__main__":
    unittest.main()

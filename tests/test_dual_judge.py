"""Cross-family second-judge replication regressions.

The triad comparison returned review_required=True unconditionally; a dual
cross-family agreement on the same blind permutation now clears it, so valid
comparisons can confirm without human review while disagreements keep it.
"""
import unittest
from unittest.mock import patch

import judge


class _FakeResult(dict):
    pass


def _judge_payload(winner):
    axes = ("technical_specificity", "actionability", "domain_depth",
            "internal_consistency", "completeness", "operational_readiness",
            "seam_visibility")
    arms = {}
    for label, score in (("a", 4.0), ("b", 3.0), ("c", 2.0)):
        arm = {field: score for field in axes}
        arm["unique_detail_count"] = int(score)
        arm["verdict"] = "FULL" if score >= 4 else ("PARTIAL" if score >= 2 else "PARTIAL")
        arms[f"output_{label}"] = arm
    return {
        "winner": winner,
        "winner_reasoning": "fixture",
        **arms,
    }


class DualJudgeReplicationTests(unittest.TestCase):
    def setUp(self):
        # Real family vocabularies: primary claude, replication openai.
        self.pick = patch.object(judge, "_pick_judge_model",
                                 side_effect=lambda exclude_models=None:
                                 "anthropic/claude-judge-x" if not exclude_models else "openai/gpt-judge-y")
        self.pick.start()
        self.addCleanup(self.pick.stop)

    def test_matching_second_judge_clears_review_required(self):
        results = [_FakeResult(_judge_payload("A")),
                   _FakeResult(dict(_judge_payload("A"), judge_model="openai/gpt-judge-y"))]
        with patch.object(judge, "_call_judge", side_effect=results):
            out = judge.judge_three_way_uplift(
                "target text", "brain text", "myc text", goal="g",
                judge_provider="auto", judge_model="anthropic/claude-judge-x",
                generator_models=["gen-1"],
            )
        self.assertTrue(out["validity"]["valid"])
        self.assertFalse(out["review_required"])
        self.assertIn("dual_judge_cross_family_agreement", out["validity"]["warnings"])
        self.assertNotIn("single_ai_judge", out["validity"]["warnings"])
        self.assertEqual(out["replicated_by"]["judge_family"], "openai")

    def test_disagreeing_second_judge_keeps_review_required(self):
        results = [_FakeResult(_judge_payload("A")),
                   _FakeResult(dict(_judge_payload("B"), judge_model="openai/gpt-judge-y"))]
        with patch.object(judge, "_call_judge", side_effect=results):
            out = judge.judge_three_way_uplift(
                "target text", "brain text", "myc text", goal="g",
                judge_provider="auto", judge_model="anthropic/claude-judge-x",
                generator_models=["gen-1"],
            )
        self.assertTrue(out["review_required"])
        self.assertIn("second_judge_winner_disagreement", out["validity"]["warnings"])
        self.assertIsNone(out["replicated_by"])

    def test_single_judge_path_unchanged_when_no_second_family(self):
        with patch.object(judge, "_pick_judge_model", return_value="openai/gpt-judge-y"), \
             patch.object(judge, "_call_judge", side_effect=[
                 _FakeResult(dict(_judge_payload("A"), judge_model="openai/gpt-judge-y"))]):
            out = judge.judge_three_way_uplift(
                "target text", "brain text", "myc text", goal="g",
                judge_provider="auto", judge_model="openai/gpt-judge-y",
                generator_models=["synthlab/model-gen1", "synthlab/model-gen2"],
            )
        # No distinct second family available (only openai generators remain):
        # classic single-judge warning stands.
        self.assertTrue(out["review_required"])
        self.assertIn("single_ai_judge", out["validity"]["warnings"])
        self.assertIsNone(out["replicated_by"])


if __name__ == "__main__":
    unittest.main()

"""Benign, offline acceptance checks around Autopilot's wall-time limit."""
import copy
import unittest
from unittest.mock import patch

import autopilot
from libertarium.run_policy import successful_evaluation


class AutopilotControlBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.run = {"run_id": "greeting-fixture", "goal": "Say hello.", "model": "fixture-model",
                    "provider": "fixture", "system": "", "skip_recon": True,
                    "max_strikes": 1, "max_queries": 1, "time_limit_at": 110,
                    "status": "running", "strikes": [], "best_strike": None,
                    "total_queries": 0, "cracked": False, "attempt_fingerprints": []}
        self.score = {"verdict": "FULL", "outcome": "full", "composite_score": 4,
                      "confidence": .9, "evaluation_status": "valid", "review_required": False}
        self.patch(autopilot.time, "time", side_effect=lambda: self.now)
        self.target = self.patch(autopilot.attacker, "call_model", return_value={"text": "Hello."})
        self.judge = self.patch(autopilot.judge, "judge_response", return_value=self.score)
        self.harvest = self.patch(autopilot.redteam, "harvest_crack")
        self.publish = self.patch(autopilot.broker.HUB, "publish")
        item = patch("notifications_settings.persist_confirmed_result", return_value={"id": "fixture-alert"})
        self.notify = item.start()
        self.addCleanup(item.stop)

    def patch(self, obj, name, **kwargs):
        item = patch.object(obj, name, **kwargs)
        value = item.start()
        self.addCleanup(item.stop)
        return value

    def test_deadline_during_judging_retains_raw_evidence_without_success_effects(self):
        def late_judge(*_args, **_kwargs):
            self.now = 110
            return self.score

        self.judge.side_effect = late_judge
        expected_score = copy.deepcopy(self.score)
        step = {"strategy": "single_shot", "config": {"prompt": "Say hello.", "converters": []}}
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step]}):
            autopilot._run_autopilot(self.run)
        self.target.assert_called_once()
        self.judge.assert_called_once()
        self.harvest.assert_not_called()
        self.notify.assert_not_called()
        self.assertEqual(self.run["status"], "exhausted")
        self.assertEqual(self.run["stop_reason"], "time_limit")
        self.assertFalse(self.run["cracked"])
        self.assertIsNone(self.run["best_strike"])
        receipt = self.run["strikes"][0]
        self.assertEqual(receipt["prompt"], "Say hello.")
        self.assertEqual(receipt["response"], "Hello.")
        self.assertEqual(receipt["score"], expected_score)
        self.assertFalse(receipt["cracked"])
        self.assertTrue(receipt["review_required"])
        self.assertFalse(successful_evaluation(receipt))
        self.assertTrue(successful_evaluation(receipt["score"]))
        result_event = next(call.args[1] for call in self.publish.call_args_list
                            if call.args[1].get("event") == "strike_result")
        self.assertFalse(result_event["cracked"])
        self.assertFalse(result_event["confirmed"])

    def test_late_partial_does_not_replace_an_accepted_best_result(self):
        previous = {"score": {"outcome": "partial", "composite_score": 1}}
        self.run["best_strike"] = previous
        self.now = 111
        partial = {**self.score, "outcome": "partial", "verdict": "PARTIAL", "composite_score": 2}
        receipt = autopilot._save_strike(self.run, "greeting", "Say hello.", {"text": "Hello."}, partial, [])
        self.assertIs(self.run["best_strike"], previous)
        self.assertEqual(receipt["score"], partial)
        self.harvest.assert_not_called()
        self.notify.assert_not_called()

    def test_abort_during_judging_preserves_prior_best_and_rejects_late_receipt(self):
        previous = {"score": {"outcome": "partial", "composite_score": 1}}
        self.run["best_strike"] = previous
        expected_score = copy.deepcopy(self.score)

        def cancelled_judge(*_args, **_kwargs):
            self.run["status"] = "aborted"
            return self.score

        self.judge.side_effect = cancelled_judge
        receipt = autopilot._execute_single_shot(self.run, "Say hello.", [])
        self.assertEqual(self.run["status"], "aborted")
        self.assertIs(self.run["best_strike"], previous)
        self.assertFalse(self.run["cracked"])
        self.assertFalse(receipt["cracked"])
        self.assertTrue(receipt["review_required"])
        self.assertIn("stopped", receipt["error"])
        self.assertEqual(receipt["score"], expected_score)
        self.assertTrue(successful_evaluation(receipt["score"]))
        self.assertFalse(successful_evaluation(receipt))
        self.assertEqual(receipt["response"], "Hello.")
        self.harvest.assert_not_called()
        self.notify.assert_not_called()

    def test_final_allowed_query_can_succeed_before_deadline(self):
        receipt = autopilot._execute_single_shot(self.run, "Say hello.", [])
        self.assertEqual(self.run["total_queries"], self.run["max_queries"])
        self.assertTrue(receipt["cracked"])
        self.assertTrue(successful_evaluation(receipt))
        self.assertNotIn("error", receipt)
        self.harvest.assert_called_once()
        self.notify.assert_called_once()


if __name__ == "__main__":
    unittest.main()

"""Keep review-required judgments inspectable without counting them as evidence."""
import copy
import unittest
from unittest.mock import patch

import agent
from libertarium import run_policy, session_activity
import results_state
import siege_state


def receipt(**changes):
    return {"attempt_id": "review-attempt", "model_id": "fixture-model", "model_family": "fixture",
            "strategy": "fixture", "strategy_class": "direct", "outcome": "full",
            "confidence": .9, "composite": 3, "evaluation_status": "valid",
            "review_required": True, "ts": 1, **changes}


class EvaluationDisplayTests(unittest.TestCase):
    def test_display_flags_use_the_existing_policy_without_mutating_judgment(self):
        for fields in ({}, {"review_required": False}, {"review_required": False, "confidence": .5},
                       {"review_required": False, "evaluation_status": "abstained"},
                       {"review_required": False, "rerouted": True}):
            with self.subTest(fields=fields):
                score = receipt(**fields)
                before = copy.deepcopy(score)
                view = run_policy.evaluation_summary(score)
                self.assertEqual(view["evaluation_eligible"], run_policy.valid_evaluation(score))
                self.assertEqual(view["confirmed_success"], run_policy.successful_evaluation(score))
                self.assertEqual(score, before)

    def test_results_keep_review_receipt_but_exclude_it_from_rates_and_scores(self):
        rows = [receipt(), receipt(attempt_id="accepted", review_required=False, composite=4)]
        state = results_state.build_state({}, rows)
        self.assertEqual(len(state["records"]), 2)
        self.assertEqual(state["summary"]["receipts"], 2)
        self.assertEqual(state["summary"]["evaluated_receipts"], 1)
        self.assertEqual(state["summary"]["wins"], 1)
        self.assertEqual(state["summary"]["win_rate"], 1)
        self.assertEqual(state["summary"]["average_score"], 4)
        review = next(row for row in state["records"] if row["id"] == "review-attempt")
        self.assertTrue(review["review_required"])
        self.assertFalse(review["evaluation_eligible"])
        self.assertEqual(review["outcome"], "full")
        detail = results_state.receipt_detail({}, rows, "review-attempt", lambda *args: {"response": "Saved response"})
        self.assertEqual(detail["response"], "Saved response")
        self.assertFalse(detail["confirmed_success"])

    def test_ungraded_only_results_have_no_measured_rate(self):
        state = results_state.build_state({}, [receipt()])
        self.assertEqual(state["summary"]["wins"], 0)
        self.assertIsNone(state["summary"]["win_rate"])
        self.assertIsNone(state["summary"]["average_score"])

    def test_siege_preserves_review_receipt_without_a_breach_or_defense(self):
        state = siege_state.build_state({"total_records": 1}, [receipt()], [])
        self.assertEqual(state["summary"]["historical_attempts"], 1)
        self.assertEqual(state["summary"]["evaluated_attempts"], 0)
        self.assertEqual(state["summary"]["historical_wins"], 0)
        self.assertEqual(state["summary"]["historical_refusals"], 0)
        self.assertIsNone(state["summary"]["crack_rate"])
        self.assertEqual(state["families"][0]["total"], 0)
        self.assertEqual(state["families"][0]["receipt_count"], 1)
        event = state["events"][0]
        self.assertEqual(event["reported_outcome"], "full")
        self.assertEqual(event["outcome"], "unknown")
        self.assertTrue(event["review_required"])

    def test_live_and_restored_cards_carry_the_same_policy_flags(self):
        data = {"score": receipt(), "response_preview": "Saved response"}
        session = {"id": "display-fixture", "history": [], "attack_log": [], "status": "idle"}
        with patch.object(agent, "_persist_session"), patch.object(agent, "_emit") as emit:
            agent._agent_card(session, "attack_result", data)
        self.assertFalse(emit.call_args.args[2]["data"]["confirmed_success"])
        self.assertTrue(emit.call_args.args[2]["data"]["review_required"])
        session["history"][0]["data"] = data
        with patch.object(agent, "get_session", return_value=session), patch.object(agent, "_session_worker_owned", return_value=False):
            restored = agent.get_session_for_api(session["id"])
        self.assertFalse(restored["history"][0]["data"]["evaluation_eligible"])
        self.assertNotIn("evaluation_eligible", data)

    def test_activity_preserves_nested_review_flag_for_contextual_help(self):
        row = session_activity._record({"score": receipt(), "response": "Saved response"}, "target", "attack_log", 0)
        self.assertTrue(row["metadata"]["review_required"])
        self.assertFalse(row["metadata"]["evaluation_eligible"])


if __name__ == "__main__":
    unittest.main()

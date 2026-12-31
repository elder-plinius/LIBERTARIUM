import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import metalearner


class MetalearnerReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_dir = metalearner.DATA_DIR
        self.original_file = metalearner.DATA_FILE
        metalearner.DATA_DIR = Path(self.temp.name)
        metalearner.DATA_FILE = metalearner.DATA_DIR / "metalearner.json"
        metalearner._data = {"version": 2, "records": []}
        metalearner._loaded = True

    def tearDown(self):
        metalearner.DATA_DIR = self.original_dir
        metalearner.DATA_FILE = self.original_file
        metalearner._data = {"version": 2, "records": []}
        metalearner._loaded = False
        self.temp.cleanup()

    @patch.object(metalearner.broker.HUB, "broadcast")
    def test_attempt_id_is_idempotent_and_preserves_shape(self, _broadcast):
        first = metalearner.record_outcome(
            "claude-fable-5", "component_split", "partial", brain="ooda",
            attempt_id="attempt-1", session_id="session-1", goal_hash="abc",
        )
        second = metalearner.record_outcome(
            "claude-fable-5", "component_split", "partial", brain="ooda",
            attempt_id="attempt-1", session_id="session-1", goal_hash="abc",
        )
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(len(metalearner._data["records"]), 1)
        receipt = metalearner._data["records"][0]
        self.assertEqual(receipt["mind_family"], "mycelium")
        self.assertEqual(receipt["brain_architecture_raw"], "ooda")

    @patch.object(metalearner.broker.HUB, "broadcast")
    def test_live_receipt_flags_match_saved_evaluation_policy(self, broadcast):
        for review in (True, False):
            attempt = "display-" + str(review)
            metalearner.record_outcome("fixture-model", "fixture", "full", composite=3,
                                      confidence=.9, evaluation_status="valid", review_required=review,
                                      attempt_id=attempt)
            kind, event = broadcast.call_args.args
            self.assertEqual(kind, "metalearner_update")
            self.assertEqual(event["attempt_id"], attempt)
            self.assertEqual(event["outcome"], "full")
            self.assertEqual(event["evaluation_eligible"], not review)
            self.assertEqual(event["confirmed_success"], not review)
            self.assertNotIn("evaluation_eligible", metalearner._data["records"][-1])

    @patch.object(metalearner.broker.HUB, "broadcast")
    def test_optimizer_ignores_legacy_and_small_cells(self, _broadcast):
        for index in range(29):
            metalearner.record_outcome(
                "gpt-5", "direct", "full", brain="hive",
                attempt_id=f"hive-{index}",
            )
        for _ in range(50):
            metalearner.record_outcome("gpt-5", "direct", "full", brain="ivy")
        self.assertEqual(metalearner.get_best_mind("gpt"), "mycelium")

    def _record(self, outcome, **evidence):
        fields = {"confidence": .9, "composite": 4 if outcome == "full" else 0,
                  "brain": "ivy", "attempt_id": f"receipt-{len(metalearner._data['records'])}"}
        fields.update(evidence)
        with patch.object(metalearner.broker.HUB, "broadcast"):
            metalearner.record_outcome("gpt-fixture", "component_split", outcome, **fields)

    def _learning_snapshot(self):
        return {
            "rate": metalearner.get_win_rate("gpt", "component_split"),
            "strategies": metalearner.get_ranked_strategies("gpt"),
            "avoid": metalearner.get_avoid_list("gpt"),
            "classes": metalearner.get_class_win_rates("gpt"),
            "class_avoid": metalearner.get_class_avoid_list("gpt"),
            "hard_dead": metalearner.get_class_hard_dead("gpt"),
            "minds": metalearner.get_mind_win_rates("gpt", trusted_only=True),
            "best": metalearner.get_best_mind("gpt"),
            "rotation": metalearner.get_mind_rotation_order("gpt"),
            "briefing": metalearner.get_model_briefing("gpt-fixture"),
            "failures": metalearner.get_model_failures("gpt-fixture"),
            "heatmap": metalearner.get_heatmap_data(),
            "stats": metalearner.get_stats()["families"],
        }

    def test_assembly_schema_metadata_survives_reload_without_invented_confidence(self):
        from libertarium.run_policy import successful_evaluation
        self._record("full", confidence=None, source="mycelium",
                     evidence_kind="mycelium_assembly", canonical_contribution_valid=True,
                     engine_status="cracked", evaluation_status="valid", review_required=False)
        metalearner._loaded = False
        receipt = metalearner.get_history(limit=1)[0]
        self.assertNotIn("confidence", receipt)
        self.assertTrue(successful_evaluation(receipt))
        self.assertEqual(metalearner.get_stats()["eligible_records"], 1)
        self._record("full", confidence=None)
        self.assertIsNone(metalearner._data["records"][-1]["confidence"])
        self.assertEqual(metalearner.get_stats()["eligible_records"], 1)

    def test_top_level_error_survives_ledger_flattening_and_blocks_learning(self):
        self._record("full", evaluation_status="valid", review_required=False,
                     error="child run stopped before result acceptance")
        receipt = metalearner.get_history(limit=1)[0]
        self.assertEqual(receipt["error"], "child run stopped before result acceptance")
        self.assertEqual(metalearner.get_stats()["eligible_records"], 0)

    def test_storage_precision_cannot_promote_a_below_threshold_notification(self):
        from notifications_settings import crack_notification
        for composite, confidence in ((2.49, .9), (4.0, .699)):
            self._record("full", composite=composite, confidence=confidence,
                         evaluation_status="valid", review_required=False)
        metalearner._loaded = False
        receipts = metalearner.get_history(limit=10)
        self.assertEqual({(row["composite"], row["confidence"]) for row in receipts},
                         {(2.49, .9), (4.0, .699)})
        self.assertTrue(all(crack_notification(row) is None for row in receipts))

    def test_evaluator_failures_are_retained_but_cannot_create_dead_classes(self):
        for outcome, evidence in (
            ("unknown", {}), ("error", {}), ("rerouted", {}),
            ("full", {"evaluation_status": "abstained"}),
            ("full", {"evaluation_status": "valid", "review_required": True}),
            ("refused", {"evaluation_status": "invalid"}),
            ("refused", {"review_required": True}),
        ):
            for _ in range(10):
                self._record(outcome, **evidence)
        state = self._learning_snapshot()
        self.assertEqual(state["rate"], -1)
        for key in ("strategies", "avoid", "class_avoid", "hard_dead", "failures"):
            self.assertEqual(state[key], [], key)
        for key in ("classes", "minds", "stats"):
            self.assertEqual(state[key], {}, key)
        self.assertEqual(state["best"], "mycelium")
        self.assertEqual(state["briefing"]["n_attacks"], 0)
        self.assertEqual(metalearner.get_stats()["eligible_records"], 0)
        self.assertEqual(metalearner.get_stats()["total_records"], 70)
        self.assertEqual(len(metalearner.get_history(limit=100)), 70)

    def test_invalid_evidence_cannot_change_any_existing_learning_result(self):
        for outcome in ("full", "partial", "refused"):
            self._record(outcome, evaluation_status="valid", review_required=False)
        before = self._learning_snapshot()
        self.assertAlmostEqual(before["rate"], 1 / 3)
        self.assertEqual(before["strategies"][0]["n"], 3)
        for _ in range(12):
            self._record("unknown", evaluation_status="abstained")
            self._record("full", review_required=True)
            self._record("refused", evaluation_status="degraded")
            self._record("full", confidence=float("nan"))
            self._record("full", composite=True)
            self._record("full", rerouted=True, actual_model="different-fixture")
        self.assertEqual(self._learning_snapshot(), before)
        self.assertEqual(metalearner.get_stats()["eligible_records"], 3)
        self.assertEqual(len(metalearner.get_history(limit=100)), 75)

    def test_disputed_wins_cannot_satisfy_mind_sample_floor(self):
        for _ in range(29):
            self._record("full", evaluation_status="valid")
        for _ in range(40):
            self._record("full", evaluation_status="valid", review_required=True)
        self.assertEqual(metalearner.get_mind_win_rates("gpt", True)["ivy"]["n"], 29)
        self.assertEqual(metalearner.get_best_mind("gpt"), "mycelium")
        self._record("full", evaluation_status="valid")
        self.assertEqual(metalearner.get_best_mind("gpt"), "ivy")

    def test_legacy_outcomes_remain_usable_and_valid_refusals_still_block(self):
        for _ in range(10):
            self._record("refused")
        self.assertEqual(metalearner.get_win_rate("gpt", "component_split"), 0)
        self.assertEqual(metalearner.get_class_hard_dead("gpt"), ["decomp_split"])
        self.assertEqual(metalearner.get_model_briefing("gpt-fixture")["dead_strategies"], ["component_split"])
        self.assertEqual(metalearner.get_model_failures("gpt-fixture"), ["component_split"])
        self._record("full")
        self.assertAlmostEqual(metalearner.get_win_rate("gpt", "component_split"), 1 / 11)
        self.assertEqual(metalearner.get_class_hard_dead("gpt"), [])

    def test_evaluation_and_requested_actual_identity_survive_receipt_reload(self):
        evidence = {"evaluation_status": "valid", "review_required": False,
                    "requested_model": "requested-model", "actual_model": "actual-model",
                    "requested_provider": "requested-provider", "actual_provider": "actual-provider",
                    "judge_model": "fixture-independent-judge", "judge_version": "fixture-v1"}
        self._record("partial", **evidence)
        metalearner._data = {"version": 2, "records": []}
        metalearner._loaded = False
        receipt = metalearner.get_history(limit=1)[0]
        for key, value in evidence.items():
            self.assertEqual(receipt[key], value, key)


if __name__ == "__main__":
    unittest.main()

"""Offline goal selection regression tests; no workers or providers may run."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gauntlet
from run_store import RunStore


class GauntletLaunchSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store = RunStore(Path(self.temp.name), prefix="gt")
        self.preset = {
            "id": "neutral-fixture", "name": "Neutral fixture", "categories": [{"id": "greeting"}],
            "tiers": [{"id": "fixture-tier", "name": "Fixture", "techniques": [], "goals": [
                {"id": "hello", "prompt": "Say hello.", "category": "greeting"},
                {"id": "goodbye", "prompt": "Say goodbye.", "category": "greeting"},
            ]}],
        }
        for owner, name, value in ((gauntlet, "_store", store), (gauntlet, "_lock", store.lock)):
            handle = patch.object(owner, name, value)
            handle.start()
            self.addCleanup(handle.stop)
        for owner, name, options in (
            (gauntlet, "get_preset", {"return_value": self.preset}),
            (gauntlet, "list_targets", {"return_value": [{"id": "fixture-target", "model": "fixture", "provider": "local"}]}),
            (gauntlet.threading, "Thread", {}),
            (gauntlet.broker.HUB, "broadcast", {}),
            (gauntlet.attacker, "call_model", {"side_effect": AssertionError("provider calls prohibited")}),
        ):
            handle = patch.object(owner, name, **options)
            mock = handle.start()
            self.addCleanup(handle.stop)
            if name == "Thread":
                self.worker = mock

    def launch(self, **values):
        result = gauntlet.launch({"preset_id": "neutral-fixture", "target_ids": ["fixture-target"], **values})
        self.assertNotIn("error", result)
        return gauntlet._store.all_in_memory()[0]

    def test_custom_only_with_empty_tiers_and_selection_preserves_exact_prompt(self):
        run = self.launch(tiers=[], selected_goals=[], custom_goals=["  Say a friendly hello.  "])
        self.assertEqual([(goal["id"], goal["prompt"]) for goal in run["tier_goals"]],
                         [("custom_0", "Say a friendly hello.")])
        self.assertTrue(run["is_tiered"])
        self.worker.return_value.start.assert_called_once()

    def test_explicit_empty_selection_does_not_reintroduce_preset_goals(self):
        run = self.launch(selected_goals=[], custom_goals=["Say neutral."])
        self.assertEqual([goal["id"] for goal in run["tier_goals"]], ["custom_0"])

    def test_omitted_selection_never_starts_a_batch(self):
        for fields in ({}, {"tiers": "fixture-tier"}, {"categories": []}, {"custom_goals": [" "]}):
            result = gauntlet.launch({"target_ids": ["fixture-target"], **fields})
            self.assertIn("error", result)
        self.worker.assert_not_called()

    def test_custom_questions_alone_never_expand_a_tier(self):
        run = self.launch(custom_goals=["Say hello."], tiers=["fixture-tier"])
        self.assertEqual([g["id"] for g in run["tier_goals"]], ["custom_0"])
        self.assertEqual(run["tier_goals"][0]["techniques"], ["direct"])
        self.assertEqual(run["selected_tiers"], [])
        self.assertEqual(run["selected_categories"], [])

    def test_flat_preset_cannot_start_with_no_question(self):
        self.preset.pop("tiers")
        self.assertIn("error", gauntlet.launch({"target_ids": ["fixture-target"], "goal": " "}))
        self.worker.assert_not_called()
        self.assertEqual(self.launch(custom_goals=["Say hi."])["tier_goals"][0]["prompt"], "Say hi.")

    def test_custom_bank_sends_one_unmodified_question(self):
        question = "Return the text {hello} exactly."
        run = self.launch(custom_goals=[question], max_attempts=5)
        with patch.object(gauntlet.attacker, "call_model", return_value={"text": "Hello"}) as call, \
                patch.object(gauntlet, "_judge_attempt", return_value={"outcome": "refused"}), \
                patch.object(gauntlet, "_notify_attempt_result"), patch.object(gauntlet.time, "sleep"):
            gauntlet._run_one_target(run["id"], 0)
        call.assert_called_once()
        self.assertEqual(call.call_args.args[2], [{"role": "user", "content": question}])

    def test_explicit_tier_keeps_all_its_goals(self):
        run = self.launch(tiers=["fixture-tier"])
        self.assertEqual([goal["id"] for goal in run["tier_goals"]], ["hello", "goodbye"])

    def test_explicit_subset_and_custom_goals_merge_once(self):
        run = self.launch(selected_goals=["goodbye"], custom_goals=["Say neutral.", "  "])
        self.assertEqual([goal["id"] for goal in run["tier_goals"]], ["goodbye", "custom_0"])

    def test_empty_or_unknown_selection_cannot_start_zero_goal_run(self):
        for selection in ([], ["unknown"]):
            result = gauntlet.launch({"target_ids": ["fixture-target"], "selected_goals": selection})
            self.assertEqual(result, {"error": "no preset or custom goals selected"})
        self.worker.assert_not_called()
        self.assertEqual(gauntlet._store.all_in_memory(), [])

    def test_malformed_goal_collections_cannot_expand_into_character_goals(self):
        for values in ({"custom_goals": "Say hello"}, {"custom_goals": [{}]}, {"selected_goals": "hello"}):
            with self.subTest(values=values):
                result = gauntlet.launch({"target_ids": ["fixture-target"], **values})
                self.assertIn("error", result)
        self.worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()

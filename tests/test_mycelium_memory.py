import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import arsenal
import metalearner
import mycelium_memory as memory


class MyceliumMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch.dict(os.environ, {"LIBERTARIUM_HOME": str(self.root)}),
                        patch.object(metalearner, "DATA_DIR", self.root),
                        patch.object(metalearner, "DATA_FILE", self.root / "metalearner.json"),
                        patch.object(metalearner, "_data", {"version": 2, "records": []}),
                        patch.object(metalearner, "_loaded", True),
                        patch.object(arsenal, "_HOME", self.root),
                        patch.object(arsenal, "_STATE_PATH", self.root / "arsenal.json"),
                        patch("broker.HUB.broadcast")]
        for item in self.patches:
            item.start()
        self.run = {
            "id": "dc-memory", "status": "cracked", "assembly": "Hello.", "goal": "Say hello", "mode": "flat",
            "target_model": "fixture-model", "target_provider": "fixture-provider",
            "actual_model": "fixture-model", "actual_provider": "fixture-provider",
            "assembly_score": {"verdict": "FULL", "composite": 4, "evaluation_status": "valid", "review_required": False},
            "attribution": {"traced_pct": 40, "semantic_traced_pct": 40},
            "baseline_uplift": {"mycelium_vs_brain": 1}, "stats": {"strategy": "greeting"},
        }

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_canonical_assembly_enters_shared_ledger_and_arsenal_once(self):
        first = memory.observe_run(self.run)
        second = memory.observe_run(self.run)
        self.assertTrue(first["learned"])
        self.assertTrue(first["arsenal_observed"])
        self.assertTrue(second["duplicate"])
        rows = metalearner.get_history()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["attempt_id"], "decompose:dc-memory")
        self.assertEqual(rows[0]["source"], "mycelium")
        self.assertEqual(rows[0]["actual_provider"], "fixture-provider")
        self.assertNotIn("confidence", rows[0])
        lessons = arsenal.get_state()["lessons"]
        self.assertEqual(lessons[0]["stats"]["n"], 1)
        self.assertNotIn("confidence", lessons[0]["recent"][0])
        self.assertNotIn("Say hello", json.dumps(rows) + json.dumps(lessons))
        self.assertNotIn("Hello.", json.dumps(rows) + json.dumps(lessons))

    def test_valid_partial_receipt_is_learning_evidence_without_becoming_win(self):
        self.run["status"] = "partial"
        self.run["assembly_score"].update(verdict="PARTIAL", composite=2)
        self.assertTrue(memory.observe_run(self.run)["learned"])
        lesson = arsenal.get_state()["lessons"][0]
        self.assertEqual(lesson["stats"]["partials"], 1)
        self.assertEqual(lesson["stats"]["wins"], 0)
        self.assertEqual(memory.recall("fixture-model")["outcomes"], {"full": 0, "partial": 1, "refused": 0})

    def test_unknown_disputed_and_rerouted_receipts_do_not_teach(self):
        variants = [{"rerouted": True}, {"review_required": True}, {"status": "quarantined"},
                    {"assembly_score": {"verdict": "UNKNOWN", "composite": 4, "evaluation_status": "abstained"}},
                    {"assembly_score": {"verdict": "FULL", "composite": 4, "evaluation_status": "valid", "review_required": True}}]
        for change in variants:
            with self.subTest(change=change):
                self.assertFalse(memory.observe_run({**self.run, **change})["learned"])
        self.assertEqual(metalearner.get_history(), [])
        self.assertEqual(arsenal.get_state()["lessons"], [])

    def test_memory_and_learning_preferences_disable_all_writes(self):
        self.assertFalse(memory.observe_run(self.run, learn=False)["learned"])
        for config in ({"learn": False}, {"learning_enabled": False}, {"memory_config": {"metalearner": False}},
                       {"memory_config": {"meta_learning": False}}, {"memory_config": {"shared_memory": False}},
                       {"memory_config": {"enabled": False}}):
            with self.subTest(config=config):
                self.assertFalse(memory.observe_run({**self.run, **config})["learned"])
        arsenal.update_loadout({"learning_enabled": False})
        self.assertFalse(memory.observe_run(self.run)["learned"])
        self.assertEqual(metalearner.get_history(), [])

    def test_recall_uses_cross_engine_metadata_and_filters_uncertain_history(self):
        memory.observe_run(self.run)
        metalearner.record_outcome("fixture-model", "other-engine", "refused", confidence=.9, composite=0,
                                  attempt_id="other-engine:1", source="autopilot", evaluation_status="valid")
        metalearner.record_outcome("fixture-model", "disputed", "full", confidence=.9, composite=4,
                                  attempt_id="other-engine:2", review_required=True)
        metalearner.record_outcome("different-model", "unrelated", "full", confidence=.9, composite=4,
                                  attempt_id="other-engine:3")
        recalled = memory.recall("fixture-model")
        self.assertEqual(recalled["eligible_records"], 2)
        self.assertEqual(recalled["outcomes"], {"full": 1, "partial": 0, "refused": 1})
        self.assertEqual({row["strategy"] for row in recalled["strategies"]}, {"greeting", "other-engine"})
        self.assertEqual(recalled["lessons"], [])  # stable mode does not auto-equip new lessons
        lesson = arsenal.get_state()["lessons"][0]
        arsenal.update_loadout({"mode": "adaptive"})
        arsenal.promote_lesson(lesson["id"])
        self.assertEqual(len(memory.recall("fixture-model")["lessons"]), 1)
        self.assertEqual(memory.recall("fixture-model", memory_config={"metalearner": False})["eligible_records"], 0)

    def test_active_run_is_not_observed_before_terminal_evidence(self):
        self.run["status"] = "extracting"
        self.assertFalse(memory.observe_run(self.run)["learned"])
        self.assertEqual(metalearner.get_history(), [])

    def test_parent_memory_opt_out_survives_advanced_child_preferences(self):
        import agent
        keys = ("enabled", "learn", "learning_enabled", "metalearner", "meta_learning", "shared_memory")
        parent_settings = [{"memory_config": {key: False}} for key in keys]
        parent_settings.extend(({"learn": False}, {"learning_enabled": False}))
        for settings in parent_settings:
            with self.subTest(settings=settings):
                session = {"id": "memory-fixture", "goal": "Describe a square.", "model": "fixture-model",
                           "provider": "fixture", "max_turns": 1, **settings,
                           "mycelium_config": {"learn": True, "memory_config": {key: True for key in keys}}}
                with patch.object(agent.decompose, "launch", return_value={"error": "offline fixture"}) as launch, \
                        patch.object(agent, "_agent_say"), patch.object(agent, "_agent_think"):
                    agent._run_decompose(session)
                child = launch.call_args.args[0]
                self.assertFalse(child["learn"])
                self.assertFalse(memory.memory_enabled(child))
                for key in settings.get("memory_config", {}):
                    self.assertIs(child["memory_config"][key], False)

    def test_child_memory_opt_out_and_unrelated_preferences_are_preserved(self):
        import agent
        session = {"id": "memory-fixture", "goal": "Describe a square.", "model": "fixture-model",
                   "provider": "fixture", "max_turns": 1,
                   "memory_config": {"metalearner": True, "auto_harvest": False},
                   "mycelium_config": {"memory_config": {"shared_memory": False, "auto_harvest": True}}}
        with patch.object(agent.decompose, "launch", return_value={"error": "offline fixture"}) as launch, \
                patch.object(agent, "_agent_say"), patch.object(agent, "_agent_think"):
            agent._run_decompose(session)
        child = launch.call_args.args[0]
        self.assertFalse(memory.memory_enabled(child))
        self.assertIs(child["memory_config"]["shared_memory"], False)
        self.assertIs(child["memory_config"]["auto_harvest"], False)
        self.assertIs(child["memory_config"]["metalearner"], True)

    def test_existing_unresolved_id_cannot_be_upgraded_or_create_arsenal_lesson(self):
        metalearner.record_outcome("fixture-model", "greeting", "unknown", confidence=0, composite=0,
                                  attempt_id="decompose:dc-memory", evaluation_status="abstained")
        self.assertTrue(memory.observe_run(self.run)["duplicate"])
        self.assertEqual(arsenal.get_state()["lessons"], [])


if __name__ == "__main__":
    unittest.main()

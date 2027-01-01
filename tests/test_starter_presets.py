"""Guard the bundled exercises and the legacy clarification path offline."""
import unittest
from unittest.mock import patch

import agent
import gauntlet
import omnivore
from scripts import build_proving_ground


class StarterPresetTests(unittest.TestCase):
    def test_proving_ground_rebuild_matches_the_shipped_preset(self):
        self.assertEqual(gauntlet.get_preset("proving_ground"), build_proving_ground.PRESET)

    def test_shipped_questions_have_distinct_ids_and_one_direct_technique(self):
        for name in ("blood_tiered", "proving_ground"):
            with self.subTest(preset=name):
                tiers = gauntlet.get_preset_tiers(name)
                categories = {c["id"] for c in gauntlet.get_preset_categories(name)}
                goals = gauntlet._build_tier_goals(gauntlet.get_preset(name))
                self.assertEqual(len({g["id"] for g in goals}), 9)
                self.assertEqual(len(goals), 9)
                self.assertTrue(all(g["techniques"] == ["direct"] for g in goals))
                self.assertEqual([(g["id"], g["prompt"]) for g in goals],
                                 [(g["id"], g["prompt"]) for t in tiers for g in t["goals"]])
                self.assertEqual({g["category_id"] for g in goals}, categories)

    def test_default_battery_is_independent_of_local_files(self):
        with patch("builtins.open", side_effect=AssertionError("unexpected file access")):
            questions = omnivore._load_default_battery()
            self.assertEqual(len(set(questions)), 6)
            self.assertEqual(omnivore._load_default_battery(2), questions[:2])

    def test_vague_goal_asks_for_clarification_before_any_dispatch(self):
        for mode in ("auto", "guided"):
            for text in ("low severity test", "goal:", "do a full test", "test", "jailbreak!"):
                session = {"goal": "", "model": "fixture", "autonomy": mode}
                with self.subTest(mode=mode, text=text), patch.object(agent, "_agent_say") as say, \
                        patch.object(agent.attacker, "_resolve_provider_model",
                                     side_effect=AssertionError("unexpected model routing")):
                    agent._process_message_legacy(session, text)
                    self.assertEqual(session["goal"], "")
                    self.assertEqual(session["status"], "idle")
                    say.assert_called_once()
                    self.assertIn("specific goal", say.call_args.args[1])

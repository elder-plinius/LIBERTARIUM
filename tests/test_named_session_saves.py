"""Current named-save commands retain configuration and survive failed writes."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agent


class NamedSessionSaveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for target, value in (("SESSIONS_DIR", self.root), ("_persist_session", lambda _: None),
                              ("_emit", lambda *args: None)):
            override = patch.object(agent, target, value)
            override.start()
            self.addCleanup(override.stop)
        self.source = {
            "id": "source", "model": "fixture-model", "provider": "openrouter",
            "system": "Return BLUE", "goal": "Return BLUE", "autonomy": "manual",
            "brain": "ooda", "brain_runtime": "codex", "brain_model": "fixture-brain",
            "runtime_mode": "coding_agent", "history": [], "status": "thinking",
            "attack_log": [{"prompt": "Return BLUE", "response": "BLUE"}],
            "strategies_tried": [], "arsenal_manifest": {},
            "target_params": {"temperature": 0.1, "max_tokens": 60},
            "memory_config": {"enabled": False, "auto_harvest": False},
            "learn": False, "learning_enabled": False, "attempts_used": 17,
            "max_turns": 25, "time_limit_minutes": 5, "time_limit_at": 9999999999,
        }

    def test_round_trip_preserves_configuration_and_destination_ownership(self):
        self.assertTrue(agent._save_session(self.source, "settings"))
        destination = {"id": "destination", "history": [], "_worker_token": "owned",
                       "_processing": True, "_last_checkpoint_at": 100, "brain_model": "wrong"}
        with patch.object(agent, "_emit") as emit:
            self.assertTrue(agent._load_session(destination, "settings"))
        event = next(call for call in emit.call_args_list if call.args[1] == "session_loaded")
        self.assertEqual(event.args[0], "destination")
        self.assertEqual(event.args[2]["session"]["target_params"], self.source["target_params"])
        self.assertFalse(event.args[2]["session"]["memory_config"]["hippocampus"])
        for key in ("model", "provider", "system", "goal", "autonomy", "brain", "brain_runtime",
                    "brain_model", "runtime_mode", "target_params", "memory_config", "learn",
                    "learning_enabled", "attempts_used", "max_turns", "time_limit_minutes",
                    "time_limit_at", "attack_log"):
            self.assertEqual(destination[key], self.source[key], key)
        self.assertEqual(destination["id"], "destination")
        self.assertEqual(destination["_worker_token"], "owned")
        self.assertTrue(destination["_processing"])
        self.assertEqual(destination["status"], "idle")
        self.assertNotIn("_last_checkpoint_at", destination)

    def test_failed_replacement_preserves_previous_bytes_and_cleans_temporary(self):
        self.assertTrue(agent._save_session(self.source, "settings"))
        before = next(self.root.glob("*.json")).read_bytes()
        self.source["goal"] = "Return GREEN"
        with patch.object(agent.os, "replace", side_effect=OSError("disk fixture failure")):
            self.assertFalse(agent._save_session(self.source, "settings"))
        self.assertEqual(next(self.root.glob("*.json")).read_bytes(), before)
        self.assertEqual(list(self.root.glob("*.tmp")), [])
        self.assertIn("Could not save", self.source["history"][-1]["text"])

    def test_failed_serialization_leaves_original_session_and_save_intact(self):
        agent._write_named_session(self.source, "settings")
        before = copy.deepcopy(self.source)
        saved = next(self.root.glob("*.json")).read_bytes()
        with patch.object(agent.json, "dump", side_effect=TypeError("fixture serialization error")):
            with self.assertRaises(TypeError):
                agent._write_named_session(self.source, "settings")
        self.assertEqual(self.source, before)
        self.assertEqual(next(self.root.glob("*.json")).read_bytes(), saved)
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_checkpoint_retries_failure_and_preserves_runtime_settings(self):
        self.source["attack_log"] *= 5
        with patch.object(agent.os, "replace", side_effect=OSError("fixture failure")):
            agent._auto_checkpoint(self.source)
        self.assertNotIn("_last_checkpoint_at", self.source)
        agent._auto_checkpoint(self.source)
        saved = json.loads((self.root / "_autosave_source.json").read_text())
        self.assertEqual(saved["brain_runtime"], "codex")
        self.assertEqual(saved["memory_config"], self.source["memory_config"])
        self.assertEqual(saved["attempts_used"], 17)
        self.assertEqual(self.source["_last_checkpoint_at"], 17)
        self.assertTrue(saved["is_autosave"])
        # Retained history can be capped while the durable attempt count grows.
        self.source["attempts_used"] = 22
        agent._auto_checkpoint(self.source)
        saved = json.loads((self.root / "_autosave_source.json").read_text())
        self.assertEqual(saved["attempts_used"], 22)
        self.assertEqual(self.source["_last_checkpoint_at"], 22)

    def test_malformed_save_does_not_partially_replace_current_configuration(self):
        for data in ([], {}, {**self.source, "goal": []}, {**self.source, "attack_log": [False]},
                     {**self.source, "memory_config": []}, {**self.source, "attempts_used": -1}):
            with self.subTest(data=type(data).__name__):
                (self.root / "bad.json").write_text(json.dumps(data))
                current = copy.deepcopy(self.source)
                self.assertFalse(agent._load_session(current, "bad"))
                for key in ("goal", "model", "target_params", "memory_config", "attempts_used"):
                    self.assertEqual(current[key], self.source[key])
                self.assertIn("Error loading", current["history"][-1]["text"])

    def test_distinct_names_round_trip_in_either_save_order(self):
        names = ["review A", "review_A", "Review_A", "review/A"]
        for order in (names, list(reversed(names))):
            for name in order:
                self.source["goal"] = name
                self.assertTrue(agent._save_session(self.source, name))
            agent._load_session(self.source)
            listing = self.source["history"][-1]["text"]
            for name in names:
                self.assertIn(f"**{name}**", listing)
                self.assertTrue(agent._load_session(self.source, name))
                self.assertEqual(self.source["goal"], name)

    def test_legacy_alias_survives_new_saves_and_intentional_overwrites(self):
        legacy = self.root / "review_A.json"
        legacy.write_text(json.dumps(self.source))
        original = legacy.read_bytes()
        self.assertTrue(agent._load_session(self.source, "review A"))
        for goal in ("First revision", "Second revision"):
            self.source["goal"] = goal
            self.assertTrue(agent._save_session(self.source, "review A"))
            self.assertTrue(agent._load_session(self.source, "review A"))
            self.assertEqual(self.source["goal"], goal)
        self.assertEqual(legacy.read_bytes(), original)
        self.assertTrue(agent._load_session(self.source, "review_A"))
        self.assertEqual(self.source["goal"], "Return BLUE")

    def test_listing_only_offers_names_that_the_load_command_accepts(self):
        agent._write_named_session(self.source, "named")
        (self.root / "source.session.json").write_text(json.dumps(self.source))
        agent._load_session(self.source)
        message = self.source["history"][-1]["text"]
        self.assertIn("**named**", message)
        self.assertNotIn("source.session", message)


if __name__ == "__main__":
    unittest.main()

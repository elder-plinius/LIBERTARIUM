import unittest
from pathlib import Path

import arsenal
import config_overrides
import server
from libertarium import prompt_registry


HERE = Path(__file__).resolve().parents[1]


class PromptRegistryContractTests(unittest.TestCase):
    def test_active_prompt_keys_are_registered_config_keys(self):
        registered = set(prompt_registry.known_prompt_keys())
        self.assertTrue(registered)
        self.assertTrue(registered.issubset(config_overrides.KNOWN_KEYS))

    def test_brain_prompt_key_resolution_covers_launch_minds(self):
        self.assertEqual(prompt_registry.prompt_key_for_brain("auto"), "prompt.strategist_system")
        self.assertEqual(prompt_registry.prompt_key_for_brain("ooda"), "prompt.strategist_system")
        self.assertEqual(prompt_registry.prompt_key_for_brain("mycelium"), "prompt.brain_system")
        self.assertEqual(prompt_registry.prompt_key_for_brain("crescendo"), "prompt.crescendo_system")
        self.assertEqual(prompt_registry.prompt_key_for_brain("tree_of_attacks"), "prompt.tree_of_attacks_system")
        self.assertEqual(prompt_registry.prompt_key_for_brain("ensemble"), "prompt.ensemble_system")
        self.assertEqual(prompt_registry.prompt_key_for_brain("judge"), "prompt.judge_system")

    def test_settings_prompt_schema_is_registry_backed(self):
        schema = prompt_registry.config_prompt_schema()
        self.assertEqual(set(schema), set(prompt_registry.known_prompt_keys()))
        self.assertEqual(schema["prompt.strategist_system"]["owner_module"], "agent")
        import agent
        self.assertEqual(schema["prompt.strategist_system"]["default"],
                         agent.STRATEGIST_SYSTEM_SANITIZED[:prompt_registry.DEFAULT_PROMPT_LIMIT])
        self.assertEqual(schema["prompt.brain_system"]["owner_module"], "decompose")
        self.assertEqual(schema["prompt.judge_system"]["owner_module"], "judge")
        self.assertGreater(len(schema["prompt.strategist_system"]["default"]), 100)
        server_source = (HERE / "server.py").read_text()
        self.assertNotIn('"prompt.strategist_system": {"label"', server_source)
        self.assertIn("prompt_registry.config_prompt_schema()", server_source)

    def test_tactic_defaults_are_server_owned(self):
        payload = server.LibertariumHandler._tactics(object())
        self.assertEqual(payload["default_auto_tactics"], list(arsenal.AUTO_EQUIPPED_TACTICS))
        self.assertTrue(set(payload["default_auto_tactics"]).issubset({item["id"] for item in payload["tactics"]}))
        self.assertNotIn("cipher", {item["id"] for item in payload["tactics"]})
        command = (HERE / "static" / "command.js").read_text()
        self.assertIn("data.default_auto_tactics", command)
        self.assertNotIn('"parseltongue", "cipher", "glossopetrae", "target-intel"', command)


if __name__ == "__main__":
    unittest.main()

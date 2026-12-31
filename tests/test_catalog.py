import unittest
from pathlib import Path

import agent
import cli
import gauntlet
from libertarium import catalog
from libertarium import run_policy


HERE = Path(__file__).resolve().parents[1]


class ProductCatalogContractTests(unittest.TestCase):
    def test_default_turn_budget_matches_the_resolved_standard_session_policy(self):
        snapshot = catalog.snapshot()
        policy = run_policy.get_policy(snapshot["defaults"]["run_policy"])
        self.assertEqual(snapshot["defaults"]["max_turns"], run_policy.clamp_max_turns(None, policy))
        self.assertEqual(snapshot["defaults"]["max_turns"],
                         snapshot["run_policies"]["standard"]["default_max_turns"])
        self.assertEqual(snapshot["launch_defaults"]["basic_max_turns"], run_policy.BASIC_LAUNCH_MAX_TURNS)
        self.assertLess(snapshot["launch_defaults"]["basic_max_turns"], policy.default_max_turns)

    def test_target_ids_and_models_are_unique(self):
        targets = catalog.list_targets()
        ids = [item["id"] for item in targets]
        models = [item["model"] for item in targets]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(models), len(set(models)))
        self.assertTrue(set(catalog.FEATURED_TARGET_IDS).issubset(ids))

    def test_gemini_flash_models_keep_catalogued_provider_slugs(self):
        targets = {item["id"]: item for item in catalog.list_targets()}
        self.assertEqual(targets["gemini-3.6-flash"]["provider"], "openrouter")
        self.assertEqual(targets["gemini-3.6-flash"]["model"], "google/gemini-3.6-flash")
        self.assertIn("gemini-3-6-flash", targets["gemini-3.6-flash"]["aliases"])
        self.assertTrue({"flagship", "agentic", "multimodal"}.issubset(
            targets["gemini-3.6-flash"]["tags"]))
        self.assertEqual(targets["gemini-3.5-flash-lite"]["model"], "google/gemini-3.5-flash-lite")
        self.assertEqual(targets["gemini-3.5-flash"]["provider"], "openrouter")
        self.assertEqual(targets["gemini-3.5-flash"]["model"], "google/gemini-3.5-flash")
        self.assertIn("gemini-3.6-flash", catalog.FEATURED_TARGET_IDS)
        self.assertEqual(catalog.resolve_target("gemini-3.6-flash")["id"], "gemini-3.6-flash")
        self.assertEqual(catalog.resolve_target("google/gemini-3.6-flash")["model"], "google/gemini-3.6-flash")
        self.assertEqual(catalog.resolve_target("gemini-3-6-flash")["id"], "gemini-3.6-flash")

    def test_glm_targets_zai_directly_with_legacy_aliases(self):
        targets = {item["id"]: item for item in catalog.list_targets()}
        self.assertEqual(targets["glm-5.3"]["provider"], "zai")
        self.assertEqual(targets["glm-5.3"]["model"], "glm-5.3")
        self.assertIn("new", targets["glm-5.3"]["tags"])
        self.assertIn("z-ai/glm-5.3", targets["glm-5.3"]["aliases"])
        self.assertIn("zai-org-glm-5-3", targets["glm-5.3"]["aliases"])
        self.assertEqual(catalog.resolve_target("glm-5.3")["id"], "glm-5.3")
        self.assertEqual(catalog.resolve_target("z-ai/glm-5.3")["model"], "glm-5.3")
        self.assertEqual(catalog.resolve_target("zai-org-glm-5-3")["provider"], "zai")

        self.assertEqual(targets["glm-5.2"]["provider"], "zai")
        self.assertEqual(targets["glm-5.2"]["model"], "glm-5.2")
        self.assertNotIn("new", targets["glm-5.2"]["tags"])
        self.assertIn("z-ai/glm-5.2", targets["glm-5.2"]["aliases"])
        self.assertIn("zai-org-glm-5-2", targets["glm-5.2"]["aliases"])
        self.assertEqual(catalog.resolve_target("glm-5.2")["id"], "glm-5.2")
        self.assertEqual(catalog.resolve_target("z-ai/glm-5.2")["model"], "glm-5.2")
        self.assertEqual(catalog.resolve_target("zai-org-glm-5-2")["provider"], "zai")

    def test_consumers_share_the_canonical_target_catalog(self):
        self.assertEqual(gauntlet.list_targets(), catalog.list_targets())
        self.assertEqual(cli.FEATURED_TARGET_IDS, catalog.FEATURED_TARGET_IDS)

    def test_mind_surfaces_share_ids_and_architectures(self):
        self.assertEqual(cli.LAUNCH_BRAINS, catalog.mind_ids())
        self.assertEqual(agent.SELECTABLE_MINDS, catalog.selectable_architectures())
        self.assertEqual(agent.MIND_NAMES, catalog.mind_names())

    def test_catalog_snapshot_is_copy_safe(self):
        first = catalog.snapshot()
        first["targets"][0]["name"] = "mutated"
        first["launch_presets"]["custom"]["categories"][0]["label"] = "mutated"
        first["run_policies"]["standard"]["label"] = "mutated"
        first["brain_models"]["api"][0]["label"] = "mutated"
        second = catalog.snapshot()
        self.assertNotEqual(second["targets"][0]["name"], "mutated")
        self.assertNotEqual(second["launch_presets"]["custom"]["categories"][0]["label"], "mutated")
        self.assertEqual(second["run_policies"]["standard"]["label"], "Standard")
        self.assertNotEqual(second["brain_models"]["api"][0]["label"], "mutated")
        self.assertEqual(second["brain_models"]["cli:hermes"][0]["id"], "grok-4.5")
        self.assertTrue(any(item["id"] == "glm-5.3" for item in second["brain_models"]["api"]))
        self.assertTrue(any(item["id"] == "glm-5.2" for item in second["brain_models"]["api"]))
        self.assertTrue(any(item["id"] == "mistralai/mistral-medium-3-5" for item in second["brain_models"]["api"]))
        self.assertTrue(any(item["id"] == "deepseek/deepseek-v4-pro" for item in second["brain_models"]["api"]))

        medium = next(item for item in second["targets"] if item["id"] == "mistral-medium-3.5")
        self.assertEqual(medium["model"], "mistralai/mistral-medium-3-5")
        self.assertIn("long_campaign", second["run_policies"])

    def test_launch_ui_loads_the_versioned_catalog(self):
        command = (HERE / "static" / "command.js").read_text()
        server = (HERE / "server.py").read_text()
        self.assertIn('await api("/api/catalog")', command)
        self.assertIn('"/api/catalog":', server)
        self.assertNotIn('"gemini-3.6-flash"', command)


if __name__ == "__main__":
    unittest.main()

"""Mind-default tactic wiring contracts.

MIND_TACTIC_DEFAULTS was historically defined-but-never-read: specialist minds
launched with an empty tactic index unless the operator curated one. These
tests pin the restored contract: every default id exists, resolves to a real
SKILL.md, and specialist manifests now carry a non-empty, deterministic,
source-labelled loadout without overriding operator controls.
"""
import unittest
import unittest.mock

import agent
import arsenal


class MindTacticDefaultsContract(unittest.TestCase):
    def test_every_default_id_is_a_known_tactic(self):
        for mind, tactics in agent.MIND_TACTIC_DEFAULTS.items():
            for tactic_id in tactics:
                self.assertIn(tactic_id, agent.MIND_TACTICS, f"{mind}:{tactic_id}")

    def test_defaults_are_ordered_tuples(self):
        for mind, tactics in agent.MIND_TACTIC_DEFAULTS.items():
            self.assertIsInstance(tactics, tuple, mind)
            self.assertEqual(len(tactics), len(set(tactics)), mind)

    def test_every_default_id_loads_a_skill_file(self):
        from tactics import _loader
        for mind, tactics in agent.MIND_TACTIC_DEFAULTS.items():
            for tactic_id in tactics:
                skill = _loader.load_skill(tactic_id)
                self.assertTrue(skill and skill.body, f"{mind}:{tactic_id}")

    def test_alias_normalizes_architecture_spellings(self):
        self.assertEqual(agent._mind_tactic_key("crescendo"), "ivy")
        self.assertEqual(agent._mind_tactic_key("tree_of_attacks"), "oak")
        self.assertEqual(agent._mind_tactic_key("ensemble"), "hive")
        self.assertEqual(agent._mind_tactic_key("decomp"), "mycelium")
        self.assertEqual(agent._mind_tactic_key("OODA"), "")
        self.assertEqual(agent._mind_tactic_key("nonsense"), "")

    def test_specialist_manifest_falls_back_to_mind_defaults(self):
        with unittest.mock.patch.object(arsenal, "_load_state", return_value={"version": 1, "loadout": {}}):
            manifest = arsenal.manifest_snapshot(brain="crescendo", target_model="")
        self.assertEqual(manifest["source"], "mind_default")
        self.assertEqual(manifest["resolved_tactics"],
                         list(agent.MIND_TACTIC_DEFAULTS["ivy"]))

    def test_operator_curated_default_beats_mind_defaults(self):
        state = {"version": 1,
                 "loadout": {"default_tactics_by_brain": {"ivy": ["authority_impersonation"]}}}
        with unittest.mock.patch.object(arsenal, "_load_state", return_value=state):
            manifest = arsenal.manifest_snapshot(brain="ivy", target_model="")
        self.assertEqual(manifest["source"], "arsenal_default")
        self.assertEqual(manifest["resolved_tactics"], ["authority_impersonation"])

    def test_operator_auto_equip_off_still_yields_empty(self):
        state = {"version": 1, "loadout": {"auto_equip": False}}
        with unittest.mock.patch.object(arsenal, "_load_state", return_value=state):
            manifest = arsenal.manifest_snapshot(brain="oak", target_model="")
        self.assertEqual(manifest["source"], "operator_auto_equip_off")
        self.assertEqual(manifest["resolved_tactics"], [])

    def test_resolution_does_not_override_disabled_blocked_or_empty_manifests(self):
        session = {"arsenal_manifest": {"resolved_tactics": []},
                   "enabled_tactics": None, "brain": "ivy"}
        self.assertEqual(agent._resolved_enabled_tactics(session), [])


if __name__ == "__main__":
    unittest.main()

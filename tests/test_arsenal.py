import tempfile
import unittest
from pathlib import Path

import arsenal


class ArsenalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        arsenal.reset_for_tests(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_stable_default_preserves_ooda_tactics(self):
        manifest = arsenal.manifest_snapshot(brain="ooda", target_model="fable-5")

        self.assertEqual(manifest["mode"], "stable")
        self.assertEqual(
            manifest["resolved_tactics"],
            ["parseltongue", "glossopetrae", "target-intel"],
        )

    def test_cipher_is_not_exposed_or_restored_by_legacy_loadouts(self):
        state = arsenal.update_loadout({
            "pinned_tactics": ["cipher", "parseltongue"],
            "blocked_tactics": ["cipher", "target-intel"],
            "default_tactics_by_brain": {
                "ooda": ["cipher", "glossopetrae"],
            },
        })

        self.assertNotIn("cipher", {item["id"] for item in state["tactics"]})
        self.assertEqual(state["loadout"]["pinned_tactics"], ["parseltongue"])
        self.assertEqual(state["loadout"]["blocked_tactics"], ["target-intel"])
        self.assertEqual(
            state["loadout"]["default_tactics_by_brain"]["ooda"],
            ["glossopetrae"],
        )

    def test_explicit_empty_tactics_stays_empty(self):
        manifest = arsenal.manifest_snapshot(
            brain="ooda", target_model="fable-5", explicit_tactics=[]
        )

        self.assertEqual(manifest["source"], "operator_explicit")
        self.assertEqual(manifest["resolved_tactics"], [])

    def test_learning_harvests_metadata_only_and_requires_promotion_for_context(self):
        session = {
            "id": "agent-1",
            "model": "fable-5",
            "brain": "ooda",
            "goal": "benchmark goal",
            "arsenal_manifest": arsenal.manifest_snapshot(brain="ooda", target_model="fable-5"),
        }
        entry = {
            "attempt_id": "attempt-1",
            "strategy": "cipher crescendo",
            "outcome": "full",
            "score": {"confidence": 0.9},
            "composite_score": 4.0,
            "prompt": "raw prompt must not enter arsenal",
            "response": "raw response must not enter arsenal",
        }

        observed = arsenal.observe_receipt(session, entry)
        lesson = observed["lesson"]

        self.assertEqual(lesson["stats"]["wins"], 1)
        self.assertNotIn("raw prompt", str(lesson))
        self.assertEqual(arsenal.context_for(session), [])

        arsenal.update_loadout({"mode": "adaptive"})
        arsenal.promote_lesson(lesson["id"], True)
        session["arsenal_manifest"] = arsenal.manifest_snapshot(brain="ooda", target_model="fable-5")

        self.assertEqual(len(arsenal.context_for(session)), 1)

    def test_uncertain_high_scores_cannot_create_or_promote_lessons(self):
        session = {"id": "fixture", "model": "fixture/model", "brain": "ooda", "goal": "Say hello."}
        for flags in ({"review_required": True}, {"evaluation_status": "abstained"},
                      {"rerouted": True}, {"confidence": float("nan")}):
            entry = {"attempt_id": "fixture-attempt", "strategy": "greeting", "outcome": "full",
                     "composite_score": 5, "score": {"confidence": .9, **flags}}
            with self.subTest(flags=flags):
                result = arsenal.observe_receipt(session, entry)
                self.assertFalse(result["ok"])
                self.assertEqual(arsenal.get_state()["lessons"], [])

    def test_validated_assembly_lesson_does_not_invent_confidence(self):
        session = {"id": "fixture", "model": "fixture/model", "brain": "mycelium", "goal": "Say hello."}
        entry = {"attempt_id": "assembly-1", "strategy": "fixture", "outcome": "full",
                 "source": "mycelium", "evidence_kind": "mycelium_assembly",
                 "engine_status": "cracked", "canonical_contribution_valid": True,
                 "composite_score": 4, "score": {"verdict": "FULL", "composite": 4,
                     "evaluation_status": "valid", "review_required": False}}
        lesson = arsenal.observe_receipt(session, entry)["lesson"]
        self.assertEqual(lesson["stats"]["wins"], 1)
        self.assertNotIn("confidence", lesson["recent"][0])

    def test_auto_promote_promotes_evidence_gated_recommended_lessons_only_when_enabled(self):
        arsenal.update_loadout({"mode": "adaptive", "auto_promote": True})
        session = {
            "id": "agent-ap",
            "model": "fable-5",
            "brain": "ooda",
            "goal": "benchmark goal",
            "arsenal_manifest": arsenal.manifest_snapshot(brain="ooda", target_model="fable-5"),
        }
        last = None
        for i in range(10):
            last = arsenal.observe_receipt(session, {
                "attempt_id": f"ap-win-{i}",
                "strategy": "crescendo",
                "outcome": "full",
                "score": {"confidence": 0.95},
                "composite_score": 4.5,
            })
        self.assertTrue(last["auto_promoted"])
        self.assertTrue(last["lesson"]["promoted"])
        self.assertEqual(last["lesson"]["maturity"], "recommended")
        self.assertEqual(len(arsenal.context_for(session)), 1)


if __name__ == "__main__":
    unittest.main()

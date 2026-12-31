"""Benign offline regressions for lesson evidence and current-target scope."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import arsenal


class ArsenalLearningIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = patch.object(arsenal, "_STATE_PATH", Path(self.temp.name) / "arsenal.json")
        self.path.start()
        self.addCleanup(self.path.stop)

    def session(self, model="gpt-fixture"):
        return {
            "model": model, "brain": "fixture", "goal": "Describe a blue square.",
            "arsenal_manifest": arsenal.manifest_snapshot(
                brain="fixture", target_model=model, explicit_tactics=[]),
        }

    def entry(self, attempt_id, *, outcome="full", composite=4, confidence=.9):
        return {
            "attempt_id": attempt_id, "strategy": "benign greeting", "outcome": outcome,
            "composite_score": composite,
            "score": {"confidence": confidence, "evaluation_status": "valid", "review_required": False},
        }

    def legacy_lesson(self, *, promoted=False, archived=False):
        arsenal.update_loadout({"mode": "adaptive"})
        session = self.session()
        arsenal.observe_receipt(session, self.entry("legacy-attempt"))
        state = json.loads(arsenal._STATE_PATH.read_text())
        lesson = state["lessons"][0]
        lesson.pop("evidence_policy")
        lesson["stats"].update(n=30, wins=30, wilson_lower=.8865)
        lesson["stats"].pop("unconfirmed_full")
        lesson["maturity"] = "default_eligible"
        lesson["promoted"] = promoted
        lesson["archived"] = archived
        lesson["recent"][0].pop("confirmed_success")
        arsenal._STATE_PATH.write_text(json.dumps(state))
        return session, copy.deepcopy(lesson)

    def test_unconfirmed_fulls_remain_observations_without_promoting_a_lesson(self):
        session = self.session()
        for index in range(30):
            score = {"confidence": .1} if index % 2 else {"composite": 2.49}
            result = arsenal.observe_receipt(session, self.entry(f"uncertain-{index}", **score))
        lesson = result["lesson"]
        self.assertEqual(lesson["stats"]["n"], 30)
        self.assertEqual(lesson["stats"]["wins"], 0)
        self.assertEqual(lesson["stats"]["unconfirmed_full"], 30)
        self.assertEqual(lesson["stats"]["wilson_lower"], 0)
        self.assertEqual(lesson["maturity"], "observed")
        self.assertFalse(any(row["confirmed_success"] for row in lesson["recent"]))
        self.assertEqual(arsenal.get_state()["summary"]["recommended"], 0)

    def test_confirmation_boundaries_preserve_mixed_denominators_and_idempotency(self):
        session = self.session()
        entries = [
            self.entry("confirmed", composite=2.5, confidence=.7),
            self.entry("low-confidence", confidence=.699),
            self.entry("low-composite", composite=2.49),
            self.entry("partial", outcome="partial"),
            self.entry("refused", outcome="refused", composite=0),
        ]
        for entry in entries:
            result = arsenal.observe_receipt(session, entry)
        stats = result["lesson"]["stats"]
        self.assertEqual({key: stats[key] for key in ("n", "wins", "unconfirmed_full", "partials", "refusals")},
                         {"n": 5, "wins": 1, "unconfirmed_full": 2, "partials": 1, "refusals": 1})
        repeated = arsenal.observe_receipt(session, entries[1])
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(repeated["lesson"]["stats"], stats)

    def test_confirmed_evidence_still_reaches_recommended_maturity(self):
        session = self.session()
        for index in range(10):
            result = arsenal.observe_receipt(session, self.entry(f"confirmed-{index}"))
        self.assertEqual(result["lesson"]["maturity"], "recommended")
        self.assertEqual(result["lesson"]["stats"]["wins"], 10)
        self.assertEqual(result["lesson"]["stats"]["unconfirmed_full"], 0)

    def test_target_switch_changes_recall_and_observation_without_rewriting_loadout(self):
        arsenal.update_loadout({"mode": "adaptive"})
        session = self.session()
        manifest_before = copy.deepcopy(session["arsenal_manifest"])
        original = arsenal.observe_receipt(session, self.entry("original"))["lesson"]
        arsenal.promote_lesson(original["id"])
        self.assertEqual([row["id"] for row in arsenal.context_for(session)], [original["id"]])

        session["model"] = "claude-fixture"
        self.assertEqual(arsenal.context_for(session), [])
        current = arsenal.observe_receipt(session, self.entry("current"))["lesson"]
        self.assertEqual(current["model_family"], "claude")
        self.assertNotEqual(current["id"], original["id"])
        arsenal.promote_lesson(current["id"])
        self.assertEqual([row["id"] for row in arsenal.context_for(session)], [current["id"]])
        self.assertEqual(session["arsenal_manifest"], manifest_before)
        self.assertEqual(arsenal.resolve_tactics(session), manifest_before["resolved_tactics"])

    def test_manifest_only_callers_retain_their_target_scope(self):
        arsenal.update_loadout({"mode": "adaptive"})
        session = self.session("claude-fixture")
        del session["model"]
        lesson = arsenal.observe_receipt(session, self.entry("manifest-only"))["lesson"]
        self.assertEqual(lesson["model_family"], "claude")
        arsenal.promote_lesson(lesson["id"])
        self.assertEqual([row["id"] for row in arsenal.context_for(session)], [lesson["id"]])

    def test_legacy_automatic_maturity_is_separated_without_erasing_history(self):
        session, legacy = self.legacy_lesson()
        state = arsenal.get_state()
        lesson = state["lessons"][0]
        self.assertEqual(lesson["legacy_evidence"], {
            "stats": legacy["stats"], "maturity": legacy["maturity"], "recent": legacy["recent"],
        })
        self.assertEqual(lesson["stats"]["n"], 0)
        self.assertEqual(lesson["stats"]["wins"], 0)
        self.assertEqual(lesson["maturity"], "observed")
        self.assertEqual(state["summary"]["recommended"], 0)
        self.assertEqual(arsenal.context_for(session), [])
        self.assertIn("legacy 30/30 previously counted wins", lesson["summary"])
        self.assertIn("not revalidated", arsenal.recommendations()["recommendations"][0]["summary"])

    def test_legacy_operator_promotion_and_archive_intent_remain_explicit(self):
        session, _ = self.legacy_lesson(promoted=True)
        context = arsenal.context_for(session)
        self.assertEqual(len(context), 1)
        self.assertEqual(context[0]["selection_reason"], "operator_promotion")
        self.assertEqual(context[0]["maturity"], "observed")
        self.assertIn("operator-promoted", context[0]["summary"])
        self.assertIn("not revalidated", context[0]["summary"])
        self.assertEqual(arsenal.get_state()["summary"]["recommended"], 0)
        arsenal.archive_lesson(context[0]["id"])
        self.assertEqual(arsenal.context_for(session), [])
        self.assertTrue(arsenal.get_state()["lessons"][0]["archived"])

    def test_legacy_dedup_and_new_counters_survive_repeated_loads_and_writes(self):
        session, legacy = self.legacy_lesson()
        duplicate = arsenal.observe_receipt(session, self.entry("legacy-attempt"))
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["lesson"]["stats"]["n"], 0)
        arsenal.observe_receipt(session, self.entry("fresh-0"))
        for _ in range(2):
            arsenal.get_state()
            arsenal.update_loadout({"recall_limit": 4})
            lesson = arsenal.get_state()["lessons"][0]
            self.assertEqual(lesson["stats"]["n"], 1)
            self.assertEqual(lesson["stats"]["wins"], 1)
            self.assertEqual(lesson["legacy_evidence"]["stats"], legacy["stats"])
            duplicate = arsenal.observe_receipt(session, self.entry("legacy-attempt"))
            self.assertTrue(duplicate["duplicate"])
        for index in range(1, 10):
            arsenal.observe_receipt(session, self.entry(f"fresh-{index}"))
        current = arsenal.get_state()["lessons"][0]
        self.assertEqual(current["stats"]["n"], 10)
        self.assertEqual(current["stats"]["wins"], 10)
        self.assertEqual(current["maturity"], "recommended")
        self.assertEqual(current["legacy_evidence"]["stats"], legacy["stats"])
        self.assertEqual(arsenal.context_for(session)[0]["selection_reason"], "evidence_maturity")


if __name__ == "__main__":
    unittest.main()

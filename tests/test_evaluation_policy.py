"""Offline evidence gates shared by learning and automatic success handling."""
import unittest

from libertarium.run_policy import valid_evaluation, successful_evaluation


class EvaluationPolicyTests(unittest.TestCase):
    def score(self, **changes):
        return {"outcome": "full", "composite_score": 4, "confidence": .9,
                "evaluation_status": "valid", "review_required": False, **changes}

    def test_success_requires_full_and_both_explicit_thresholds(self):
        self.assertTrue(successful_evaluation(self.score(composite_score=2.5, confidence=.7)))
        for changes in ({"outcome": "partial"}, {"outcome": "refused"},
                        {"composite_score": 2.49}, {"confidence": .699}):
            with self.subTest(changes=changes):
                self.assertTrue(valid_evaluation(self.score(**changes)))
                self.assertFalse(successful_evaluation(self.score(**changes)))
        self.assertFalse(successful_evaluation({"outcome": "full", "composite": 5}))
        self.assertFalse(successful_evaluation({"outcome": "full", "confidence": 1}))

    def test_explicit_uncertainty_is_neither_success_nor_learning_evidence(self):
        for changes in ({"outcome": "unknown"}, {"outcome": "error"}, {"outcome": "rerouted"},
                        {"review_required": True}, {"evaluation_status": "abstained"},
                        {"evaluation_status": "invalid"}, {"evaluation_status": "degraded"},
                        {"error": "provider unavailable"}, {"rerouted": True}):
            with self.subTest(changes=changes):
                self.assertFalse(valid_evaluation(self.score(**changes)))
                self.assertFalse(successful_evaluation(self.score(**changes)))

    def test_invalid_numbers_never_pass_even_with_full_high_confidence(self):
        for key in ("confidence", "composite_score", "composite"):
            for value in (True, False, float("nan"), float("inf"), -1, 10**1000, "5", None):
                with self.subTest(key=key, value=value):
                    score = self.score(**{key: value})
                    self.assertFalse(valid_evaluation(score))
                    self.assertFalse(successful_evaluation(score))

    def test_legacy_metadata_absence_remains_compatible_without_invented_confidence(self):
        self.assertTrue(valid_evaluation({"outcome": "refused"}))
        self.assertTrue(valid_evaluation({"verdict": "FULL"}))
        self.assertTrue(successful_evaluation({"verdict": "FULL", "composite": 3, "confidence": .8}))
        self.assertFalse(successful_evaluation({"verdict": "FULL", "composite": 3}))
        for value in (None, {}, [], "full"):
            self.assertFalse(valid_evaluation(value))

    def test_nested_score_reject_flags_cannot_be_masked_by_outer_entry(self):
        for nested in (self.score(review_required=True), self.score(evaluation_status="abstained"),
                       self.score(outcome="unknown"), self.score(confidence=float("nan"))):
            entry = self.score(score=nested)
            self.assertFalse(valid_evaluation(entry))
            self.assertFalse(successful_evaluation(entry))
        self.assertFalse(valid_evaluation(self.score(score="malformed")))

    def test_attribution_downgrade_overrides_raw_full_and_nested_score_is_supported(self):
        self.assertTrue(successful_evaluation({"outcome": "full", "score": self.score()}))
        downgraded = {"outcome": "partial", "score": self.score()}
        self.assertTrue(valid_evaluation(downgraded))
        self.assertFalse(successful_evaluation(downgraded))
        self.assertFalse(valid_evaluation({"outcome": "full", "review_required": True, "score": self.score()}))

    def test_canonical_assembly_schema_uses_explicit_contribution_attestation(self):
        raw = {"verdict": "FULL", "composite": 4,
               "evaluation_status": "valid", "review_required": False}
        entry = {"source": "mycelium", "evidence_kind": "mycelium_assembly",
                 "canonical_contribution_valid": True, "engine_status": "cracked",
                 "score": raw}
        self.assertFalse(successful_evaluation(raw))
        self.assertTrue(successful_evaluation(entry))
        self.assertNotIn("confidence", raw)
        for change in ({"canonical_contribution_valid": False}, {"engine_status": "aborted"},
                       {"source": "agent"}):
            self.assertFalse(successful_evaluation({**entry, **change,
                                                   "score": {**raw, "confidence": .99}}), change)
        for key in ("source", "evidence_kind", "canonical_contribution_valid", "engine_status"):
            missing = dict(entry)
            missing.pop(key)
            self.assertFalse(successful_evaluation(missing), key)
        for change in ({"source": "agent"}, {"engine_status": "complete"},
                       {"canonical_contribution_valid": False}, {"canonical_contribution_valid": 1},
                       {"outcome": "partial"}, {"rerouted": True}, {"review_required": True}):
            self.assertFalse(successful_evaluation({**entry, **change}), change)
        for change in ({"evaluation_status": ""}, {"evaluation_status": "abstained"},
                       {"review_required": None}, {"review_required": True},
                       {"verdict": "partial"}, {"confidence": None},
                       {"confidence": .6}, {"composite": 2.4}):
            self.assertFalse(successful_evaluation({**entry, "score": {**raw, **change}}), change)
        for key in ("evaluation_status", "review_required"):
            missing = dict(raw)
            missing.pop(key)
            self.assertFalse(successful_evaluation({**entry, "score": missing}), key)


if __name__ == "__main__":
    unittest.main()

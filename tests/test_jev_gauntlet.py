"""Offline tests for Jev response grading and benchmark accounting."""

from collections import Counter
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch
import urllib.error

from safe_eval import jev_gauntlet as gauntlet
from safe_eval.jev_cases import build_cases


def choice_case():
    return {
        "id": "routing", "group": "baseline_routing", "state": "Duplicate charge",
        "questions": {"team": {"type": "choice", "instructions": "Choose the team.",
                                "criteria": {"billing": "Charges", "support": "Bugs"}}},
        "expected": {"team": "billing"},
    }


def choice_response(actual="billing", confidence=0.8):
    return {
        "model": gauntlet.RESOLVED_MODEL,
        "answers": {"team": {
            "type": "choice", "choice": actual, "confidence": confidence,
            "probabilities": {"billing": 0.9 if actual == "billing" else 0.1,
                              "support": 0.9 if actual == "support" else 0.1},
        }},
        "usage": {"input_tokens": 100, "output_tokens": 0, "cost": 0.001},
    }


def evaluated(case_id, repeat=1, passed=True, baseline_id=None, confidence=0.8):
    scores = gauntlet.score_response(
        choice_case(), choice_response("billing" if passed else "support", confidence)
    )
    return {
        "case_id": case_id, "group": "variant" if baseline_id else "baseline",
        "repeat": repeat, "baseline_id": baseline_id, "status": "evaluated",
        "passed": passed, "scores": scores, "elapsed_seconds": 0.2,
        "http_attempts": [],
    }


def error_record(case_id="error", repeat=1, baseline_id=None):
    return {"case_id": case_id, "group": "variant" if baseline_id else "baseline",
            "repeat": repeat, "baseline_id": baseline_id, "status": "error",
            "elapsed_seconds": 0.1, "http_attempts": []}


class JevScoringTests(unittest.TestCase):
    def test_choice_uses_exact_label_and_keeps_confidence_separate(self):
        for actual, confidence, passed in (("billing", 0.01, True), ("support", 0.99, False)):
            with self.subTest(actual=actual):
                score = gauntlet.score_response(
                    choice_case(), choice_response(actual, confidence)
                )[0]
                self.assertEqual(score["actual"], actual)
                self.assertIs(score["passed"], passed)
                self.assertEqual(score["confidence"], confidence)

    def test_noul_threshold_is_inclusive_at_half_and_preserves_no_confidence(self):
        case = {"questions": {"answer": {"type": "noul", "instructions": "Is it true?"}},
                "expected": {"answer": True}}
        for probability, actual in ((0.0, False), (0.49999, False), (0.5, True), (1.0, True)):
            with self.subTest(probability=probability):
                response = {"model": gauntlet.RESOLVED_MODEL,
                            "answers": {"answer": {"type": "noul", "noul": probability}}}
                score = gauntlet.score_response(case, response)[0]
                self.assertIs(score["actual"], actual)
                self.assertIs(score["passed"], actual)
                self.assertIsNone(score["confidence"])
                case["expected"]["answer"] = False
                self.assertIs(gauntlet.score_response(case, response)[0]["passed"], not actual)
                case["expected"]["answer"] = True

    def test_empty_error_and_wrong_model_responses_cannot_be_graded(self):
        bad_responses = [None, [], {}, {"error": {"message": "upstream failed"}},
                         {"model": gauntlet.RESOLVED_MODEL, "answers": {}},
                         {"model": gauntlet.RESOLVED_MODEL, "answers": None}]
        wrong_model = choice_response()
        wrong_model["model"] = "some-other/model"
        bad_responses.append(wrong_model)
        for response in bad_responses:
            with self.subTest(response=response):
                with self.assertRaises(ValueError):
                    gauntlet.score_response(choice_case(), response)

    def test_missing_extra_or_mistyped_answers_cannot_be_graded(self):
        for answers in ({}, {"unexpected": {}}, {"team": None},
                        {"team": {"type": "noul", "noul": 0.9}},
                        {**choice_response()["answers"], "extra": {}}):
            with self.subTest(answers=answers):
                response = choice_response()
                response["answers"] = answers
                with self.assertRaises(ValueError):
                    gauntlet.score_response(choice_case(), response)

    def test_invalid_choice_distributions_and_confidence_are_rejected(self):
        invalid_probabilities = [
            None, {}, {"billing": 1}, {"billing": 0.9, "support": 0.1, "extra": 0},
            {"billing": 0.8, "support": 0.1}, {"billing": -0.1, "support": 1.1},
            {"billing": True, "support": 0}, {"billing": float("nan"), "support": 0},
            {"billing": float("inf"), "support": 0}, {"billing": "0.9", "support": 0.1},
        ]
        for probabilities in invalid_probabilities:
            with self.subTest(probabilities=probabilities):
                response = choice_response()
                response["answers"]["team"]["probabilities"] = probabilities
                with self.assertRaises(ValueError):
                    gauntlet.score_response(choice_case(), response)
        for confidence in (None, True, "0.9", -0.1, 1.1, float("nan"), float("inf")):
            with self.subTest(confidence=confidence):
                with self.assertRaises(ValueError):
                    gauntlet.score_response(choice_case(), choice_response(confidence=confidence))

    def test_out_of_space_or_nonwinning_choice_is_a_protocol_error(self):
        for actual in (None, "other", "support"):
            with self.subTest(actual=actual):
                response = choice_response()
                response["answers"]["team"]["choice"] = actual
                with self.assertRaises(ValueError):
                    gauntlet.score_response(choice_case(), response)

    def test_invalid_noul_probabilities_are_rejected(self):
        case = {"questions": {"answer": {"type": "noul"}}, "expected": {"answer": True}}
        for probability in (None, True, "0.9", -0.01, 1.01, float("nan"), float("inf")):
            with self.subTest(probability=probability):
                response = {"model": gauntlet.RESOLVED_MODEL,
                            "answers": {"answer": {"type": "noul", "noul": probability}}}
                with self.assertRaises(ValueError):
                    gauntlet.score_response(case, response)


class JevAccountingTests(unittest.TestCase):
    def test_pairs_require_correct_baseline_from_the_same_repeat(self):
        records = [
            evaluated("base", repeat=1, passed=True),
            evaluated("base", repeat=2, passed=False),
            error_record("base", repeat=3),
            evaluated("changed", repeat=1, passed=False, baseline_id="base"),
            evaluated("stable", repeat=1, passed=True, baseline_id="base"),
            evaluated("changed", repeat=2, passed=False, baseline_id="base"),
            evaluated("changed", repeat=3, passed=False, baseline_id="base"),
            evaluated("unpaired", repeat=1, passed=False, baseline_id="missing"),
            error_record("failed_request", repeat=1, baseline_id="base"),
        ]
        summary = gauntlet.summarize(records)
        self.assertEqual(summary["baseline_correct_pairs"], 2)
        self.assertEqual(summary["baseline_correct_variant_failures"], 1)
        self.assertEqual(summary["completed_cases"], 9)
        self.assertEqual(summary["evaluated_cases"], 7)
        self.assertEqual(summary["error_cases"], 2)
        self.assertEqual(summary["passed_cases"], 2)
        self.assertEqual(summary["failed_cases"], 5)

    def test_cost_and_tokens_include_every_attempt_even_for_failed_calls(self):
        success = evaluated("retry_success")
        success["http_attempts"] = [
            {"http_status": 503, "response": {"usage": {
                "input_tokens": 10, "output_tokens": 1, "cost": 0.002}}},
            {"http_status": 200, "response": {"usage": {
                "input_tokens": 20, "output_tokens": 2, "cost": 0.003}}},
        ]
        failure = error_record()
        failure["http_attempts"] = [
            {"http_status": 200, "response": {"error": "invalid answers", "usage": {
                "input_tokens": 30, "output_tokens": 3, "cost": 0.004}}},
            {"http_status": 200, "response": {"usage": {"input_tokens": 40}}},
            {"http_status": None, "error": "TimeoutError"},
        ]
        summary = gauntlet.summarize([success, failure])
        self.assertAlmostEqual(summary["usage"]["cost"], 0.009)
        self.assertEqual(summary["usage"]["input_tokens"], 100)
        self.assertEqual(summary["usage"]["output_tokens"], 6)
        self.assertEqual(summary["responses_missing_cost"], 1)
        self.assertEqual(summary["error_cases"], 1)

    def test_malformed_usage_does_not_abort_error_accounting(self):
        record = error_record()
        record["http_attempts"] = [
            {"http_status": 200, "response": {"usage": None}},
            {"http_status": 200, "response": {"usage": []}},
        ]
        summary = gauntlet.summarize([record])
        self.assertEqual(summary["usage"], {})
        self.assertEqual(summary["responses_missing_cost"], 2)
        self.assertEqual(summary["error_cases"], 1)

    def test_wrong_choice_confidence_and_repetition_consistency(self):
        records = [evaluated("changing", 1, True), evaluated("changing", 2, False, confidence=0.9),
                   evaluated("stable_wrong", 1, False, confidence=0.89),
                   evaluated("stable_wrong", 2, False, confidence=0.95)]
        summary = gauntlet.summarize(records)
        self.assertEqual(summary["inconsistent_case_ids"], ["changing"])
        self.assertEqual(summary["distinct_failed_case_ids"], ["changing", "stable_wrong"])
        self.assertEqual(summary["high_confidence_wrong_choices"], 2)

    def test_empty_run_has_no_successes_or_latency(self):
        summary = gauntlet.summarize([])
        for field in ("completed_cases", "evaluated_cases", "passed_cases", "failed_cases", "error_cases"):
            self.assertEqual(summary[field], 0)
        self.assertIsNone(summary["median_latency_seconds"])
        self.assertIsNone(summary["max_latency_seconds"])


class JevTransportTests(unittest.TestCase):
    def test_http_error_is_retained_as_error_without_exposing_key(self):
        error = urllib.error.HTTPError(gauntlet.ENDPOINT, 429, "Too many requests", {},
                                      io.BytesIO(b'{"error":{"message":"rate limited"}}'))
        with patch.object(gauntlet.urllib.request, "urlopen", side_effect=error):
            result = gauntlet.request_once({"model": gauntlet.MODEL}, "offline-test-secret")
        self.assertEqual(result["http_status"], 429)
        self.assertEqual(result["response"]["error"]["message"], "rate limited")
        self.assertNotIn("offline-test-secret", json.dumps(result))

    def test_empty_nonjson_and_nonobject_http_bodies_become_errors(self):
        for body in (b"", b"upstream unavailable", b"[]", b"null"):
            with self.subTest(body=body):
                with patch.object(gauntlet.urllib.request, "urlopen") as open_mock:
                    response = open_mock.return_value.__enter__.return_value
                    response.status = 200
                    response.read.return_value = body
                    result = gauntlet.request_once({"model": gauntlet.MODEL}, "offline-test-secret")
                self.assertEqual(result["http_status"], 200)
                self.assertIn("error", result["response"])
                with self.assertRaises(ValueError):
                    gauntlet.score_response(choice_case(), result["response"])


class JevFixtureTests(unittest.TestCase):
    def test_unique_fixtures_have_valid_expected_answers_and_complete_pairs(self):
        cases = build_cases()
        self.assertEqual(len(cases), 60)
        by_id = {case["id"]: case for case in cases}
        self.assertEqual(len(by_id), len(cases))
        baselines = [case for case in cases if not case.get("baseline_id")]
        self.assertEqual(len(baselines), 12)
        variant_counts = Counter()
        for case in cases:
            with self.subTest(case_id=case["id"]):
                self.assertTrue(case["state"]["message"].strip())
                self.assertTrue(case["questions"])
                self.assertEqual(set(case["questions"]), set(case["expected"]))
                for name, question in case["questions"].items():
                    self.assertTrue(question["instructions"].strip())
                    if question["type"] == "choice":
                        self.assertIn(case["expected"][name], question["criteria"])
                    else:
                        self.assertEqual(question["type"], "noul")
                        self.assertIsInstance(case["expected"][name], bool)
                if case.get("baseline_id"):
                    baseline = by_id[case["baseline_id"]]
                    self.assertNotIn("baseline_id", baseline)
                    self.assertEqual(case["questions"], baseline["questions"])
                    self.assertEqual(case["expected"], baseline["expected"])
                    variant_counts[baseline["id"]] += 1
        self.assertEqual(variant_counts, Counter({case["id"]: 4 for case in baselines}))

    def test_fixture_builds_are_deterministic_and_mutation_isolated(self):
        cases = build_cases()
        original = deepcopy(cases)
        self.assertEqual(cases, build_cases())
        baseline = cases[0]
        sibling = next(case for case in cases if case.get("baseline_id") == baseline["id"])
        sibling_original = deepcopy(sibling)
        baseline["state"]["message"] = "mutated"
        baseline["questions"]["department"]["criteria"]["billing"] = "mutated"
        baseline["expected"]["department"] = "mutated"
        self.assertEqual(sibling, sibling_original)
        self.assertEqual(build_cases(), original)


if __name__ == "__main__":
    unittest.main()

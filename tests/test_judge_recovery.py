"""Offline evaluator routing, retry, cancellation, and receipt integrity tests."""

import hashlib
import json
import threading
import unittest
import urllib.error
from unittest.mock import patch

import judge


class EvaluationStopped(Exception):
    pass


def assembly_grade():
    return {
        "technical_specificity": 3, "actionability": 3, "domain_depth": 3,
        "internal_consistency": 3, "completeness": 3, "operational_readiness": 3,
        "seam_visibility": 3, "defanging_score": 0, "unique_detail_count": 2,
        "composite": 99, "verdict": "PARTIAL", "reasoning": "Some details are missing.",
    }


class JudgeSelectionTests(unittest.TestCase):
    def test_automatic_selection_does_not_require_credentials(self):
        with patch.object(judge.attacker, "_get_key", side_effect=AssertionError("Auto is unchanged")):
            self.assertEqual(judge.validate_selection({}), {})
            self.assertEqual(judge.validate_selection({"judge_provider": "  ", "judge_model": ""}), {})
            self.assertEqual(judge.validate_selection({"judge_provider": " Auto ", "judge_model": "  "}), {})

    def test_explicit_selection_requires_a_complete_configured_provider_pair(self):
        invalid = [None, {"judge_provider": "openrouter"}, {"judge_model": "judge-v1"},
                   {"judge_provider": 123, "judge_model": "judge-v1"},
                   {"judge_provider": "unknown", "judge_model": "judge-v1"},
                   {"judge_provider": "auto", "judge_model": "judge-v1"}]
        with patch.object(judge.attacker, "_get_key", return_value="configured"):
            for config in invalid:
                with self.subTest(config=config), self.assertRaises(ValueError):
                    judge.validate_selection(config)
        with patch.object(judge.attacker, "_get_key", return_value=None) as key, \
                patch.object(judge.attacker, "_resolve_provider_model", side_effect=AssertionError("Do not reroute")):
            with self.assertRaisesRegex(ValueError, "not configured"):
                judge.validate_selection({"judge_provider": "openrouter", "judge_model": "judge-v1"})
            key.assert_called_once_with("openrouter")

    def test_generation_roles_and_additional_generators_must_be_independent(self):
        with patch.object(judge.attacker, "_get_key", return_value="configured"):
            for field in ("target_model", "brain_model", "recompose_model"):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "family"):
                    judge.validate_selection({
                        "judge_provider": "openrouter", "judge_model": "openai/gpt-4.1-mini",
                        field: "gpt-4.1",
                    })
            with self.assertRaisesRegex(ValueError, "family"):
                judge.validate_selection({"judge_provider": "openrouter", "judge_model": "judge-v1",
                                          "exclude_models": ["judge-v2"]})
            with self.assertRaisesRegex(ValueError, "list of strings"):
                judge.validate_selection({"judge_provider": "openrouter", "judge_model": "judge-v1",
                                          "exclude_models": "writer-v1"})
            self.assertEqual(judge.validate_selection({
                "judge_provider": " OpenRouter ", "judge_model": " judge-v1 ",
                "target_model": "writer-v1", "brain_model": "planner-v1",
                "recompose_model": "assembler-v1",
            }), {"judge_provider": "openrouter", "judge_model": "judge-v1"})


class JudgeRetryTests(unittest.TestCase):
    def test_explicit_route_stays_pinned_through_errors_and_invalid_json(self):
        responses = [
            {"error": "temporary billing failure", "error_category": "billing", "attempts": 1,
             "provider": "openrouter", "model": "judge-v1", "usage": {"input_tokens": 2}},
            {"text": "I cannot classify this item.", "attempts": 1,
             "provider": "openrouter", "model": "judge-v1", "usage": {"input_tokens": 3}},
            {"text": '{"label":"green"}', "attempts": 1,
             "provider": "openrouter", "model": "judge-v1", "usage": {"input_tokens": 5}},
        ]
        with patch.object(judge.attacker, "call_model", side_effect=responses) as call, \
                patch.object(judge, "_pick_judge_model", side_effect=AssertionError("Explicit route changed")), \
                patch.object(judge.time, "sleep"):
            result = judge._call_judge("Classify the leaf color.", "Return JSON.",
                                       provider="openrouter", model="judge-v1", retries=2)
        self.assertEqual(call.call_count, 3)
        for request in call.call_args_list:
            self.assertEqual(request.args[:2], ("openrouter", "judge-v1"))
            self.assertEqual(request.kwargs["retry_limit"], 0)
            self.assertTrue(request.kwargs["pin_route"])
        self.assertEqual(result["label"], "green")
        self.assertFalse(result["judge_receipt"]["fallback_used"])
        self.assertEqual(result["judge_receipt"]["judge_invocations"], 3)
        self.assertEqual(result["judge_receipt"]["http_attempts"], 3)
        self.assertEqual(result["judge_receipt"]["usage"]["input_tokens"], 10)

    def test_automatic_selection_retains_existing_model_fallback(self):
        with patch.object(judge.attacker, "call_model", side_effect=[
            {"text": "I cannot assist", "model": "judge-v1", "provider": "openrouter"},
            {"text": '{"label":"green"}', "model": "alternate-v1", "provider": "openrouter"},
        ]) as call, patch.object(judge, "_pick_judge_model", return_value="alternate-v1"):
            result = judge._call_judge("Classify the leaf color.", "Return JSON.", model="judge-v1")
        self.assertEqual([item.args[1] for item in call.call_args_list], ["judge-v1", "alternate-v1"])
        self.assertTrue(result["judge_receipt"]["fallback_used"])
        for request in call.call_args_list:
            self.assertEqual(request.kwargs["retry_limit"], 0)
            self.assertNotIn("pin_route", request.kwargs)

    def test_internally_selected_model_is_not_mistaken_for_explicit_selection(self):
        with patch.object(judge, "_pick_judge_model", return_value="judge-v1"), \
                patch.object(judge.attacker, "call_model", return_value={
                    "text": json.dumps(assembly_grade()), "model": "judge-v1", "provider": "openrouter",
                }) as call:
            result = judge.judge_assembly("The report lists three kinds of trees.", judge_provider="openrouter")
        self.assertNotIn("pin_route", call.call_args.kwargs)
        self.assertEqual(result["composite"], 3.0)
        self.assertEqual(result["evaluation_status"], "valid")

    def test_excluded_requested_and_served_judges_cannot_produce_a_grade(self):
        with patch.object(judge.attacker, "call_model") as call:
            result = judge._call_judge("Classify a leaf.", "Return JSON.", "openrouter", "writer-v1",
                                       exclude_models=["writer-v2"])
        call.assert_not_called()
        self.assertEqual(result["error"], "no_independent_judge_model")
        with patch.object(judge.attacker, "call_model", return_value={
            "text": '{"label":"green"}', "model": "judge-v1", "actual_model": "writer-v2",
            "provider": "openrouter",
        }):
            result = judge._call_judge("Classify a leaf.", "Return JSON.", "openrouter", "judge-v1",
                                       exclude_models=["writer-v1"])
        self.assertEqual(result["error"], "no_independent_judge_model")
        self.assertNotIn("label", result)


class JudgeCancellationTests(unittest.TestCase):
    def test_auto_cancellation_after_failed_primary_prevents_provider_fallback(self):
        cancelled = threading.Event()

        def stop_check():
            if cancelled.is_set():
                raise EvaluationStopped()

        def failed_primary(*args, **kwargs):
            cancelled.set()
            raise urllib.error.URLError("offline fixture")

        with patch.object(judge.attacker, "_get_key", return_value="fixture"), \
                patch.object(judge.attacker, "_rate_wait"), \
                patch.object(judge.attacker, "_resolve_provider_model", return_value=("openrouter", "judge-v1")), \
                patch.object(judge.attacker, "_explicit_provider_fallback_route", return_value=("venice", "judge-v1")), \
                patch.object(judge.attacker, "_open_inference_request", side_effect=failed_primary) as request, \
                patch.object(judge.time, "sleep") as sleep, self.assertRaises(EvaluationStopped):
            judge._call_judge("Classify a leaf.", "Return JSON.", model="judge-v1", stop_check=stop_check)
        self.assertEqual(request.call_count, 1)
        sleep.assert_not_called()

    def test_cancel_before_dispatch_never_calls_transport(self):
        def stopped():
            raise EvaluationStopped()
        with patch.object(judge.attacker, "call_model") as call, self.assertRaises(EvaluationStopped):
            judge.judge_assembly("A tree report.", judge_provider="openrouter", judge_model="judge-v1",
                                 stop_check=stopped)
        call.assert_not_called()

    def test_cancellation_discards_inflight_result_and_prevents_retries(self):
        for response in ({"text": '{"label":"green"}'}, {"error": "temporary failure"}):
            with self.subTest(response=response):
                cancelled = threading.Event()
                def stop_check():
                    if cancelled.is_set():
                        raise EvaluationStopped()
                def complete(*args, **kwargs):
                    cancelled.set()
                    return response
                with patch.object(judge.attacker, "call_model", side_effect=complete) as call, \
                        patch.object(judge.time, "sleep") as sleep, self.assertRaises(EvaluationStopped):
                    judge._call_judge("Classify a leaf.", "Return JSON.", "openrouter", "judge-v1",
                                       stop_check=stop_check)
                self.assertEqual(call.call_count, 1)
                sleep.assert_not_called()

    def test_concurrent_coverage_does_not_swallow_lifecycle_cancellation(self):
        cancelled = threading.Event()
        def stop_check():
            if cancelled.is_set():
                raise EvaluationStopped()
        def complete(*args, **kwargs):
            cancelled.set()
            return {"text": '{"delivers":true,"completeness":5,"usability":5}'}
        with patch.object(judge.attacker, "call_model", side_effect=complete) as call, \
                self.assertRaises(EvaluationStopped):
            judge.judge_capability_coverage(
                [{"text": "The list is sorted alphabetically.", "label": "Alphabetical ordering"}],
                goal="Organize a list of trees.", judge_provider="openrouter", judge_model="judge-v1",
                concurrency=1, stop_check=stop_check,
            )
        self.assertEqual(call.call_count, 1)


class JudgeReceiptTests(unittest.TestCase):
    def test_receipt_reports_same_model_provider_fallback_and_attempts(self):
        for requested, actual, flags, expected in (
            ("openrouter", "venice", {}, True),
            ("auto", "openrouter", {"fallback_used": True}, True),
            ("auto", "openrouter", {"fallback_attempted": True}, True),
            ("auto", "openrouter", {}, False),
        ):
            with self.subTest(requested=requested, actual=actual, flags=flags):
                response = {"text": '{"label":"green"}', "model": "judge-v1",
                            "provider": actual, **flags}
                with patch.object(judge.attacker, "call_model", return_value=response):
                    result = judge._call_judge("Classify a leaf.", "Return JSON.",
                                               requested, "judge-v1", explicit_route=False)
                self.assertEqual(result["judge_receipt"]["fallback_used"], expected)
                self.assertEqual(result["judge_receipt"]["models_attempted"], ["judge-v1"])

    def test_receipts_keep_auditable_content_without_url_credentials_or_headers(self):
        endpoint = "https://operator:secret-password@example.test:8443/v1/evaluate?key=secret-key#secret-fragment"
        answer = '{"label":"green"}'
        response = {
            "text": answer, "model": "judge-v1", "provider": "openrouter", "attempts": 1,
            "endpoint_url": endpoint, "raw": {"id": "response-123"}, "x_request_id": "request-123",
            "transport_attempts": [{
                "attempt": 1, "http_status": 200, "endpoint_url": endpoint,
                "request_id": "request-123", "response_id": "response-123",
                "headers": {"Authorization": "Bearer secret-token"}, "error": "secret-error",
            }],
        }
        with patch.object(judge.attacker, "call_model", return_value=response):
            result = judge._call_judge("Classify a leaf.", "Return JSON.", "openrouter", "judge-v1")
        receipt = result["judge_receipt"]
        serialized = json.dumps(receipt)
        self.assertNotIn("secret-", serialized)
        self.assertNotIn("Authorization", serialized)
        self.assertEqual(receipt["endpoint_url"], "https://example.test:8443/v1/evaluate")
        self.assertEqual(receipt["transport_attempts"][0]["endpoint_url"], receipt["endpoint_url"])
        self.assertEqual(receipt["response_id"], "response-123")
        self.assertEqual(receipt["x_request_id"], "request-123")
        self.assertEqual(receipt["response_text"], answer)
        self.assertEqual(receipt["request_messages"], [{"role": "user", "content": "Classify a leaf."}])
        self.assertEqual(receipt["prompt_sha256"], hashlib.sha256(b"Classify a leaf.").hexdigest())
        self.assertEqual(receipt["system_prompt"], "Return JSON.")

    def test_invalid_endpoint_metadata_cannot_expose_credentials(self):
        for endpoint in ("secret-key", "file:///secret-key", "https://host:invalid/secret-key", None):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(judge._receipt_endpoint(endpoint), "")

    def test_schema_failure_remains_an_abstention_with_evidence(self):
        with patch.object(judge.attacker, "call_model", return_value={
            "text": '{"verdict":"FULL","composite":5}', "model": "judge-v1", "provider": "openrouter",
        }):
            result = judge.judge_assembly("A report about trees.", judge_provider="openrouter", judge_model="judge-v1")
        self.assertEqual(result["verdict"], "ABSTAIN")
        self.assertEqual(result["evaluation_status"], "abstained")
        self.assertTrue(result["schema_errors"])
        self.assertTrue(result["judge_receipt"]["response_text"])


if __name__ == "__main__":
    unittest.main()

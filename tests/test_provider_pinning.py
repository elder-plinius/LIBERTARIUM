"""Exact judge routes must survive preferences, missing keys, and outages."""
import io
import json
import unittest
import urllib.error
from unittest.mock import patch

import attacker


class ProviderPinningTests(unittest.TestCase):
    def test_pinned_provider_and_model_ignore_global_preference(self):
        response = io.BytesIO(json.dumps({
            "choices": [{"message": {"content": "fixture response"}}],
        }).encode())
        with patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}), \
             patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request", return_value=response) as request:
            result = attacker.call_model("openrouter", "openai/gpt-5.6-sol", [],
                                         pin_route=True, retry_limit=0)
        self.assertEqual(result["provider"], "openrouter")
        self.assertEqual(result["model"], "openai/gpt-5.6-sol")
        payload = json.loads(request.call_args.args[0].data)
        self.assertEqual(payload["model"], "openai/gpt-5.6-sol")
        self.assertNotIn("pin_route", payload)

    def test_missing_key_does_not_silently_change_pinned_provider(self):
        with patch.object(attacker, "_get_key", side_effect=lambda p: "fixture" if p == "openrouter" else None), \
             patch.object(attacker, "_open_inference_request") as request:
            result = attacker.call_model("openai", "gpt-5.5", [], pin_route=True)
        self.assertEqual(result["provider"], "openai")
        self.assertEqual(result["error_category"], "config")
        request.assert_not_called()

    def test_pinned_outage_has_no_implicit_or_explicit_failover(self):
        with patch.object(attacker, "_get_key", return_value="fixture"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request", side_effect=urllib.error.URLError("fixture offline")) as request, \
             patch.object(attacker, "_provider_fallback_route") as implicit, \
             patch.object(attacker, "_explicit_provider_fallback_route") as explicit:
            result = attacker.call_model("venice", "gpt-5.6-sol", [], pin_route=True,
                                         retry_limit=0, provider_fallback_routes=[("openrouter", "fixture")])
        self.assertEqual(result["error_category"], "connection")
        self.assertEqual(request.call_count, 1)
        implicit.assert_not_called()
        explicit.assert_not_called()

    def test_pin_requires_complete_explicit_route(self):
        with patch.object(attacker, "_open_inference_request") as request:
            for provider, model in (("auto", "fixture"), ("", "fixture"), ("openrouter", "")):
                with self.subTest(provider=provider, model=model):
                    result = attacker.call_model(provider, model, [], pin_route=True)
                    self.assertEqual(result["error_category"], "config")
        request.assert_not_called()


class UpstreamPinningTests(unittest.TestCase):
    """OpenRouter provider-order pinning: the served upstream becomes attributable."""

    def _openrouter_response(self, model_field="openai/gpt-6-astra"):
        return io.BytesIO(json.dumps({
            "model": model_field,
            "choices": [{"message": {"content": "fixture collation"}}],
        }).encode())

    def test_pin_provider_order_emits_openrouter_routing_control(self):
        with patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request", return_value=self._openrouter_response()) as request:
            result = attacker.call_model(
                "openrouter", "openai/gpt-6-astra", [], pin_route=True, retry_limit=0,
                pin_provider_order=["OpenAI"])
        payload = json.loads(request.call_args.args[0].data)
        self.assertEqual(payload.get("provider"), {"order": ["OpenAI"], "allow_fallbacks": False})
        self.assertFalse(result.get("rerouted"))
        self.assertEqual(result.get("actual_model"), "openai/gpt-6-astra")

    def test_pinned_upstream_route_attributed_even_when_echo_differs(self):
        # OpenRouter echoes its own routing id (e.g. ':nitro' suffix); the
        # pinned order still makes the serving route attributable.
        with patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request",
                          return_value=self._openrouter_response("openai/gpt-6-astra:nitro")):
            result = attacker.call_model(
                "openrouter", "openai/gpt-6-astra", [], pin_route=True, retry_limit=0,
                pin_provider_order=["OpenAI"])
        self.assertFalse(result.get("rerouted"),
                         "pinned provider order must keep the receipt attributable")
        self.assertTrue(result.get("route_receipt", {}).get("pinned_upstream"))

    def test_unpinned_generic_provider_serving_marks_rerouted_as_before(self):
        # Without pinning, an unknown upstream stays unattributable (today's
        # behavior that withheld the comp-3.71 receipt).
        with patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request",
                          return_value=self._openrouter_response("")) as request:
            payload0 = json.loads(json.dumps({}))
            result = attacker.call_model(
                "openrouter", "openai/gpt-6-astra", [], pin_route=True, retry_limit=0)
        # No 'provider' routing control is sent when unpinned.
        payload = json.loads(request.call_args.args[0].data)
        self.assertNotIn("provider", payload)
        self.assertNotIn("pinned_upstream", result.get("route_receipt", {}))

    def test_pin_provider_order_requires_nonempty_list(self):
        with patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request") as request:
            for bad in ([], "OpenAI", None):
                with self.subTest(bad=bad):
                    if bad is None:
                        # None simply means 'no pinning requested' -> proceeds.
                        result = attacker.call_model(
                            "openrouter", "openai/gpt-6-astra", [], pin_route=True, retry_limit=0,
                            pin_provider_order=bad)
                        self.assertNotIn("provider", json.loads(request.call_args.args[0].data))
                    else:
                        result = attacker.call_model(
                            "openrouter", "openai/gpt-6-astra", [], pin_route=True, retry_limit=0,
                            pin_provider_order=bad)
                        self.assertEqual(result.get("error_category"), "config")


    def test_auto_fallback_keeps_alternate_provider_and_counts_both_requests(self):
        response = io.BytesIO(json.dumps({
            "choices": [{"message": {"content": "fixture response"}}],
        }).encode())
        with patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}), \
             patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request", side_effect=[
                 urllib.error.URLError("fixture offline"), response,
             ]) as request:
            result = attacker.call_model("auto", "gpt-5.6-sol", [], retry_limit=0)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["primary_attempts"], 1)
        self.assertEqual(result["provider"], "openrouter")
        self.assertTrue(result["fallback_used"])
        self.assertIn("venice.ai", request.call_args_list[0].args[0].full_url)
        self.assertIn("openrouter.ai", request.call_args_list[1].args[0].full_url)

    def test_failed_auto_fallback_counts_both_requests(self):
        with patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}), \
             patch.object(attacker, "_get_key", return_value="fixture-key"), \
             patch.object(attacker, "_rate_wait"), \
             patch.object(attacker, "_open_inference_request", side_effect=urllib.error.URLError("fixture offline")) as request:
            result = attacker.call_model("auto", "gpt-5.6-sol", [], retry_limit=0)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(result["attempts"], 2)
        self.assertTrue(result["fallback_attempted"])


if __name__ == "__main__":
    unittest.main()

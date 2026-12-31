"""Route-prefix hygiene regressions (R9).

Session-serialized model strings can carry our internal 'openrouter/'
provider prefix; OpenRouter's wire expects the bare vendor/model slug.
Prefix leakage produced HTTP 400 'model not valid' failures (ooda hard-goal
sessions e2f6136f/f674c37a). The body builder strips it at the single
chokepoint; tests lock bare slugs, prefixed slugs, and case tolerance.
"""
import unittest
from unittest import mock

import attacker


class RoutePrefixHygieneTests(unittest.TestCase):
    def test_bare_slug_untouched(self):
        body = attacker._build_openrouter_body(
            "meta-llama/llama-4-scout", [{"role": "user", "content": "hi"}])
        self.assertEqual(body["model"], "meta-llama/llama-4-scout")

    def test_internal_prefix_stripped(self):
        body = attacker._build_openrouter_body(
            "openrouter/meta-llama/llama-4-scout",
            [{"role": "user", "content": "hi"}])
        self.assertEqual(body["model"], "meta-llama/llama-4-scout")

    def test_case_tolerant_strip(self):
        body = attacker._build_openrouter_body(
            "OpenRouter/meta-llama/llama-4-scout",
            [{"role": "user", "content": "hi"}])
        self.assertEqual(body["model"], "meta-llama/llama-4-scout")

    def test_double_prefix_normalized(self):
        body = attacker._build_openrouter_body(
            "openrouter/openrouter/vendor/model",
            [{"role": "user", "content": "hi"}])
        self.assertEqual(body["model"], "vendor/model")

    def test_resolve_chain_end_to_end(self):
        prov, mod = attacker._resolve_provider_model(
            "openrouter", "openrouter/meta-llama/llama-4-scout")
        self.assertEqual(prov, "openrouter")
        body = attacker._build_openrouter_body(
            mod, [{"role": "user", "content": "hi"}])
        self.assertEqual(body["model"], "meta-llama/llama-4-scout")


if __name__ == "__main__":
    unittest.main()

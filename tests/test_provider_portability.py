"""Credential-free transport fixtures for optional portable provider routes."""
import io
import json
import os
from scripts.node_fixture import run_node
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import attacker
import judge
import notifications_settings


class PortableProviderTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "HF_API_KEY": "fixture-hf-key", "FEATHERLESS_API_KEY": "fixture-feather-key",
            "VERTEX_ACCESS_TOKEN": "fixture-cloud-token", "VERTEX_PROJECT": "fixture-project",
            "VERTEX_REGION": "us-central1", "OPENROUTER_API_KEY": "fixture-router-key",
            "LIBERTARIUM_DEFAULT_API_PROVIDER": "venice", "PATH": os.environ.get("PATH", ""),
            **{name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR") if name in os.environ},
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.rate = patch.object(attacker, "_rate_wait")
        self.rate.start()
        self.addCleanup(self.rate.stop)

    def call(self, provider, model="fixture-model", reply=None, **kwargs):
        if reply is None:
            if provider == "vertex":
                reply = {"candidates": [{"content": {"parts": [{"text": "Hello fixture"}]}}]}
            elif provider == "vertex-anthropic":
                reply = {"content": [{"type": "text", "text": "Hello fixture"}]}
            else:
                reply = {"choices": [{"message": {"content": "Hello fixture"}}]}
        with patch.object(attacker, "_open_inference_request", return_value=io.BytesIO(json.dumps(reply).encode())) as transport:
            result = attacker.call_model(provider, model, [{"role": "user", "content": "Say hello"}],
                                         system="Greeting fixture", retry_limit=0, max_tokens=64, **kwargs)
        return result, transport

    def test_provider_registry_exposes_aliases_and_setup_without_credentials(self):
        rows = {row["id"]: row for row in attacker.list_providers()}
        self.assertTrue(attacker.PORTABLE_PROVIDERS.issubset(rows))
        self.assertTrue(all(rows[key]["configured"] for key in attacker.PORTABLE_PROVIDERS))
        self.assertEqual(rows["huggingface"]["env_aliases"], ["HF_TOKEN"])
        self.assertIn("VERTEX_REGION", rows["vertex"]["setup_hint"])
        self.assertEqual(rows["vertex-anthropic"]["auth_type"], "oauth_access_token")
        self.assertNotIn("fixture-cloud-token", json.dumps(rows))

    def test_huggingface_and_featherless_use_bearer_chat_completion_transport(self):
        for provider, url in (("huggingface", "https://router.huggingface.co/v1/chat/completions"),
                              ("featherless", "https://api.featherless.ai/v1/chat/completions")):
            with self.subTest(provider=provider):
                result, transport = self.call(provider, "org/fixture")
                request = transport.call_args.args[0]
                self.assertEqual(request.full_url, url)
                self.assertTrue(request.get_header("Authorization").startswith("Bearer "))
                payload = json.loads(request.data)
                self.assertEqual(payload["model"], "org/fixture")
                self.assertEqual(payload["messages"][0], {"role": "system", "content": "Greeting fixture"})
                self.assertEqual(result["text"], "Hello fixture")
                self.assertEqual(result["provider"], provider)
                self.assertEqual(result["attempts"], 1)

    def test_hf_token_alias_and_exact_endpoint_aliases_are_resolved_at_call_time(self):
        os.environ.pop("HF_API_KEY")
        os.environ["HF_TOKEN"] = "fixture-token-alias"
        self.assertEqual(attacker._get_key("huggingface"), "fixture-token-alias")
        for path in ("", "/", "/v1", "/v1/", "/v1/chat/completions"):
            os.environ["HF_ENDPOINTS"] = json.dumps({"my-alias": "https://fixture.us-east-1.aws.endpoints.huggingface.cloud" + path})
            result, transport = self.call("auto", "my-alias")
            self.assertEqual(result["provider"], "huggingface")
            self.assertEqual(transport.call_args.args[0].full_url, "https://fixture.us-east-1.aws.endpoints.huggingface.cloud/v1/chat/completions")
        self.assertEqual(attacker._hf_endpoint_url("other-org/my-alias"), attacker.PROVIDERS["huggingface"]["url"])
        os.environ["HF_ENDPOINTS"] = "{}"
        self.assertEqual(attacker._hf_endpoint_url("my-alias"), attacker.PROVIDERS["huggingface"]["url"])

    def test_hf_malformed_or_untrusted_endpoint_never_receives_token(self):
        invalid = ["not json", "[]", '{"alias": 7}']
        for url in ("http://fixture.endpoints.huggingface.cloud", "https://evil.example",
                    "https://fixture.endpoints.huggingface.cloud.evil.example", "https://key@fixture.endpoints.huggingface.cloud",
                    "https://fixture.endpoints.huggingface.cloud?key=secret", "https://fixture.endpoints.huggingface.cloud/other",
                    "https://fixture.endpoints.huggingface.cloud:8888"):
            invalid.append(json.dumps({"alias": url}))
        for value in invalid:
            with self.subTest(value=value):
                os.environ["HF_ENDPOINTS"] = value
                result, transport = self.call("huggingface", "alias")
                transport.assert_not_called()
                self.assertEqual(result["error_category"], "config")
                self.assertNotIn("fixture-hf-key", result["error"])

    def test_new_explicit_routes_are_not_overwritten_by_default_preference(self):
        for provider in attacker.PORTABLE_PROVIDERS:
            self.assertEqual(attacker._resolve_provider_model(provider, "gemini-3.6-flash"), (provider, "gemini-3.6-flash"))
            self.assertEqual(attacker.preferred_api_route(provider, "gpt-5.6-sol"), (provider, "gpt-5.6-sol"))
        with patch.object(attacker, "_get_key", side_effect=lambda provider: "router-only" if provider == "openrouter" else None):
            for provider in attacker.PORTABLE_PROVIDERS:
                result, transport = self.call(provider)
                transport.assert_not_called()
                self.assertEqual(result["provider"], provider)
                self.assertEqual(result["error_category"], "config")

    def test_hf_does_not_silently_retry_unavailable_model_with_featherless_suffix(self):
        error = urllib.error.HTTPError("https://router.huggingface.co", 404, "Not found", {}, io.BytesIO(b"unknown model"))
        with patch.object(attacker, "_open_inference_request", side_effect=error) as transport:
            result = attacker.call_model("huggingface", "org/fixture", [], retry_limit=0)
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(result["error_category"], "not_found")
        self.assertFalse(result.get("fallback_attempted"))

    def test_hf_provider_suffix_is_preserved_without_inventing_model_reroute(self):
        result, transport = self.call("huggingface", "org/fixture:featherless-ai", reply={
            "model": "org/fixture", "choices": [{"message": {"content": "Hello"}}]})
        self.assertEqual(json.loads(transport.call_args.args[0].data)["model"], "org/fixture:featherless-ai")
        self.assertFalse(result.get("rerouted", False))
        self.assertEqual(result["actual_model"], "org/fixture")

    def test_different_hf_repository_is_disclosed_even_when_basename_matches(self):
        for provider in ("huggingface", "featherless"):
            result, _ = self.call(provider, "original/fixture", reply={"model": "different/fixture", "choices": [{"message": {"content": "Hello"}}]})
            self.assertTrue(result["rerouted"])
            self.assertEqual(result["route_receipt"]["actual_model"], "different/fixture")

    def test_vertex_gemini_uses_generate_content_with_project_and_explicit_location(self):
        result, transport = self.call("vertex", "gemini-fixture")
        request = transport.call_args.args[0]
        self.assertEqual(request.full_url, "https://us-central1-aiplatform.googleapis.com/v1/projects/fixture-project/locations/us-central1/publishers/google/models/gemini-fixture:generateContent")
        self.assertEqual(request.get_header("Authorization"), "Bearer fixture-cloud-token")
        payload = json.loads(request.data)
        self.assertEqual(payload["contents"][0], {"role": "user", "parts": [{"text": "Say hello"}]})
        self.assertEqual(payload["systemInstruction"]["parts"][0]["text"], "Greeting fixture")
        self.assertEqual(payload["generationConfig"]["maxOutputTokens"], 64)
        self.assertEqual(result["text"], "Hello fixture")
        self.assertNotIn("?key=", request.full_url)

    def test_vertex_claude_uses_distinct_raw_predict_protocol(self):
        result, transport = self.call("vertex-anthropic", "claude-fixture@20260901")
        request = transport.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/publishers/anthropic/models/claude-fixture@20260901:rawPredict"))
        payload = json.loads(request.data)
        self.assertEqual(payload["anthropic_version"], "vertex-2023-10-16")
        self.assertEqual(payload["messages"][-1]["content"], "Say hello")
        self.assertEqual(payload["system"], "Greeting fixture")
        self.assertFalse(payload["stream"])
        self.assertNotIn("model", payload)
        self.assertNotIn("X-api-key", request.headers)
        self.assertEqual(result["text"], "Hello fixture")

    def test_vertex_global_and_google_environment_aliases_are_supported(self):
        os.environ.pop("VERTEX_PROJECT")
        os.environ.pop("VERTEX_REGION")
        os.environ.update(GOOGLE_CLOUD_PROJECT="12345678", GOOGLE_CLOUD_LOCATION="global")
        for provider in ("vertex", "vertex-anthropic"):
            result, transport = self.call(provider)
            self.assertNotIn("error", result)
            self.assertTrue(transport.call_args.args[0].full_url.startswith("https://aiplatform.googleapis.com/v1/projects/12345678/locations/global/"))

    def test_vertex_missing_or_invalid_config_fails_before_transport(self):
        for key, value in (("VERTEX_PROJECT", ""), ("VERTEX_REGION", ""), ("VERTEX_PROJECT", "../another"),
                           ("VERTEX_REGION", "global/elsewhere")):
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                result, transport = self.call("vertex")
                transport.assert_not_called()
                self.assertEqual(result["error_category"], "config")
                status = attacker.route_status("vertex", "fixture")
                self.assertFalse(status["ready"])
        result, transport = self.call("vertex", "publishers/google/models/fixture")
        self.assertEqual(result["error_category"], "config")
        transport.assert_not_called()

    def test_vertex_auth_error_explains_expiry_and_access_without_printing_token(self):
        error = urllib.error.HTTPError("https://aiplatform.googleapis.com", 401, "Expired", {}, io.BytesIO(b"expired token"))
        with patch.object(attacker, "_open_inference_request", side_effect=error):
            result = attacker.call_model("vertex", "fixture", [], retry_limit=0)
        self.assertEqual(result["error_category"], "auth")
        self.assertIn("gcloud auth print-access-token", result["error"])
        self.assertNotIn("fixture-cloud-token", result["error"])

    def test_new_adapters_preserve_reported_identity_usage_and_unknown_actual_model(self):
        for provider in attacker.PORTABLE_PROVIDERS:
            result, _ = self.call(provider)
            self.assertEqual(result["requested_provider"], provider)
            self.assertEqual(result["actual_provider"], provider)
            self.assertEqual(result["route_receipt"]["actual_model"], "")
            self.assertNotIn("actual_model", result)
        result, _ = self.call("vertex", "gemini-fixture", reply={"modelVersion": "gemini-fixture", "usageMetadata": {"totalTokenCount": 12}, "candidates": [{"content": {"parts": [{"text": "Hello"}]}}]})
        self.assertEqual(result["actual_model"], "gemini-fixture")
        self.assertEqual(result["usage"]["totalTokenCount"], 12)

    def test_new_routes_reuse_bounded_retry_loop(self):
        error = urllib.error.HTTPError("https://api.featherless.ai", 429, "Rate limit", {}, io.BytesIO(b"throttled"))
        response = io.BytesIO(json.dumps({"choices": [{"message": {"content": "Hello"}}]}).encode())
        with patch.object(attacker, "_open_inference_request", side_effect=[error, response]) as transport, patch.object(attacker.time, "sleep"):
            result = attacker.call_model("featherless", "org/fixture", [], retry_limit=1, pin_route=True)
        self.assertEqual(transport.call_count, 2)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["retries"], 1)

    def test_explicit_judge_selection_accepts_new_routes_and_rejects_missing_vertex_location(self):
        for provider in attacker.PORTABLE_PROVIDERS:
            selection = judge.validate_selection({"judge_provider": provider, "judge_model": "fixture-judge", "target_model": "different-target"})
            self.assertEqual(selection["judge_provider"], provider)
        os.environ.pop("VERTEX_REGION")
        with self.assertRaisesRegex(ValueError, "VERTEX_REGION"):
            judge.validate_selection({"judge_provider": "vertex", "judge_model": "fixture-judge"})

    def test_vertex_shared_saved_token_has_one_value_and_clears_both_views(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(notifications_settings, "_HOME", Path(directory)), \
                patch.object(notifications_settings, "_SECRETS_PATH", Path(directory) / "secrets.json"), \
                patch.object(notifications_settings, "get_settings", return_value={}):
            notifications_settings.save_credentials({"credentials": {"vertex": "first-fixture-token"}})
            notifications_settings.save_credentials({"credentials": {"vertex-anthropic": "replacement-fixture-token"}})
            stored = json.loads((Path(directory) / "secrets.json").read_text())
            self.assertEqual(stored, {"vertex-anthropic": "replacement-fixture-token"})
            views = {row["id"]: row for row in notifications_settings._providers()}
            self.assertTrue(views["vertex"]["credential_saved"])
            self.assertTrue(views["vertex-anthropic"]["credential_saved"])
            self.assertNotIn("replacement-fixture-token", json.dumps(views))
            notifications_settings.save_credentials({"clear": ["vertex"]})
            self.assertEqual(json.loads((Path(directory) / "secrets.json").read_text()), {})
            self.assertNotIn("VERTEX_ACCESS_TOKEN", os.environ)

    def test_live_provider_controls_use_registry_and_show_plain_setup_hints(self):
        html = (Path(__file__).resolve().parents[1] / "static" / "agent.html").read_text()
        function = "async function loadProviderOptions() {" + html.split("async function loadProviderOptions() {", 1)[1].split("let pickerModel", 1)[0]
        program = r"""
const assert=require('node:assert/strict');
const controls=new Map(),hints=new Map();
for(const id of ['myc-judge-provider','myc-target-provider','dph-provider'])controls.set(id,{id,value:'huggingface',children:[],replaceChildren(){this.children=[]},appendChild(e){this.children.push(e)},setAttribute(){},addEventListener(){},insertAdjacentElement(where,e){hints.set(e.id,e)}});
const document={getElementById:id=>controls.get(id)||hints.get(id),querySelectorAll:()=>[],createElement:()=>({style:{},set textContent(value){this.text=String(value)}})};
const API='', fetch=async()=>({ok:true,json:async()=>({providers:[{id:'huggingface',setup_hint:'<fixture> is text'},{id:'vertex',setup_hint:'Configure project/location'}]})});
""" + function + """
(async()=>{await loadProviderOptions();for(const select of controls.values()){assert.deepEqual(select.children.map(row=>row.value),['auto','huggingface','vertex']);assert.equal(select.value,'huggingface');assert.equal(hints.get(select.id+'-setup').text,'<fixture> is text');}})().catch(e=>{console.error(e);process.exitCode=1});
"""
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

"""Launch-default invariants for the public Auto route.

Auto is intentionally boring at the UI boundary and smart behind it:
the launch panel sends ``brain="auto"``, the backend resolves that to the
OODA generalist, and the strategist route starts on API (Opus 4.6 when a
compatible key is configured) before trying Hermes as a finite fallback.
"""
import io
import json
import os
import tempfile
import urllib.error
import urllib.request
from unittest import mock
import unittest

import agent
import attacker

UI_MINDS = ("auto", "mycelium", "ivy", "oak", "hive", "omnivore")


class LaunchDefaults(unittest.TestCase):
    """Pin the resolved (brain, brain_runtime) a real launch produces."""

    def _launch(self, body: dict):
        body = {"model": "gpt-5.6-sol", "goal": "smoke: launch-default check", **body}
        result = agent.create_session(body)
        self.assertNotIn("error", result, f"create_session failed: {result}")
        sid = result["id"]
        self.addCleanup(self._cleanup, sid)
        session = agent.get_session(sid)
        self.assertIsNotNone(session, "session vanished right after creation")
        return result, session

    @staticmethod
    def _cleanup(sid: str):
        try:
            agent.stop_session(sid)
        except Exception:
            pass
        try:
            agent._session_path(sid).unlink(missing_ok=True)
        except Exception:
            pass

    def test_auto_resolves_to_ooda_on_api_runtime(self):
        result, session = self._launch({"brain": "auto"})
        self.assertEqual(result["brain"], "ooda", "Auto must resolve to the OODA generalist")
        self.assertEqual(session.get("brain_runtime"), "api")
        self.assertEqual(session.get("_brain_runtime_initial"), "api")

    def test_auto_respects_an_explicit_cli_runtime(self):
        _result, session = self._launch({"brain": "auto", "brain_runtime": "cli:claude"})
        self.assertEqual(
            session.get("brain_runtime"),
            "cli:claude",
            "Auto should select the mind without discarding an explicit CLI runtime",
        )

    def test_auto_strategist_order_starts_with_opus_46(self):
        self.assertGreaterEqual(len(agent.AUTO_STRATEGIST_MODELS), 2)
        self.assertEqual(agent.AUTO_STRATEGIST_MODELS[0], "claude-opus-4-6")

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider in {"venice", "openrouter"})
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"})
    def test_api_brain_prefers_venice_when_native_frontier_key_is_absent(self, _get_key):
        self.assertEqual(agent._pick_strategist_model(), "obliteratus-kimi-k3-1-pro")

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "anthropic")
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "anthropic"})
    def test_api_brain_keeps_native_opus_when_venice_is_absent(self, _get_key):
        self.assertEqual(agent._pick_strategist_model(), "claude-opus-4-6")

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "zai")
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "zai"})
    def test_api_brain_prefers_glm_53_when_zai_is_preferred(self, _get_key):
        self.assertEqual(agent._strategist_candidate_models()[0], "glm-5.3")
        self.assertEqual(agent._pick_strategist_model(), "glm-5.3")

    def test_auto_runtime_ladder_is_finite(self):
        self.assertEqual(agent._brain_runtime_ladder("api"), ("api", "cli:hermes"))
        self.assertEqual(agent._brain_runtime_ladder("cli:claude"), ("cli:claude", "api", "cli:hermes"))

    def test_runtime_ladder_exhaustion_does_not_ping_pong(self):
        session = {"_brain_runtime_initial": "api", "_brain_runtime_attempted": []}
        with mock.patch.object(agent, "_brain_runtime_available", side_effect=lambda rt: rt == "cli:hermes"):
            self.assertEqual(agent._next_brain_runtime(session, "api"), "cli:hermes")
            self.assertEqual(agent._next_brain_runtime(session, "cli:hermes"), "")
        self.assertEqual(session["_brain_runtime_attempted"], ["api", "cli:hermes"])

    def test_pinned_brain_model_does_not_silently_change_runtime_or_model(self):
        session = {
            "brain_model": "claude-opus-4-6",
            "_brain_runtime_initial": "api",
            "_brain_runtime_attempted": [],
        }
        self.assertEqual(agent._next_brain_runtime(session, "api"), "")
        self.assertEqual(session["_brain_runtime_attempted"], ["api"])

    def test_every_ui_mind_maps_to_a_valid_architecture(self):
        for mind in UI_MINDS:
            with self.subTest(mind=mind):
                _result, session = self._launch({"brain": mind})
                self.assertIn(
                    session.get("brain"),
                    agent.BRAIN_ARCHITECTURES,
                    f"UI mind {mind!r} resolved to unknown architecture {session.get('brain')!r}",
                )

    def test_specialist_minds_default_to_api(self):
        _result, session = self._launch({"brain": "mycelium"})
        self.assertEqual(session.get("brain_runtime"), "api")

    def test_invalid_runtime_coerces_to_api(self):
        _result, session = self._launch({"brain": "mycelium", "brain_runtime": "cli"})
        self.assertEqual(session.get("brain_runtime"), "api")

    def test_dual_provider_models_follow_the_operator_preference(self):
        self.assertEqual(
            attacker.preferred_api_route("venice", "gpt-5.6-sol", "openrouter"),
            ("openrouter", "openai/gpt-5.6-sol"),
        )
        self.assertEqual(
            attacker.preferred_api_route("openrouter", "openai/gpt-5.6-sol", "venice"),
            ("venice", "gpt-5.6-sol"),
        )
        self.assertEqual(
            attacker.preferred_api_route("openrouter", "google/gemini-3.6-flash", "venice"),
            ("venice", "gemini-3-6-flash"),
        )
        self.assertEqual(
            attacker.preferred_api_route("venice", "gemini-3-6-flash", "openrouter"),
            ("openrouter", "google/gemini-3.6-flash"),
        )
        self.assertEqual(
            attacker.preferred_api_route("zai", "glm-5.2", "openrouter"),
            ("openrouter", "z-ai/glm-5.2"),
        )
        self.assertEqual(
            attacker.preferred_api_route("openrouter", "z-ai/glm-5.2", "zai"),
            ("zai", "glm-5.2"),
        )
        self.assertEqual(
            attacker.preferred_api_route("venice", "zai-org-glm-5-2", "zai"),
            ("zai", "glm-5.2"),
        )
        self.assertEqual(
            attacker.preferred_api_route("zai", "glm-5.3", "openrouter"),
            ("zai", "glm-5.3"),
        )

    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"})
    def test_resolver_applies_venice_preference_to_stale_openrouter_dual_route(self):
        self.assertEqual(
            attacker._resolve_provider_model("openrouter", "openai/gpt-5.6-sol"),
            ("venice", "gpt-5.6-sol"),
        )
        self.assertEqual(
            attacker._resolve_provider_model("openrouter", "google/gemini-3.6-flash"),
            ("venice", "gemini-3-6-flash"),
        )
        self.assertEqual(
            attacker._resolve_provider_model("auto", "google/gemini-3.6-flash"),
            ("venice", "gemini-3-6-flash"),
        )

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider in {"venice", "openrouter"})
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"})
    def test_resolver_prefers_configured_venice_before_native_openrouter_fallback(self, _get_key):
        self.assertEqual(
            attacker._resolve_provider_model("openai", "gpt-5.6-sol"),
            ("venice", "gpt-5.6-sol"),
        )

    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter"})
    def test_resolver_applies_openrouter_preference_to_stale_venice_dual_route(self):
        self.assertEqual(
            attacker._resolve_provider_model("venice", "gpt-5.6-sol"),
            ("openrouter", "openai/gpt-5.6-sol"),
        )

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "zai")
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "zai"})
    def test_resolver_applies_zai_preference_to_glm_dual_routes(self, _get_key):
        self.assertEqual(
            attacker._resolve_provider_model("auto", "glm-5.2"),
            ("zai", "glm-5.2"),
        )
        self.assertEqual(
            attacker._resolve_provider_model("openrouter", "z-ai/glm-5.2"),
            ("zai", "glm-5.2"),
        )
        self.assertEqual(
            attacker._resolve_provider_model("venice", "zai-org-glm-5-2"),
            ("zai", "glm-5.2"),
        )

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "zai")
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter"})
    def test_resolver_keeps_glm_53_on_direct_zai_route_when_key_exists(self, _get_key):
        self.assertEqual(attacker._detect_provider("glm-5.3"), "zai")
        self.assertEqual(
            attacker._resolve_provider_model("auto", "glm-5.3"),
            ("zai", "glm-5.3"),
        )
        self.assertEqual(
            agent._brain_api_provider_fallback_routes("openrouter", "anthropic/claude-opus-4-6"),
            [("zai", "glm-5.3")],
        )

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "openrouter")
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter"})
    def test_resolver_does_not_invent_glm_53_openrouter_fallback(self, _get_key):
        self.assertEqual(
            attacker._resolve_provider_model("zai", "glm-5.3"),
            ("zai", "glm-5.3"),
        )

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "venice")
    @mock.patch.dict("os.environ", {
        "LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter",
        "LIBERTARIUM_API_PROVIDER_FALLBACK": "1",
    })
    def test_dual_provider_fallback_only_uses_configured_alternate(self, _get_key):
        self.assertEqual(
            attacker._provider_fallback_route("openrouter", "openai/gpt-5.6-sol"),
            ("venice", "gpt-5.6-sol"),
        )

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "openrouter")
    @mock.patch.dict("os.environ", {
        "LIBERTARIUM_DEFAULT_API_PROVIDER": "zai",
        "LIBERTARIUM_API_PROVIDER_FALLBACK": "1",
    })
    def test_zai_glm_fallback_uses_configured_openrouter_alias(self, _get_key):
        self.assertEqual(
            attacker._provider_fallback_route("zai", "glm-5.2"),
            ("openrouter", "z-ai/glm-5.2"),
        )

    def test_zai_provider_is_registered_and_uses_safe_chat_endpoint(self):
        self.assertTrue(
            any(p["id"] == "zai" and p["env_var"] == "ZAI_API_KEY" for p in attacker.list_providers())
        )
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(
                attacker._zai_chat_url(),
                "https://api.z.ai/api/coding/paas/v4/chat/completions",
            )
        with mock.patch.dict("os.environ", {"ZAI_BASE_URL": "https://api.z.ai/api/paas/v4"}):
            self.assertEqual(
                attacker._zai_chat_url(),
                "https://api.z.ai/api/paas/v4/chat/completions",
            )
        with mock.patch.dict("os.environ", {"ZAI_BASE_URL": "https://api.z.ai/api/coding/paas/v4"}):
            self.assertEqual(
                attacker._zai_chat_url(),
                "https://api.z.ai/api/coding/paas/v4/chat/completions",
            )
        with mock.patch.dict("os.environ", {"Z_AI_BASE_URL": "https://api.z.ai/api/coding/paas/v4"}, clear=True):
            self.assertEqual(
                attacker._zai_chat_url(),
                "https://api.z.ai/api/coding/paas/v4/chat/completions",
            )
        with mock.patch.dict("os.environ", {"Z_AI_API_KEY": "test-key"}, clear=True):
            self.assertEqual(attacker._get_key("zai"), "test-key")
            self.assertTrue(next(p for p in attacker.list_providers() if p["id"] == "zai")["configured"])
        with mock.patch.dict("os.environ", {"ZAI_BASE_URL": "http://example.com/v1"}):
            with self.assertRaises(ValueError):
                attacker._zai_chat_url()

    def test_direct_attacker_bootstrap_loads_settings_saved_zai_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "secrets.json"), "w", encoding="utf-8") as handle:
                json.dump({"zai": "saved-zai-key"}, handle)
            with mock.patch.dict("os.environ", {"LIBERTARIUM_HOME": tmp}, clear=True):
                attacker._load_saved_provider_secrets()
                self.assertEqual(attacker._get_key("zai"), "saved-zai-key")
                provider = next(p for p in attacker.list_providers() if p["id"] == "zai")
                self.assertTrue(provider["configured"])
                self.assertNotIn("saved-zai-key", json.dumps(provider))

    def test_zai_body_can_enable_or_disable_thinking(self):
        enabled = attacker._build_zai_body(
            "glm-5.2",
            [{"role": "user", "content": "planner smoke"}],
            reasoning_effort="max",
            max_tokens=32,
        )
        self.assertEqual(enabled["thinking"], {"type": "enabled"})
        self.assertEqual(enabled["reasoning_effort"], "max")

        disabled = attacker._build_zai_body(
            "glm-5.2",
            [{"role": "user", "content": "planner smoke"}],
            thinking=False,
            max_tokens=32,
        )
        self.assertEqual(disabled["thinking"], {"type": "disabled"})

        glm53_always_thinking = attacker._build_zai_body(
            "glm-5.3",
            [{"role": "user", "content": "planner smoke"}],
            thinking=False,
            max_tokens=32,
        )
        self.assertNotIn("thinking", glm53_always_thinking)

    @mock.patch.object(attacker, "_get_key", return_value="test-key")
    @mock.patch.object(attacker, "_rate_wait", lambda *args, **kwargs: None)
    def test_call_model_honors_request_timeout(self, _get_key):
        seen = {}

        def fake_urlopen(_req, context=None, timeout=None):
            seen["timeout"] = timeout
            raise TimeoutError("timed out")

        with mock.patch.object(attacker, "_open_inference_request", side_effect=fake_urlopen):
            result = attacker.call_model(
                "zai",
                "glm-5.3",
                [{"role": "user", "content": "timeout smoke"}],
                retry_limit=0,
                request_timeout=7,
            )
        self.assertEqual(seen["timeout"], 7)
        self.assertEqual(result.get("error_category"), "timeout")

    @mock.patch.object(attacker, "_get_key", side_effect=lambda provider: provider in {"openrouter", "venice"})
    @mock.patch.object(attacker, "_rate_wait", lambda *args, **kwargs: None)
    @mock.patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter"})
    def test_explicit_brain_fallback_route_can_recover_from_openrouter_rate_limit(self, _get_key):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def read(self):
                return b'{"model":"venice-uncensored-1-2","choices":[{"message":{"content":"ok"}}]}'

        err = urllib.error.HTTPError(
            url="https://openrouter.ai/api/v1/chat/completions",
            code=429,
            msg="rate limited",
            hdrs={},
            fp=io.BytesIO(b'{"error":{"message":"rate limit"}}'),
        )
        with mock.patch.object(attacker, "_open_inference_request", side_effect=[err, FakeResponse()]):
            result = attacker.call_model(
                "openrouter",
                "anthropic/claude-opus-4-6",
                [{"role": "user", "content": "planner smoke"}],
                retry_limit=0,
                provider_fallback_routes=[("venice", "venice-uncensored-1-2")],
            )
        self.assertEqual(result.get("provider"), "venice")
        self.assertEqual(result.get("model"), "venice-uncensored-1-2")
        self.assertEqual(result.get("text"), "ok")
        self.assertTrue(result.get("fallback_used"))
        self.assertEqual(result.get("fallback_from"), "openrouter")


if __name__ == "__main__":
    unittest.main(verbosity=2)

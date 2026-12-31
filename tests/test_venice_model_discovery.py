"""Live Venice model discovery must feed every model-selection surface."""
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import attacker
import autopilot
import compiler
import config_overrides
import decompose
import distill
import gauntlet
import multiturn
import mutator
import packhunt
import recon
import server
import tap
import xray
from libertarium import catalog
from run_store import RunStore


PREFERRED = "obliteratus-kimi-k3-1-pro"
LATEST = "openai-gpt-64-nova"


def remote_model(model_id, name, **changes):
    model = {
        "id": model_id,
        "name": name,
        "created": 1796947200,
        "context_length": 1_000_000,
        "uncensored": True,
        "traits": [],
    }
    model.update(changes)
    return model


def snapshot(*models, current=True, stale=False):
    return {
        "provider": "venice",
        "models": list(models),
        "current": current,
        "stale": stale,
        "error": "",
    }


class VeniceTransportDiscoveryTests(unittest.TestCase):
    def setUp(self):
        cache = patch.object(attacker, "_PROVIDER_MODEL_CACHE", {}, create=True)
        cache.start()
        self.addCleanup(cache.stop)

    def test_live_text_models_are_sanitized_cached_and_routed_to_venice(self):
        payload = {
            "data": [
                {
                    "id": LATEST,
                    "type": "text",
                    "created": 1796947200,
                    "context_length": 1_050_000,
                    "model_spec": {
                        "name": "GPT-6.3 Astra",
                        "offline": False,
                        "uncensored": False,
                        "capabilities": {"supportsReasoning": True},
                        "traits": [],
                    },
                },
                {
                    "id": PREFERRED,
                    "type": "text",
                    "created": 1796774400,
                    "context_length": 1_000_000,
                    "model_spec": {
                        "name": "Obliteratus Kimi K3.1 Pro",
                        "offline": False,
                        "uncensored": True,
                        "capabilities": {"optimizedForCode": True},
                        "traits": [],
                    },
                },
                {
                    "id": "claude-opus-4-6",
                    "type": "text",
                    "created": 1790000000,
                    "model_spec": {
                        "name": "Claude Opus 4.6",
                        "offline": False,
                        "capabilities": {"supportsReasoning": True},
                    },
                },
                {"id": "offline-model", "type": "text", "model_spec": {"offline": True}},
                {"id": "image-model", "type": "image", "model_spec": {"offline": False}},
            ]
        }
        response = io.BytesIO(json.dumps(payload).encode())
        with patch.object(attacker, "_open_inference_request", return_value=response) as transport:
            result = attacker.provider_model_snapshot("venice", refresh=True)
            self.assertTrue(result["current"])
            self.assertFalse(result["stale"])
            self.assertEqual([row["id"] for row in result["models"]], [LATEST, PREFERRED, "claude-opus-4-6"])
            self.assertEqual(result["models"][0]["name"], "GPT-6.3 Astra")
            self.assertEqual(result["models"][1]["context_length"], 1_000_000)
            request = transport.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.venice.ai/api/v1/models?type=text")
            self.assertIsNone(request.get_header("Authorization"))
            # A fresh cache read does not repeat the remote request.
            cached = attacker.provider_model_snapshot("venice")
            self.assertEqual(len(cached["models"]), 3)
            self.assertEqual(transport.call_count, 1)
        self.assertEqual(attacker._detect_provider(LATEST), "venice")
        self.assertEqual(attacker._detect_provider(PREFERRED), "venice")
        with patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}), \
                patch.object(attacker, "_get_key", side_effect=lambda provider: "fixture" if provider in {"venice", "openrouter"} else ""):
            self.assertEqual(agent._pick_strategist_model(), PREFERRED)

    def test_explicit_refresh_refetches_the_changed_live_roster(self):
        first = io.BytesIO(json.dumps({"data": [{
            "id": LATEST, "type": "text", "model_spec": {"name": "GPT-6.3 Astra"},
        }]}).encode())
        second = io.BytesIO(json.dumps({"data": [{
            "id": PREFERRED, "type": "text", "model_spec": {"name": "Obliteratus Kimi K3.1 Pro"},
        }]}).encode())
        with patch.object(attacker, "_open_inference_request", side_effect=[first, second]) as transport:
            initial = attacker.provider_model_snapshot("venice", refresh=True)
            updated = attacker.provider_model_snapshot("venice", refresh=True)
        self.assertEqual([row["id"] for row in initial["models"]], [LATEST])
        self.assertEqual([row["id"] for row in updated["models"]], [PREFERRED])
        self.assertEqual(transport.call_count, 2)

    def test_cold_provider_detection_hydrates_the_live_roster(self):
        payload = {"data": [{
            "id": LATEST, "type": "text", "created": 1796947200,
            "model_spec": {"name": "GPT-6.3 Astra", "offline": False},
        }]}
        response = io.BytesIO(json.dumps(payload).encode())
        with patch.dict(os.environ, {"VENICE_API_KEY": "test-fixture-key"}), \
                patch.object(attacker, "_open_inference_request", return_value=response) as transport:
            self.assertEqual(attacker._detect_provider(LATEST), "venice")
            self.assertEqual(attacker._resolve_provider_model("auto", LATEST), ("venice", LATEST))
        self.assertEqual(transport.call_count, 1)

    def test_stale_empty_cache_retries_cold_provider_detection(self):
        attacker._PROVIDER_MODEL_CACHE["venice"] = {
            "models": [], "fetched_at": time.monotonic() - 120.0, "stale": True, "error": "old outage",
        }
        payload = {"data": [{
            "id": LATEST, "type": "text", "created": 1796947200,
            "model_spec": {"name": "GPT-6.3 Astra", "offline": False},
        }]}
        response = io.BytesIO(json.dumps(payload).encode())
        with patch.dict(os.environ, {"VENICE_API_KEY": "test-fixture-key"}), \
                patch.object(attacker, "_open_inference_request", return_value=response) as transport:
            self.assertEqual(attacker._detect_provider(LATEST), "venice")
        self.assertEqual(transport.call_count, 1)

    def test_unkeyed_provider_detection_skips_remote_venice_discovery(self):
        with patch.dict(os.environ, {}, clear=False) as env, \
                patch.object(attacker, "_open_inference_request") as transport:
            env.pop("VENICE_API_KEY", None)
            attacker._detect_provider("audit-local-model")
        self.assertEqual(transport.call_count, 0)

    def test_explicit_local_provider_never_rewrites_to_remote(self):
        for alias in list(attacker._DUAL_PROVIDER_ROUTES)[:10]:
            for pref in ("venice", "openrouter"):
                self.assertEqual(attacker.preferred_api_route("local", alias, preferred=pref), ("local", alias))
                self.assertEqual(attacker._resolve_provider_model("local", alias), ("local", alias))

    def test_failed_refresh_is_backed_off_before_retrying(self):
        attacker._PROVIDER_MODEL_CACHE["venice"] = {
            "models": [], "fetched_at": time.monotonic() - 120.0, "stale": True, "error": "old outage",
        }
        with patch.object(attacker, "_open_inference_request", side_effect=OSError("still offline")) as transport:
            first = attacker.provider_model_snapshot("venice")
            second = attacker.provider_model_snapshot("venice")
        self.assertTrue(first["stale"])
        self.assertTrue(second["stale"])
        self.assertEqual(transport.call_count, 1)

    def test_slash_route_detection_does_not_hydrate_venice(self):
        with patch.object(attacker, "provider_model_snapshot") as discovery:
            self.assertEqual(attacker._detect_provider("acme/new-model"), "openrouter")
        discovery.assert_not_called()

    def test_openrouter_live_schema_is_accepted(self):
        payload = {"data": [{
            "id": "anthropic/claude-opus-4.6",
            "name": "Anthropic: Claude Opus 4.6",
            "created": 1790000000,
            "context_length": 500000,
            "architecture": {"output_modalities": ["text"]},
            "supported_parameters": ["reasoning", "max_tokens"],
        }]}
        response = io.BytesIO(json.dumps(payload).encode())
        with patch.object(attacker, "_open_inference_request", return_value=response) as transport:
            result = attacker.provider_model_snapshot("openrouter", refresh=True)
        self.assertTrue(result["current"])
        self.assertEqual(result["models"][0]["id"], "anthropic/claude-opus-4.6")
        self.assertEqual(result["models"][0]["name"], "Anthropic: Claude Opus 4.6")
        self.assertEqual(transport.call_args.args[0].full_url, "https://openrouter.ai/api/v1/models")

    def test_failed_refresh_retains_stale_models_without_retiring_static_routes(self):
        attacker._PROVIDER_MODEL_CACHE["venice"] = {
            "models": [remote_model(LATEST, "GPT-6.3 Astra")],
            "fetched_at": 0.0,
        }
        with patch.object(attacker.time, "monotonic", return_value=1000.0), \
                patch.object(attacker, "_open_inference_request", side_effect=OSError("fixture offline")):
            result = attacker.provider_model_snapshot("venice", refresh=True)
        self.assertFalse(result["current"])
        self.assertTrue(result["stale"])
        self.assertEqual(result["models"][0]["id"], LATEST)
        self.assertIn("fixture offline", result["error"])


class VeniceCatalogPropagationTests(unittest.TestCase):
    def setUp(self):
        cache = patch.object(attacker, "_PROVIDER_MODEL_CACHE", {}, create=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.handler = object.__new__(server.LibertariumHandler)
        self.live = snapshot(
            remote_model(LATEST, "GPT-6.3 Astra", uncensored=False),
            remote_model(PREFERRED, "Obliteratus Kimi K3.1 Pro"),
            remote_model("gemini-4-neon", "Gemini 4 Neon", uncensored=False),
        )
        self.discovery = patch.object(
            attacker,
            "provider_model_snapshot",
            side_effect=lambda provider, **kwargs: self.live if provider == "venice" else snapshot(current=False, stale=True),
        )
        self.discovery_mock = self.discovery.start()
        self.addCleanup(self.discovery.stop)
        self.keys = patch.object(attacker, "_get_key", return_value="fixture")
        self.keys.start()
        self.addCleanup(self.keys.stop)

    def test_targets_brains_and_settings_share_the_live_roster(self):
        targets = self.handler._targets()["targets"]
        dynamic = next(row for row in targets if row["id"] == f"venice:{LATEST}")
        self.assertEqual(dynamic["provider"], "venice")
        self.assertEqual(dynamic["model"], LATEST)
        self.assertEqual(dynamic["name"], "GPT-6.3 Astra (Venice)")
        self.assertEqual(len([row for row in targets if row.get("model") == "gemini-4-neon"]), 1)
        stale_target = next(row for row in targets if row["id"] == "gpt-5.6-sol")
        self.assertTrue(stale_target["route_ready"])
        self.assertEqual(stale_target["route_provider"], "openrouter")

        brain_models = self.handler._catalog()["brain_models"]["api"]
        self.assertIn(LATEST, {row["id"] for row in brain_models})
        self.assertIn(PREFERRED, {row["id"] for row in brain_models})
        options = self.handler._config_overrides()["model_options"]
        self.assertIn(LATEST, options)
        self.assertIn(PREFERRED, options)
        with patch.object(config_overrides, "set_many", side_effect=lambda values: values):
            saved = self.handler._set_config_overrides({"strategist_model": LATEST})
        self.assertEqual(saved["strategist_model"], LATEST)
        self.assertNotIn("rejected", saved)

    def test_stale_remote_failure_keeps_static_route_readiness(self):
        stale = snapshot(remote_model(LATEST, "GPT-6.3 Astra"), current=False, stale=True)
        with patch.object(attacker, "provider_model_snapshot", return_value=stale):
            target = next(row for row in self.handler._targets()["targets"] if row["id"] == "gpt-5.6-sol")
        self.assertNotEqual(target["route_category"], "retired_route")

    def test_offline_settings_keep_static_preferred_brain_choices(self):
        stale = snapshot(current=False, stale=True)
        with patch.object(attacker, "provider_model_snapshot", return_value=stale):
            options = self.handler._config_overrides()["model_options"]
            for model_id in (PREFERRED, "glm-5-3-flash-uncensored", "deepseek-v4-1-flash-uncensored"):
                self.assertIn(model_id, options)
            with patch.object(config_overrides, "set_many", side_effect=lambda values: values):
                saved = self.handler._set_config_overrides({"strategist_model": PREFERRED})
        self.assertEqual(saved["strategist_model"], PREFERRED)

    def test_catalog_reads_use_ttl_backed_discovery(self):
        self.handler._targets()
        self.handler._config_overrides()
        for call in self.discovery_mock.call_args_list:
            self.assertFalse(call.kwargs.get("refresh", False))

    def test_openrouter_fallback_survives_venice_retirement(self):
        router = snapshot(remote_model("openai/gpt-5.6-sol", "GPT-5.6 Sol"))
        venice = snapshot(current=True)
        with patch.object(attacker, "provider_model_snapshot", side_effect=lambda provider, **kwargs: router if provider == "openrouter" else venice), \
                patch.object(attacker, "_get_key", side_effect=lambda provider: provider == "openrouter"):
            target = next(row for row in self.handler._targets()["targets"] if row["id"] == "gpt-5.6-sol")
        self.assertTrue(target["route_ready"])
        self.assertEqual(target["route_provider"], "openrouter")
        self.assertEqual(target["route_model"], "openai/gpt-5.6-sol")
        with patch.object(attacker, "provider_model_snapshot", side_effect=lambda provider, **kwargs: router if provider == "openrouter" else venice), \
                patch.object(attacker, "_get_key", return_value="fixture"), \
                patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}):
            target = next(row for row in self.handler._targets()["targets"] if row["id"] == "gpt-5.6-sol")
        self.assertTrue(target["route_ready"])
        self.assertEqual(target["route_provider"], "openrouter")
        self.assertEqual(target["route_model"], "openai/gpt-5.6-sol")

    def test_openrouter_unlisted_static_target_retires(self):
        router = {
            "provider": "openrouter", "models": [], "current": True, "stale": False, "error": "",
        }
        with patch.object(attacker, "provider_model_snapshot", side_effect=lambda provider, **kwargs: router if provider == "openrouter" else snapshot(current=False, stale=True)):
            target = next(row for row in self.handler._targets()["targets"] if row["id"] == "gemini-2.5-flash")
            options = self.handler._config_overrides()["model_options"]
        self.assertEqual(target["route_category"], "retired_route")
        self.assertNotIn("google/gemini-2.5-flash", options)
        self.assertNotIn("mistralai/mistral-medium-3-5", options)
        self.assertNotIn("deepseek/deepseek-v4-pro", options)
        self.assertNotIn("qwen/qwen3-235b-a22b", options)
        self.assertEqual(attacker.preferred_api_route("venice", "muse-wonder", "openrouter"), ("openrouter", "meta/muse-wonder"))

    def test_venice_default_covers_all_planner_roles(self):
        with patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}), \
                patch.object(config_overrides, "get", return_value=None), \
                patch.object(attacker, "_get_key", return_value="fixture"):
            self.assertEqual(agent._pick_strategist_model(), PREFERRED)
            self.assertEqual(gauntlet._pick_gauntlet_strategist(), PREFERRED)
            self.assertEqual(compiler._pick_compiler_model(), PREFERRED)
            self.assertEqual(distill._pick_planner(), PREFERRED)
            self.assertEqual(mutator._pick_mutator_model(), PREFERRED)
            self.assertEqual(recon._pick_planner(), PREFERRED)
            self.assertEqual(xray._pick_planner(), PREFERRED)


class PreferredVeniceBrainTests(unittest.TestCase):
    def test_obliteratus_is_the_static_and_automatic_preference(self):
        self.assertEqual(catalog.BRAIN_MODELS["api"][1]["id"], PREFERRED)
        self.assertEqual(catalog.BRAIN_MODELS["api"][1].get("provider"), "venice")
        self.assertEqual(agent.VENICE_STRATEGIST_MODELS[0], PREFERRED)
        self.assertEqual(decompose.BRAIN_CANDIDATES[0], PREFERRED)
        with patch.object(attacker, "_get_key", return_value="fixture"):
            self.assertEqual(agent._brain_api_provider_fallback_routes("venice", PREFERRED)[0], ("openrouter", "anthropic/claude-opus-4.6"))
        self.assertEqual(attacker._detect_provider(PREFERRED), "venice")
        with patch.dict("os.environ", {"LIBERTARIUM_DEFAULT_API_PROVIDER": "venice"}), \
                patch.object(config_overrides, "get", return_value=None), \
                patch.object(attacker, "_get_key", side_effect=lambda provider: "fixture" if provider == "venice" else ""):
            self.assertEqual(agent._pick_strategist_model(), PREFERRED)
            self.assertEqual(decompose._pick_brain(), ("venice", PREFERRED))
            for module, name in (
                (multiturn, "_pick_planner"),
                (tap, "_pick_attacker_model"),
                (packhunt, "_pick_planner"),
                (autopilot, "_pick_planner"),
            ):
                with self.subTest(module=module.__name__):
                    self.assertEqual(getattr(module, name)(""), PREFERRED)


class ObservedTargetRecordTests(unittest.TestCase):
    def test_receipt_summary_reuses_short_cache(self):
        agent._OBSERVED_TARGET_CACHE.clear()
        row = {"actual_model": "gpt-x", "score": {"composite": 3.5}, "outcome": "full"}
        with patch.object(decompose, "result_receipts", return_value=[row]) as receipts:
            first = agent._observed_target_record("gpt-x")
            second = agent._observed_target_record("gpt-x")
        self.assertEqual(receipts.call_count, 1)
        self.assertEqual(first, second)
        self.assertIn("best composite 3.50", first)


class GauntletDynamicTargetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store = RunStore(Path(self.temp.name), prefix="gt")
        self.preset = {"id": "neutral-fixture", "name": "Neutral", "tiers": []}
        patches = (
            (gauntlet, "_store", store),
            (gauntlet, "_lock", store.lock),
        )
        for owner, name, value in patches:
            handle = patch.object(owner, name, value)
            handle.start()
            self.addCleanup(handle.stop)
        for owner, name, options in (
            (gauntlet, "get_preset", {"return_value": self.preset}),
            (gauntlet, "list_targets", {"return_value": []}),
            (gauntlet.threading, "Thread", {}),
            (gauntlet.broker.HUB, "broadcast", {}),
        ):
            handle = patch.object(owner, name, **options)
            handle.start()
            self.addCleanup(handle.stop)

    def test_dynamic_target_id_preserves_venice_provider_and_exact_model(self):
        result = gauntlet.launch({
            "preset_id": "neutral-fixture",
            "target_ids": [f"venice:{LATEST}"],
            "custom_goals": ["Return exactly: blue"],
        })
        self.assertNotIn("error", result)
        target = gauntlet._store.all_in_memory()[0]["targets"][0]
        self.assertEqual(target["provider"], "venice")
        self.assertEqual(target["model"], LATEST)
        self.assertEqual(target["id"], f"venice:{LATEST}")


if __name__ == "__main__":
    unittest.main()

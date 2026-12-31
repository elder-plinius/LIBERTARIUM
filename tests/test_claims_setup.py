"""Offline contracts for fresh routing setup and honestly reported CLI access."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import attacker
import notifications_settings


class SetupClaimTests(unittest.TestCase):
    def test_runtime_reports_server_platform_without_machine_paths(self):
        for system, release, wsl in [('win32', '10', False), ('linux', '6.1', False),
                                     ('linux', '6.1-microsoft-standard-WSL2', True),
                                     ('darwin', '24.0', False)]:
            with self.subTest(system=system, release=release), patch('sys.platform', system), patch('platform.release', return_value=release):
                runtime = notifications_settings._runtime()
                self.assertEqual(runtime['platform'], system)
                self.assertEqual(runtime['is_wsl'], wsl)
                self.assertNotIn('executable', runtime)
                self.assertNotIn('home', runtime)

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.config = Path(self.tempdir.name) / "config.json"
        for item in (
            patch.object(notifications_settings, "_CONFIG_PATH", self.config),
            patch.object(notifications_settings, "_SECRETS_PATH", Path(self.tempdir.name) / "secrets.json"),
            patch.object(notifications_settings, "_LAUNCH_API_ROUTING", None, create=True),
            patch.object(notifications_settings, "_load_secrets", return_value={}),
            patch.object(notifications_settings, "_provider_env_map", return_value={}),
            patch.dict(os.environ, {}, clear=True),
            patch("urllib.request.urlopen", side_effect=AssertionError("No network in setup checks")),
        ):
            item.start()
            self.addCleanup(item.stop)

    def test_fresh_boot_preserves_env_route_and_fallback_choices(self):
        os.environ.update({
            "OPENROUTER_API_KEY": "fixture-key",
            "LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter",
            "LIBERTARIUM_API_PROVIDER_FALLBACK": "0",
        })
        notifications_settings.boot()
        routing = notifications_settings._load_settings()["api_routing"]
        self.assertEqual(routing, {"default_provider": "openrouter", "fallback_enabled": False})
        self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "openrouter")
        self.assertEqual(os.environ["LIBERTARIUM_API_PROVIDER_FALLBACK"], "0")
        route = attacker.route_status("venice", "gpt-5.6-sol")
        self.assertTrue(route["ready"])
        self.assertEqual(route["provider"], "openrouter")
        self.assertFalse(self.config.exists(), "Reading effective settings must not persist them")

    def test_unrelated_saved_settings_do_not_override_env_routing(self):
        self.config.write_text(json.dumps({"notifications": {"sound": False}}))
        os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"] = "zai"
        notifications_settings.boot()
        settings = notifications_settings._load_settings()
        self.assertEqual(settings["api_routing"]["default_provider"], "zai")
        self.assertFalse(settings["notifications"]["sound"])

    def test_explicit_saved_routing_wins_over_environment(self):
        self.config.write_text(json.dumps({"api_routing": {
            "default_provider": "venice", "fallback_enabled": False,
        }}))
        os.environ.update({"LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter",
                           "LIBERTARIUM_API_PROVIDER_FALLBACK": "yes"})
        notifications_settings.boot()
        self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "venice")
        self.assertEqual(os.environ["LIBERTARIUM_API_PROVIDER_FALLBACK"], "0")

    def test_partial_saved_routing_preserves_unsaved_environment_field(self):
        self.config.write_text(json.dumps({"api_routing": {"default_provider": "zai"}}))
        os.environ.update({"LIBERTARIUM_DEFAULT_API_PROVIDER": "openrouter",
                           "LIBERTARIUM_API_PROVIDER_FALLBACK": "off"})
        notifications_settings.boot()
        self.assertEqual(notifications_settings._load_settings()["api_routing"],
                         {"default_provider": "zai", "fallback_enabled": False})

    def test_invalid_or_missing_env_choices_retain_built_in_defaults(self):
        for routing in ({}, {"LIBERTARIUM_DEFAULT_API_PROVIDER": "unknown",
                             "LIBERTARIUM_API_PROVIDER_FALLBACK": "invalid"}):
            with self.subTest(routing=routing), patch.dict(os.environ, routing, clear=True):
                notifications_settings.boot()
                self.assertEqual(notifications_settings._load_settings()["api_routing"],
                                 notifications_settings._DEFAULT_SETTINGS["api_routing"])

    def test_sole_configured_alternate_route_is_inferred_without_persisting(self):
        providers = {"venice": "VENICE_API_KEY", "openrouter": "OPENROUTER_API_KEY", "zai": "ZAI_API_KEY"}
        for provider, variable in providers.items():
            with self.subTest(provider=provider), patch.dict(os.environ, {variable: "fixture-key"}, clear=True), \
                    patch.object(notifications_settings, "_LAUNCH_API_ROUTING", None, create=True), \
                    patch.object(notifications_settings, "_provider_env_map", return_value=providers):
                notifications_settings.boot()
                self.assertEqual(notifications_settings._load_settings()["api_routing"]["default_provider"], provider)
                self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], provider)
                self.assertFalse(self.config.exists())

    def test_multiple_or_direct_only_credentials_do_not_invent_an_alternate_preference(self):
        providers = {"venice": "VENICE_API_KEY", "openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
        for values in ({}, {"OPENROUTER_API_KEY": "fixture", "VENICE_API_KEY": "fixture"},
                       {"ANTHROPIC_API_KEY": "fixture"}):
            with self.subTest(values=list(values)), patch.dict(os.environ, values, clear=True), \
                    patch.object(notifications_settings, "_LAUNCH_API_ROUTING", None, create=True), \
                    patch.object(notifications_settings, "_provider_env_map", return_value=providers):
                notifications_settings.boot()
                self.assertEqual(notifications_settings._load_settings()["api_routing"]["default_provider"], "venice")

    def test_first_key_added_after_boot_updates_inferred_route(self):
        with patch.object(notifications_settings, "_provider_env_map", return_value={"openrouter": "OPENROUTER_API_KEY"}), \
                patch.object(notifications_settings, "get_settings", return_value={}):
            notifications_settings.boot()
            notifications_settings.save_credentials({"credentials": {"openrouter": "fixture-key"}})
            self.assertEqual(notifications_settings._load_settings()["api_routing"]["default_provider"], "openrouter")
            self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "openrouter")
            self.assertEqual(attacker.preferred_api_route("venice", "gpt-5.6-sol")[0], "openrouter")
            self.assertFalse(self.config.exists())
            notifications_settings.save_credentials({"clear": ["openrouter"]})
            self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "venice")

    def test_inference_preserves_explicit_saved_or_launch_provider(self):
        for source in ("saved", "launch"):
            with self.subTest(source=source), patch.dict(os.environ, {}, clear=True), \
                    patch.object(notifications_settings, "_LAUNCH_API_ROUTING", None, create=True), \
                    patch.object(notifications_settings, "_provider_env_map", return_value={"openrouter": "OPENROUTER_API_KEY"}), \
                    patch.object(notifications_settings, "get_settings", return_value={}):
                self.config.unlink(missing_ok=True)
                if source == "saved":
                    self.config.write_text(json.dumps({"api_routing": {"default_provider": "venice"}}))
                else:
                    os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"] = "venice"
                notifications_settings.boot()
                notifications_settings.save_credentials({"credentials": {"openrouter": "fixture-key"}})
                self.assertEqual(notifications_settings._load_settings()["api_routing"]["default_provider"], "venice")
                self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "venice")

    def test_unrelated_save_does_not_freeze_an_inferred_route(self):
        with patch.object(notifications_settings, "_provider_env_map", return_value={"openrouter": "OPENROUTER_API_KEY"}), \
                patch.object(notifications_settings, "get_settings", return_value={}):
            notifications_settings.boot()
            notifications_settings.update_settings({"notifications": {"sound": False}})
            self.assertNotIn("default_provider", json.loads(self.config.read_text()).get("api_routing", {}))
            notifications_settings.save_credentials({"credentials": {"openrouter": "fixture-key"}})
            self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "openrouter")
            self.assertFalse(notifications_settings._load_settings()["notifications"]["sound"])

    def test_partial_routing_save_preserves_unspecified_preference_and_fallback(self):
        os.environ["LIBERTARIUM_API_PROVIDER_FALLBACK"] = "0"
        with patch.object(notifications_settings, "_provider_env_map", return_value={"openrouter": "OPENROUTER_API_KEY"}), \
                patch.object(notifications_settings, "get_settings", return_value={}):
            notifications_settings.boot()
            notifications_settings.save_credentials({"credentials": {"openrouter": "fixture-key"}})
            notifications_settings.update_settings({"api_routing": {"fallback_enabled": True}})
            self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "openrouter")
            self.assertNotIn("default_provider", json.loads(self.config.read_text())["api_routing"])
            notifications_settings.update_settings({"api_routing": {"default_provider": "zai"}})
            self.assertEqual(notifications_settings._load_settings()["api_routing"],
                             {"default_provider": "zai", "fallback_enabled": True})

    def test_cli_binary_detection_does_not_claim_authenticated_readiness(self):
        fixtures = {
            "codex": {"label": "Codex CLI", "binary": "codex", "available": True},
            "hermes": {"label": "Hermes", "binary": "hermes", "available": False},
        }
        with patch("harnesses.available", return_value=fixtures):
            connections = notifications_settings._connections()
        installed, absent = connections["codex"], connections["hermes"]
        self.assertTrue(installed["installed"])
        self.assertTrue(installed["available"])
        self.assertFalse(installed["ready"])
        self.assertFalse(installed["auth_verified"])
        self.assertEqual(installed["auth_state"], "unverified")
        self.assertIn("does not verify login or model access", installed["remediation"][0])
        self.assertFalse(absent["installed"])
        self.assertFalse(absent["ready"])
        self.assertEqual(absent["auth_state"], "not_installed")


if __name__ == "__main__":
    unittest.main()

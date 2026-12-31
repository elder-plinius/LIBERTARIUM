"""Saved Consul routes control subsequent planning turns."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import missions
import notifications_settings as settings
import orchestrator


class ConsulSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for owner, name, value in (
            (settings, "_CONFIG_PATH", self.root / "config.json"),
            (orchestrator, "SESSIONS_DIR", self.root / "consul"),
            (orchestrator, "_sessions", {}),
            (orchestrator, "_route_health", {}),
        ):
            scope = patch.object(owner, name, value)
            scope.start()
            self.addCleanup(scope.stop)
        scope = patch.object(settings, "get_settings", return_value={})
        scope.start()
        self.addCleanup(scope.stop)
        scope = patch.object(settings, "_apply_api_routing")
        scope.start()
        self.addCleanup(scope.stop)
        self.addCleanup(missions.reset_for_tests, missions.MISSIONS_DIR.parent)
        missions.reset_for_tests(self.root / "missions")

    def save(self, **values):
        settings.update_settings({"consul": values})

    @staticmethod
    def reply(body):
        return {"text": '{"message":"Fixture reply."}', "runtime_kind": "coding_agent",
                "adapter": body["adapter"], "model": body["model"]}

    def test_saved_primary_reaches_cli_in_normal_chat_and_help(self):
        self.save(primary_adapter="claude", primary_model="provider/custom-model",
                  fallback_adapter="codex", fallback_model="fixture-fallback")
        for help_mode in (False, True):
            with self.subTest(help_mode=help_mode), \
                    patch.object(orchestrator.harnesses, "invoke", side_effect=self.reply) as invoke, \
                    patch.object(orchestrator, "_fleet_context", return_value=""):
                body = {"text": "Explain this control."}
                if help_mode:
                    body["help"] = {"component": "results-runs"}
                result = orchestrator.message(body, {})
                self.assertEqual(invoke.call_count, 1)
                self.assertEqual(invoke.call_args.args[0]["adapter"], "claude")
                self.assertEqual(invoke.call_args.args[0]["model"], "provider/custom-model")
                self.assertEqual(invoke.call_args.args[0]["approval"], "plan")
                self.assertEqual(result["runtime"]["requested_model"], "provider/custom-model")
                self.assertEqual(result["runtime"]["role"], "primary")
                self.assertFalse(result["fallback_used"])
                self.assertIsNone(result["plan"])

    def test_saved_fallback_and_status_use_the_same_routes(self):
        self.save(primary_adapter="hermes", primary_model="primary-model",
                  fallback_adapter="codex", fallback_model="backup-model")
        with patch.object(orchestrator.harnesses, "invoke", side_effect=[
                {"error": "fixture unavailable"},
                {"text": '{"message":"Fallback reply."}', "adapter": "codex", "model": "backup-model"},
        ]) as invoke:
            result, route, used, _, attempts = orchestrator._attempt_routes([], "", help_mode=True)
        self.assertEqual([(c.args[0]["adapter"], c.args[0]["model"]) for c in invoke.call_args_list],
                         [("hermes", "primary-model"), ("codex", "backup-model")])
        self.assertTrue(used)
        self.assertEqual(route["role"], "fallback")
        self.assertEqual(attempts[-1]["requested_model"], "backup-model")
        routes = orchestrator.routes()
        self.assertEqual(routes["primary"]["cli"], "hermes")
        self.assertEqual(routes["fallback"]["resolved_model"], "backup-model")

    def test_model_change_does_not_inherit_previous_health(self):
        self.save(primary_model="first-model")
        installed = {key: {"path": "/fixture/"+key} for key in ("codex", "claude", "hermes")}
        with patch.object(orchestrator.harnesses, "invoke", side_effect=self.reply), \
                patch.object(orchestrator.harnesses, "available", return_value=installed):
            orchestrator._attempt_routes([], "", help_mode=True)
            self.assertEqual(orchestrator.routes()["primary"]["authentication"], "ready")
            with patch.object(orchestrator.harnesses, "available", return_value={}):
                self.assertEqual(orchestrator.routes()["primary"]["authentication"], "unavailable")
            self.save(primary_model="second-model")
            self.assertEqual(orchestrator.routes()["primary"]["authentication"], "unverified")

    def test_settings_change_does_not_replace_inflight_fallback(self):
        self.save(primary_model="first", fallback_model="original-backup")
        def invoke(body):
            if body["adapter"] == "codex":
                self.save(fallback_model="next-turn-backup")
                return {"error": "fixture unavailable"}
            return self.reply(body)
        with patch.object(orchestrator.harnesses, "invoke", side_effect=invoke) as call:
            orchestrator._attempt_routes([], "", help_mode=True)
        self.assertEqual(call.call_args_list[-1].args[0]["model"], "original-backup")
        self.assertEqual(orchestrator.routes()["fallback"]["resolved_model"], "next-turn-backup")

    def test_identical_configured_routes_are_not_dispatched_twice(self):
        for adapter, model, expected in (("claude", "", ["claude", "hermes"]),
                                         ("hermes", orchestrator.harnesses.ADAPTERS["hermes"]["default_model"], ["hermes"])):
            self.save(primary_adapter=adapter, primary_model=model,
                      fallback_adapter=adapter, fallback_model=model)
            with self.subTest(adapter=adapter), \
                    patch.object(orchestrator.harnesses, "invoke", return_value={"error": "fixture unavailable"}) as invoke, \
                    patch.object(orchestrator, "_api_fallback", return_value={"error": "fixture unavailable"}):
                orchestrator._attempt_routes([], "", help_mode=True)
            self.assertEqual([c.args[0]["adapter"] for c in invoke.call_args_list], expected)

    def test_invalid_route_settings_do_not_write_any_part_of_update(self):
        self.save(primary_model="retained-model")
        before = settings._CONFIG_PATH.read_bytes()
        for value in ({"primary_adapter": "unknown"}, {"fallback_adapter": []},
                      {"primary_model": {"bad": "value"}}, {"fallback_model": "x"*161},
                      {"primary_model": "model\nother"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                settings.update_settings({"consul": value, "notifications": {"sound": False}})
            self.assertEqual(settings._CONFIG_PATH.read_bytes(), before)

    def test_default_route_order_and_models_stay_unchanged(self):
        with patch.object(orchestrator.harnesses, "invoke", return_value={"error": "fixture unavailable"}) as invoke, \
                patch.object(orchestrator, "_api_fallback", return_value={"error": "fixture unavailable"}):
            orchestrator._attempt_routes([], "", help_mode=True)
        self.assertEqual([(c.args[0]["adapter"], c.args[0]["model"]) for c in invoke.call_args_list],
                         [("codex", "gpt-5.6-sol"), ("claude", "claude-opus-4-6"), ("hermes", "")])


if __name__ == "__main__":
    unittest.main()

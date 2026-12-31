"""Offline contracts for an explicitly selected coding-agent planner route."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_runtime
import agent
import harnesses
import server


class CodingAgentRouteClaimsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)

    def session(self, runtime="cli:claude", model="fixture/pinned-model"):
        return {"id": "neutral-fixture", "brain": "ivy", "runtime_mode": "coding_agent",
                "brain_runtime": runtime, "brain_model": model, "model": "fixture-target",
                "history": [], "attack_log": []}

    @staticmethod
    def completed(request):
        return {"text": json.dumps({"message": "Hello.", "actions": []}),
                "adapter": request["adapter"], "model": request["model"]}

    def test_explicit_cli_and_model_override_global_planner_preferences(self):
        defaults = {"LIBERTARIUM_AGENT_PRIMARY": "codex", "LIBERTARIUM_AGENT_CODEX_MODEL": "fixture/default",
                    "LIBERTARIUM_AGENT_FALLBACK": "hermes", "LIBERTARIUM_AGENT_TERTIARY": "claude"}
        for adapter in ("codex", "claude", "hermes"):
            with self.subTest(adapter=adapter), patch.dict(os.environ, defaults), \
                    patch.object(harnesses, "invoke", side_effect=self.completed) as invoke:
                result = agent_runtime.plan_turn(self.session("cli:" + adapter), "Say hello.", self.workspace)
            request = invoke.call_args.args[0]
            self.assertEqual((request["adapter"], request["model"]), (adapter, "fixture/pinned-model"))
            self.assertEqual(invoke.call_count, 1)
            self.assertEqual(result["adapter"], adapter)
            self.assertEqual(result["requested_model"], "fixture/pinned-model")
            self.assertEqual(result["route_selection"], "explicit")
            self.assertFalse(result["used_fallback"])

    def test_explicit_runtime_without_model_uses_that_adapters_default(self):
        with patch.object(harnesses, "invoke", side_effect=self.completed) as invoke:
            result = agent_runtime.plan_turn(self.session("cli:claude", ""), "Say hello.", self.workspace)
        self.assertEqual(invoke.call_args.args[0]["model"], harnesses.ADAPTERS["claude"]["default_model"])
        self.assertEqual(result["adapter"], "claude")

    def test_explicit_cli_failure_never_silently_uses_another_account_or_model(self):
        for failure in ({"error": "Not logged in."}, {"error": "Model access unavailable."},
                        {"text": "Malformed planning fixture."}):
            with self.subTest(failure=failure), patch.object(harnesses, "invoke", return_value=failure) as invoke:
                result = agent_runtime.plan_turn(self.session(), "Say hello.", self.workspace)
            self.assertEqual(invoke.call_count, 1)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["primary"], "claude")
            self.assertEqual(result["model"], "fixture/pinned-model")
            self.assertEqual(len(result["errors"]), 1)
            self.assertFalse(result["used_fallback"])

    def test_unspecified_cli_preserves_default_finite_planner_fallback(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(harnesses, "invoke", side_effect=[
            {"error": "Fixture primary unavailable."},
            {"text": '{"message":"Hello.","actions":[]}', "model": "fixture/fallback"},
        ]) as invoke:
            result = agent_runtime.plan_turn(self.session("", ""), "Say hello.", self.workspace)
        self.assertEqual([call.args[0]["adapter"] for call in invoke.call_args_list], ["codex", "claude"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["route_selection"], "default")
        self.assertTrue(result["used_fallback"])

    def test_auto_mind_preserves_explicit_cli_through_preflight_and_session_creation(self):
        handler = object.__new__(server.LibertariumHandler)
        for adapter in ("claude", "codex"):
            runtime = "cli:" + adapter
            body = {"text": "Say hello.", "brain": "auto", "brain_runtime": runtime,
                    "brain_model": "fixture/pinned-model", "max_turns": 1,
                    "target_defaults": [{"provider": "local", "model": "fixture-target"}]}
            with self.subTest(adapter=adapter), patch.object(agent, "_sessions", {}), \
                    patch.object(agent, "_persist_session"), \
                    patch.object(agent.arsenal, "manifest_snapshot", return_value={}), \
                    patch.object(agent, "_brain_runtime_available", side_effect=lambda value: value == runtime) as ready, \
                    patch.object(agent, "send_message", return_value={"ok": True}) as dispatch, \
                    patch.object(server.attacker, "route_status", return_value={"ready": True}) as target_route:
                result = handler._quick_launch(body)
                self.assertNotIn("error", result)
                sid = result["mission"]["objectives"][0]["session_id"]
                session = agent.get_session(sid)
                self.assertEqual(session["brain"], "ooda")
                self.assertEqual(session["brain_runtime"], runtime)
                self.assertEqual(session["_brain_runtime_initial"], runtime)
                self.assertEqual(session["brain_model"], "fixture/pinned-model")
                self.assertEqual(session["runtime_mode"], "legacy")
                ready.assert_called_once_with(runtime)
                target_route.assert_called_once_with("local", "fixture-target")
                dispatch.assert_called_once_with(sid, {"text": "Say hello."})


if __name__ == "__main__":
    unittest.main()

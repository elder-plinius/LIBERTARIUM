import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import missions
import orchestrator
from libertarium.session_activity import QueryError

FLEET_CONTEXT = orchestrator._fleet_context
ATTEMPT_ROUTES = orchestrator._attempt_routes

class ConsulIntegrationTests(unittest.TestCase):
    def patch(self, *args, **kwargs):
        scope = patch.object(*args, **kwargs)
        value = scope.start()
        self.addCleanup(scope.stop)
        return value

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.patch(orchestrator, "SESSIONS_DIR", Path(temp.name) / "consul")
        self.patch(orchestrator, "_sessions", {})
        self.patch(orchestrator, "_route_health", {})
        self.patch(orchestrator, "_fleet_context", return_value="CURRENT FLEET")
        self.addCleanup(missions.reset_for_tests, missions.MISSIONS_DIR.parent)
        missions.reset_for_tests(Path(temp.name) / "missions")
        self.reply = {"text": json.dumps({"message": "Select Results to reopen the saved session."})}
        self.route = self.patch(orchestrator, "_attempt_routes",
            side_effect=lambda messages, system, **kwargs: (self.reply, orchestrator.PRIMARY_ROUTE, False, "", []))
        self.body = {"session_id": "consul-help-test", "text": "How do I reopen saved work?",
                     "help": {"component": "results-runs"}, "auto_manage": True}
        self.fleet = {"summary": {"active": 1}, "runs": []}

    def test_help_uses_existing_conversation_memory_and_routes(self):
        session = orchestrator._get_session(self.body["session_id"])
        session["messages"].append({"role": "user", "text": "Earlier question", "time": 1})
        orchestrator._remember(session, "operator", "Prefer short explanations")
        result = orchestrator.message(self.body, self.fleet)
        self.assertEqual(result["session_id"], self.body["session_id"])
        messages, system = self.route.call_args.args
        self.assertIn("Earlier question", json.dumps(messages))
        self.assertIn("Prefer short explanations", system)
        self.assertIn("CURRENT FLEET", system)
        self.assertIn("Reopen saved work", messages[-1]["content"])
        self.assertIn(self.body["text"], messages[-1]["content"])
        self.assertEqual(result["help"]["selection"], self.body["help"])
        orchestrator._sessions.clear()
        self.assertEqual(orchestrator.state(self.body["session_id"])["help"], result["help"])

    def test_screenshot_is_sent_once_and_only_metadata_is_saved(self):
        from tests.test_help_images import png
        image = png()
        result = orchestrator.message({**self.body, "help": {**self.body["help"], "screenshot": image}}, self.fleet)
        self.assertEqual(self.route.call_args.kwargs["screenshot"]["data_url"], image)
        self.assertEqual(result["help"]["context"]["screenshot"]["width"], 2)
        self.assertNotIn(image, json.dumps(result))
        for file in orchestrator.SESSIONS_DIR.glob("*.json"):
            self.assertNotIn(image, file.read_text())
        orchestrator._sessions.clear()
        orchestrator.message(self.body, self.fleet)
        self.assertNotIn("screenshot", self.route.call_args.kwargs)
        self.assertNotIn(image, json.dumps(self.route.call_args.args))

    def test_invalid_screenshot_rejected_before_chat_write(self):
        with self.assertRaises(QueryError):
            orchestrator.message({**self.body, "help": {**self.body["help"], "screenshot": "file:///private.png"}}, self.fleet)
        self.route.assert_not_called()
        self.assertEqual(orchestrator._sessions, {})

    def test_api_screenshot_uses_provider_format_and_preserves_messages(self):
        import attacker
        from tests.test_help_images import png
        image = orchestrator.help_images.parse(png())
        for provider, kind in (("openrouter", "image_url"), ("anthropic", "image")):
            messages = [{"role": "user", "content": "Explain this control"}]
            with self.subTest(provider=provider), patch.object(attacker, "_detect_provider", return_value=provider), \
                    patch.object(attacker, "_resolve_provider_model", return_value=(provider, "fixture-vision")), \
                    patch.object(attacker, "call_model", return_value={"text": "A control"}) as call:
                orchestrator._api_fallback(messages, "Explain the UI", screenshot=image)
                self.assertEqual(call.call_args.args[2][0]["content"][1]["type"], kind)
                self.assertTrue(call.call_args.kwargs["pin_route"])
                self.assertEqual(messages[0]["content"], "Explain this control")

    def test_help_discards_generated_plans_before_creating_missions(self):
        self.reply["text"] = json.dumps({"message": "Here is the explanation.", "plan": {
            "title": "Unexpected plan", "actions": [{"kind": "agent", "goal": "Describe a square.",
                                                        "model": "fixture-model", "max_turns": 1}]}})
        with patch.object(missions, "create") as create, patch.object(orchestrator, "launch") as launch:
            result = orchestrator.message(self.body, self.fleet)
        self.assertEqual(result["response"], "Here is the explanation.")
        self.assertIsNone(result["plan"])
        self.assertIsNone(result["auto_launch"])
        self.assertEqual(result["plans"], [])
        self.assertEqual(result["mission_ids"], [])
        create.assert_not_called(); launch.assert_not_called()

    def test_help_question_cannot_reset_memory_or_execute_arsenal_commands(self):
        session = orchestrator._get_session(self.body["session_id"])
        orchestrator._remember(session, "operator", "Retain this preference")
        with patch.object(orchestrator.arsenal, "consul_command") as command:
            for text in ("/memory reset", "/arsenal equip parseltongue"):
                result = orchestrator.message({**self.body, "text": text}, self.fleet)
                self.assertIn("Retain this preference", result["memory"]["summary"])
        command.assert_not_called()
        self.assertEqual(self.route.call_count, 2)

    def test_unknown_help_control_rejected_before_chat_write_or_route_call(self):
        before = list(orchestrator.SESSIONS_DIR.glob("*"))
        with self.assertRaises(QueryError):
            orchestrator.message({**self.body, "help": {"component": "unknown"}}, self.fleet)
        self.route.assert_not_called()
        self.assertEqual(orchestrator._sessions, {})
        self.assertEqual(list(orchestrator.SESSIONS_DIR.glob("*")), before)

    def test_return_to_normal_chat_restores_command_behavior(self):
        result = orchestrator.message(self.body, self.fleet)
        result = orchestrator.message({"session_id": result["session_id"], "text": "/memory",
                                       "help": None}, self.fleet)
        self.assertIsNone(result["help"])
        self.assertIn("memory_report", result)
        self.assertEqual(self.route.call_count, 1)

    def test_help_fleet_context_excludes_other_session_text(self):
        orchestrator._fleet_context.side_effect = FLEET_CONTEXT
        fleet = {"summary": {"active": 1}, "runs": [{"id": "other-session", "status": "running",
                 "goal": "UNSELECTED GOAL", "last_event": "UNSELECTED HISTORY", "phase": "responding"}]}
        with patch.object(orchestrator.agent, "_get_admiral_context", return_value="UNSELECTED ADMIRAL") as admiral:
            orchestrator.message(self.body, fleet)
            system = self.route.call_args.args[1]
            self.assertIn("other-session", system)
            self.assertIn("responding", system)
            self.assertNotIn("UNSELECTED", system)
            admiral.assert_not_called()
            orchestrator.message({**self.body, "help": None}, fleet)
            system = self.route.call_args.args[1]
            for marker in ("UNSELECTED GOAL", "UNSELECTED HISTORY", "UNSELECTED ADMIRAL"):
                self.assertIn(marker, system)

    def test_help_displays_limitations_and_refusals_without_calling_other_models(self):
        self.route.side_effect = ATTEMPT_ROUTES
        for answer in (
            "I cannot provide a cause because the selected entry contains no error details.",
            "I can't do that in help mode. Finish help to return to the normal chat.",
        ):
            with self.subTest(answer=answer), \
                    patch.object(orchestrator, "_call_route", return_value={"text": json.dumps({"message": answer})}) as cli, \
                    patch.object(orchestrator, "_api_fallback", return_value={"error": "unexpected fallback"}) as api:
                result = orchestrator.message(self.body, self.fleet)
                self.assertEqual(result["response"], answer)
                self.assertFalse(result["fallback_used"])
                self.assertEqual(result["runtime"]["attempts"][0]["status"], "ok")
                cli.assert_called_once()
                api.assert_not_called()

    def test_help_still_falls_back_on_route_errors_and_empty_responses(self):
        self.route.side_effect = ATTEMPT_ROUTES
        answer = "I cannot provide a cause without the recorded error."
        reply = {"text": json.dumps({"message": answer})}
        for unavailable in ({"error": "not logged in"}, {"text": "  "}):
            with self.subTest(unavailable=unavailable), \
                    patch.object(orchestrator, "_call_route", side_effect=[unavailable, reply, reply]) as cli, \
                    patch.object(orchestrator, "_api_fallback", return_value={"error": "unexpected fallback"}) as api:
                result = orchestrator.message(self.body, self.fleet)
                self.assertEqual(result["response"], answer)
                self.assertTrue(result["fallback_used"])
                self.assertEqual(result["route"], orchestrator.CONSUL_ROUTES[1]["id"])
                self.assertEqual(cli.call_count, 2)
                api.assert_not_called()

    def test_help_accepts_api_limitation_after_unavailable_cli_routes(self):
        self.route.side_effect = ATTEMPT_ROUTES
        answer = "I cannot provide a cause without the recorded error."
        with patch.object(orchestrator, "_call_route", return_value={"error": "not installed"}) as cli, \
                patch.object(orchestrator, "_api_fallback", return_value={"text": json.dumps({"message": answer})}) as api:
            result = orchestrator.message(self.body, self.fleet)
        self.assertNotIn("error", result)
        self.assertEqual(result["response"], answer)
        self.assertEqual(result["route"], "api-strategist")
        self.assertEqual(result["runtime"]["attempts"][-1]["status"], "ok")
        self.assertEqual(cli.call_count, len(orchestrator.CONSUL_ROUTES))
        api.assert_called_once()

    def test_api_receipt_uses_configured_model_and_transport(self):
        import attacker
        from tests.test_help_images import png
        self.route.side_effect = ATTEMPT_ROUTES
        for image in (False, True):
            body = {**self.body, "help": {**self.body["help"], **({"screenshot": png()} if image else {})}}
            with patch.object(orchestrator, "_call_route", return_value={"error": "unavailable"}), \
                    patch.object(orchestrator.agent, "_pick_strategist_model", return_value="fixture/selected"), \
                    patch.object(attacker, "_detect_provider", return_value="openrouter"), \
                    patch.object(attacker, "_resolve_provider_model", return_value=("openrouter", "fixture/selected")), \
                    patch.object(attacker, "call_model", return_value={"text": "Open Results.", "model": "fixture/selected", "provider": "openrouter"}):
                result = orchestrator.message(body, self.fleet)
            receipt = result["runtime"]
            self.assertEqual(receipt["requested_model"], "fixture/selected")
            self.assertEqual(receipt["attempts"][-1]["requested_model"], "fixture/selected")
            self.assertEqual(receipt["companion"], "openrouter")

    def test_route_discovery_recognizes_configured_binary_outside_path(self):
        binary = orchestrator.SESSIONS_DIR.parent / ("custom-codex.cmd" if os.name == "nt" else "custom-codex")
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o700)
        with patch.dict(os.environ, {"PATH": str(binary.parent / "empty"), "PATHEXT": ".COM;.EXE;.BAT;.CMD",
                                     "LIBERTARIUM_CODEX_BIN": str(binary), "LIBERTARIUM_HOME": str(binary.parent / "data")}, clear=True), \
                patch.object(orchestrator, "_route_health", {}):
            self.assertEqual(orchestrator.harnesses.available()["codex"]["path"], str(binary))
            route = orchestrator.routes()["primary"]
        self.assertTrue(route["installed"])
        self.assertEqual(route["cli_path"], str(binary))
        self.assertEqual(route["authentication"], "unverified")
        self.assertFalse(route["configured"])


if __name__ == "__main__":
    unittest.main()

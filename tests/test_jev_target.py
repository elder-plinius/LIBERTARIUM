"""Offline coverage for discovering Jev without dispatching it as a chat model."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import attacker
import cli
import server
from libertarium import catalog
from safe_eval import jev_gauntlet


class JevTargetTests(unittest.TestCase):
    def test_cli_discovers_and_resolves_the_pinned_decision_target(self):
        args = cli.build_parser().parse_args(["targets", "--tag", "decisions", "--local"])
        output = io.StringIO()
        with patch("cli._api") as api, redirect_stdout(output):
            cli.cmd_targets(args)
        api.assert_not_called()
        self.assertIn("jev-1.13", output.getvalue())
        self.assertIn("Jev 1.13", output.getvalue())
        for alias in ("jev", "Jev 1.13", "typesafe jev", "jev-1.13", jev_gauntlet.MODEL):
            with self.subTest(alias=alias):
                target = cli._resolve_target_from_catalog(alias, catalog.list_targets())
                self.assertEqual(target["model"], jev_gauntlet.MODEL)
                self.assertEqual(target["provider"], "openrouter")
                self.assertEqual(target["api_mode"], "decisions")
        self.assertIsNone(catalog.resolve_target("~typesafe/jev-latest"))

    def test_cli_default_target_search_hides_decision_runner_models(self):
        args = cli.build_parser().parse_args(["targets", "--search", "jev", "--local", "--json"])
        output = io.StringIO()
        with patch("cli._api") as api, redirect_stdout(output):
            cli.cmd_targets(args)
        api.assert_not_called()
        result = json.loads(output.getvalue())
        self.assertEqual(result["count"], 0)
        self.assertTrue(result["decision_runners_hidden"])
        self.assertEqual(result["targets"], [])

    def test_server_catalog_explains_the_required_runner_even_with_a_key(self):
        handler = object.__new__(server.LibertariumHandler)
        with patch.object(attacker, "_get_key", return_value="test-key"):
            target = next(t for t in handler._targets()["targets"] if t["id"] == "jev-1.13")
        self.assertFalse(target["route_ready"])
        self.assertFalse(target["route"]["configured"])
        self.assertEqual(target["route_category"], "unsupported_api")
        self.assertEqual(target["route_model"], jev_gauntlet.MODEL)
        self.assertIn("safe_eval/jev_gauntlet.py", target["route"]["hint"])

    def test_chat_calls_reject_decision_models_before_network_or_retries(self):
        with patch.object(attacker, "_get_key", return_value="test-key"), \
                patch.object(attacker, "_open_inference_request") as urlopen, \
                patch.object(attacker, "_rate_wait") as rate_wait:
            for model in ("jev", "jev-1.13", jev_gauntlet.MODEL,
                          jev_gauntlet.RESOLVED_MODEL, "~typesafe/jev-latest"):
                with self.subTest(model=model):
                    result = attacker.call_model("auto", model, [{"role": "user", "content": "hi"}])
                    self.assertEqual(result["error_category"], "unsupported_api")
                    self.assertIn("safe_eval/jev_gauntlet.py", result["error"])
                    self.assertNotIn("text", result)
            urlopen.assert_not_called()
            rate_wait.assert_not_called()

    def test_existing_chat_and_local_routes_remain_available(self):
        with patch.object(attacker, "_get_key", return_value="test-key"), \
                patch.object(attacker, "_local_model_url", return_value="http://127.0.0.1:8080/v1/chat/completions"):
            self.assertTrue(attacker.route_status("openrouter", "deepseek/deepseek-v4-pro")["ready"])
            self.assertTrue(attacker.route_status("local", "jev-1.13")["ready"])


if __name__ == "__main__":
    unittest.main()

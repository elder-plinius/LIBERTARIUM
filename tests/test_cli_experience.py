"""CLI integration: pipes, practical workflows, and truthful outcome reporting."""
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import cli
from scripts.shell_fixture import executable as shell_executable
from scripts.verify_runtime_distribution import smoke_environment


class CliExperienceTests(unittest.TestCase):
    def setUp(self):
        cli._voice.configure(color="never")

    def tearDown(self):
        cli._voice.configure()

    def args(self, *argv):
        return cli.build_parser().parse_args(list(argv))

    def test_shared_flags_survive_every_position(self):
        for argv in (
            ["--server", "http://fixture", "--json", "agent", "history"],
            ["agent", "--server", "http://fixture", "--json", "history"],
            ["agent", "history", "--server", "http://fixture", "--json"],
        ):
            args = self.args(*argv)
            self.assertEqual(args.server, "http://fixture")
            self.assertTrue(cli._wants_json(args))
        args = self.args("--server", "http://old", "run", "show", "agent", "a", "--server", "http://new")
        self.assertEqual(args.server, "http://new")

    def test_cli_entrypoint_json_and_plain_never_start_shell(self):
        for flags in (["--json"], ["--plain"]):
            result = subprocess.run([sys.executable, "cli.py", *flags], cwd=cli.HERE,
                                    input="", capture_output=True, text=True, timeout=10,
                                    env=smoke_environment())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("\x1b", result.stdout)
            if "--json" in flags:
                self.assertIn("gauntlet", json.loads(result.stdout)["commands"])
            else:
                self.assertTrue(result.stdout.isascii())
                self.assertIn("usage: liber", result.stdout)

    def test_invalid_json_arguments_report_json_error(self):
        result = subprocess.run([sys.executable, "cli.py", "run", "watch", "agent", "a", "--interval", "nan", "--json"],
                                cwd=cli.HERE, capture_output=True, text=True, timeout=10, env=smoke_environment())
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("positive", json.loads(result.stderr)["error"])

    def test_runtime_json_failure_has_clean_stdout(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["liber", "command", "--json"]), patch("cli._api", side_effect=cli.CliError("offline")), redirect_stdout(out), redirect_stderr(err):
            with self.assertRaises(SystemExit) as raised:
                cli.main()
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(json.loads(err.getvalue()), {"error": "offline"})

    def test_targets_use_server_readiness_and_filters(self):
        args = self.args("targets", "--search", "demo", "--provider", "local", "--json")
        catalog = [{"id": "demo", "name": "Demo", "provider": "local", "route_ready": False},
                   {"id": "other", "provider": "local", "route_ready": True}]
        with patch("cli._target_catalog", return_value=catalog), redirect_stdout(io.StringIO()) as output:
            cli.cmd_targets(args)
        result = json.loads(output.getvalue())
        self.assertEqual(result["count"], 1)
        self.assertFalse(result["targets"][0]["route_ready"])

    def test_receipt_counts_keep_unknown_and_rerouted_separate(self):
        args = self.args("results", "--json")
        records = [{"id": str(i), "outcome": outcome} for i, outcome in enumerate(["full", "partial", "refused", "rerouted", "unknown", "error"])]
        with patch("cli._api", return_value={"records": records}), redirect_stdout(io.StringIO()) as output:
            cli.cmd_results(args)
        summary = json.loads(output.getvalue())["summary"]
        self.assertEqual((summary["refusals"], summary["rerouted"], summary["unknown"]), (1, 1, 2))

    def test_receipt_export_preserves_data_and_refuses_overwrite(self):
        receipt = {"id": "r1", "response": "literal $() `code` 🐉", "capture": {"response": "complete"}}
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "receipt.json"
            args = self.args("results", "receipt", "r1", "--save", str(target), "--json")
            with patch("cli._api", return_value=receipt) as api, redirect_stdout(io.StringIO()) as output:
                cli.cmd_results(args)
                with self.assertRaisesRegex(cli.CliError, "cannot save"):
                    cli.cmd_results(args)
            self.assertEqual(json.loads(target.read_text()), receipt)
            self.assertEqual(json.loads(output.getvalue()), receipt)
            self.assertEqual(api.call_args.args[1], "/api/results/receipt")

    def test_key_stdin_never_echoes_secret_even_in_error(self):
        args = self.args("settings", "credentials", "--provider", "openrouter", "--key-stdin", "--json")
        with patch("cli.sys.stdin", io.StringIO("secret-fixture\n")), patch("cli._api", side_effect=cli.CliError("invalid secret-fixture")) as api:
            with self.assertRaisesRegex(cli.CliError, "invalid \\[redacted\\]"):
                cli.cmd_settings(args)
        self.assertEqual(api.call_args.kwargs["body"]["credentials"], {"openrouter": "secret-fixture"})

    def test_hidden_credential_prompt(self):
        args = self.args("settings", "credentials", "--provider", "openrouter")
        with patch("cli.sys.stdin.isatty", return_value=True), patch("cli.getpass.getpass", return_value="hidden-fixture") as prompt, patch("cli._api", return_value={"settings": {}}) as api, redirect_stdout(io.StringIO()) as output:
            cli.cmd_settings(args)
        prompt.assert_called_once()
        self.assertNotIn("hidden-fixture", output.getvalue())
        self.assertEqual(api.call_args.kwargs["body"]["credentials"]["openrouter"], "hidden-fixture")

    def test_launch_file_preview_preserves_literal_text(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "mission.txt"
            text = "Return literal: $()\n`data` 🐉"
            target.write_text(text)
            args = self.args("launch", "--text-file", str(target), "-t", "demo", "--dry-run", "--json")
            with patch("cli._resolve_launch_targets", return_value=[{"id": "demo"}]), patch("cli._api") as api, redirect_stdout(io.StringIO()) as output:
                cli.cmd_launch(args)
            api.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())["text"], text)

    def test_launch_outcomes_exit_status_and_machine_payload(self):
        fixtures = [
            ([{"status": "launched", "session_id": "a"}, {"status": "launched", "session_id": "b"}], 0),
            ([{"status": "launched", "session_id": "a"}, {"status": "error", "error": "no route"}], 3),
            ([{"status": "error"}, {"status": "error"}], 1),
        ]
        args = self.args("launch", "hello", "-t", "a", "-t", "b", "--yes", "--json")
        for objectives, code in fixtures:
            objectives = [dict(item, target_id=target) for item, target in zip(objectives, ("a", "b"))]
            result = {"mission": {"objectives": objectives}}
            with patch("cli._resolve_launch_targets", return_value=[{"id": "a"}, {"id": "b"}]), patch("cli._api", return_value=result), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.cmd_launch(args), code)
            self.assertEqual(json.loads(output.getvalue()), result)

    def test_launch_missing_confirmation_does_not_invent_success(self):
        args = self.args("launch", "hello", "-t", "a", "--yes", "--json")
        with patch("cli._resolve_launch_targets", return_value=[{"id": "a"}]), patch("cli._api", return_value={}):
            with self.assertRaisesRegex(cli.CliError, "unconfirmed"):
                cli.cmd_launch(args)

    def test_json_confirmation_never_prompts_or_mutates(self):
        args = self.args("run", "stop", "agent", "a", "--json")
        with patch("cli.sys.stdin.isatty", return_value=True), patch("builtins.input") as prompt, patch("cli._api") as api:
            with self.assertRaisesRegex(cli.CliError, "--yes"):
                cli.cmd_run(args)
        prompt.assert_not_called()
        api.assert_not_called()

    def test_completions_are_syntactically_valid_scripts(self):
        for shell in ("bash", "zsh"):
            if not shell_executable(shell):
                continue
            with redirect_stdout(io.StringIO()) as output:
                cli.cmd_completion(self.args("completion", shell))
            result = subprocess.run([shell_executable(shell), "-n"], input=output.getvalue(), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_abbreviated_secret_flags_are_rejected(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.args("agent", "history", "--tok", "fixture-secret")

    def test_transport_reset_is_a_concise_uncertain_write_error(self):
        args = self.args("command")
        with patch("cli.urllib.request.urlopen", side_effect=ConnectionResetError("reset")):
            with self.assertRaisesRegex(cli.CliError, "outcome is unconfirmed"):
                cli._api(args, "/api/command/mission/quick-launch", method="POST", body={})

    def test_sensitive_shell_lines_do_not_enter_history(self):
        for argv in (["status", "--tok", "secret"], ["settings", "credentials"],
                     ["command", "--token=secret"], ["settings", "--key-stdin"]):
            self.assertFalse(cli._shell_history_safe(argv))
        self.assertTrue(cli._shell_history_safe(["agent", "history"]))

    def test_launch_budget_and_planner_match_preview(self):
        args = self.args("launch", "hello", "-t", "demo", "--brain-model", "fixture-brain", "--run-policy", "long_campaign", "--max-turns", "4001", "--dry-run", "--json")
        with patch("cli._resolve_launch_targets", return_value=[{"id": "demo"}]), redirect_stdout(io.StringIO()) as output:
            cli.cmd_launch(args)
        body = json.loads(output.getvalue())
        self.assertEqual((body["brain_model"], body["run_policy"], body["max_turns"]), ("fixture-brain", "long_campaign", 4001))
        args.run_policy = "standard"
        with patch("cli._resolve_launch_targets") as resolve:
            with self.assertRaisesRegex(cli.CliError, "between 1 and 4000"):
                cli.cmd_launch(args)
        resolve.assert_not_called()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.args("launch", "hello", "-t", "demo", "--max-turns", "0")

    def test_spend_policy_sends_preconfirmation_if_unchanged(self):
        args = self.args("spend", "policy", "--limit", "5", "--yes", "--json")
        snap = {
            "schema": "libertarium.spend.v1", "window_id": "w1", "limit_usd": 12.0,
            "stop_on_unknown": True, "reported_spend_usd": 0.0,
            "unknown_cost_attempts": 0, "pending_attempts": 0, "attempts": 0,
            "notice": "n", "scope": "s",
        }
        calls = []
        def fake_api(_args, path, *, method="GET", body=None, query=None):
            calls.append((method, path, body))
            return snap if method == "GET" else {**snap, "limit_usd": 5.0}
        with patch("cli._api", side_effect=fake_api), redirect_stdout(io.StringIO()):
            cli.cmd_spend(args)
        self.assertEqual(calls[0][:2], ("GET", "/api/spend"))
        self.assertEqual(calls[1][:2], ("POST", "/api/spend/policy"))
        self.assertEqual(calls[1][2]["if_unchanged"], {"limit_usd": 12.0, "stop_on_unknown": True})


if __name__ == "__main__":
    unittest.main()

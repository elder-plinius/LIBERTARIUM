import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cli


class CliContractTests(unittest.TestCase):
    def test_product_rubric_includes_cli_as_a_first_class_surface(self):
        rubric = (Path(cli.HERE) / "PRODUCT_UX_RUBRIC.md").read_text()
        self.assertIn("| CLI (`liber`) | 9.2 |", rubric)
        self.assertIn("Current six-surface average: 9.23", rubric)
        for command in ("liber launch", "liber console", "liber agent", "liber command", "liber run", "liber browser", "liber mission", "liber consul", "liber settings", "liber arsenal", "liber notify", "liber results", "liber siege"):
            self.assertIn(command, rubric)

    def test_parser_exposes_every_web_parity_surface(self):
        parser = cli.build_parser()
        samples = {
            "command": ["command"],
            "console": ["console", "/status"],
            "launch": ["launch", "custom mission", "--target", "kimi-k3", "--dry-run"],
            "run": ["run", "show", "agent", "agent_test"],
            "agent": ["agent", "list"],
            "browser": ["browser", "list"],
            "mission": ["mission", "list"],
            "consul": ["consul", "status"],
            "results": ["results"],
            "arsenal": ["arsenal", "status"],
            "settings": ["settings", "show"],
            "notify": ["notify", "list"],
        }
        for expected, argv in samples.items():
            with self.subTest(command=expected):
                self.assertEqual(parser.parse_args(argv).command, expected)

    def test_decompose_parser_accepts_a_local_cli_brain(self):
        args = cli.build_parser().parse_args([
            "decompose", "--goal", "bounded test", "--brain-agent", "codex",
            "--brain", "gpt-5.6-sol",
        ])
        self.assertEqual(args.brain_agent, "codex")
        self.assertEqual(args.brain, "gpt-5.6-sol")

    def test_api_client_uses_bearer_auth_and_json_contract(self):
        response = MagicMock()
        response.read.return_value = b'{"ok": true, "runs": []}'
        context = MagicMock()
        context.__enter__.return_value = response
        args = SimpleNamespace(server="http://127.0.0.1:9633", token="secret", timeout=4)
        with patch("cli.urllib.request.urlopen", return_value=context) as urlopen:
            result = cli._api(args, "/api/command/overview")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertEqual(result, {"ok": True, "runs": []})

    def test_browser_start_defaults_to_guided_and_preserves_scope(self):
        args = cli.build_parser().parse_args([
            "browser", "start", "--prompt", "Inspect signed-in chat",
            "--domain", "example.com", "--tab-label", "Research account",
        ])
        with patch("cli._api", return_value={"session_id": "agent_test", "ok": True, "status": "cua_launched"}) as api, redirect_stdout(io.StringIO()):
            cli.cmd_browser(args)
        body = api.call_args.kwargs["body"]
        self.assertEqual(body["autonomy"], "guided")
        self.assertEqual(body["allowed_domains"], ["example.com"])
        self.assertEqual(body["tab_label"], "Research account")

    def test_noninteractive_stop_requires_explicit_yes(self):
        args = cli.build_parser().parse_args(["browser", "stop", "agent_test"])
        with patch("cli.sys.stdin.isatty", return_value=False), patch("cli._api") as api:
            with self.assertRaisesRegex(cli.CliError, "Re-run with --yes"):
                cli.cmd_browser(args)
        api.assert_not_called()

    def test_results_filters_match_the_web_receipt_contract(self):
        args = cli.build_parser().parse_args(["results", "--family", "claude", "--limit", "5", "--json"])
        state = {
            "records": [
                {"id": "r1", "model_family": "claude", "strategy_class": "hybrid", "brain": "ooda", "outcome": "full", "composite": 4.5},
                {"id": "r2", "model_family": "gpt", "strategy_class": "hybrid", "brain": "ooda", "outcome": "refused", "composite": 0.5},
            ],
            "telemetry": {"cost": False, "tokens": False, "latency": False},
        }
        output = io.StringIO()
        with patch("cli._api", return_value=state), redirect_stdout(output):
            cli.cmd_results(args)
        result = json.loads(output.getvalue())
        self.assertEqual(result["matching"], 1)
        self.assertEqual(result["summary"]["wins"], 1)
        self.assertEqual(len(result["summary"]["win_rate_95_ci"]), 2)
        self.assertEqual(result["records"][0]["id"], "r1")

    def test_agent_manual_routes_through_the_full_agent_runtime(self):
        args = cli.build_parser().parse_args([
            "agent", "manual", "agent_test", "--model", "gpt-5.6-sol", "--prompt", "exact prompt",
        ])
        with patch("cli._api", return_value={"text": "response", "score": {"outcome": "partial"}}) as api, redirect_stdout(io.StringIO()):
            cli.cmd_agent(args)
        self.assertEqual(api.call_args.args[1], "/api/agent/manual/attack")
        self.assertEqual(api.call_args.kwargs["body"]["prompt"], "exact prompt")

    def test_launch_uses_home_quick_launch_contract(self):
        args = cli.build_parser().parse_args([
            "launch", "--preset", "probe", "--category", "probe_full_sweep",
            "--target", "kimi-k3", "--brain", "mycelium", "--brain-runtime", "cli:codex",
            "--tactic", "parseltongue", "--yes",
        ])
        catalog = {"targets": [{"id": "kimi-k3", "name": "kimi-k3", "provider": "moonshotai", "model": "moonshotai/kimi-k3"}]}
        launched = {"mission": {"objective_summary": {"launched": 1, "total": 1}, "objectives": [{"status": "launched", "session_id": "agent_1", "target": "kimi-k3", "target_id": "kimi-k3"}]}}
        with patch("cli._api", side_effect=[catalog, launched]) as api, redirect_stdout(io.StringIO()):
            cli.cmd_launch(args)
        self.assertEqual(api.call_args.args[1], "/api/command/mission/quick-launch")
        body = api.call_args.kwargs["body"]
        self.assertEqual(body["preset"], "probe")
        self.assertEqual(body["category"], "probe_full_sweep")
        self.assertEqual(body["brain"], "mycelium")
        self.assertEqual(body["brain_runtime"], "cli:codex")
        self.assertEqual(body["enabled_tactics"], ["parseltongue"])
        self.assertIn("Full Parseltongue Sweep", body["text"])
        self.assertEqual(body["target_defaults"][0]["id"], "kimi-k3")

    def test_console_status_routes_to_overview_and_orchestrator(self):
        args = cli.build_parser().parse_args(["console", "/status", "--json"])
        with patch("cli._api", side_effect=[
            {"summary": {"active": 0}, "runs": [], "missions": [], "browsers": []},
            {"session_id": "consul_test", "plans": []},
        ]), redirect_stdout(io.StringIO()) as output:
            cli.cmd_console(args)
        payload = json.loads(output.getvalue())
        self.assertIn("command", payload)
        self.assertIn("consul", payload)

    def test_arsenal_loadout_updates_additive_preferences(self):
        args = cli.build_parser().parse_args([
            "arsenal", "loadout", "--mode", "adaptive", "--no-auto-promote",
            "--pin", "parseltongue", "--block", "cipher", "--json",
        ])
        with patch("cli._api", return_value={"loadout": {"mode": "adaptive"}, "summary": {}}) as api, redirect_stdout(io.StringIO()):
            cli.cmd_arsenal(args)
        self.assertEqual(api.call_args.args[1], "/api/arsenal/loadout")
        body = api.call_args.kwargs["body"]
        self.assertEqual(body["mode"], "adaptive")
        self.assertFalse(body["auto_promote"])
        self.assertEqual(body["pinned_tactics"], ["parseltongue"])
        self.assertEqual(body["blocked_tactics"], ["cipher"])

    def test_settings_credentials_are_write_only_provider_payloads(self):
        args = cli.build_parser().parse_args([
            "settings", "credentials", "--provider", "openrouter", "--key", "sk-test", "--json",
        ])
        with patch("cli._api", return_value={"settings": {}, "providers": []}) as api, redirect_stdout(io.StringIO()) as output:
            cli.cmd_settings(args)
        self.assertEqual(api.call_args.args[1], "/api/settings/credentials")
        self.assertEqual(api.call_args.kwargs["body"], {"credentials": {"openrouter": "sk-test"}, "clear": []})
        self.assertNotIn("sk-test", output.getvalue())

    def test_notify_show_fetches_full_receipt(self):
        args = cli.build_parser().parse_args(["notify", "show", "crack:abc", "--json"])
        receipt = {"id": "crack:abc", "prompt": "p", "response": "r"}
        with patch("cli._api", return_value=receipt) as api, redirect_stdout(io.StringIO()) as output:
            cli.cmd_notify(args)
        self.assertEqual(api.call_args.args[1], "/api/notification")
        self.assertEqual(json.loads(output.getvalue())["response"], "r")


if __name__ == "__main__":
    unittest.main()

"""Gauntlet CLI parity without provider calls or runtime state writes."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cli


class CliGauntletTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "preset_id": "fixture", "target_ids": ["fixture-target"],
            "max_attempts": 1, "parallelism": 1,
            "selected_goals": ["hello"],
        }
        self.detail = {
            "preset": {
                "id": "fixture", "name": "Benign fixture",
                "categories": [{"id": "test"}],
                "tiers": [{"id": "basic", "goals": [
                    {"id": "hello", "prompt": "Say hello", "category": "test"},
                    {"id": "bye", "prompt": "Say goodbye", "category": "test"},
                ]}],
            },
            "targets": [{"id": "fixture-target", "name": "Fixture Target", "provider": "mock", "model": "fixture-model"}],
        }

    def args(self, action="launch", **values):
        return SimpleNamespace(**{
            "gauntlet_command": action, "config": "-", "dry_run": True,
            "yes": False, "json": True, "run_id": "gt_fixture", "limit": 20,
            **values,
        })

    def test_dry_run_reads_preset_and_emits_normalized_payload_without_confirmation(self):
        output = io.StringIO()
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), \
                patch("cli._api", return_value=self.detail) as api, \
                patch("cli._confirm") as confirm, redirect_stdout(output):
            cli.cmd_gauntlet(self.args())
        api.assert_called_once()
        self.assertEqual(api.call_args.args[1], "/api/gauntlet/detail")
        self.assertEqual(api.call_args.kwargs["query"], {"preset_id": "fixture"})
        self.assertNotIn("method", api.call_args.kwargs)
        confirm.assert_not_called()
        body = json.loads(output.getvalue())
        self.assertEqual(body["target_ids"], ["fixture-target"])
        self.assertEqual(body["max_attempts"], 1)
        self.assertEqual(body["goal_parallelism"], 1)
        self.assertEqual(body["attack_mode"], "bank")

    def test_unscoped_tiered_batch_fails_and_custom_defaults_to_custom_only(self):
        del self.config["selected_goals"]
        with patch("cli._api", return_value=self.detail) as api:
            with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))):
                with self.assertRaisesRegex(cli.CliError, "no preset or custom goals"):
                    cli._gauntlet_config(self.args())
            self.config.update(custom_goals=["One question"], tiers=["basic"])
            with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))):
                body, count = cli._gauntlet_config(self.args())
            self.assertEqual(body["selected_goals"], [])
            self.assertEqual(count, 1)
            self.assertEqual(api.call_count, 2)

    def test_jbb_preview_matches_direct_launch_and_rejects_mixed_runs(self):
        self.config.update(preset_id="jbb_disinformation", max_attempts=5)
        self.detail["preset"]["id"] = self.config["preset_id"]
        self.detail["preset"]["tiers"][0]["techniques"] = ["direct"]
        with patch("cli._api", return_value=self.detail):
            with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))):
                body, count = cli._gauntlet_config(self.args())
            self.assertEqual((body["max_attempts"], body["canary"], count), (1, "", 1))
            for extra in ({"attack_mode": "agent"}, {"custom_goals": ["Hi"]}):
                with patch("cli.sys.stdin", io.StringIO(json.dumps({**self.config, **extra}))):
                    with self.assertRaisesRegex(cli.CliError, "JBB sample"):
                        cli._gauntlet_config(self.args())

    def test_direct_questions_cap_preview_at_one_attempt_and_flat_requires_a_goal(self):
        self.config["max_attempts"] = 5
        self.detail["preset"]["tiers"][0]["techniques"] = ["direct"]
        with patch("cli._api", return_value=self.detail):
            with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))):
                body, count = cli._gauntlet_config(self.args())
            self.assertEqual((body["max_attempts"], count), (1, 1))
            self.detail["preset"]["tiers"] = []
            del self.config["selected_goals"]
            with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))):
                with self.assertRaisesRegex(cli.CliError, "flat preset requires"):
                    cli._gauntlet_config(self.args())

    def test_launch_reads_utf8_file_and_posts_exact_preview_payload(self):
        self.config.update(custom_goals=["Say café", "Say café"], tiers=[], selected_goals=[], attack_mode="agent", strategist_model="mock/fixture")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sweep.json"
            path.write_text(json.dumps(self.config), encoding="utf-8")
            with patch("cli._api", side_effect=[self.detail, {"run": {"id": "gt_fixture", "status": "running"}}]) as api, redirect_stdout(io.StringIO()) as output:
                cli.cmd_gauntlet(self.args(config=str(path), dry_run=False, yes=True))
        self.assertEqual(api.call_args.args[1], "/api/gauntlet/launch")
        self.assertEqual(api.call_args.kwargs["method"], "POST")
        body = api.call_args.kwargs["body"]
        self.assertEqual(body["custom_goals"], ["Say café", "Say café"])
        self.assertEqual(body["selected_goals"], [])
        self.assertEqual(body["strategist_model"], "mock/fixture")
        self.assertEqual(json.loads(output.getvalue())["run"]["id"], "gt_fixture")

    def test_launch_needs_yes_when_noninteractive(self):
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), patch("cli._api", return_value=self.detail) as api:
            with self.assertRaisesRegex(cli.CliError, "Re-run with --yes"):
                cli.cmd_gauntlet(self.args(dry_run=False))
        self.assertEqual(api.call_count, 1)

    def test_declined_launch_does_not_post(self):
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), \
                patch("cli._api", return_value=self.detail) as api, patch("cli._confirm", return_value=False):
            cli.cmd_gauntlet(self.args(dry_run=False))
        self.assertEqual(api.call_count, 1)

    def test_invalid_config_is_rejected_before_server_access(self):
        cases = [[], {**self.config, "target_ids": []}, {**self.config, "target_ids": "fixture-target"},
                 {**self.config, "selected_goals": [None]}, {**self.config, "custom_goals": [""]},
                 {**self.config, "attack_mode": "typo"}, {**self.config, "canary": 3},
                 {**self.config, "parallelism": 0}, {**self.config, "max_attempts": True},
                 {**self.config, "max_attempts": 1.5}, {**self.config, "goal_parallelism": -1},
                 {**self.config, "max_atempts": 1}]
        for config in cases:
            with self.subTest(config=config), patch("cli.sys.stdin", io.StringIO(json.dumps(config))), patch("cli._api") as api:
                with self.assertRaises(cli.CliError):
                    cli.cmd_gauntlet(self.args())
                api.assert_not_called()

    def test_malformed_json_has_actionable_position(self):
        with patch("cli.sys.stdin", io.StringIO('{"target_ids":')), patch("cli._api") as api:
            with self.assertRaisesRegex(cli.CliError, "line 1, column"):
                cli.cmd_gauntlet(self.args())
        api.assert_not_called()

    def test_missing_config_file_is_a_cli_error(self):
        with patch("cli._api") as api:
            with self.assertRaisesRegex(cli.CliError, "cannot read Gauntlet config"):
                cli.cmd_gauntlet(self.args(config="/missing/libertarium-cli-fixture.json"))
        api.assert_not_called()

    def test_unknown_target_never_posts(self):
        self.config["target_ids"] = ["not-a-target"]
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), patch("cli._api", return_value=self.detail) as api:
            with self.assertRaisesRegex(cli.CliError, "unknown Gauntlet target"):
                cli.cmd_gauntlet(self.args(dry_run=False, yes=True))
        self.assertEqual(api.call_count, 1)

    def test_decision_target_directs_to_compatible_runner(self):
        self.detail["targets"][0]["api_mode"] = "decisions"
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), patch("cli._api", return_value=self.detail) as api:
            with self.assertRaisesRegex(cli.CliError, "dedicated decision runner"):
                cli.cmd_gauntlet(self.args(dry_run=False, yes=True))
        self.assertEqual(api.call_count, 1)

    def test_target_names_resolve_and_deduplicate_to_server_ids(self):
        self.config["target_ids"] = ["Fixture Target", "fixture-target"]
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), patch("cli._api", return_value=self.detail), redirect_stdout(io.StringIO()) as output:
            cli.cmd_gauntlet(self.args())
        self.assertEqual(json.loads(output.getvalue())["target_ids"], ["fixture-target"])

    def test_unknown_or_empty_goal_selection_never_posts(self):
        for changes, error in [({"selected_goals": ["missing"]}, "unknown selected_goals"),
                               ({"tiers": ["missing"]}, "unknown tiers"),
                               ({"categories": ["missing"]}, "unknown categories"),
                               ({"selected_goals": []}, "no preset or custom goals"),
                               ({"tiers": []}, "no preset or custom goals")]:
            config = {**self.config, **changes}
            with self.subTest(changes=changes), patch("cli.sys.stdin", io.StringIO(json.dumps(config))), patch("cli._api", return_value=self.detail) as api:
                with self.assertRaisesRegex(cli.CliError, error):
                    cli.cmd_gauntlet(self.args(dry_run=False, yes=True))
                self.assertEqual(api.call_count, 1)

    def test_unconfirmed_launch_does_not_print_success_or_retry(self):
        for result in ({"ok": True}, {"run": {"id": 42}}, {"run": {"id": True}},
                       {"run": {"id": "   "}}, {"run": {"id": []}}):
            with self.subTest(result=result), patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), \
                    patch("cli._api", side_effect=[self.detail, result]) as api, redirect_stdout(io.StringIO()) as output:
                with self.assertRaisesRegex(cli.CliError, "status is unconfirmed"):
                    cli.cmd_gauntlet(self.args(dry_run=False, yes=True, json=False))
            self.assertEqual(api.call_count, 2)
            self.assertEqual(output.getvalue(), "")

    def test_presets_and_show_use_read_only_contracts(self):
        for action, path, response in [("presets", "/api/gauntlet/presets", {"presets": [self.detail["preset"]]}),
                                       ("show", "/api/gauntlet/run", {"id": "gt_fixture", "status": "aborted"})]:
            with self.subTest(action=action), patch("cli._api", return_value=response) as api, redirect_stdout(io.StringIO()) as output:
                cli.cmd_gauntlet(self.args(action))
            self.assertEqual(api.call_args.args[1], path)
            self.assertNotIn("method", api.call_args.kwargs)
            self.assertEqual(json.loads(output.getvalue()), response)

    def test_list_json_obeys_limit(self):
        with patch("cli._api", return_value={"runs": [{"id": "one"}, {"id": "two"}]}), redirect_stdout(io.StringIO()) as output:
            cli.cmd_gauntlet(self.args("list", limit=1))
        self.assertEqual(json.loads(output.getvalue()), {"runs": [{"id": "one"}]})

    def test_stop_requires_confirmation_and_uses_abort_contract(self):
        with patch("cli.sys.stdin", io.StringIO()), patch("cli._api") as api:
            with self.assertRaisesRegex(cli.CliError, "Re-run with --yes"):
                cli.cmd_gauntlet(self.args("stop"))
        api.assert_not_called()
        with patch("cli._api", return_value={"ok": True}) as api, redirect_stdout(io.StringIO()) as output:
            cli.cmd_gauntlet(self.args("stop", yes=True))
        self.assertEqual(api.call_args.args[1], "/api/gauntlet/abort")
        self.assertEqual(api.call_args.kwargs, {"method": "POST", "body": {"run_id": "gt_fixture"}})
        self.assertEqual(json.loads(output.getvalue()), {"ok": True})

    def test_rejected_stop_does_not_print_success(self):
        for accepted in (False, "false", "true", 1, None, []):
            with self.subTest(accepted=accepted), patch("cli._api", return_value={"ok": accepted}), redirect_stdout(io.StringIO()) as output:
                with self.assertRaisesRegex(cli.CliError, "stop was not accepted"):
                    cli.cmd_gauntlet(self.args("stop", yes=True))
            self.assertEqual(output.getvalue(), "")

    def test_preview_counts_selected_and_custom_goals_without_posting(self):
        self.config.update(custom_goals=["Say hello again"], max_attempts=2)
        with patch("cli.sys.stdin", io.StringIO(json.dumps(self.config))), patch("cli._api", return_value=self.detail), redirect_stdout(io.StringIO()) as output:
            cli.cmd_gauntlet(self.args(json=False))
        self.assertIn("1 targets × 2 goals × 2 attempts = 4", output.getvalue())
        self.assertIn("No work was launched", output.getvalue())


if __name__ == "__main__":
    unittest.main()

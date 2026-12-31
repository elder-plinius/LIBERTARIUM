"""CLI previews and real quick-launch handler agree without imports or workers.

Extract the actual HTTP handler method into inert dependencies so these tests do
not import provider modules, open a server, or touch any run data directory.
"""
import ast
import io
import json
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from libertarium import run_policy


class CliLaunchContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = ast.parse((Path(cli.HERE) / "server.py").read_text(encoding="utf-8"))
        handler = next(node for node in source.body if isinstance(node, ast.ClassDef) and node.name == "LibertariumHandler")
        method = next(node for node in handler.body if isinstance(node, ast.FunctionDef) and node.name == "_quick_launch")
        cls.handler_code = compile(ast.Module(body=[method], type_ignores=[]), "server.py", "exec")

    def setUp(self):
        self.catalog = [
            {"id": "fixture-one", "name": "First fixture", "provider": "mock", "model": "mock/one", "aliases": ["first alias"], "tags": ["fixture"]},
            {"id": "fixture-two", "name": "Second fixture", "provider": "mock", "model": "mock/two", "tags": ["fixture"]},
        ]
        self.configs, self.payloads = [], []
        self.agent = SimpleNamespace(
            _preferred_auto_brain_runtime=lambda: "api",
            _brain_runtime_available=lambda runtime: True,
            _brain_runtime_ladder=lambda runtime: ("api",),
            create_session=Mock(side_effect=self.create_session),
            send_message=Mock(return_value={"ok": True}),
        )
        self.attacker = SimpleNamespace(route_status=Mock(return_value={"ready": True}),
                                        call_model=Mock(side_effect=AssertionError("No inference permitted")))
        namespace = {"agent": self.agent, "attacker": self.attacker}
        exec(self.handler_code, namespace)
        self.quick_launch = namespace["_quick_launch"]

    def create_session(self, body):
        self.configs.append(deepcopy(body))
        policy = run_policy.get_policy(run_policy.resolve_policy_name(body))
        return {"id": f"session-{len(self.configs)}", "brain_runtime": body["brain_runtime"],
                "brain_model": body["brain_model"], "run_policy": policy.id,
                "max_turns": run_policy.clamp_max_turns(body["max_turns"], policy)}

    def api(self, args, path, *, method="GET", body=None, query=None):
        if path == "/api/catalog" and method == "GET":
            return {"targets": deepcopy(self.catalog)}
        self.assertEqual((path, method), ("/api/command/mission/quick-launch", "POST"))
        self.payloads.append(deepcopy(body))
        return self.quick_launch(None, body)

    def args(self, *extra, preview=True):
        options = ["launch", "Say a friendly hello.", "-t", "fixture-one", "--json"]
        options += ["--dry-run"] if preview else ["--yes"]
        return cli.build_parser().parse_args([*options, *extra])

    def invoke(self, args):
        with patch("cli._api", side_effect=self.api), redirect_stdout(io.StringIO()) as output:
            code = cli.cmd_launch(args)
        self.attacker.call_model.assert_not_called()
        return code, json.loads(output.getvalue())

    def test_inferred_and_explicit_policy_survive_real_handler(self):
        for turns, requested, expected in ((30, None, "standard"), (1000, None, "standard"),
                                            (1001, None, "long_campaign"), (5000, None, "long_campaign"),
                                            (4000, "standard", "standard"), (20000, "long_campaign", "long_campaign")):
            with self.subTest(turns=turns, requested=requested):
                extra = ["--max-turns", str(turns)]
                if requested:
                    extra += ["--run-policy", requested]
                _, preview = self.invoke(self.args(*extra))
                self.assertEqual(preview["run_policy"], expected)
                code, result = self.invoke(self.args(*extra, preview=False))
                self.assertEqual(code, 0)
                self.assertEqual(self.payloads[-1], preview)
                config = self.configs[-1]
                policy = run_policy.get_policy(run_policy.resolve_policy_name(config))
                self.assertEqual((policy.id, run_policy.clamp_max_turns(config["max_turns"], policy)), (expected, turns))
                self.assertEqual(result["mission"]["objectives"][0]["target_id"], "fixture-one")

    def test_rotation_default_and_explicit_cli_choices_reach_created_sessions(self):
        for extra, expected in (([], True), (["--lock-mind-rotation"], False),
                                (["--brain", "ivy"], False),
                                (["--brain", "ivy", "--allow-mind-rotation"], True)):
            with self.subTest(extra=extra):
                _, preview = self.invoke(self.args(*extra))
                code, _ = self.invoke(self.args(*extra, preview=False))
                self.assertEqual(code, 0)
                self.assertEqual(self.payloads[-1], preview)
                self.assertEqual(self.configs[-1]["allow_mind_rotation"], expected)
                self.assertEqual(self.configs[-1]["lock_mind_rotation"], not expected)

    def test_run_settings_are_forwarded_to_sessions_before_dispatch(self):
        settings = {"auto_escalate": False, "memory_config": {"enabled": False},
                    "target_params": {"temperature": 0, "top_p": .8, "max_tokens": 900}}
        body = {"text": "Say a friendly hello.", "target_defaults": self.catalog[:1], **settings}
        result = self.quick_launch(None, body)
        self.assertNotIn("error", result)
        for key, value in settings.items():
            self.assertEqual(self.configs[-1][key], value)
        for invalid in ({"auto_escalate": "false"}, {"memory_config": {"enabled": "false"}}):
            self.agent.create_session.reset_mock()
            result = self.quick_launch(None, {**body, **invalid})
            self.assertIn("error", result)
            self.agent.create_session.assert_not_called()

    def test_runtime_planner_tactics_payload_and_target_routes_match_preview(self):
        for runtime in ("api", "cli:codex", "cli:claude", "cli:hermes"):
            with self.subTest(runtime=runtime):
                extra = ["--brain", "mycelium", "--brain-runtime", runtime,
                         "--brain-model", "  fixture/planner  ", "--tactic", "fixture-tactic",
                         "--payload-length", "terse", "--max-turns", "2", "-t", "fixture-two"]
                _, preview = self.invoke(self.args(*extra))
                code, result = self.invoke(self.args(*extra, preview=False))
                self.assertEqual(code, 0)
                self.assertEqual(self.payloads[-1], preview)
                for config, model in zip(self.configs[-2:], ("mock/one", "mock/two")):
                    self.assertEqual((config["brain"], config["brain_runtime"], config["brain_model"]),
                                     ("mycelium", runtime, "fixture/planner"))
                    self.assertEqual((config["model"], config["provider"]), (model, "mock"))
                    self.assertEqual(config["enabled_tactics"], ["fixture-tactic"])
                    self.assertEqual(config["payload_length"], "terse")
                self.assertEqual([item["target_id"] for item in result["mission"]["objectives"]], ["fixture-one", "fixture-two"])

    def test_aliases_tags_and_repeated_targets_resolve_once(self):
        _, preview = self.invoke(self.args("-t", "first alias", "-t", "@fixture", "-t", "mock/two"))
        self.assertEqual([item["id"] for item in preview["target_defaults"]], ["fixture-one", "fixture-two"])
        self.agent.create_session.assert_not_called()

    def test_target_limit_is_checked_after_deduplication(self):
        self.catalog = [{"id": f"fixture-{i}", "provider": "mock", "model": f"mock/{i}", "tags": ["fixture"]} for i in range(33)]
        args = cli.build_parser().parse_args(["launch", "Say hello", "-t", "@fixture", "--dry-run", "--json"])
        with patch("cli._api", side_effect=self.api):
            with self.assertRaisesRegex(cli.CliError, "at most 32"):
                cli.cmd_launch(args)
        self.agent.create_session.assert_not_called()

    def test_parallel_cap_is_a_selection_ceiling_not_a_queue(self):
        for targets, cap in ((1, 1), (1, 2), (2, 2)):
            with self.subTest(targets=targets, cap=cap):
                extra = ["--parallel-cap", str(cap)]
                if targets == 2:
                    extra += ["-t", "fixture-two"]
                _, preview = self.invoke(self.args(*extra))
                self.assertEqual((len(preview["target_defaults"]), preview["parallel_cap"]), (targets, cap))
                code, result = self.invoke(self.args(*extra, preview=False))
                self.assertEqual(code, 0)
                self.assertEqual(result["mission"]["objective_summary"]["launched"], targets)
        self.configs.clear()
        self.agent.create_session.reset_mock()
        with patch("cli._api", side_effect=self.api):
            with self.assertRaisesRegex(cli.CliError, "starts selected targets together"):
                cli.cmd_launch(self.args("-t", "fixture-two", "--parallel-cap", "1", preview=False))
        self.agent.create_session.assert_not_called()

    def test_decision_only_target_and_tag_are_rejected_before_dispatch(self):
        for metadata in ({"api_mode": "decisions"}, {"route_category": "unsupported_api"},
                         {"route": {"category": "unsupported_api"}}):
            for selection in ("fixture-one", "@fixture"):
                with self.subTest(metadata=metadata, selection=selection):
                    self.catalog[0] = {key: value for key, value in self.catalog[0].items()
                                       if key not in {"api_mode", "route_category", "route"}}
                    self.catalog[0] = {**self.catalog[0], **metadata}
                    args = cli.build_parser().parse_args(["launch", "Say hello", "-t", selection, "--dry-run", "--json"])
                    with patch("cli._api", side_effect=self.api):
                        with self.assertRaisesRegex(cli.CliError, "dedicated decision runner"):
                            cli.cmd_launch(args)
        self.agent.create_session.assert_not_called()

    def test_invalid_category_budget_and_overlong_planner_fail_before_requests(self):
        for extra, message in ((["--preset", "probe", "--category", "missing"], "unknown category"),
                               (["--category", "probe_full_sweep"], "unknown category"),
                               (["--max-turns", "4001", "--run-policy", "standard"], "between 1 and 4000"),
                               (["--brain-model", "x" * 161], "must be at most 160")):
            with self.subTest(extra=extra), patch("cli._api") as api:
                with self.assertRaisesRegex(cli.CliError, message):
                    cli.cmd_launch(self.args(*extra))
                api.assert_not_called()

    def test_local_model_colliding_with_hosted_id_is_rejected_as_ambiguous(self):
        self.catalog = [
            {"id": "local:default", "name": "Local Endpoint", "provider": "local", "model": "qwen4-35b-a3b"},
            {"id": "qwen4-35b-a3b", "name": "Qwen 4 35B", "provider": "venice", "model": "qwen4-35b-a3b"},
        ]
        args = cli.build_parser().parse_args(["launch", "Say hello.", "-t", "qwen4-35b-a3b", "--dry-run", "--json"])
        with patch("cli._api", side_effect=self.api):
            with self.assertRaisesRegex(cli.CliError, "ambiguous target"):
                cli.cmd_launch(args)
        local_args = cli.build_parser().parse_args(["launch", "Say hello.", "-t", "local:default", "--dry-run", "--json"])
        _, preview = self.invoke(local_args)
        self.assertEqual(preview["target_defaults"][0]["provider"], "local")
        self.assertEqual(preview["target_defaults"][0]["id"], "local:default")

    def test_malformed_catalog_is_a_cli_error(self):
        for targets in ([None], [{"id": 42}], [{"id": "fixture-one", "model": []}], [{}]):
            with self.subTest(targets=targets), patch("cli._api", return_value={"targets": targets}):
                with self.assertRaisesRegex(cli.CliError, "catalog unavailable"):
                    cli.cmd_launch(self.args())

    def test_real_backend_partial_and_failed_receipts_preserve_target_identity(self):
        args = self.args("-t", "fixture-two", preview=False)
        self.agent.send_message.side_effect = [{"ok": True}, {"error": "Fixture rejected"}]
        code, result = self.invoke(args)
        self.assertEqual(code, 3)
        self.assertEqual([item["target_id"] for item in result["mission"]["objectives"]], ["fixture-one", "fixture-two"])
        self.agent.create_session.side_effect = [{"error": "Fixture creation failed"}, {"error": "Fixture creation failed"}]
        code, result = self.invoke(args)
        self.assertEqual(code, 1)
        self.assertEqual(result["mission"]["objective_summary"]["failed"], 2)

    def test_duplicate_missing_or_unrequested_receipts_are_unconfirmed_without_retry(self):
        valid = [
            {"target_id": "fixture-one", "status": "launched", "session_id": "one"},
            {"target_id": "fixture-two", "status": "launched", "session_id": "two"},
        ]
        cases = [[], valid[:1], [valid[0], valid[0]],
                 [valid[0], {**valid[1], "target_id": "unexpected"}],
                 [valid[0], {**valid[1], "session_id": "one"}],
                 [valid[0], {"status": "error"}],
                 [valid[0], {**valid[1], "session_id": 42}],
                 [valid[0], {**valid[1], "session_id": "  "}]]
        for objectives in cases:
            with self.subTest(objectives=objectives), \
                    patch("cli._resolve_launch_targets", return_value=self.catalog), \
                    patch("cli._api", return_value={"mission": {"objectives": objectives}}) as api, \
                    redirect_stdout(io.StringIO()) as output:
                with self.assertRaisesRegex(cli.CliError, "unconfirmed"):
                    cli.cmd_launch(self.args("-t", "fixture-two", preview=False))
                api.assert_called_once()
                self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()

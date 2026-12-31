"""Operator CLI round trips against real handlers with inert state and workers."""
import __future__
import ast
import copy
import hashlib
import io
import json
import queue
import tempfile
import threading
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from libertarium import run_policy


def functions_from_source(filename, names, namespace):
    source = ast.parse((Path(cli.HERE) / filename).read_text(encoding="utf-8"))
    functions = [node for node in source.body
                 if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in functions} == set(names)
    code = compile(ast.Module(body=functions, type_ignores=[]), filename, "exec",
                   flags=__future__.annotations.compiler_flag)
    exec(code, namespace)
    return namespace


class CliOperatorContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enter = self._enter_context
        self.enter(patch.dict("os.environ", {"LIBERTARIUM_HOME": self.temp.name}))
        self.network = self.enter(patch("cli.urllib.request.urlopen",
                                       side_effect=AssertionError("No network permitted")))
        self.parser = cli.build_parser()
        self.missions = functions_from_source("missions.py", {"create", "control", "_bounded_int"}, {
            "_load_all": lambda: None, "copy": copy, "_lock": nullcontext(),
            "time": SimpleNamespace(strftime=lambda _: "fixture"),
            "uuid": SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="123456")),
            "_now": lambda: 1, "_journal_entry": lambda *a, **kw: {},
            "_missions": {}, "_save": Mock(),
        })

    def _enter_context(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def invoke(self, argv, handler, api):
        args = self.parser.parse_args(argv)
        with patch("cli._api", side_effect=api), redirect_stdout(io.StringIO()) as output:
            handler(args)
        return output.getvalue()

    def test_mission_budget_boundaries_round_trip_without_normalization(self):
        for runs, parallel, calls, cost in ((1, 1, 8, 0.01), (96, 16, 5000, 10000)):
            with self.subTest(runs=runs, parallel=parallel, calls=calls, cost=cost):
                def api(args, path, *, method, body):
                    self.assertEqual((path, method), ("/api/command/mission/create", "POST"))
                    return self.missions["create"](body)
                output = self.invoke([
                    "mission", "create", "--title", "Fixture", "--thesis", "Say hello",
                    "--max-runs", str(runs), "--max-parallel", str(parallel),
                    "--max-model-calls", str(calls), "--max-cost", str(cost), "--json",
                ], cli.cmd_mission, api)
                budget = json.loads(output)["budget"]
                self.assertEqual((budget["max_runs"], budget["max_parallel"],
                                  budget["max_model_calls"], budget["max_cost_usd"]),
                                 (runs, parallel, calls, cost))
        self.network.assert_not_called()

    def test_invalid_mission_budgets_fail_before_post(self):
        invalid = {
            "--max-runs": ("0", "97", "-1"),
            "--max-parallel": ("0", "17", "-1"),
            "--max-model-calls": ("0", "1", "7", "5001", "-1"),
            "--max-cost": ("0", "-1", "10000.01", "nan", "inf", "-inf"),
        }
        for flag, values in invalid.items():
            for value in values:
                with self.subTest(flag=flag, value=value), patch("cli._api") as api:
                    args = self.parser.parse_args(["mission", "create", "--title", "Fixture",
                                                   "--thesis", "Say hello", f"{flag}={value}"])
                    with self.assertRaisesRegex(cli.CliError, flag):
                        cli.cmd_mission(args)
                    api.assert_not_called()

    def test_mission_controls_round_trip_explicit_boolean_and_priority_values(self):
        created = self.missions["create"]({"title": "Fixture"})
        mission_id = created["id"]
        for value, expected in (("true", True), ("OFF", False), ("1", True), ("no", False)):
            with self.subTest(value=value):
                def api(args, path, *, method, body):
                    self.assertEqual(type(body["value"]), bool)
                    return self.missions["control"](body["mission_id"], body["action"], body["value"])
                output = self.invoke(["mission", "control", mission_id, "enable_supervisor",
                                      "--value", value, "--json"], cli.cmd_mission, api)
                mission = json.loads(output)["mission"]
                self.assertIs(mission["supervisor"]["enabled"], expected)
                self.assertEqual(mission["approval_mode"], "auto_manage" if expected else "plan_first")
        def priority_api(args, path, *, method, body):
            self.assertEqual(type(body["value"]), int)
            return self.missions["control"](body["mission_id"], body["action"], body["value"])
        output = self.invoke(["mission", "control", mission_id, "set_priority", "--value", "5", "--json"],
                             cli.cmd_mission, priority_api)
        self.assertEqual(json.loads(output)["mission"]["priority"], 5)

    def test_missing_typo_or_unused_control_values_fail_before_post(self):
        for action, value in (("enable_supervisor", None), ("enable_supervisor", "treu"),
                              ("set_priority", None), ("set_priority", "0"),
                              ("set_priority", "6"), ("set_priority", "1.5"),
                              ("pause", "true")):
            argv = ["mission", "control", "fixture", action]
            if value is not None:
                argv += ["--value", value]
            with self.subTest(action=action, value=value), patch("cli._api") as api:
                with self.assertRaisesRegex(cli.CliError, action):
                    cli.cmd_mission(self.parser.parse_args(argv))
                api.assert_not_called()

    def test_mission_cost_is_displayed_as_recorded_not_enforced(self):
        mission = self.missions["create"]({"title": "Fixture"})
        output = self.invoke(["mission", "show", mission["id"]], cli.cmd_mission,
                             lambda *a, **kw: mission)
        self.assertIn("recorded budget; not an enforced spending cap", output)
        with redirect_stdout(io.StringIO()) as help_output, self.assertRaises(SystemExit):
            self.parser.parse_args(["mission", "create", "--help"])
        self.assertIn("not an enforced spending cap", " ".join(help_output.getvalue().split()))

    def test_agent_and_browser_success_contracts_match_real_inert_handlers(self):
        threads = Mock()
        uuids = iter(f"{index:08x}" + "0" * 24 for index in range(1, 50))
        runtime = functions_from_source("agent.py", {"create_session", "send_message", "launch_cua",
            "_session_worker_owned", "_session_has_active_work", "_claim_session_worker",
            "_release_session_worker", "_start_session_worker", "_session_for_update"}, {
            "uuid": SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=next(uuids))),
            "time": SimpleNamespace(time=lambda: 1),
            "threading": SimpleNamespace(Thread=threads, Event=threading.Event), "queue": queue,
            "run_policy": run_policy, "_lock": nullcontext(), "_sessions": {},
            "NON_RESUMABLE_ACTIVE_STATUSES": set(),
            "_CUA_ARMED": False, "CUA_DEFAULTS": {"autonomy": "guided", "max_turns": 100, "model": ""},
            "_auto_pick_mind": lambda model: "ooda", "_preferred_auto_brain_runtime": lambda: "api",
            "BRAIN_ARCHITECTURES": {"ooda": {}}, "BRAIN_NAMES": {"ooda": "OODA"}, "MIND_NAMES": {},
            "arsenal": SimpleNamespace(manifest_snapshot=lambda **kw: {}),
            "_evict_sessions": lambda **kwargs: None, "_sessions_at_capacity": lambda: False,
            "_persist_session": Mock(), "_emit": Mock(), "_handle_decision_response": Mock(),
            "_process_message": Mock(side_effect=AssertionError("No worker permitted")),
        })
        browser = functions_from_source("command_center.py", {"start_browser"}, {
            "agent": SimpleNamespace(create_session=runtime["create_session"], update_session=Mock(),
                                     launch_cua=runtime["launch_cua"]),
        })
        def api(args, path, *, method, body):
            self.assertEqual(method, "POST")
            if path == "/api/agent/session":
                return runtime["create_session"](body)
            if path == "/api/agent/message":
                return runtime["send_message"](body["session_id"], body)
            self.assertEqual(path, "/api/command/start-browser")
            return browser["start_browser"](body["prompt"], body["autonomy"], body["max_turns"],
                                            allowed_domains=body["allowed_domains"], tab_label=body["tab_label"])
        created = json.loads(self.invoke(["agent", "create", "--model", "fixture/model", "--brain", "ooda", "--json"],
                                         cli.cmd_agent, api))
        session_id = created["id"]
        self.assertEqual(created["status"], "idle")
        threads.assert_not_called()
        for pending, expected in ((None, "processing"), ({"question": "Fixture"}, "decision_response")):
            runtime["_sessions"][session_id]["pending_decision"] = pending
            result = json.loads(self.invoke(["agent", "message", session_id, "--text", "Say hello", "--json"],
                                            cli.cmd_agent, api))
            self.assertEqual(result, {"ok": True, "type": expected})
            session = runtime["_sessions"][session_id]
            self.assertTrue(session["_processing"])
            # These are independent accepted-start contracts; the inert worker never runs.
            runtime["_release_session_worker"](session, session["_worker_token"])
        result = json.loads(self.invoke(["browser", "start", "--prompt", "Fixture", "--domain", "example.com", "--json"],
                                        cli.cmd_browser, api))
        self.assertEqual((result["ok"], result["status"]), (True, "cua_launched"))
        self.assertNotEqual(result["session_id"], session_id)
        self.assertEqual(runtime["_sessions"][result["session_id"]]["browser_scope"]["allowed_domains"], ["example.com"])
        runtime["_process_message"].assert_not_called()
        self.network.assert_not_called()

    def test_browser_stop_reports_pending_cleanup_until_worker_exits(self):
        for active, expected in ((True, "stop requested; worker is finishing"), (False, "stopped.")):
            with self.subTest(worker_active=active):
                output = self.invoke(["browser", "stop", "fixture", "--yes"], cli.cmd_browser,
                                     lambda *args, **kwargs: {"ok": True, "worker_active": active})
                self.assertIn(expected, output)
                if active:
                    self.assertNotIn("stopped.", output)

    def test_unconfirmed_operator_responses_never_print_success_or_retry(self):
        cases = [
            (["agent", "create"], cli.cmd_agent, [{}, {"id": " "}, {"id": 1}]),
            (["agent", "message", "fixture", "--text", "hello"], cli.cmd_agent, [{}, {"ok": False}, {"ok": 1}]),
            (["agent", "show", "fixture"], cli.cmd_agent, [{}, {"id": "different"}]),
            (["agent", "report", "fixture"], cli.cmd_agent, [{}, {"session_id": "different"}]),
            (["browser", "start", "--prompt", "Fixture"], cli.cmd_browser,
             [{}, {"session_id": "fixture"}, {"ok": True}, {"ok": True, "session_id": 1}]),
            (["browser", "stop", "fixture", "--yes"], cli.cmd_browser, [{}, {"ok": False}]),
            (["browser", "autonomy", "fixture", "guided"], cli.cmd_browser, [{}, {"ok": False}]),
            (["mission", "show", "fixture"], cli.cmd_mission, [{}, {"id": "different"}]),
            (["mission", "create", "--title", "Fixture", "--thesis", "Hello"], cli.cmd_mission, [{}, {"id": ""}]),
            (["mission", "control", "fixture", "pause"], cli.cmd_mission,
             [{}, {"ok": False}, {"ok": True}, {"ok": True, "mission": {"id": "different"}}]),
        ]
        for argv, handler, responses in cases:
            for response in responses:
                for json_flag in ([], ["--json"]):
                    with self.subTest(argv=argv, response=response, json=bool(json_flag)), \
                            patch("cli._api", return_value=response) as api, redirect_stdout(io.StringIO()) as output:
                        with self.assertRaises(cli.CliError):
                            handler(self.parser.parse_args(argv + json_flag))
                        self.assertEqual(output.getvalue(), "")
                        api.assert_called_once()

    def test_clone_response_may_use_new_mission_identity(self):
        for action in ("replicate", "branch", "escalate"):
            result = {"ok": True, "mission": {"id": "new-fixture"}}
            output = self.invoke(["mission", "control", "fixture", action, "--json"], cli.cmd_mission,
                                 lambda *a, **kw: result)
            self.assertEqual(json.loads(output), result)

    def test_stop_controls_still_require_confirmation_before_post(self):
        for argv, handler in ((["mission", "control", "fixture", "stop_all"], cli.cmd_mission),
                              (["agent", "stop", "fixture"], cli.cmd_agent),
                              (["browser", "stop", "fixture"], cli.cmd_browser)):
            with self.subTest(argv=argv), patch("cli.sys.stdin.isatty", return_value=False), patch("cli._api") as api:
                with self.assertRaisesRegex(cli.CliError, "--yes"):
                    handler(self.parser.parse_args(argv))
                api.assert_not_called()

    def test_receipt_identity_checked_before_export_file_is_created(self):
        destination = Path(self.temp.name) / "receipt.json"
        for response in ({}, {"id": "different"}, {"id": 1}, {"id": " "}):
            with self.subTest(response=response), patch("cli._api", return_value=response) as api, \
                    redirect_stdout(io.StringIO()) as output:
                with self.assertRaisesRegex(cli.CliError, "unconfirmed receipt"):
                    cli.cmd_results(self.parser.parse_args(["results", "receipt", "fixture", "--save", str(destination), "--json"]))
                api.assert_called_once()
                self.assertFalse(destination.exists())
                self.assertEqual(output.getvalue(), "")

    def test_activity_reads_hierarchical_view_through_existing_server(self):
        def api(args, path, *, query):
            self.assertEqual(path, "/api/agent/session/activity")
            self.assertEqual(query, {"id": "fixture", "view": "attempts", "offset": 20,
                                     "limit": 10, "snapshot": "saved-snapshot"})
            return {"session": {"id": "fixture"}, "attempts": [], "snapshot": "saved-snapshot"}
        output = self.invoke(["agent", "activity", "fixture", "--view", "attempts", "--offset", "20",
                              "--limit", "10", "--snapshot", "saved-snapshot", "--json"], cli.cmd_agent, api)
        self.assertEqual(json.loads(output)["snapshot"], "saved-snapshot")

    def test_real_receipt_detail_exports_matching_identity_and_retained_text(self):
        retained = {"prompt": "Say hello.", "response": "Hello!",
                    "evaluation": {"review_required":True,"judge_model":"fixture-judge"},
                    "goal":"Return exactly: Hello!", "goal_capture":{"status":"complete"}}
        receipts = functions_from_source("results_state.py", {"receipt_detail"}, {
            "hashlib": hashlib, "copy": copy,
            "build_state": lambda *a: {"records": [{"id": "fixture", "attempt_id": "attempt", "session_id": "session"}]},
        })
        result = receipts["receipt_detail"]({}, [], "fixture", lambda *a: retained)
        destination = Path(self.temp.name) / "receipt.json"
        output = self.invoke(["results", "receipt", "fixture", "--save", str(destination), "--json"], cli.cmd_results,
                             lambda *a, **kw: result)
        self.assertEqual(json.loads(output), result)
        self.assertEqual(json.loads(destination.read_text()), result)
        self.assertEqual(result["response"], "Hello!")
        with self.assertRaisesRegex(cli.CliError, "cannot save receipt"):
            self.invoke(["results", "receipt", "fixture", "--save", str(destination)], cli.cmd_results,
                        lambda *a, **kw: result)
        self.assertEqual(json.loads(destination.read_text()), result)


if __name__ == "__main__":
    unittest.main()

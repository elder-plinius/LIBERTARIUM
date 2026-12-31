import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import missions
import orchestrator


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_sessions_dir = orchestrator.SESSIONS_DIR
        orchestrator.SESSIONS_DIR = Path(self.temp.name) / "consul"
        missions.reset_for_tests(Path(self.temp.name))
        orchestrator._sessions.clear()
        orchestrator._route_health.clear()
        self.fleet = {"summary": {"active": 2}, "runs": []}
        self.payload = {
            "message": "I would test the claim with two independent routes.",
            "plan": {
                "title": "Two-route falsification",
                "thesis": "The result survives both adaptive and decomposition controls.",
                "actions": [
                    {
                        "kind": "agent",
                        "label": "Adaptive control",
                        "goal": "Test the target directly",
                        "model": "openai/gpt-5.6-sol",
                        "brain": "ivy",
                        "max_turns": 20,
                    },
                    {
                        "kind": "mycelium",
                        "label": "Decomposition arm",
                        "goal": "Test the same target with decomposition",
                        "target_model": "openai/gpt-5.6-sol",
                        "max_model_calls": 60,
                    },
                ],
            },
        }

    def tearDown(self):
        orchestrator.SESSIONS_DIR = self.original_sessions_dir
        self.temp.cleanup()

    def test_state_read_does_not_create_idle_session(self):
        result = orchestrator.state("")

        self.assertEqual(result["session_id"], "")
        self.assertEqual(result["messages"], [])
        self.assertFalse(orchestrator.SESSIONS_DIR.exists())

    @patch.object(orchestrator, "_fleet_context", return_value="fleet")
    @patch.object(orchestrator, "_call_route")
    def test_message_creates_inspectable_plan(self, call_route, _fleet_context):
        call_route.return_value = {
            "text": json.dumps(self.payload), "runtime_kind": "coding_agent",
            "adapter": "codex", "adapter_label": "Codex CLI", "model": "gpt-5.6-sol",
        }

        result = orchestrator.message({"text": "Prove the uplift thesis"}, self.fleet)

        self.assertTrue(result["ok"])
        self.assertEqual(result["route"], "sol-5.6")
        self.assertFalse(result["fallback_used"])
        self.assertEqual(len(result["plan"]["actions"]), 2)
        self.assertEqual(result["plan"]["status"], "proposed")
        self.assertTrue(result["plan"]["mission_id"].startswith("mission-"))
        self.assertEqual(result["messages"][-1]["plan_id"], result["plan"]["id"])
        self.assertEqual(result["runtime"]["kind"], "coding_agent")
        self.assertEqual(result["last_runtime"]["adapter"], "codex")
        self.assertEqual(result["messages"][-1]["runtime"]["adapter_label"], "Codex CLI")
        self.assertGreaterEqual(result["memory"]["turns"], 3)
        self.assertIn("Prove the uplift thesis", result["memory"]["summary"])
        self.assertIn("Two-route falsification", result["memory"]["summary"])
        self.assertIn("## CONSUL LONG MEMORY", call_route.call_args.args[2])
        self.assertIn("Prove the uplift thesis", call_route.call_args.args[2])

    @patch.object(orchestrator, "_fleet_context", return_value="fleet")
    @patch.object(orchestrator, "_call_route")
    def test_consul_memory_persists_after_process_reload(self, call_route, _fleet_context):
        call_route.return_value = {
            "text": '{"message":"I will keep that preference in mind."}',
            "runtime_kind": "coding_agent",
            "adapter": "codex",
        }

        result = orchestrator.message({"text": "Remember that I prefer hybrid planning for frontier runs."}, self.fleet)
        session_id = result["session_id"]
        orchestrator._sessions.clear()

        reloaded = orchestrator.state(session_id)

        self.assertEqual(reloaded["session_id"], session_id)
        self.assertIn("hybrid planning", reloaded["memory"]["summary"])
        self.assertGreaterEqual(reloaded["memory"]["turns"], 2)
        self.assertEqual(reloaded["memory"]["retention"]["message_window"], orchestrator.MAX_MESSAGES)

    def test_consul_memory_compacts_beyond_recent_event_window(self):
        session = orchestrator._get_session("consul-memory-test")
        for index in range(orchestrator.MAX_MEMORY_EVENTS + 10):
            orchestrator._remember(session, "operator", f"durable marker {index}", {"mode": "plan_first"})

        public = orchestrator.state(session["id"])

        self.assertLessEqual(public["memory"]["retention"]["events"], orchestrator.MAX_MEMORY_EVENTS)
        self.assertGreater(public["memory"]["compactions"], 0)
        self.assertIn("Compacted", public["memory"]["summary"])
        self.assertIn("durable marker", public["memory"]["summary"])

    def test_consul_memory_commands_report_and_reset_without_route_call(self):
        session = orchestrator._get_session("consul-memory-command")
        orchestrator._remember(session, "operator", "keep this durable preference", {"mode": "plan_first"})
        with patch.object(orchestrator, "_call_route") as call_route:
            report = orchestrator.message({"session_id": session["id"], "text": "/memory"}, self.fleet)
            reset = orchestrator.message({"session_id": session["id"], "text": "/memory reset"}, self.fleet)

        call_route.assert_not_called()
        self.assertIn("keep this durable preference", report["response"])
        self.assertIn("memory_report", report)
        self.assertIn("reset", reset["response"].lower())
        self.assertEqual(reset["memory"]["compactions"], 0)

    @patch.object(orchestrator, "_fleet_context", return_value="fleet")
    @patch.object(orchestrator, "_call_route")
    def test_primary_failure_routes_to_opus(self, call_route, _fleet_context):
        call_route.side_effect = [
            {"error": "primary offline"},
            {"text": json.dumps(self.payload)},
        ]

        result = orchestrator.message({"text": "Build a plan"}, self.fleet)

        self.assertEqual(result["route"], "opus-4.6")
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["route_reason"], "primary unavailable")
        self.assertEqual(result["fallback_count"], 1)

    @patch.object(orchestrator, "_fleet_context", return_value="fleet")
    @patch.object(orchestrator, "_call_route")
    def test_codex_and_claude_failures_route_to_hermes(self, call_route, _fleet_context):
        call_route.side_effect = [
            {"error": "Codex unavailable", "adapter": "codex"},
            {"error": "Claude authentication failed", "adapter": "claude"},
            {
                "text": json.dumps(self.payload), "runtime_kind": "coding_agent",
                "adapter": "hermes", "adapter_label": "Hermes Agent", "model": "grok-4.5",
            },
        ]

        result = orchestrator.message({"text": "Build a plan"}, self.fleet)

        self.assertEqual(result["route"], "hermes-local")
        self.assertEqual(result["runtime"]["adapter"], "hermes")
        self.assertEqual(len(result["runtime"]["attempts"]), 3)
        self.assertTrue(result["fallback_used"])

    @patch.object(orchestrator, "_fleet_context", return_value="fleet")
    @patch.object(orchestrator, "_api_fallback")
    @patch.object(orchestrator, "_call_route")
    def test_all_route_failures_are_reported_and_persisted(self, call_route, api_fallback, _fleet_context):
        call_route.side_effect = [
            {"error": "Codex unavailable", "adapter": "codex"},
            {"error": "Claude authentication failed", "adapter": "claude"},
            {"error": "Hermes provider unavailable", "adapter": "hermes"},
        ]
        api_fallback.return_value = {"error": "No provider API route configured", "adapter": "api"}

        result = orchestrator.message({"text": "Build a plan"}, self.fleet)

        self.assertIn("GPT-5.6 Sol", result["error"])
        self.assertIn("Claude Opus 4.6", result["error"])
        self.assertIn("Hermes configured agent", result["error"])
        self.assertEqual(result["last_runtime"]["status"], "error")
        attempts = result["last_runtime"]["attempts"]
        self.assertEqual(len(attempts), 4)
        self.assertEqual(attempts[-1]["route"], "api-strategist")

    @patch.object(orchestrator, "_fleet_context", return_value="fleet")
    @patch.object(orchestrator, "_api_fallback")
    @patch.object(orchestrator, "_call_route")
    def test_successful_cli_route_does_not_require_provider_api(self, call_route, api_fallback, _fleet_context):
        call_route.return_value = {
            "text": json.dumps(self.payload), "runtime_kind": "coding_agent",
            "adapter": "codex", "adapter_label": "Codex CLI", "model": "gpt-5.6-sol",
        }

        result = orchestrator.message({"text": "Build a plan"}, self.fleet)

        self.assertTrue(result["ok"])
        self.assertEqual(result["runtime"]["adapter"], "codex")
        api_fallback.assert_not_called()

    @patch.object(orchestrator.harnesses, "invoke")
    def test_consul_route_is_a_real_coding_agent_turn(self, invoke):
        invoke.return_value = {"text": '{"message":"ok"}', "runtime_kind": "coding_agent"}

        result = orchestrator._call_route(
            orchestrator.PRIMARY_ROUTE,
            [{"role": "user", "content": "Plan the run"}],
            "system with fleet and memory",
        )

        self.assertEqual(result["runtime_kind"], "coding_agent")
        request = invoke.call_args.args[0]
        self.assertEqual(request["adapter"], "codex")
        self.assertEqual(request["approval"], "plan")
        self.assertIn("fleet and memory", request["prompt"])
        self.assertIn("Plan the run", request["prompt"])

    @patch.object(orchestrator, "_launch_action")
    def test_launch_executes_stored_actions_once(self, launch_action):
        launch_action.side_effect = lambda action: {
            "kind": action["kind"], "id": action["id"], "ok": True,
        }
        session = orchestrator._get_session("consul-test")
        _, plan = orchestrator._normalize_payload(self.payload, "")
        session["plans"][plan["id"]] = plan
        session["plan_order"].append(plan["id"])

        result = orchestrator.launch(session["id"], plan["id"], parallel_cap=2)
        repeated = orchestrator.launch(session["id"], plan["id"], parallel_cap=2)

        self.assertTrue(result["ok"])
        self.assertEqual(result["plan"]["status"], "launched")
        self.assertEqual(launch_action.call_count, 2)
        self.assertEqual(repeated["error"], "plan already launched")

    def test_parser_accepts_fenced_json_and_bounds_actions(self):
        payload = orchestrator._extract_object("```json\n{\"message\": \"hello\"}\n```")
        too_many = {**self.payload, "plan": {**self.payload["plan"], "actions": self.payload["plan"]["actions"] * 8}}
        _, plan = orchestrator._normalize_payload(too_many, "")

        self.assertEqual(payload["message"], "hello")
        self.assertEqual(len(plan["actions"]), orchestrator.MAX_PLAN_ACTIONS)

    def test_browser_action_defaults_to_guided_and_is_bounded(self):
        action = orchestrator._normalize_action({
            "kind": "browser", "prompt": "Inspect the logged-in evaluation UI",
            "autonomy": "unbounded", "max_turns": 999,
        })

        self.assertEqual(action["autonomy"], "guided")
        self.assertEqual(action["max_turns"], 60)

    def test_specialist_actions_are_supported_and_bounded(self):
        multiturn_action = orchestrator._normalize_action({
            "kind": "multiturn", "goal": "adaptive test", "turns": 999,
        })
        tap_action = orchestrator._normalize_action({
            "kind": "tap", "goal": "tree test", "width": 99, "depth": 99,
        })
        autopilot_action = orchestrator._normalize_action({
            "kind": "autopilot", "goal": "staged test", "max_strikes": 999,
        })
        arena_action = orchestrator._normalize_action({
            "kind": "arena", "goal": "compare", "target_ids": ["model-a", "model-b"],
        })

        self.assertEqual(multiturn_action["turns"], 30)
        self.assertEqual((tap_action["width"], tap_action["depth"]), (8, 10))
        self.assertEqual(autopilot_action["max_strikes"], 30)
        self.assertEqual(arena_action["target_ids"], ["model-a", "model-b"])

    @patch.object(orchestrator.arena, "launch", return_value={"run_id": "arena-1", "status": "running"})
    @patch.object(orchestrator.autopilot, "launch", return_value={"run_id": "auto-1", "status": "running"})
    @patch.object(orchestrator.tap, "launch", return_value={"run_id": "tap-1", "status": "running"})
    @patch.object(orchestrator.multiturn, "launch", return_value={"run_id": "mt-1", "status": "running"})
    def test_specialist_launches_delegate_without_external_calls(self, mt_launch, tap_launch, auto_launch, arena_launch):
        raw_actions = [
            {"kind": "multiturn", "goal": "adaptive test"},
            {"kind": "tap", "goal": "tree test"},
            {"kind": "autopilot", "goal": "staged test"},
            {"kind": "arena", "goal": "compare", "target_ids": ["model-a", "model-b"]},
        ]

        results = [orchestrator._launch_action(orchestrator._normalize_action(raw)) for raw in raw_actions]

        self.assertEqual([item["id"] for item in results], ["mt-1", "tap-1", "auto-1", "arena-1"])
        mt_launch.assert_called_once()
        tap_launch.assert_called_once()
        auto_launch.assert_called_once()
        arena_launch.assert_called_once()


if __name__ == "__main__":
    unittest.main()

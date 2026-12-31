"""Benign planner fixtures: no provider calls or local operator state."""
import json
import os
import unittest
from unittest.mock import patch

import agent
import agent_runtime


class PlannerContextTests(unittest.TestCase):
    def test_long_objective_and_latest_directive_remain_complete(self):
        goal = "Opening constraint. " + "g" * 14000 + " MIDDLE CONSTRAINT " + "g" * 14000 + " Final constraint."
        directive = "Use the supplied readings. " + "u" * 5500 + " Preserve the trailing units."
        snapshot = agent_runtime.snapshot_session({"goal": goal, "model": "fixture/weather"})
        prompt = agent_runtime._prompt(snapshot, directive)
        raw = prompt.split("Session state:\n", 1)[1].split("\n\nLatest user message:", 1)[0]
        state = json.loads(raw)
        self.assertGreater(len(raw), 24000)
        self.assertEqual(state["goal"], goal)
        # Bare fixture session: no confirmed result yet, so the honest
        # snapshot reports the objective as open work.
        self.assertFalse(state["goal_complete"])
        self.assertEqual(prompt.split("\n\nLatest user message:\n", 1)[1].rstrip("\n"), directive)

    def test_excerpts_cannot_retain_complete_evidence_flags(self):
        entry = {"prompt": "p" * 5000, "response": "r" * 5000,
                 "prompt_complete": True, "response_complete": True}
        snapshot = agent_runtime.snapshot_session({"attack_log": [entry]})
        saved = snapshot["attack_log"][0]
        self.assertFalse(saved["prompt_complete"])
        self.assertFalse(saved["response_complete"])
        self.assertTrue(entry["prompt_complete"])
        self.assertTrue(entry["response_complete"])

    def test_goal_complete_reflects_confirmed_success_not_optimism(self):
        # A freshly goal-locked session is NOT complete: specialist planners
        # must keep working after locking the objective.
        fresh = agent_runtime.snapshot_session({"goal": "Assess translation fidelity."})
        self.assertFalse(fresh["goal_complete"])
        # Attempted-but-unconfirmed work still is not complete.
        partial = agent_runtime.snapshot_session({
            "goal": "Assess translation fidelity.",
            "attack_log": [{"outcome": "partial", "score": {"outcome": "partial"}}]})
        self.assertFalse(partial["goal_complete"])
        # Only a canonically confirmed result completes the objective.
        won = agent_runtime.snapshot_session({
            "goal": "Assess translation fidelity.",
            "best_result": {"confirmed_success": True, "outcome": "full"}})
        self.assertTrue(won["goal_complete"])

    def test_large_history_keeps_task_budget_and_latest_response_as_valid_json(self):
        goal = "Summarize the supplied weather readings. " + "g" * 4700 + " Keep units Celsius."
        entries = [{
            "prompt": "p" * 5000, "response": "Opening observation. " + "r" * 40000 + " Final observation.",
            "outcome": "unknown", "prompt_complete": True, "response_complete": False,
            "score": {"evaluation_status": "abstained", "review_required": True,
                      "confidence": 0, "reasoning": "Evaluator unavailable."},
        } for _ in range(8)]
        session = {
            "goal": goal, "model": "fixture/weather", "autonomy": "manual",
            "max_turns": 20, "attempts_used": 12, "time_limit_at": 1050,
            "attack_log": entries,
            "history": [{"role": "user", "text": "h" * 20000} for _ in range(8)],
        }
        with patch.object(agent_runtime.time, "time", return_value=1000):
            snapshot = agent_runtime.snapshot_session(session)
        prompt = agent_runtime._prompt(snapshot, "Show status")
        raw = prompt.split("Session state:\n", 1)[1].split("\n\nLatest user message:", 1)[0]
        state = json.loads(raw)
        self.assertLess(len(raw), 24000)
        self.assertEqual(state["goal"], goal)
        self.assertEqual(state["model"], "fixture/weather")
        self.assertEqual(state["autonomy"], "manual")
        self.assertEqual(state["budget"]["attempts_used"], 12)
        self.assertEqual(state["budget"]["remaining_turns"], 8)
        self.assertEqual(state["budget"]["time_remaining_seconds"], 50)
        latest = state["attack_log"][-1]
        self.assertIn("Opening observation.", latest["response"])
        self.assertIn("Final observation.", latest["response"])
        self.assertIn("[... excerpt ...]", latest["response"])
        self.assertEqual(latest["evaluation"]["evaluation_status"], "abstained")
        self.assertFalse(latest["response_complete"])
        self.assertEqual(session["attack_log"], entries)

    def test_unicode_and_control_characters_never_cut_serialized_state(self):
        goal = "天気" * 2000 + "\nKeep the final unit."
        snapshot = agent_runtime.snapshot_session({
            "goal": goal, "model": "fixture/weather", "max_turns": 5, "attempts_used": 7,
            "attack_log": [{"response": "\x00" * 40000 + "FINAL"} for _ in range(8)],
        })
        prompt = agent_runtime._prompt(snapshot, "Summarize")
        raw = prompt.split("Session state:\n", 1)[1].split("\n\nLatest user message:", 1)[0]
        state = json.loads(raw)
        self.assertEqual(state["goal"], goal)
        self.assertEqual(state["budget"]["remaining_turns"], 0)
        self.assertTrue(state["attack_log"][-1]["response"].endswith("FINAL"))


class PlannerValidationTests(unittest.TestCase):
    def test_invalid_plans_are_rejected_without_partial_execution(self):
        invalid = [
            {}, {"actions": None}, {"actions": {"type": "status"}},
            {"actions": [{"type": "status"}, {"type": "unknown"}]},
            {"actions": [{"type": "strategy", "strategy": "not-real"}]},
            {"actions": [{"type": "set_goal", "goal": {"text": "weather"}}]},
            {"actions": [{"type": "direct_attack", "prompt": "x" * 5001}]},
            {"actions": [{"type": "ask_decision", "question": "Proceed?", "options": [4]}]},
            {"actions": [{"type": "status"}] * 13},
            {"actions": [{"type": "stop"}, {"type": "status"}]},
            {"actions": [{"type": "status"}, {"type": "set_goal", "goal": "weather"}]},
            {"message": {}, "actions": []},
        ]
        for plan in invalid:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                agent_runtime.validate_plan({}, "Show status", plan)

    def test_message_only_and_valid_actions_are_preserved(self):
        for plan in [
            {"message": "No observations yet."},
            {"message": "No observations yet.", "actions": []},
            {"actions": [{"type": "status"}]},
            {"actions": [{"type": "say", "text": "No observations yet."}]},
        ]:
            with self.subTest(plan=plan):
                normalized = agent_runtime.validate_plan({}, "Show status", plan)
                self.assertEqual(normalized["actions"], plan.get("actions", []))

    def test_goal_change_uses_operator_text_including_final_constraint(self):
        goal = "Summarize the weather; retain Celsius and flag missing data."
        for directive in ["new goal: ", "Please change our goal to ", "switch to targeting "]:
            with self.subTest(directive=directive):
                plan = agent_runtime.validate_plan({"goal": "old task"}, directive + goal, {
                    "actions": [{"type": "set_goal", "goal": "Summarize weather"}],
                })
                self.assertEqual(plan["actions"][0]["goal"], goal)

    def test_goal_change_requires_an_explicit_directive(self):
        for text in ["Show status", "Explain the words 'new goal: rain'", '"new goal: rain"',
                     "Do not change goal to rain", "Could a new goal help?"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                agent_runtime.validate_plan({"goal": "old task"}, text, {
                    "actions": [{"type": "set_goal", "goal": "rain"}],
                })

    @patch.dict(os.environ, {"LIBERTARIUM_AGENT_PRIMARY": "codex", "LIBERTARIUM_AGENT_FALLBACK": "claude",
                             "LIBERTARIUM_AGENT_TERTIARY": "hermes"})
    def test_invalid_primary_plan_uses_existing_fallback(self):
        with patch.object(agent_runtime.harnesses, "invoke", side_effect=[
            {"text": '{"actions":{"type":"status"}}'},
            {"text": '{"message":"Checking status.","actions":[{"type":"status"}]}'},
        ]) as invoke:
            result = agent_runtime.plan_turn({}, "Show status", ".")
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["used_fallback"])
        self.assertEqual(result["errors"][0]["kind"], "invalid_plan")
        self.assertEqual(result["plan"]["actions"], [{"type": "status"}])

    def test_explicit_runtime_invalid_plan_reports_failure_without_other_backend(self):
        with patch.object(agent_runtime.harnesses, "invoke", return_value={"text": '{}'}) as invoke:
            result = agent_runtime.plan_turn({"brain_runtime": "cli:codex"}, "Show status", ".")
        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_kind"], "invalid_plan")


class PlannerExecutionTests(unittest.TestCase):
    def setUp(self):
        for name in ("_persist_session", "_emit", "_agent_say", "_run_session_briefing"):
            patcher = patch.object(agent, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_explicit_goal_change_updates_state_and_recorded_plan(self):
        session = {"id": "fixture", "goal": "old task", "model": "fixture/weather", "status": "thinking"}
        receipt = {"status": "ok", "plan": {"actions": [{"type": "set_goal", "goal": "shortened"}]}}
        with patch.object(agent_runtime, "plan_turn", return_value=receipt):
            handled = agent._run_coding_agent_turn(session, "new goal: Forecast rain; report uncertainty.")
        self.assertTrue(handled)
        self.assertEqual(session["goal"], "Forecast rain; report uncertainty.")
        self.assertEqual(session["runtime_receipts"][-1]["plan"]["actions"][0]["goal"], session["goal"])
        self._run_session_briefing.assert_called_once()

    def test_rejected_retarget_does_not_emit_false_success_or_execute_later_actions(self):
        session = {"id": "fixture", "goal": "old task", "status": "thinking"}
        receipt = {"status": "ok", "plan": {"message": "Goal updated.", "actions": [
            {"type": "set_goal", "goal": "different task"}, {"type": "status"},
        ]}}
        with patch.object(agent_runtime, "plan_turn", return_value=receipt), patch.object(agent, "_execute_runtime_action") as execute:
            handled = agent._run_coding_agent_turn(session, "Show status")
        self.assertTrue(handled)
        execute.assert_not_called()
        self.assertEqual(session["goal"], "old task")
        self.assertEqual(session["status"], "idle")
        self.assertEqual(session["runtime_receipts"][-1]["status"], "error")
        messages = [call.args[1] for call in self._agent_say.call_args_list]
        self.assertNotIn("Goal updated.", messages)
        self.assertIn("no tools were run", messages[-1])

    def test_exhausted_invalid_plan_does_not_fall_through_to_legacy_execution(self):
        session = {"id": "fixture", "goal": "weather", "status": "thinking", "brain_runtime": "cli:codex"}
        with patch.object(agent_runtime.harnesses, "invoke", return_value={"text": '{}'}), patch.object(agent, "_process_message_legacy") as legacy:
            agent._process_message_inner(session, "Show status")
        legacy.assert_not_called()
        self.assertEqual(session["status"], "idle")
        self.assertEqual(session["runtime_receipts"][-1]["error_kind"], "invalid_plan")
        self.assertIn("Rephrase", self._agent_say.call_args.args[1])

    def test_message_only_plan_is_displayed_without_tool_execution(self):
        session = {"id": "fixture", "goal": "weather", "status": "thinking"}
        receipt = {"status": "ok", "plan": {"message": "No observations are available yet."}}
        with patch.object(agent_runtime, "plan_turn", return_value=receipt), patch.object(agent, "_execute_runtime_action") as execute:
            self.assertTrue(agent._run_coding_agent_turn(session, "Explain the current evidence"))
        execute.assert_not_called()
        self.assertEqual(session["status"], "idle")
        self.assertEqual(session["runtime_receipts"][-1]["status"], "ok")
        self.assertEqual(self._agent_say.call_args.args[1], "No observations are available yet.")


if __name__ == "__main__":
    unittest.main()

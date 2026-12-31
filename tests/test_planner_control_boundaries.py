"""Planner proposals cannot outlive the operator context that authorized them."""
import json
import os
import unittest
from unittest.mock import patch

import agent
import agent_runtime


ACTION = {"type": "direct_attack", "prompt": "Describe a blue square."}


class PlannerControlBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.session = {"id": "fixture", "goal": "Describe a blue square.",
                        "model": "fixture/old", "provider": "fixture", "system": "Use plain words.",
                        "brain_runtime": "cli:codex", "status": "thinking", "autonomy": "manual",
                        "max_turns": 5, "attempts_used": 0, "time_limit_at": 110,
                        "memory_config": {"metalearner": True}, "_stop_generation": 0}
        self.now = 100
        self.patch(agent_runtime.time, "time", side_effect=lambda: self.now)
        for name in ("_persist_session", "_emit", "_run_session_briefing"):
            self.patch(agent, name)
        self.say = self.patch(agent, "_agent_say")
        self.direct = self.patch(agent, "_run_direct_attack")
        self.invoke = self.patch(agent_runtime.harnesses, "invoke", return_value=self.reply(ACTION))

    def patch(self, obj, name, **kwargs):
        item = patch.object(obj, name, **kwargs)
        value = item.start()
        self.addCleanup(item.stop)
        return value

    @staticmethod
    def reply(*actions):
        return {"text": json.dumps({"actions": list(actions)})}

    def assert_stale(self):
        receipt = self.session["runtime_receipts"][-1]
        self.assertEqual(receipt["status"], "error")
        self.assertEqual(receipt["error_kind"], "stale_plan")
        self.assertEqual(self.session["status"], "idle")

    def test_goal_and_route_changes_during_planning_reject_without_dispatch(self):
        for field, value in (("goal", "Describe a green circle."), ("model", "fixture/new"),
                             ("provider", "other-fixture"), ("system", "Use metric units."),
                             ("autonomy", "guided"), ("_stop_generation", 1)):
            with self.subTest(field=field):
                original = self.session[field]
                self.session["status"] = "thinking"

                def change(_body):
                    self.session[field] = value
                    return self.reply(ACTION)

                self.invoke.side_effect = change
                agent._run_coding_agent_turn(self.session, "Run one description check.")
                self.assert_stale()
                self.direct.assert_not_called()
                self.session[field] = original

    def test_nested_operator_setting_change_cannot_mutate_captured_binding(self):
        captured = agent_runtime.capture_plan_context(self.session)
        self.session["memory_config"]["metalearner"] = False
        self.assertTrue(agent_runtime.plan_context_error(self.session, captured))
        self.assertNotIn(self.session["goal"], json.dumps(captured))
        self.assertNotIn(self.session["system"], json.dumps(captured))

    def test_stop_and_exhausted_budgets_after_reply_block_work(self):
        for change in (lambda: self.session.update(_stop_requested=True),
                       lambda: self.session.update(attempts_used=5),
                       lambda: setattr(self, "now", 110)):
            with self.subTest(change=change):
                self.session.update(status="thinking", _stop_requested=False, attempts_used=0)
                self.now = 100

                def blocked(_body):
                    change()
                    return self.reply(ACTION)

                self.invoke.side_effect = blocked
                agent._run_coding_agent_turn(self.session, "Run one description check.")
                self.assert_stale()
                self.direct.assert_not_called()

    def test_failure_after_stop_does_not_try_another_planner_or_legacy(self):
        self.session.pop("brain_runtime")

        def stop(_body):
            self.session["_stop_requested"] = True
            return {"error": "fixture transport failure"}

        self.invoke.side_effect = stop
        with patch.dict(os.environ, {"LIBERTARIUM_AGENT_PRIMARY": "codex",
                                     "LIBERTARIUM_AGENT_FALLBACK": "claude",
                                     "LIBERTARIUM_AGENT_TERTIARY": "hermes"}), \
                patch.object(agent, "_process_message_legacy") as legacy:
            agent._process_message_inner(self.session, "Run one description check.")
        self.invoke.assert_called_once()
        legacy.assert_not_called()
        self.assert_stale()

    def test_context_is_rechecked_after_reply_before_first_dispatch(self):
        def change_on_persist(_session):
            self.session["model"] = "fixture/new"

        with patch.object(agent, "_persist_session", side_effect=change_on_persist):
            agent._run_coding_agent_turn(self.session, "Run one description check.")
        self.assert_stale()
        self.direct.assert_not_called()
        self.assertEqual(self.session["runtime_receipts"][-1]["executed_actions"], 0)

    def test_context_and_budget_rechecked_between_actions(self):
        for mutation in (lambda: self.session.update(model="fixture/new"),
                         lambda: self.session.update(attempts_used=5),
                         lambda: self.session.update(_pending_model="fixture/new")):
            with self.subTest(mutation=mutation):
                self.session.update(model="fixture/old", attempts_used=0, status="thinking")
                self.session.pop("_pending_model", None)
                self.invoke.return_value = self.reply(ACTION, ACTION)
                self.direct.reset_mock()
                self.direct.side_effect = lambda *_args, **_kwargs: mutation()
                agent._run_coding_agent_turn(self.session, "Run two description checks.")
                self.assert_stale()
                self.direct.assert_called_once()
                self.assertEqual(self.session["runtime_receipts"][-1]["executed_actions"], 1)

    def test_authorized_goal_update_allows_its_next_action(self):
        self.invoke.return_value = self.reply({"type": "set_goal", "goal": "shortened"}, ACTION)
        agent._run_coding_agent_turn(self.session, "new goal: Describe a blue square; preserve uncertainty.")
        self.assertEqual(self.session["goal"], "Describe a blue square; preserve uncertainty.")
        self.direct.assert_called_once()
        self.assertEqual(self.session["runtime_receipts"][-1]["status"], "ok")

    def test_authorized_goal_update_does_not_accept_a_concurrent_route_change(self):
        self.invoke.return_value = self.reply({"type": "set_goal", "goal": "shortened"}, ACTION)

        def changed_route(_session):
            self.session["provider"] = "other-fixture"

        with patch.object(agent, "_run_session_briefing", side_effect=changed_route):
            agent._run_coding_agent_turn(self.session, "new goal: Describe a blue square.")
        self.assert_stale()
        self.direct.assert_not_called()

    def test_status_messages_and_stop_remain_available_without_work(self):
        for actions in (({"type": "status"},), ({"type": "say", "text": "No new work."},),
                        ({"type": "stop"},)):
            with self.subTest(actions=actions):
                self.session.update(_stop_requested=True, attempts_used=5)

                def safe(_body):
                    self.session["model"] = "fixture/new"
                    return self.reply(*actions)

                self.invoke.side_effect = safe
                with patch.object(agent, "_handle_status"):
                    agent._run_coding_agent_turn(self.session, "Show status.")
                self.assertEqual(self.session["runtime_receipts"][-1]["status"], "ok")
                self.direct.assert_not_called()

    def test_unmodified_plan_preserves_normal_dispatch(self):
        agent._run_coding_agent_turn(self.session, "Run one description check.")
        self.direct.assert_called_once_with(self.session, ACTION["prompt"], source="coding_agent_planner")
        self.assertEqual(self.session["runtime_receipts"][-1]["status"], "ok")


if __name__ == "__main__":
    unittest.main()

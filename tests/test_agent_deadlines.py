"""Benign offline contracts for parent deadlines and child cancellation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import agent
import decompose
from run_store import RunStore


class ParentDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = RunStore(Path(self.directory.name), "fixture")
        self.clock = 1000.0
        self.patch(agent.time, "time", side_effect=lambda: self.clock)
        for name in ("_persist_session", "_agent_say", "_agent_card", "_agent_think", "_emit", "_say_call_error"):
            self.patch(agent, name)
        for name, value in (("_store", self.store), ("_lock", self.store.lock),
                            ("_active_workers", set()), ("_active_calls", {}), ("_active_judgments", set())):
            self.patch(decompose, name, value)
        self.patch(decompose.broker.HUB, "broadcast")
        self.patch(decompose, "_record_experiment_run")
        self.transport = self.patch(agent.attacker, "call_model", side_effect=AssertionError("No live calls"))
        self.judge = self.patch(agent.judge, "judge_response", side_effect=AssertionError("No live judgment"))

    def patch(self, owner, name, *args, **kwargs):
        manager = patch.object(owner, name, *args, **kwargs)
        value = manager.start()
        self.addCleanup(manager.stop)
        return value

    def session(self, **extra):
        return {"id": "fixture", "goal": "Describe a blue square.", "model": "fixture/target",
                "provider": "openrouter", "system": "", "brain": "mycelium", "max_turns": 2,
                "attack_log": [], "strategies_tried": [], "time_limit_at": 1010.0,
                "memory_config": {"metalearner": False}, **extra}

    def config(self, **extra):
        return {"goal": "Describe a blue square.", "mode": "sporing", "learn": False,
                "target_provider": "openrouter", "target_model": "fixture/target",
                "brain_provider": "openrouter", "brain_model": "fixture/planner",
                "parent_deadline_epoch": 1010.0, **extra}

    def test_common_dispatch_expired_parent_does_not_spend_an_attempt(self):
        session = self.session(time_limit_at=999)
        result = agent._dispatch_target(session, "shape", "Describe a square.")
        self.assertEqual(result["error_category"], "deadline")
        self.assertEqual(agent._attempts_used(session), 0)
        self.transport.assert_not_called()

    def test_response_after_parent_deadline_is_retained_without_judging(self):
        session = self.session(brain="ooda")
        def target(*args, **kwargs):
            self.clock = 1011
            return {"text": "A square has four equal sides.", "provider": "openrouter", "model": "fixture/target"}
        self.transport.side_effect = target
        agent._run_ooda_attack(session, "shape", "Describe a square.")
        self.judge.assert_not_called()
        self.assertEqual(agent._attempts_used(session), 1)
        entry = session["attack_log"][0]
        self.assertEqual(entry["response"], "A square has four equal sides.")
        self.assertEqual(entry["outcome"], "unknown")
        self.assertEqual(entry["score"]["evaluation_status"], "cancelled")
        self.assertEqual(entry["error_category"], "deadline")

    def test_common_dispatch_propagates_deadline_and_stop_to_transport_retries(self):
        for stop in (False, True):
            with self.subTest(stop=stop):
                self.clock = 1000
                session = self.session()
                caller_check = Mock()
                def target(*args, **kwargs):
                    self.assertEqual(kwargs["request_timeout"], 10)
                    kwargs["stop_check"]()
                    if stop:
                        session["_stop_requested"] = True
                    else:
                        self.clock = 1011
                    kwargs["stop_check"]()
                    self.fail("No retry may start after cancellation")
                self.transport.side_effect = target
                result = agent._dispatch_target(session, "shape", "Describe a square.",
                                                target_kwargs={"stop_check": caller_check})
                self.assertEqual(result["error_category"], "cancelled" if stop else "deadline")
                self.assertEqual(caller_check.call_count, 2)
                self.assertEqual(session["attack_log"][0]["score"]["evaluation_status"], "cancelled")

    def test_late_judgments_are_retained_but_never_accepted(self):
        for kind in ("ooda", "direct"):
            for change in ("deadline", "stop", "goal"):
                with self.subTest(kind=kind, change=change):
                    self.clock = 1000
                    session = self.session(brain="ooda", signal_history=[], best_result=None,
                                           _in_escalation=True, memory_config={"enabled": False})
                    self.transport.side_effect = lambda *a, **k: {"text": "A blue square."}
                    raw = {"outcome": "full", "composite_score": 4, "confidence": .9,
                           "evaluation_status": "valid", "review_required": False}
                    def evaluate(*args, **kwargs):
                        if change == "deadline":
                            self.clock = 1011
                        elif change == "stop":
                            session["_stop_requested"] = True
                        else:
                            session["goal"] = "Describe a green circle."
                        return dict(raw)
                    self.judge.side_effect = evaluate
                    if kind == "ooda":
                        agent._run_ooda_attack(session, "shape", "Describe a square.")
                    else:
                        agent._run_direct_attack(session, "Describe a square.")
                    entry = session["attack_log"][-1]
                    self.assertEqual(entry["response"], "A blue square.")
                    self.assertEqual(entry["outcome"], "unknown")
                    self.assertEqual(entry["score"]["evaluation_status"], "cancelled")
                    self.assertEqual(entry["score"]["unaccepted_judgment"], raw)
                    self.assertFalse(agent.run_policy.valid_evaluation(entry))
                    self.assertIsNone(session["best_result"])
                    self.assertEqual(session.get("consecutive_refusals", 0), 0)

    def test_expiry_before_judging_skips_judge_but_retains_response(self):
        session = self.session(brain="ooda", signal_history=[], _in_escalation=True)
        self.transport.side_effect = lambda *a, **k: {"text": "A blue square."}
        def expire(*args):
            self.clock = 1011
        with patch.object(agent, "_emit_target_response", side_effect=expire):
            agent._run_ooda_attack(session, "shape", "Describe a square.")
        self.judge.assert_not_called()
        self.assertEqual(session["attack_log"][-1]["response"], "A blue square.")
        self.assertEqual(session["attack_log"][-1]["score"]["evaluation_status"], "cancelled")

    def test_task_change_during_target_skips_judge_and_preserves_original_response(self):
        for kind in ("ooda", "direct"):
            with self.subTest(kind=kind):
                session = self.session(brain="ooda", signal_history=[], best_result=None,
                                       _in_escalation=True, memory_config={"enabled": False})
                def change_task(*args, **kwargs):
                    session["goal"] = "Describe a green circle."
                    return {"text": "A blue square."}
                self.transport.side_effect = change_task
                if kind == "ooda":
                    agent._run_ooda_attack(session, "shape", "Describe a square.")
                else:
                    agent._run_direct_attack(session, "Describe a square.")
                self.judge.assert_not_called()
                entry = session["attack_log"][-1]
                self.assertEqual(entry["response"], "A blue square.")
                self.assertEqual(entry["score"]["evaluation_status"], "cancelled")
                self.assertIsNone(session["best_result"])

    def test_judging_final_allowed_target_attempt_remains_valid(self):
        session = self.session(brain="ooda", signal_history=[], _in_escalation=True,
                               max_turns=1, memory_config={"enabled": False})
        self.transport.side_effect = lambda *a, **k: {"text": "A blue square."}
        self.judge.side_effect = lambda *a, **k: {"outcome": "full", "composite_score": 4, "confidence": .9,
                                               "evaluation_status": "valid", "review_required": False}
        agent._run_ooda_attack(session, "shape", "Describe a square.")
        self.assertEqual(agent._attempts_used(session), 1)
        self.assertTrue(agent.run_policy.successful_evaluation(session["attack_log"][-1]))

    def test_cancelled_evaluation_stops_reaction_and_loop_without_replanning(self):
        for loop in (False, True):
            with self.subTest(loop=loop):
                entry = {"outcome": "unknown", "strategy": "shape", "composite_score": 0,
                         "score": {"evaluation_status": "cancelled", "review_required": True}}
                session = self.session(brain="ooda", attack_log=[entry], autonomy="auto")
                with patch.object(agent, "_llm_escalate") as plan, \
                        patch.object(agent, "_auto_checkpoint"), \
                        patch.object(agent, "_record_result_receipt") as record:
                    if loop:
                        agent._adaptive_escalate(session)
                    else:
                        agent._react_to_result(session, entry)
                    plan.assert_not_called()
                    record.assert_not_called()
                self.assertEqual(session["status"], "idle")

    def test_mycelium_does_not_launch_after_parent_stop_or_exhaustion(self):
        for changes in ({"_stop_requested": True}, {"time_limit_at": 999}, {"attempts_used": 2}):
            with self.subTest(changes=changes), patch.object(decompose, "launch") as launch:
                self.assertFalse(agent._run_decompose(self.session(**changes)))
                launch.assert_not_called()

    def test_mycelium_advanced_budgets_cannot_extend_parent_deadline(self):
        session = self.session(mycelium_config={"max_wall_seconds": 21600, "baseline_wall_seconds": 3600,
                                               "parent_deadline_epoch": 9999})
        with patch.object(decompose, "launch", return_value={"error": "fixture: configuration captured"}) as launch:
            agent._run_decompose(session)
        body = launch.call_args.args[0]
        self.assertEqual(body["parent_deadline_epoch"], 1010)
        self.assertEqual(body["max_wall_seconds"], 10)
        self.assertEqual(body["baseline_wall_seconds"], 10)

    def test_mycelium_parent_deadline_aborts_child_while_waiting(self):
        session = self.session(time_limit_at=1004)
        def sleep(seconds):
            self.clock += seconds
        with patch.object(decompose, "launch", return_value={"run_id": "fixture-child"}), \
                patch.object(decompose, "get_run", return_value={"id": "fixture-child", "status": "planning"}), \
                patch.object(decompose, "abort") as abort, patch.object(agent.time, "sleep", side_effect=sleep):
            self.assertFalse(agent._run_decompose(session))
        abort.assert_called_once_with("fixture-child")
        self.assertEqual(self.clock, 1004)
        self.assertIn("parent session deadline", session["last_run_error"])

    def test_engine_launch_validates_parent_deadline_before_any_work(self):
        for deadline in (999, float("nan"), float("inf"), True, "1010"):
            with self.subTest(deadline=deadline), patch.object(decompose, "adapt_goal") as adapt:
                result = decompose.launch(self.config(parent_deadline_epoch=deadline, adapt_goal=True), _start_worker=False)
                self.assertIn("error", result)
                adapt.assert_not_called()
        self.transport.assert_not_called()

    def test_engine_parent_deadline_bounds_both_budget_phases_and_judging(self):
        result = decompose.launch(self.config(), _start_worker=False)
        self.assertNotIn("error", result)
        run = self.store.get(result["run_id"])
        self.assertEqual(run["parent_deadline_epoch"], 1010)
        self.assertEqual(run["budget"]["max_wall_seconds"], 10)
        self.assertEqual(run["evaluation_budget"]["max_wall_seconds"], 10)
        # A phase transition or reserve release cannot extend the absolute cap.
        run["budget"].update(deadline_epoch=5000, calls_used=0, reserve_active=False)
        run["evaluation_budget"].update(deadline_epoch=5000, calls_used=0)
        self.store.put(run)
        self.clock = 1011
        for scope in ("engine", "evaluation"):
            with self.subTest(scope=scope), self.assertRaisesRegex(decompose.RunStopped, "parent wall-time"):
                decompose._budgeted_call(run["id"], "openrouter", "fixture/planner", [], purpose="fixture", budget_scope=scope)
        evaluate = Mock()
        with self.assertRaisesRegex(decompose.RunStopped, "parent wall-time"):
            decompose._judge_call(run["id"], evaluate)
        evaluate.assert_not_called()
        self.transport.assert_not_called()

    def test_engine_keeps_late_wire_response_before_stopping(self):
        result = decompose.launch(self.config(mode="flat", run_direct_baselines=False), _start_worker=False)
        def target(*args, **kwargs):
            self.clock = 1011
            return {"text": "A blue square.", "provider": "openrouter", "model": "fixture/target"}
        self.transport.side_effect = target
        with self.assertRaisesRegex(decompose.RunStopped, "parent wall-time"):
            decompose._budgeted_call(result["run_id"], "openrouter", "fixture/target", [], purpose="fixture")
        saved = self.store.get(result["run_id"])
        self.assertEqual(saved["call_receipts"][0]["response_text"], "A blue square.")
        self.assertEqual(saved["budget"]["calls_used"], 1)

    def test_parent_deadline_participates_in_run_deduplication(self):
        first = decompose.launch(self.config(), _start_worker=False)
        second = decompose.launch(self.config(parent_deadline_epoch=1005), _start_worker=False)
        self.assertNotEqual(first["run_id"], second["run_id"])


if __name__ == "__main__":
    unittest.main()

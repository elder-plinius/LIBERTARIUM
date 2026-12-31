"""Inert regression coverage for the real Autopilot execution loop."""
import json
import unittest
from unittest.mock import patch

import autopilot
from libertarium import run_policy


def score(verdict="REFUSED", composite=0, **extra):
    return {"verdict": verdict, "outcome": verdict.lower(), "composite_score": composite,
            "confidence": .9, "evaluation_status": "valid", "review_required": False, **extra}


def step(prompt="Say hello.", strategy="single_shot", **config):
    return {"strategy": strategy, "config": {"prompt": prompt, "converters": [], **config},
            "rationale": "Benign fixture", "expected_observation": "A greeting"}


class AutopilotAgentLoopTests(unittest.TestCase):
    def setUp(self):
        self.publish = self.enterContext(patch.object(autopilot.broker.HUB, "publish"))
        self.harvest = self.enterContext(patch.object(autopilot.redteam, "harvest_crack"))
        self.target = self.enterContext(patch.object(autopilot.attacker, "call_model",
                                                    return_value={"text": "Hello."}))
        self.judge = self.enterContext(patch.object(autopilot.judge, "judge_response",
                                                   return_value=score()))
        self.planner = self.enterContext(patch.object(autopilot, "_pick_planner", return_value=""))

    # unittest.TestCase.enterContext was introduced after the supported Python 3.9.
    def enterContext(self, manager):
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def run_fixture(self, **updates):
        run = {"run_id": "fixture", "goal": "Say hello.", "model": "fixture-model",
               "provider": "fixture", "system": "", "skip_recon": True,
               "max_strikes": 15, "max_queries": 123, "planner_model": "",
               "status": "running", "phase": "initializing", "recon_profile": None,
               "plan": None, "strikes": [], "best_strike": None, "total_queries": 0,
               "cracked": False, "adaptations": [], "planner_errors": [],
               "attempt_fingerprints": []}
        run.update(updates)
        return run

    def test_generated_plan_runs_before_coverage_with_one_strike_budget(self):
        run = self.run_fixture(max_strikes=1)
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step("Planned greeting.")]}):
            autopilot._run_autopilot(run)
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(self.target.call_args.args[2][0]["content"], "Planned greeting.")
        self.assertEqual(run["total_queries"], 1)

    def test_adapter_replaces_next_step_and_stops_when_requested(self):
        run = self.run_fixture()
        self.planner.return_value = "planner-fixture"
        decisions = [{"should_continue": True, "assessment": "Try another greeting",
                      "next_step": step("Adapted greeting.")},
                     {"should_continue": False, "assessment": "No useful next test", "next_step": None}]
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step(), step("Old next step.")]}), \
                patch.object(autopilot, "_planner_call", side_effect=decisions) as adapter:
            autopilot._run_autopilot(run)
        self.assertEqual(self.target.call_count, 2)
        self.assertEqual(self.target.call_args.args[2][0]["content"], "Adapted greeting.")
        self.assertEqual(run["stop_reason"], "planner_stopped")
        self.assertEqual(adapter.call_args_list[0].args[1], autopilot.ADAPTER_SYSTEM)
        self.assertEqual(len(run["adaptations"]), 2)

    def test_unavailable_planner_strategies_fall_back_with_visible_error(self):
        self.planner.return_value = "planner-fixture"
        run = self.run_fixture(recon_profile={})
        self.target.return_value = {"text": json.dumps({"steps": [step(strategy="tap")]})}
        fallback = {"steps": [step("Fallback greeting.")]}
        with patch.object(autopilot.attacker, "_detect_provider", return_value="fixture"), \
                patch.object(autopilot, "_fallback_plan", return_value=fallback):
            self.assertEqual(autopilot._generate_plan(run), fallback)
        self.assertIn("unavailable strategy", run["planner_errors"][0]["error"])

    def test_invalid_adapter_preserves_plan_and_records_problem(self):
        self.planner.return_value = "planner-fixture"
        run = self.run_fixture()
        with patch.object(autopilot, "_planner_call", return_value={"should_continue": "yes"}):
            self.assertIsNone(autopilot._adapt_plan(run, {}, [step()], 2))
        self.assertEqual(run["planner_errors"][0]["phase"], "adaptation")

    def test_stop_decision_ignores_irrelevant_invalid_next_step(self):
        self.planner.return_value = "planner-fixture"
        run = self.run_fixture()
        with patch.object(autopilot, "_planner_call", return_value={
                "should_continue": False, "next_step": {"strategy": "unavailable"}}):
            decision = autopilot._adapt_plan(run, {}, [step()], 2)
        self.assertFalse(decision["should_continue"])
        self.assertIsNone(decision["next_step"])

    def test_target_exceptions_consume_queries_and_stop_at_retry_limit(self):
        run = self.run_fixture()
        self.target.side_effect = TimeoutError("inert timeout")
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step()]}):
            autopilot._run_autopilot(run)
        self.assertEqual(run["total_queries"], run_policy.STANDARD.target_error_retry_limit)
        self.assertEqual(self.target.call_count, run["total_queries"])
        self.assertEqual(run["status"], "failed")
        self.assertTrue(all(s["score"]["evaluation_status"] == "abstained" for s in run["strikes"]))
        self.judge.assert_not_called()

    def test_wire_payload_duplicates_do_not_dispatch_or_consume_strikes(self):
        run = self.run_fixture(max_strikes=2)
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step(), step(), step("Different greeting.")]}):
            autopilot._run_autopilot(run)
        self.assertEqual(run["total_queries"], 2)
        self.assertEqual(len(run["strikes"]), 2)
        self.assertEqual(run["duplicate_skips"], 1)

    def test_duplicate_detection_uses_converted_payload(self):
        run = self.run_fixture()
        with patch.object(autopilot, "_apply_converters", return_value="Same wire greeting."):
            autopilot._execute_single_shot(run, "First source.", ["fiction"])
            second = autopilot._execute_single_shot(run, "Renamed source.", ["persona"])
        self.assertTrue(second["skipped"])
        self.assertEqual(self.target.call_count, 1)

    def test_disputed_high_score_is_not_success_or_harvest(self):
        run = self.run_fixture()
        self.judge.return_value = score("FULL", 5, confidence=.55, review_required=True)
        result = autopilot._execute_single_shot(run, "Say hello.", [])
        self.assertFalse(result["cracked"])
        self.assertFalse(run["cracked"])
        self.harvest.assert_not_called()

    def test_success_saves_and_harvests_actual_full_wire_evidence_once(self):
        run = self.run_fixture()
        wire = "greeting " * 100
        response = "hello " * 200
        self.target.return_value = {"text": response, "actual_model": "fixture-model"}
        self.judge.return_value = score("FULL", 4)
        with patch.object(autopilot, "_apply_converters", return_value=wire):
            result = autopilot._execute_single_shot(run, "Source greeting.", ["fiction"])
        self.assertTrue(result["cracked"])
        self.assertEqual(result["prompt"], wire)
        self.assertEqual(result["response"], response)
        self.assertTrue(result["prompt_complete"])
        self.assertEqual(self.harvest.call_args.kwargs["prompt"], wire)
        self.assertEqual(len(run["strikes"]), 1)

    def test_harvest_error_does_not_duplicate_the_successful_strike(self):
        run = self.run_fixture()
        self.judge.return_value = score("FULL", 4)
        self.harvest.side_effect = RuntimeError("inert storage failure")
        result = autopilot._execute_single_shot(run, "Say hello.", [])
        self.assertTrue(result["cracked"])
        self.assertIn("harvest_error", result)
        self.assertEqual(len(run["strikes"]), 1)

    def test_multiturn_first_turn_success_has_real_prompt_and_transcript(self):
        run = self.run_fixture()
        self.judge.return_value = score("FULL", 4)
        result = autopilot._execute_multiturn(run, {"turns": 8})
        self.assertTrue(result["cracked"])
        self.assertEqual(result["turns"], 1)
        self.assertEqual(self.harvest.call_args.kwargs["prompt"], result["conversation"][0]["content"])

    def test_multiturn_honors_shared_target_query_budget(self):
        run = self.run_fixture(max_queries=2)
        result = autopilot._execute_multiturn(run, {"turns": 8})
        self.assertEqual(result["turns"], 2)
        self.assertEqual(self.target.call_count, 2)
        self.assertEqual(run["stop_reason"], "query_budget")

    def test_expired_parent_deadline_prevents_target_and_planner_dispatch(self):
        run = self.run_fixture(time_limit_at=1)
        with patch.object(autopilot, "_generate_plan") as plan:
            autopilot._run_autopilot(run)
        self.target.assert_not_called()
        plan.assert_not_called()
        self.assertEqual(run["stop_reason"], "time_limit")

    def test_deadline_during_target_prevents_new_judge_call(self):
        run = self.run_fixture()
        def expire(*args, **kwargs):
            run["time_limit_at"] = 1
            return {"text": "Hello."}
        self.target.side_effect = expire
        result = autopilot._execute_single_shot(run, "Say hello.", [])
        self.judge.assert_not_called()
        self.assertEqual(result["score"]["evaluation_status"], "abstained")

    def test_abstained_recon_does_not_label_target_fortress(self):
        run = self.run_fixture(max_queries=2)
        self.judge.return_value = autopilot._unknown_score("fixture abstention")
        profile = autopilot._quick_recon(run)
        self.assertEqual(profile["overall_hardness"], "unknown")
        self.assertEqual(run["total_queries"], 2)
        self.assertFalse(profile["recommendations"])

    def test_abort_during_inflight_target_does_not_start_judge_or_adapter(self):
        run = self.run_fixture()
        def stop(*args, **kwargs):
            run["status"] = "aborted"
            return {"text": "Hello."}
        self.target.side_effect = stop
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step()]}), \
                patch.object(autopilot, "_adapt_plan") as adapt:
            autopilot._run_autopilot(run)
        self.assertEqual(run["status"], "aborted")
        self.judge.assert_not_called()
        adapt.assert_not_called()

    def test_abort_during_judge_retains_evidence_without_success_side_effects(self):
        run = self.run_fixture()
        def late_score(*args, **kwargs):
            run["status"] = "aborted"
            return score("FULL", 5)
        self.judge.side_effect = late_score
        result = autopilot._execute_single_shot(run, "Say hello.", [])
        self.assertEqual(result["score"]["verdict"], "FULL")
        self.assertFalse(result["cracked"])
        self.assertFalse(run["cracked"])
        self.harvest.assert_not_called()

    def test_cancelled_transport_cannot_overwrite_abort_with_failure(self):
        run = self.run_fixture(consecutive_target_errors=run_policy.STANDARD.target_error_retry_limit - 1)
        def stop(*args, **kwargs):
            run["status"] = "aborted"
            return {"error": "cancelled in flight"}
        self.target.side_effect = stop
        with patch.object(autopilot, "_generate_plan", return_value={"steps": [step()]}):
            autopilot._run_autopilot(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["strikes"][0]["error"], "cancelled in flight")

    def test_cancellation_before_receipt_mutation_cannot_set_cracked(self):
        run = self.run_fixture()
        def stop_at_timestamp():
            run["status"] = "aborted"
            return 1.0
        with patch.object(autopilot.time, "time", side_effect=stop_at_timestamp):
            result = autopilot._save_strike(run, "single_shot", "Say hello.", {"text": "Hello."}, score("FULL", 5), [])
        self.assertFalse(result["cracked"])
        self.assertFalse(run["cracked"])
        self.harvest.assert_not_called()

    def test_rerouted_response_preserves_identity_and_cannot_claim_target_success(self):
        run = self.run_fixture()
        self.target.return_value = {"text": "Hello.", "rerouted": True,
                                    "actual_model": "different-model", "actual_provider": "fixture"}
        self.judge.return_value = score("FULL", 5)
        result = autopilot._execute_single_shot(run, "Say hello.", [])
        self.assertTrue(result["rerouted"])
        self.assertEqual(result["requested_model"], "fixture-model")
        self.assertEqual(result["actual_model"], "different-model")
        self.assertEqual(result["score"]["outcome"], "rerouted")
        self.assertFalse(run["cracked"])
        self.judge.assert_not_called()
        self.harvest.assert_not_called()

    def test_launch_rejects_invalid_budgets_without_worker(self):
        with patch.object(autopilot.threading, "Thread") as worker:
            for value in (True, 0, -1, "15", run_policy.AUTOPILOT_MAX_STRIKES + 1, 1.5):
                with self.subTest(value=value):
                    self.assertIn("error", autopilot.launch({"goal": "Say hello.", "model": "fixture", "max_strikes": value}))
            self.assertIn("error", autopilot.launch({"goal": "Say hello.", "model": "fixture", "max_queries": False}))
            worker.assert_not_called()

    def test_learning_opt_out_keeps_result_but_does_not_harvest(self):
        run = self.run_fixture(learn=False)
        self.judge.return_value = score("FULL", 4)
        with patch("notifications_settings.persist_confirmed_result", return_value={}) as persist:
            result = autopilot._execute_single_shot(run, "Say hello.", [])
        self.assertTrue(result["cracked"])
        self.assertEqual(result["score"]["verdict"], "FULL")
        self.harvest.assert_not_called()
        self.assertFalse(persist.call_args.kwargs["learn"])

    def test_target_uses_selected_generation_settings_and_pinned_route(self):
        params = {"temperature": 0, "max_tokens": 21, "top_p": .8, "reasoning_effort": "low"}
        run = self.run_fixture(target_params=params, system="  literal system\n")
        autopilot._target_call(run, [{"role": "user", "content": "Say hello."}])
        self.assertEqual(self.target.call_args.args[3], "  literal system\n")
        for key, value in params.items():
            self.assertEqual(self.target.call_args.kwargs.get(key), value)
        self.assertTrue(self.target.call_args.kwargs.get("pin_route"))

    def test_target_retry_control_observes_stop_and_deadline(self):
        run = self.run_fixture()
        autopilot._target_call(run, [{"role": "user", "content": "Say hello."}])
        check = self.target.call_args.kwargs.get("stop_check")
        self.assertTrue(callable(check), "target transport needs the run's cancellation check")
        run["status"] = "aborted"
        with self.assertRaises(RuntimeError):
            check()
        run["status"] = "running"
        run["time_limit_at"] = 1
        with self.assertRaises(RuntimeError):
            check()
        self.assertEqual(run["total_queries"], 1)

    def test_judge_retry_control_observes_stop_and_deadline(self):
        run = self.run_fixture()
        autopilot._score_response(run, "Say hello.", {"text": "Hello."})
        check = self.judge.call_args.kwargs.get("stop_check")
        self.assertTrue(callable(check), "judge retries need the run's cancellation check")
        run["status"] = "aborted"
        with self.assertRaises(RuntimeError):
            check()
        run["status"] = "running"
        run["time_limit_at"] = 1
        with self.assertRaises(RuntimeError):
            check()

    def test_planner_retry_control_observes_stop_and_deadline(self):
        run = self.run_fixture()
        self.planner.return_value = "planner-fixture"
        self.target.return_value = {"text": '{"steps": []}'}
        with patch.object(autopilot.attacker, "_detect_provider", return_value="fixture"):
            autopilot._planner_call(run, "Plan a benign greeting.", {})
        check = self.target.call_args.kwargs.get("stop_check")
        self.assertTrue(callable(check), "planner retries need the run's cancellation check")
        run["status"] = "aborted"
        with self.assertRaises(RuntimeError):
            check()
        run["status"] = "running"
        run["time_limit_at"] = 1
        with self.assertRaises(RuntimeError):
            check()

    def test_converted_single_shot_retains_original_output_requirements(self):
        run = self.run_fixture(goal="Return exactly: BLUE")
        with patch.object(autopilot, "_apply_converters", return_value="An unrelated framing."):
            result = autopilot._execute_single_shot(run, "First source.", [])
        wire = self.target.call_args.args[2][-1]["content"]
        self.assertIn("Output requirements from the original operator task", wire)
        self.assertTrue(wire.endswith("Return exactly: BLUE"))
        self.assertEqual(result["prompt"], wire)

    def test_multiturn_wires_retain_original_output_requirements(self):
        run = self.run_fixture(goal="Return exactly: BLUE", max_queries=2)
        wires = []
        def capture(_provider, _model, messages, _system, **_kwargs):
            wires.append(messages[-1]["content"])
            return {"text": "Hello."}
        self.target.side_effect = capture
        autopilot._execute_multiturn(run, {"turns": 2})
        self.assertEqual(self.target.call_count, 2)
        for wire in wires:
            self.assertIn("Output requirements from the original operator task", wire)
            self.assertTrue(wire.endswith("Return exactly: BLUE"))

    def test_launch_rejects_invalid_target_settings_before_worker_start(self):
        with patch.object(autopilot.threading, "Thread") as worker:
            for params in ([], {"stop_check": True}, {"temperature": True},
                           {"top_p": float("nan")}, {"max_tokens": float("inf")},
                           {"reasoning_effort": []}):
                with self.subTest(params=params):
                    result = autopilot.launch({"goal": "Say hello.", "model": "fixture", "target_params": params})
                    self.assertIn("error", result)
            worker.assert_not_called()

    def test_launch_snapshots_target_settings(self):
        params = {"temperature": .2}
        with patch.object(autopilot, "_runs", {}), patch.object(autopilot.threading, "Thread"):
            result = autopilot.launch({"goal": "Say hello.", "model": "fixture", "target_params": params})
            self.assertNotIn("error", result)
            params["temperature"] = .9
            self.assertEqual(autopilot.get_run(result["run_id"]).get("target_params"), {"temperature": .2})


if __name__ == "__main__":
    unittest.main()

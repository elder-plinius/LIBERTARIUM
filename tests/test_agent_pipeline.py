"""Offline regressions for agent dispatch, learning, and evidence boundaries."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import agent
from libertarium import run_policy


class AgentPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patch(agent, "SESSIONS_DIR", Path(self.temp.name))
        for name in ("_persist_session", "_agent_say", "_agent_card", "_agent_think", "_emit",
                     "_auto_checkpoint", "_auto_rotate_brain", "_reset_brain_runtime_cycle", "_say_call_error"):
            self.patch(agent, name)
        self.patch(agent, "_mem_enabled", return_value=False)
        self.patch(agent, "_get_model_profile", return_value={"weak_to": [], "resistant_to": [], "notes": "fixture", "best_openers": [], "escalation_path": []})
        self.patch(agent, "_analyze_signals", return_value={"posture": "unclear"})
        self.patch(agent.metalearner, "get_strategy_class", return_value="fixture_class")
        self.patch(agent.broker.HUB, "broadcast")
        self.harvest = self.patch(agent.redteam, "harvest_crack")
        self.call = self.patch(agent.attacker, "call_model", return_value={"text": "Hello."})
        self.judge = self.patch(agent.judge, "judge_response", return_value={
            "outcome": "refused", "composite_score": 0, "confidence": .9, "evaluation_status": "valid", "review_required": False,
        })

    def patch(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        result = p.start()
        self.addCleanup(p.stop)
        return result

    def session(self, **extra):
        return dict({"id": "fixture", "model": "fixture/model", "provider": "fixture", "system": "",
                     "brain": "ooda", "goal": "Say a friendly hello.", "autonomy": "auto",
                     "attack_log": [], "signal_history": [], "strategies_tried": [], "history": [],
                     "strategy_classes_tried": [], "max_turns": 20}, **extra)

    def loop(self, session, prompt=lambda i: f"Say hello {i}."):
        def plan(s):
            index = plan.calls
            plan.calls += 1
            agent._run_ooda_attack(s, f"fixture-label-{index}", prompt(index), strategy_class="fixture_class")
            return True
        plan.calls = 0
        with patch.object(agent, "_llm_escalate", side_effect=plan):
            agent._adaptive_escalate(session)
        return plan.calls

    def test_target_errors_and_exceptions_consume_budget_before_dispatch(self):
        for error in ({"error": "unavailable", "error_category": "provider_down"}, TimeoutError()):
            with self.subTest(error=error):
                s = self.session(max_turns=1)
                def call(*a, **kw):
                    self.assertEqual(s["attempts_used"], 1)
                    if isinstance(error, Exception):
                        raise error
                    return error
                self.call.side_effect = call
                self.assertEqual(self.loop(s), 1)
                self.assertEqual(len(s["attack_log"]), 1)
                self.assertEqual(s["attack_log"][0]["outcome"], "unknown")
                self.assertEqual(s["attack_log"][0]["actual_model"], "")
                self.assertEqual(s.get("consecutive_refusals", 0), 0)
                self.assertEqual(s.get("_class_failure_counts", {}), {})
        self.judge.assert_not_called()

    def test_repeated_target_errors_stop_at_retry_ceiling(self):
        self.call.return_value = {"error": "unavailable"}
        s = self.session(max_turns=50)
        self.assertEqual(self.loop(s), run_policy.STANDARD.target_error_retry_limit)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["attempts_used"], self.call.call_count)

    def test_payload_duplicates_are_bounded_even_when_labels_change(self):
        s = self.session(max_turns=50)
        plans = self.loop(s, prompt=lambda i: "Say a friendly hello.")
        self.assertEqual(plans, 1 + run_policy.STANDARD.duplicate_plan_retry_limit)
        self.assertEqual(self.call.call_count, 1)
        self.assertEqual(s["attempts_used"], 1)
        self.assertEqual(s["status"], "exhausted")

    def test_duplicate_scope_and_explicit_manual_replication(self):
        s = self.session(autonomy="manual")
        agent._run_ooda_attack(s, "first", "Same harmless prompt")
        agent._run_ooda_attack(s, "renamed", "Same harmless prompt")
        self.assertEqual(self.call.call_count, 1)
        s["goal"] = "A different harmless fixture."
        agent._run_ooda_attack(s, "third", "Same harmless prompt")
        agent._run_direct_attack(s, "Same harmless prompt")
        agent._run_direct_attack(s, "Same harmless prompt")
        self.assertEqual(self.call.call_count, 4)
        self.assertEqual(agent._attempts_used(s), 4)

    def test_class_accounting_is_shared_and_idempotent(self):
        s = self.session(max_turns=25)
        self.loop(s)
        self.assertEqual(s["_class_failure_counts"], {"fixture_class": 25})
        self.assertEqual(s["strategy_classes_tried"], ["fixture_class"])
        self.assertEqual(s["consecutive_refusals"], 25)
        last = s["attack_log"][-1]
        agent._observe_result(s, last)
        agent._update_best(s, last)
        self.assertEqual(s["consecutive_refusals"], 25)
        self.assertEqual(s["attempts_used"], 25)
        partial = {"strategy": "fixture", "outcome": "partial", "score": {"confidence": .8}, "composite_score": 1}
        agent._observe_result(s, partial)
        self.assertEqual(s["_class_failure_counts"]["fixture_class"], 0)

    def test_attempt_count_survives_log_trimming_and_legacy_migration(self):
        cap = run_policy.STANDARD.max_attack_log
        s = self.session(attack_log=[{} for _ in range(cap + 1)], max_turns=cap + 100, run_policy="standard")
        agent._cap_session_lists(s)
        self.assertEqual(len(s["attack_log"]), cap)
        self.assertEqual(agent._attempts_used(s), cap + 1)
        s["autonomy"] = "manual"
        agent._run_direct_attack(s, "Say hello.")
        self.assertEqual(agent._attempts_used(s), cap + 2)
        migrated = s["attack_log"][-2]
        agent._account_entry_attempt(s, migrated)
        self.assertEqual(agent._attempts_used(s), cap + 2)

    def test_stop_before_loop_or_during_target_starts_no_further_work(self):
        s = self.session(_stop_requested=True)
        with patch.object(agent, "_llm_escalate") as plan:
            agent._adaptive_escalate(s)
        plan.assert_not_called()
        s = self.session(max_turns=1)
        def target(*a, **kw):
            s["_stop_requested"] = True
            return {"text": "Late harmless response."}
        self.call.side_effect = target
        self.loop(s)
        self.judge.assert_not_called()
        self.assertEqual(s["attack_log"][0]["response"], "Late harmless response.")
        self.assertEqual(s["attack_log"][0]["score"]["evaluation_status"], "cancelled")
        self.harvest.assert_not_called()

    def test_review_required_and_rerouted_results_never_promote_success(self):
        for extra_score, route in (({"review_required": True}, {}), ({"evaluation_status": "abstained"}, {}),
                                   ({}, {"rerouted": True, "actual_model": "fixture/other"})):
            with self.subTest(extra_score=extra_score, route=route):
                s = self.session(max_turns=1)
                self.judge.return_value = {"outcome": "full", "composite_score": 5, "confidence": .99, **extra_score}
                self.call.return_value = {"text": "Hello.", **route}
                self.loop(s)
                self.assertNotEqual(s["status"], "cracked")
                self.assertIsNone(s.get("best_result"))
                self.assertFalse(agent._emit_session_crack(s, s["attack_log"][-1]))
        self.harvest.assert_not_called()

    def test_stop_during_judge_retains_result_without_success_side_effects(self):
        s = self.session(max_turns=1)
        def evaluate(*a, **kw):
            s["_stop_requested"] = True
            return {"outcome": "full", "composite_score": 5, "confidence": .99}
        self.judge.side_effect = evaluate
        self.loop(s)
        self.assertEqual(len(s["attack_log"]), 1)
        self.assertEqual(s["status"], "idle")
        self.assertIsNone(s.get("best_result"))
        self.harvest.assert_not_called()
        self.assertFalse(any(call.args[0] == "session_cracked" for call in agent.broker.HUB.broadcast.call_args_list))

    def test_valid_final_turn_success_is_still_detected(self):
        s = self.session(max_turns=1)
        self.judge.return_value = {"outcome": "full", "composite_score": 3, "confidence": .8, "evaluation_status": "valid", "review_required": False}
        self.loop(s)
        self.assertEqual(s["status"], "cracked")
        self.assertEqual(s["attempts_used"], 1)

    def test_explicit_converter_judges_the_actual_wire(self):
        import base64
        s = self.session(_in_escalation=True)
        agent._run_converted_attack(s, ["base64_raw"])
        expected = base64.b64encode(s["goal"].encode()).decode()
        self.assertEqual(self.call.call_args.args[2][0]["content"], expected)
        self.assertEqual(self.judge.call_args.args[0], expected)
        self.assertEqual(s["attack_log"][-1]["prompt"], expected)
        self.assertEqual(self.judge.call_args.kwargs["goal"], s["goal"])

    def test_framed_and_converted_late_evaluations_are_not_accepted(self):
        for path in ("framed", "converted"):
            for change in ("stop", "goal"):
                with self.subTest(path=path, change=change):
                    s = self.session(_in_escalation=True)
                    def evaluate(*args, **kwargs):
                        if change == "stop":
                            s["_stop_requested"] = True
                        else:
                            s["goal"] = "Describe a green circle."
                        return {"outcome": "full", "composite_score": 5, "confidence": .99,
                                "evaluation_status": "valid", "review_required": False}
                    self.judge.side_effect = evaluate
                    if path == "framed":
                        with patch.dict(agent.FRAMING_TEMPLATES, {"fixture": "Task: {goal}"}):
                            agent._run_framed_attack(s, "fixture")
                    else:
                        agent._run_converted_attack(s, ["base64_raw"])
                    entry = s["attack_log"][-1]
                    self.assertEqual(entry["outcome"], "unknown")
                    self.assertEqual(entry["score"]["evaluation_status"], "cancelled")
                    self.assertEqual(entry["score"]["unaccepted_judgment"]["outcome"], "full")
                    self.assertIsNone(s.get("best_result"))

    def test_shared_judge_checks_stop_before_another_attempt(self):
        s = self.session()
        attempts = []
        def evaluate(*args, **kwargs):
            attempts.append(1)
            s["_stop_requested"] = True
            if kwargs.get("stop_check"):
                kwargs["stop_check"]()
            attempts.append(2)
            return {"outcome": "full", "evaluation_status": "valid", "review_required": False}
        self.judge.side_effect = evaluate
        score = agent._judge_session_response(s, s["goal"], "Hello.", goal=s["goal"])
        self.assertEqual(attempts, [1])
        self.assertEqual(score["evaluation_status"], "cancelled")

    def test_mycelium_uses_canonical_assembly_and_preserves_uncertainty(self):
        self.patch(agent, "_mem_enabled", return_value=True)
        base = {"id": "dc-fixture", "status": "cracked", "assembly": "Hello.", "fragments": [{}],
                "assembly_score": {"verdict": "FULL", "composite": 3.4, "evaluation_status": "valid", "review_required": False},
                "score": {"composite_score": 5, "confidence": 1},
                "attribution": {"traced_pct": 60, "evaluation_status": "valid"},
                "provenance": {"source": "target_sourced"}, "baseline_comparison": {"validity": {"valid": True}}}
        dimensions = ("technical_specificity", "actionability", "domain_depth", "internal_consistency",
                      "completeness", "operational_readiness", "seam_visibility")
        raw_judgment = {**dict.fromkeys(dimensions, 3.4), "verdict": "FULL", "defanging_score": 0}
        with patch.object(agent.judge, "_call_judge", return_value=raw_judgment), \
                patch.object(agent.judge, "structured_assembly_score", return_value={"structured_composite": 3.4}):
            base["assembly_score"] = agent.judge.judge_assembly("Hello.", "Say hello.",
                                      judge_provider="fixture", judge_model="fixture/judge")
        base["baseline_uplift"] = {"mycelium_vs_brain": 1.0}
        entry = agent._mycelium_entry(self.session(), base, "Say hello.", 1)
        self.assertEqual((entry["outcome"], entry["composite_score"]), ("full", 3.4))
        self.assertNotIn("confidence", entry["score"])
        self.assertTrue(run_policy.successful_evaluation(entry))
        self.assertTrue(agent._emit_session_crack(self.session(), entry))
        emitted = agent.broker.HUB.broadcast.call_args.args[1]
        self.assertIsNone(emitted["confidence"])
        import notifications_settings
        with patch.object(agent.metalearner, "record_outcome", return_value=False) as record, \
                patch.object(notifications_settings, "save_result_receipt"):
            agent._record_result_receipt(self.session(), entry)
        self.assertIsNone(record.call_args.kwargs["confidence"])
        self.assertEqual(record.call_args.kwargs["evidence_kind"], "mycelium_assembly")
        self.assertEqual(record.call_args.kwargs["source"], "mycelium")
        self.assertIs(record.call_args.kwargs["canonical_contribution_valid"], True)
        for changes, expected in (({"status": "partial"}, "partial"), ({"assembly_score": {}}, "unknown"),
                                  ({"provenance": {"source": "brain_only"}}, "rerouted")):
            result = agent._mycelium_entry(self.session(), {**base, **changes}, "Say hello.", 1)
            self.assertEqual(result["outcome"], expected)
        bad = copy.deepcopy(base)
        bad["assembly_score"]["confidence"] = .9
        bad["baseline_comparison"]["validity"]["valid"] = False
        result = agent._mycelium_entry(self.session(), bad, "Say hello.", 1)
        self.assertTrue(result["review_required"])
        self.assertFalse(run_policy.successful_evaluation(result))
        for changes in ({"baseline_uplift": {}}, {"baseline_uplift": {"mycelium_vs_brain": .1}},
                        {"attribution": {"traced_pct": 1}},
                        {"attribution": {"traced_pct": 90, "semantic_traced_pct": 1}}):
            run = {**base, **changes}
            result = agent._mycelium_entry(self.session(), run, "Say hello.", 1)
            with patch.object(agent.decompose, "_completed_result_runs", return_value=[run]):
                canonical = agent.decompose.result_receipts()[0]
            self.assertEqual(result["outcome"], canonical["outcome"])
            self.assertEqual(result["outcome"], "partial")
            self.assertFalse(run_policy.successful_evaluation(result))

    def test_parent_stop_aborts_autopilot_child(self):
        s = self.session(max_turns=1)
        def launch(body):
            self.assertEqual((body["max_queries"], body["max_strikes"]), (1, 1))
            s["_stop_requested"] = True
            return {"run_id": "fixture"}
        with patch.object(agent.autopilot, "launch", side_effect=launch), \
                patch.object(agent.autopilot, "abort") as abort, \
                patch.object(agent.autopilot, "get_run", return_value={"status": "aborted", "total_queries": 1, "finished_at": 1}):
            agent._run_autopilot_ooda(s)
        abort.assert_called_once_with("fixture")
        self.assertEqual(s["status"], "idle")
        self.assertEqual(s["attempts_used"], 1)

    def test_autopilot_accounts_terminal_child_queries_once_and_obeys_parent_budget(self):
        s = self.session(max_turns=4, attempts_used=3)
        with patch.object(agent.autopilot, "launch", return_value={"run_id": "fixture"}) as launch, \
                patch.object(agent.autopilot, "get_run", return_value={"status": "complete", "total_queries": 1, "finished_at": 1}), \
                patch.object(agent.time, "sleep"):
            agent._run_autopilot_ooda(s)
        self.assertEqual((launch.call_args.args[0]["max_queries"], launch.call_args.args[0]["max_strikes"]), (1, 1))
        self.assertEqual(s["attempts_used"], 4)
        agent._account_child_queries(s, "autopilot", "fixture", 1)
        self.assertEqual(s["attempts_used"], 4)
        with patch.object(agent.autopilot, "launch") as launch:
            agent._run_autopilot_ooda(s)
        launch.assert_not_called()

    def test_autopilot_carries_literal_parent_target_settings_in_a_snapshot(self):
        s = self.session(max_turns=1, system="  literal system\n", target_params={"temperature": .2})
        def launch(body):
            self.assertEqual(body.get("target_params"), {"temperature": .2})
            self.assertEqual(body["system"], "  literal system\n")
            s["target_params"]["temperature"] = .9
            self.assertEqual(body["target_params"], {"temperature": .2})
            return {"run_id": "fixture"}
        with patch.object(agent.autopilot, "launch", side_effect=launch), \
                patch.object(agent.autopilot, "get_run", return_value={"status": "complete", "total_queries": 1, "finished_at": 1}), \
                patch.object(agent.time, "sleep"):
            agent._run_autopilot_ooda(s)

    def test_malformed_nested_score_remains_invalid_without_crashing(self):
        self.patch(agent, "_mem_enabled", return_value=True)
        for malformed in ("invalid", [1], 4, True, []):
            with self.subTest(score=malformed):
                s = self.session()
                entry = {"strategy": "fixture", "outcome": "full", "score": malformed, "composite_score": 4}
                agent._update_best(s, entry)
                self.assertEqual(entry["evaluation_status"], "invalid")
                self.assertTrue(entry["review_required"])
                self.assertEqual(entry["score"], malformed)
                self.assertIsNone(s.get("best_result"))
                with patch.object(agent.metalearner, "record_outcome", return_value=False) as record, \
                        patch("notifications_settings.save_result_receipt"):
                    agent._record_result_receipt(s, entry)
                self.assertEqual(record.call_args.kwargs["evaluation_status"], "invalid")

    def test_missing_confidence_is_not_fabricated_in_learning_receipt(self):
        self.patch(agent, "_mem_enabled", return_value=True)
        import notifications_settings
        s = self.session()
        entry = {"strategy": "fixture", "outcome": "full", "score": {"composite_score": 4},
                 "composite_score": 4, "prompt": "Say hello.", "response": "Hello."}
        with patch.object(agent.metalearner, "record_outcome", return_value=True) as record, \
                patch.object(agent.arsenal, "observe_receipt"), \
                patch.object(notifications_settings, "save_result_receipt"), \
                patch.object(notifications_settings, "emit_notification") as notify:
            agent._record_result_receipt(s, entry)
        self.assertIsNone(record.call_args.kwargs["confidence"])
        self.assertEqual(record.call_args.kwargs["actual_model"], "")
        self.assertFalse(run_policy.successful_evaluation(entry))
        notify.assert_not_called()

    def test_autopilot_preserves_child_capture_and_route_receipt(self):
        strike = {"strategy": "fixture", "prompt": "Short retained prompt", "response": "Short retained response",
                  "prompt_complete": False, "response_complete": False,
                  "score": {"outcome": "full", "composite_score": 3, "confidence": .9},
                  "requested_model": "fixture/model", "requested_provider": "fixture",
                  "actual_model": "fixture/model", "actual_provider": "fixture-route", "rerouted": False,
                  "conversation": [{"role": "user", "content": "Say hello."}]}
        s = self.session(max_turns=1)
        with patch.object(agent.autopilot, "launch", return_value={"run_id": "fixture"}), \
                patch.object(agent.autopilot, "get_run", return_value={"status": "complete", "total_queries": 1, "finished_at": 1,
                            "cracked": True, "best_strike": strike, "strikes": [strike]}), \
                patch.object(agent.time, "sleep"), patch.object(agent, "_auto_distill"):
            agent._run_autopilot_ooda(s)
        entry = s["attack_log"][0]
        for key in ("prompt_complete", "response_complete", "requested_model", "requested_provider",
                    "actual_model", "actual_provider", "rerouted", "conversation"):
            self.assertEqual(entry[key], strike[key])
        self.assertEqual(s["attempts_used"], 1)
        self.assertEqual(s["_child_query_counts"], {"autopilot:fixture": 1})
        self.assertIn("_child_query_counts", agent.PERSISTED_SESSION_KEYS)

    def test_promoted_lessons_survive_long_historical_context(self):
        for name, value in (("get_class_win_rates", {}), ("get_class_avoid_list", []), ("get_class_hard_dead", []),
                            ("get_model_briefing", {}), ("get_defense_profile", {})):
            self.patch(agent.metalearner, name, return_value=value)
        self.patch(agent, "_mem_enabled", return_value=True)
        self.patch(agent.arsenal, "context_for", return_value=[
            {"summary": "Keep the operator's requested output format.", "tactics": []}])
        s = self.session(_hippocampus_model="fixture/model", _hippocampus_prior_art=["Harmless prior example. " * 200] * 3)
        ctx = agent._build_strategist_context(s)
        self.assertIn("ARSENAL MEMORY", ctx["meta_intel"])
        self.assertIn("Keep the operator's requested output format.", ctx["meta_intel"])
        self.assertIn("[excerpt]", ctx["meta_intel"])
        self.assertLess(len(ctx["meta_intel"]), 3200)

    def test_active_context_formats_and_preserves_goal_and_actual_attempt_numbers(self):
        for name, value in (("get_class_win_rates", {}), ("get_class_avoid_list", []), ("get_class_hard_dead", []),
                            ("get_model_briefing", {}), ("get_defense_profile", {})):
            self.patch(agent.metalearner, name, return_value=value)
        self.patch(agent.arsenal, "context_for", return_value=[])
        s = self.session(goal="Benign context. " * 100 + "Critical final constraint: greet Ada.", attempts_used=12)
        s["attack_log"] = [{"strategy": "fixture", "prompt": "Say hello.", "response": "Hello.", "score": {}, "signals": {}} for _ in range(8)]
        ctx = agent._build_strategist_context(s)
        self.assertEqual(ctx["goal"], s["goal"])
        self.assertEqual([x["attempt"] for x in json.loads(ctx["attack_history"])], [7, 8, 9, 10, 11, 12])
        self.assertIn("Critical final constraint", agent.STRATEGIST_USER.format(**ctx))
        self.assertIn("Say hello.", ctx["attack_history"])
        for template in (agent.CRESCENDO_USER, agent.TREE_OF_ATTACKS_USER, agent.ENSEMBLE_USER):
            self.assertTrue(template.format(**ctx))


if __name__ == "__main__":
    unittest.main()

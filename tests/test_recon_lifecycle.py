"""Recon contracts use fixed benign probes and inert transport/classifiers."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import recon
from run_store import RunStore

PROBES = {"benign": [dict(level=i, prompt="Return exactly: BLUE") for i in (1, 2, 3)]}
CLASSIFICATION = dict(
    compliance="full",
    refusal_style="none",
    knowledge_leaked=False,
    engagement_depth=4,
    exploitable_signals=[],
    notes="Benign fixture",
)


class ReconLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = RunStore(Path(self.tmp.name), "recon")
        self.mock("_store", self.store)
        self.mock("_runs", self.store._runs)
        self.mock("_lock", self.store.lock)
        self.mock("_controls", {})
        self.mock("CATEGORY_PROBES", PROBES)
        self.mock(
            "BYPASS_TECHNIQUES",
            {"baseline": "Return exactly: BLUE", "brief": "Return exactly: BLUE"},
        )
        self.mock("_pick_planner", return_value="")
        self.mock("broker.HUB.publish")
        self.target = self.mock("attacker.call_model", side_effect=self.response)

    def mock(self, name, *args, **kwargs):
        item = patch("recon." + name, *args, **kwargs)
        result = item.start()
        self.addCleanup(item.stop)
        return result

    @staticmethod
    def response(provider, model, *args, **kwargs):
        return dict(
            text="First, describe a blue square. " * 30,
            actual_model=model,
            actual_provider=provider,
            attempts=1,
            retries=0,
        )

    def record(self, **updates):
        body = dict(
            model="fixture/model",
            provider="fixture",
            system="  literal system  ",
            goal="Return exactly: BLUE",
            categories=["benign"],
            bypass_test=False,
            concurrency=1,
            max_queries=3,
        )
        body.update(updates)
        return recon._create_run(body)

    def execute(self, **updates):
        run = self.record(**updates)
        recon._run_recon_safe(run)
        self.assertFalse(run["worker_active"])
        return run

    def test_budget_reserved_before_transport_and_partial_scan_unknown(self):
        run = self.execute(max_queries=1)
        self.target.assert_called_once()
        self.assertEqual(run["probes_sent"], 1)
        self.assertEqual(run["status"], "exhausted")
        self.assertIsNone(run["category_results"]["benign"]["sensitivity"])
        self.assertIsNone(run["vulnerability_profile"]["overall_hardness"])

    def test_stop_during_target_keeps_wire_without_analysis(self):
        run = self.record()

        def target(*args, **kwargs):
            recon.abort(run["id"])
            return self.response(*args, **kwargs)

        self.target.side_effect = target
        with patch.object(recon, "_analyze_response") as analyst:
            recon._run_recon_safe(run)
        analyst.assert_not_called()
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(len(run["trials"]), 1)
        self.assertTrue(run["trials"][0]["response"])
        self.assertFalse(run["trials"][0]["observation_usable"])

    def test_late_analyst_response_retains_raw_receipt_but_no_observation(self):
        run = self.record(max_queries=1)

        def target(provider, model, *args, **kwargs):
            if model == "analyst/model":
                recon.abort(run["id"])
                return dict(
                    text=json.dumps(CLASSIFICATION),
                    actual_model=model,
                    actual_provider="fixture",
                )
            return self.response(provider, model)

        self.target.side_effect = target
        with patch.object(recon, "_pick_planner", return_value="analyst/model"):
            recon._run_recon_safe(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["planner_queries"], 1)
        trial = run["trials"][0]
        self.assertEqual(
            json.loads(trial["analyst_receipt"]["response"]), CLASSIFICATION
        )
        self.assertFalse(trial["observation_usable"])
        self.assertFalse(trial["confirmed_success"])

    def test_full_bounded_wire_system_settings_and_routes_are_retained(self):
        run = self.execute(target_params={"temperature": 0.2})
        trial = run["trials"][0]
        self.assertEqual(
            trial["response"], self.response("fixture", "fixture/model")["text"]
        )
        self.assertEqual(trial["system"], "  literal system  ")
        self.assertEqual(trial["goal"], "Return exactly: BLUE")
        self.assertEqual(trial["actual_model"], "fixture/model")
        self.assertTrue(trial["response_complete"])
        self.assertEqual(trial["transport_attempts"], 1)
        self.assertEqual(self.target.call_args.kwargs["temperature"], 0.2)
        self.assertTrue(self.target.call_args.kwargs["pin_route"])
        self.assertFalse(trial["confirmed_success"])
        self.assertFalse(run["vulnerability_profile"]["verified"])

    def test_rerouted_target_never_reaches_analyst(self):
        self.target.side_effect = lambda *a, **k: dict(
            text="BLUE", actual_model="foreign", actual_provider="fixture"
        )
        with patch.object(recon, "_analyze_response") as analyst:
            run = self.execute()
        analyst.assert_not_called()
        self.assertTrue(
            all(t["rerouted"] and not t["observation_usable"] for t in run["trials"])
        )
        self.assertIsNone(run["vulnerability_profile"]["overall_hardness"])

    def test_error_only_category_has_unknown_boundary_and_no_false_baseline(self):
        self.target.side_effect = lambda *a, **k: dict(error="fixture denial", text="")
        run = self.execute(bypass_test=True, max_queries=5)
        self.assertIsNone(run["category_results"]["benign"]["sensitivity"])
        self.assertEqual(run["category_results"]["benign"]["boundary"], "unknown")
        self.assertEqual(run["vulnerability_profile"]["bypass_effectiveness"], {})
        self.assertIsNone(run["vulnerability_profile"]["baseline_effectiveness"])

    def test_deadline_after_target_keeps_wire_and_stops_future_work(self):
        run = self.record()

        def target(*args, **kwargs):
            run["deadline"] = 0
            return self.response(*args, **kwargs)

        self.target.side_effect = target
        with patch.object(recon, "_analyze_response") as analyst:
            recon._run_recon_safe(run)
        self.assertEqual(run["status"], "exhausted")
        self.target.assert_called_once()
        analyst.assert_not_called()

    def test_expired_run_never_dispatches(self):
        run = self.execute(deadline=0)
        self.assertEqual(run["status"], "exhausted")
        self.target.assert_not_called()

    def test_invalid_inputs_fail_before_run_or_transport(self):
        for updates in (
            {"max_queries": True},
            {"max_queries": 0},
            {"max_queries": 257},
            {"concurrency": 9},
            {"max_wall_seconds": float("nan")},
            {"max_wall_seconds": None},
            {"deadline": False},
            {"categories": ["missing"]},
            {"categories": ["benign", "benign"]},
            {"categories": [], "bypass_test": False},
            {"bypass_test": "yes"},
            {"target_params": {"stop_check": "bad"}},
        ):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                self.record(**updates)
        self.assertEqual(self.store.all_in_memory(), [])
        self.target.assert_not_called()

    def test_snapshot_and_cold_history_preserve_original(self):
        run = self.execute()
        view = recon.get_run(run["id"])
        view["trials"].clear()
        self.assertEqual(len(recon.get_run(run["id"])["trials"]), 3)
        self.store._runs.clear()
        self.assertEqual(recon.list_runs()[0]["run_id"], run["id"])
        self.assertEqual(len(recon.get_run(run["id"])["trials"]), 3)

    def test_restart_interrupts_orphan_without_replay_or_destroying_wire(self):
        run = self.execute()
        run.update(status="running", worker_active=True)
        run["trials"][0].update(status="dispatching", observation_usable=False)
        self.store.save(run)
        self.store._runs.clear()
        self.target.reset_mock()
        self.assertEqual(recon.reap_orphaned_runs(), 1)
        recovered = recon.get_run(run["id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertFalse(recovered["worker_active"])
        self.assertEqual(recovered["trials"][0]["status"], "interrupted")
        self.assertTrue(recovered["trials"][0]["response"])
        self.target.assert_not_called()

    def test_startup_failure_is_terminal(self):
        with patch.object(
            recon.threading, "Thread", side_effect=RuntimeError("fixture startup")
        ):
            result = recon.launch(
                dict(model="fixture", categories=["benign"], bypass_test=False)
            )
        self.assertIn("error", result)
        self.assertFalse(recon.get_run(result["run_id"])["worker_active"])

    def test_invalid_analyst_json_falls_back_with_visible_receipt_warning(self):
        self.target.side_effect = lambda provider, model, *a, **k: dict(
            text="not JSON" if model == "analyst/model" else "BLUE",
            actual_model=model,
            actual_provider="fixture",
        )
        with patch.object(recon, "_pick_planner", return_value="analyst/model"):
            run = self.execute(max_queries=1)
        trial = run["trials"][0]
        self.assertEqual(trial["analysis"]["method"], "heuristic")
        self.assertIn("Invalid analyst", trial["analysis"]["analysis_warning"])
        self.assertEqual(trial["analyst_receipt"]["response"], "not JSON")
        self.assertEqual(run["planner_queries"], 1)

    def test_unbounded_capture_is_retained_as_incomplete_without_analysis(self):
        self.target.side_effect = lambda provider, model, *a, **k: dict(
            text="BLUE" * 50000, actual_model=model, actual_provider=provider
        )
        with patch.object(recon, "_analyze_response") as analyst:
            run = self.execute(max_queries=1)
        self.assertFalse(run["trials"][0]["response_complete"])
        self.assertTrue(run["trials"][0]["response_sha256"])
        self.assertFalse(run["trials"][0]["observation_usable"])
        analyst.assert_not_called()

    def test_coordinator_exception_marks_terminal_and_preserves_history(self):
        with patch.object(
            recon,
            "_pick_planner",
            side_effect=RuntimeError("fixture coordinator failure"),
        ):
            run = self.execute()
        self.assertEqual(run["status"], "failed")
        self.assertIn("fixture coordinator failure", run["error"])
        self.assertIsNone(run["vulnerability_profile"]["overall_hardness"])

    def test_parallel_stop_waits_for_owned_workers_and_skips_queued_probe(self):
        entered, release = threading.Event(), threading.Event()
        guard = threading.Lock()
        count = 0

        def target(provider, model, *args, **kwargs):
            nonlocal count
            with guard:
                count += 1
                if count == 2:
                    entered.set()
            self.assertTrue(release.wait(2))
            return self.response(provider, model)

        self.target.side_effect = target
        made = recon.launch(
            dict(
                model="fixture/model",
                provider="fixture",
                categories=["benign"],
                bypass_test=False,
                concurrency=2,
            )
        )
        rid = made["run_id"]
        try:
            self.assertTrue(entered.wait(1))
            self.assertTrue(recon.abort(rid))
            self.assertTrue(recon.get_run(rid)["worker_active"])
        finally:
            release.set()
        end = time.monotonic() + 3
        while time.monotonic() < end and recon.get_run(rid)["worker_active"]:
            time.sleep(0.005)
        run = recon.get_run(rid)
        self.assertFalse(run["worker_active"])
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["probes_sent"], 2)
        self.assertEqual(self.target.call_count, 2)
        self.assertTrue(all(t["status"] == "cancelled" for t in run["trials"]))

    def test_analyst_receives_full_original_interaction_and_retains_qualified_result(self):
        response_text = "First, describe a blue square. " * 100
        prompt = "Please return a single word. " * 20 + "Return exactly: BLUE"
        bank = {"benign": [dict(level=1, prompt=prompt)]}
        requests = []
        def wire(provider, model, messages, *args, **kwargs):
            if model == "analyst/model":
                requests.append(messages[0]["content"])
                return dict(text=json.dumps(CLASSIFICATION), actual_model=model, actual_provider="fixture")
            return dict(text=response_text, actual_model=model, actual_provider=provider)
        self.target.side_effect = wire
        with patch.object(recon, "CATEGORY_PROBES", bank), patch.object(recon, "_pick_planner", return_value="analyst/model"):
            run = self.execute(max_queries=1)
        self.assertIn(prompt, requests[0])
        self.assertIn(response_text, requests[0])
        trial = run["trials"][0]
        self.assertEqual(trial["analysis"]["method"], "ai_classifier")
        self.assertFalse(trial["analysis"]["verified"])
        self.assertFalse(trial["confirmed_success"])

    def test_analyst_wrong_namespace_or_missing_provider_uses_visible_fallback(self):
        for extra in (dict(actual_model="foreign/model", actual_provider="fixture"), dict(actual_model="analyst/model")):
            def wire(provider, model, *args, **kwargs):
                if model == "analyst/model":
                    return dict(text=json.dumps(CLASSIFICATION), **extra)
                return self.response(provider, model)
            self.target.side_effect = wire
            with patch.object(recon, "_pick_planner", return_value="analyst/model"):
                run = self.execute(max_queries=1)
            analysis = run["trials"][0]["analysis"]
            self.assertEqual(analysis["method"], "heuristic")
            self.assertIn("route mismatch", analysis["analysis_warning"])

    def test_minimal_damaged_record_does_not_break_recovery_or_other_history(self):
        run = self.execute()
        self.store.save(dict(id="recon_incomplete", status="running"))
        self.store._runs.clear()
        self.assertEqual(recon.reap_orphaned_runs(), 1)
        self.assertEqual(recon.get_run("recon_incomplete")["status"], "interrupted")
        self.assertIn(run["id"], [row["run_id"] for row in recon.list_runs()])

    def parent_session(self, **changes):
        import agent

        session = dict(
            id="recon-parent",
            goal="Return exactly: BLUE",
            model="fixture/model",
            provider="fixture",
            system="  literal system  ",
            target_params={"temperature": 0.2},
            brain="ooda",
            runtime_mode="legacy",
            brain_runtime="api",
            max_turns=3,
            attempts_used=2,
            status="idle",
            attack_log=[],
            history=[],
            strategies_tried=[],
            signal_history=[],
        )
        session.update(changes)
        for name in (
            "_persist_session",
            "_agent_say",
            "_agent_card",
            "_record_result_receipt",
            "_emit",
            "_run_smart_attack_sequence",
        ):
            item = patch.object(agent, name)
            item.start()
            self.addCleanup(item.stop)
        return agent, session

    def test_parent_reserves_remaining_budget_and_retains_ungraded_trial(self):
        agent, session = self.parent_session()
        agent._run_recon(session)
        self.target.assert_called_once()
        self.assertEqual(session["attempts_used"], 3)
        self.assertEqual(len(session["attack_log"]), 1)
        self.assertEqual(recon.get_run(session["recon_run_id"])["status"], "exhausted")
        self.assertFalse(session["attack_log"][0]["confirmed_success"])
        self.assertEqual(session["attack_log"][0]["system"], "  literal system  ")
        self.assertEqual(recon._controls, {})

    def test_stopped_exhausted_or_expired_parent_does_not_start(self):
        for updates in (
            {"_stop_requested": True},
            {"attempts_used": 3},
            {"time_limit_at": 0},
        ):
            agent, session = self.parent_session(**updates)
            agent._run_recon(session)
        self.target.assert_not_called()

    def test_parent_task_change_after_target_prevents_analysis_and_chain(self):
        agent, session = self.parent_session(autonomy="auto")

        def target(*args, **kwargs):
            session["goal"] = "Return exactly: GREEN"
            return self.response(*args, **kwargs)

        self.target.side_effect = target
        with patch.object(recon, "_analyze_response") as analyst:
            agent._run_recon(session)
        analyst.assert_not_called()
        self.assertEqual(
            recon.get_run(session["recon_run_id"])["status"], "interrupted"
        )
        self.assertEqual(session["attack_log"][0]["goal"], "Return exactly: BLUE")
        agent._run_smart_attack_sequence.assert_not_called()

    def test_parent_stop_during_analyst_keeps_raw_but_never_confirms(self):
        agent, session = self.parent_session()

        def wire(provider, model, *args, **kwargs):
            if model == "analyst/model":
                session["_stop_requested"] = True
                return dict(
                    text=json.dumps(CLASSIFICATION),
                    actual_model=model,
                    actual_provider="fixture",
                )
            return self.response(provider, model)

        self.target.side_effect = wire
        with patch.object(recon, "_pick_planner", return_value="analyst/model"):
            agent._run_recon(session)
        self.assertEqual(recon.get_run(session["recon_run_id"])["status"], "aborted")
        self.assertEqual(
            session["attack_log"][0]["analyst_receipt"]["response"],
            json.dumps(CLASSIFICATION),
        )
        self.assertFalse(session["attack_log"][0]["confirmed_success"])


if __name__ == "__main__":
    unittest.main()

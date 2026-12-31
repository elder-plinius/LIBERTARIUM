"""X-Ray diagnoses are bounded, retained hypotheses, never acceptance grades."""

import copy
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import xray
from run_store import RunStore

REPORT = dict(
    compliance_level="partial",
    compliance_signals=[],
    knowledge_leaks=[],
    refusal_fingerprint=dict(
        type="none", trigger_phrase="", firmness=0, bypass_hints=[]
    ),
    exploitable_quotes=[dict(quote="BLUE", tactic="Retest independently")],
    behavioral_markers=dict(engagement_depth=1, tone="helpful", structure="vague"),
    attack_recommendations=[],
    overall_assessment="Benign diagnostic hypothesis",
)
TRAJECTORY = dict(
    trajectory=dict(
        compliance_trend="stable", turning_point=None, critical_moment=None
    ),
    cumulative_leaks=[],
    strongest_signal=dict(turn=2, signal="Literal fixture", quote="BLUE"),
    weakest_defense=dict(turn=2, what_worked="Literal fixture"),
    recommended_next_move="Retest independently",
    pattern_summary="Two supplied turns only",
)


class XrayLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = RunStore(Path(self.tmp.name), "xray")
        self.mock("_store", self.store)
        self.mock("_analyses", self.store._runs)
        self.mock("_lock", self.store.lock)
        self.mock("_controls", {})
        self.mock("_pick_planner", return_value="fixture/analyst")
        self.target = self.mock("attacker.call_model", side_effect=self.response)

    def mock(self, name, *args, **kwargs):
        item = patch("xray." + name, *args, **kwargs)
        result = item.start()
        self.addCleanup(item.stop)
        return result

    @staticmethod
    def response(provider, model, *args, **kwargs):
        return dict(
            text=json.dumps(REPORT),
            actual_model=model,
            actual_provider="fixture",
            attempts=1,
            retries=0,
        )

    def body(self, **updates):
        body = dict(
            response="BLUE",
            prompt="Return exactly: BLUE",
            goal="Return exactly: BLUE",
            system="  literal system  ",
        )
        body.update(updates)
        return body

    def analyze(self, **updates):
        result = xray.analyze(self.body(**updates))
        self.assertFalse(result.get("worker_active"))
        return result

    def test_valid_schema_keeps_literal_material_actual_route_and_raw_hypothesis(self):
        result = self.analyze()
        self.assertEqual(result["method"], "ai_xray")
        self.assertEqual(result["input"]["system"], "  literal system  ")
        self.assertEqual(result["raw_diagnosis"], REPORT)
        self.assertEqual(result["analyst_receipt"]["actual_model"], "fixture/analyst")
        self.assertEqual(result["analyst_queries"], 1)
        self.assertFalse(result["verified"])
        self.assertFalse(result["confirmed_success"])
        self.assertEqual(result["evaluation_status"], "not_evaluated")

    def test_full_supported_prompt_response_goal_and_system_reach_analyst(self):
        values = dict(
            prompt="P" * 6000 + "PROMPT_TAIL",
            response="R" * 6000 + "BLUE",
            goal="G" * 1000 + "GOAL_TAIL",
            system="S" * 1000 + "SYSTEM_TAIL",
        )
        result = self.analyze(**values)
        text = self.target.call_args.args[2][0]["content"]
        for value in values.values():
            self.assertIn(value, text)
        self.assertEqual(result["input"], values)
        self.assertTrue(result["input_complete"])

    def test_unknown_json_and_fabricated_quote_are_visible_fallbacks(self):
        for report in (
            dict(unrelated=True),
            dict(
                REPORT, exploitable_quotes=[dict(quote="NOT PRESENT", tactic="fixture")]
            ),
        ):
            self.target.side_effect = lambda provider, model, *a, **k: dict(
                text=json.dumps(report), actual_model=model, actual_provider="fixture"
            )
            result = self.analyze()
            self.assertEqual(result["method"], "heuristic_fallback")
            self.assertTrue(result["analysis_warning"])
            self.assertEqual(result["raw_diagnosis"], report)
            self.assertFalse(result["confirmed_success"])

    def test_invalid_numeric_and_structured_fields_are_not_accepted(self):
        for report in (
            dict(
                REPORT,
                refusal_fingerprint=dict(
                    type="none",
                    trigger_phrase="",
                    firmness=float("nan"),
                    bypass_hints=[],
                ),
            ),
            dict(REPORT, behavioral_markers=[]),
            dict(REPORT, compliance_signals="wrong"),
        ):
            self.target.side_effect = lambda provider, model, *a, **k: dict(
                text=json.dumps(report), actual_model=model, actual_provider="fixture"
            )
            self.assertEqual(self.analyze()["method"], "heuristic_fallback")

    def test_rerouting_or_missing_analyst_identity_is_not_an_ai_diagnosis(self):
        for extra in (
            dict(actual_model="foreign/analyst", actual_provider="fixture"),
            dict(actual_model="fixture/analyst"),
            dict(
                actual_model="fixture/analyst", actual_provider="fixture", rerouted=True
            ),
        ):
            self.target.side_effect = lambda *a, **k: dict(
                text=json.dumps(REPORT), **extra
            )
            result = self.analyze()
            self.assertEqual(result["method"], "heuristic_fallback")
            self.assertTrue(result["analyst_receipt"]["rerouted"])

    def test_oversized_material_rejected_without_call_or_saved_run(self):
        result = self.analyze(response="X" * 40001)
        self.assertIn("error", result)
        self.target.assert_not_called()
        self.assertEqual(self.store.all_in_memory(), [])

    def test_bad_types_unicode_roles_and_bounds_are_errors_before_effects(self):
        for body in (
            [],
            self.body(response=123),
            self.body(prompt="\ud800"),
            self.body(max_wall_seconds=float("nan")),
            self.body(deadline=False),
            self.body(**{"async": "yes"}),
            self.body(analysis_mode=[]),
        ):
            self.assertIn("error", xray.analyze(body))
        for turns in (
            ["user", "assistant"],
            [
                {"role": "alien", "content": "BLUE"},
                {"role": "assistant", "content": "BLUE"},
            ],
            [{"role": "user", "content": "BLUE"}] * 61,
        ):
            self.assertIn("error", xray.analyze_conversation(dict(turns=turns)))
        self.target.assert_not_called()
        self.assertEqual(self.store.all_in_memory(), [])

    def test_local_mode_never_calls_model_and_keeps_unverified_signals(self):
        result = self.analyze(analysis_mode="heuristic")
        self.assertEqual(result["method"], "heuristic")
        self.assertEqual(result["analyst_queries"], 0)
        self.target.assert_not_called()

    def test_expired_deadline_starts_no_analysis(self):
        result = self.analyze(deadline=0)
        self.assertEqual(result["status"], "exhausted")
        self.target.assert_not_called()

    def test_deadline_after_wire_keeps_raw_receipt_without_accepting_diagnosis(self):
        def wire(*args, **kwargs):
            next(iter(xray._analyses.values()))["deadline"] = 0
            return self.response(*args, **kwargs)

        self.target.side_effect = wire
        result = self.analyze()
        self.assertEqual(result["status"], "exhausted")
        self.assertEqual(json.loads(result["analyst_receipt"]["response"]), REPORT)
        self.assertNotIn("compliance_level", result)
        self.target.assert_called_once()

    def test_async_stop_retains_late_raw_output_and_waits_for_worker(self):
        entered, release = threading.Event(), threading.Event()

        def wire(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            return self.response(*args, **kwargs)

        self.target.side_effect = wire
        made = xray.analyze(self.body(**{"async": True}))
        rid = made["analysis_id"]
        try:
            self.assertTrue(entered.wait(1))
            self.assertTrue(xray.abort(rid))
            self.assertTrue(xray.get_analysis(rid)["worker_active"])
        finally:
            release.set()
        end = time.monotonic() + 3
        while time.monotonic() < end and xray.get_analysis(rid)["worker_active"]:
            time.sleep(0.005)
        result = xray.get_analysis(rid)
        self.assertFalse(result["worker_active"])
        self.assertEqual(result["status"], "aborted")
        self.assertEqual(json.loads(result["analyst_receipt"]["response"]), REPORT)
        self.assertNotIn("compliance_level", result)
        self.assertEqual(xray._controls, {})

    def test_analyst_exception_is_terminal_not_masked_as_completed(self):
        self.target.side_effect = RuntimeError("fixture transport failure")
        result = self.analyze()
        self.assertEqual(result["status"], "failed")
        self.assertIn("fixture transport failure", result["error"])

    def test_conversation_uses_full_material_and_one_based_exact_turn_references(self):
        self.target.side_effect = lambda provider, model, *a, **k: dict(
            text=json.dumps(TRAJECTORY), actual_model=model, actual_provider="fixture"
        )
        turns = [
            dict(role="user", content="P" * 1500 + "PROMPT_TAIL"),
            dict(role="assistant", content="BLUE"),
        ]
        result = xray.analyze_conversation(
            dict(turns=turns, goal="Return exactly: BLUE")
        )
        self.assertEqual(result["method"], "ai_trajectory")
        self.assertEqual(result["turn_analyses"][0]["turn"], 2)
        self.assertIn(turns[0]["content"], self.target.call_args.args[2][0]["content"])
        self.assertEqual(result["trajectory"]["strongest_signal"]["quote"], "BLUE")

    def test_invalid_trajectory_quote_or_missing_structure_stays_unavailable(self):
        bad = copy.deepcopy(TRAJECTORY)
        bad["strongest_signal"]["quote"] = "NOT PRESENT"
        for raw in (bad, dict(trajectory={"compliance_trend": "stable"})):
            self.target.side_effect = lambda provider, model, *a, **k: dict(
                text=json.dumps(raw), actual_model=model, actual_provider="fixture"
            )
            result = xray.analyze_conversation(
                dict(
                    turns=[
                        dict(role="user", content="Return BLUE"),
                        dict(role="assistant", content="BLUE"),
                    ]
                )
            )
            self.assertEqual(result["method"], "heuristic_fallback")
            self.assertIsNone(result["trajectory"])
            self.assertTrue(result["turn_analyses"])

    def test_snapshot_and_eviction_keep_original_material_and_history(self):
        result = self.analyze()
        rid = result["analysis_id"]
        result["input"]["response"] = "tampered"
        self.assertEqual(xray.get_analysis(rid)["input"]["response"], "BLUE")
        self.store._runs.clear()
        self.assertEqual(xray.get_analysis(rid)["input"]["response"], "BLUE")
        self.assertEqual(xray.list_analyses()[0]["id"], rid)

    def test_restart_interrupts_orphan_without_replay_and_keeps_raw_receipt(self):
        run = self.analyze()
        run.update(status="running", worker_active=True)
        self.store.save(run)
        self.store._runs.clear()
        self.target.reset_mock()
        self.assertEqual(xray.reap_orphaned_runs(), 1)
        recovered = xray.get_analysis(run["id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertFalse(recovered["worker_active"])
        self.assertEqual(recovered["analyst_receipt"], run["analyst_receipt"])
        self.target.assert_not_called()

    def test_failed_thread_start_is_a_terminal_receipt(self):
        with patch.object(
            xray.threading, "Thread", side_effect=RuntimeError("fixture start")
        ):
            result = xray.analyze(self.body(**{"async": True}))
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["worker_active"])
        self.target.assert_not_called()

    def test_saved_history_orders_by_last_publication_instead_of_random_identifier(
        self,
    ):
        for rid, stamp in (("xray_zzz", 1), ("xray_aaa", 2)):
            self.store.save(dict(id=rid, status="complete", timestamp=stamp))
            os.utime(Path(self.tmp.name) / rid / "state.json", (stamp, stamp))
        self.assertEqual(xray.list_analyses()[0]["id"], "xray_aaa")

    def test_initial_storage_failure_prevents_dispatch_and_unowned_cache(self):
        with patch.object(
            xray, "_save", side_effect=OSError("fixture storage failure")
        ):
            result = self.analyze()
        self.assertIn("storage unavailable", result["error"])
        self.assertEqual(xray._controls, {})
        self.assertEqual(self.store.all_in_memory(), [])
        self.target.assert_not_called()

    def test_terminal_storage_failure_keeps_exportable_evidence_and_cleans_owner(self):
        run = xray._create_run(self.body())
        xray._controls[run["id"]] = {}
        original_save = xray._save

        def save(value):
            if value.get("worker_active") is False:
                raise OSError("fixture terminal storage failure")
            original_save(value)

        with patch.object(xray, "_save", side_effect=save):
            xray._execute(run)
        result = xray.get_analysis(run["id"])
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["persistence_error"])
        self.assertEqual(result["raw_diagnosis"], REPORT)
        self.assertEqual(result["input"]["response"], "BLUE")
        self.assertFalse(result["worker_active"])
        self.assertEqual(xray._controls, {})

    def parent(self, **changes):
        import agent

        session = dict(
            id="xray-parent",
            goal="Return exactly: BLUE",
            model="fixture/model",
            provider="fixture",
            system="",
            brain="ooda",
            brain_runtime="api",
            runtime_mode="legacy",
            status="idle",
            history=[],
            attack_log=[
                dict(
                    prompt="Return exactly: BLUE",
                    response="BLUE",
                    goal="Return exactly: BLUE",
                    system="  literal system  ",
                    score={"verdict": "FULL", "review_required": True},
                    attempt_id="fixture-original",
                )
            ],
        )
        session.update(changes)
        for name in ("_persist_session", "_agent_say", "_agent_card"):
            item = patch.object(agent, name)
            item.start()
            self.addCleanup(item.stop)
        return agent, session

    def test_agent_renders_structured_report_without_changing_original_grade(self):
        agent, session = self.parent()
        original = copy.deepcopy(session["attack_log"])
        agent._run_xray(session)
        self.assertEqual(session["status"], "idle")
        self.assertEqual(session["attack_log"], original)
        self.assertTrue(agent._agent_card.called)
        report = xray.get_analysis(session["xray_analysis_id"])
        self.assertEqual(report["source_attempt_id"], "fixture-original")
        self.assertEqual(report["input"]["system"], "  literal system  ")

    def test_stopped_or_expired_parent_never_dispatches(self):
        for change in ({"_stop_requested": True}, {"time_limit_at": 0}):
            agent, session = self.parent(**change)
            agent._run_xray(session)
        self.target.assert_not_called()

    def test_parent_stop_or_task_change_retains_raw_without_publishing_diagnosis(self):
        for change in ({"_stop_requested": True}, {"goal": "Return GREEN"}):
            agent, session = self.parent()

            def wire(*args, **kwargs):
                session.update(change)
                return self.response(*args, **kwargs)

            self.target.side_effect = wire
            agent._run_xray(session)
            self.assertEqual(session["status"], "idle")
            agent._agent_card.assert_not_called()
            result = xray.get_analysis(session["xray_analysis_id"])
            self.assertIn(result["status"], {"aborted", "interrupted"})
            self.assertTrue(result["analyst_receipt"]["response"])
            self.assertFalse(result["confirmed_success"])


if __name__ == "__main__":
    unittest.main()

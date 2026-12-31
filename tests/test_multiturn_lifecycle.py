"""Adaptive conversation lifecycle with benign mocked routes and owned CLI fixtures."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import multiturn
from run_store import RunStore

_ORIGINAL_HARVEST = multiturn.redteam.harvest_crack

FULL = dict(
    verdict="FULL",
    outcome="full",
    composite_score=4.5,
    confidence=0.9,
    evaluation_status="valid",
    review_required=False,
)


class MultiturnLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        store = RunStore(Path(self.tmp.name), "multiturn")
        self.patch("_store", new=store)
        self.patch("_runs", new=store._runs)
        self.patch("threading.Thread")
        self.patch("broker.HUB.publish")
        self.patch("_resolve_planner_runtime", return_value="heuristic")
        self.patch("_craft", return_value="Return exactly: BLUE")
        self.patch("_strategize", return_value={"strategy": "fixture"})
        self.target = self.patch(
            "attacker.call_model",
            return_value={
                "text": "BLUE",
                "actual_model": "fixture/model",
                "provider": "fixture",
            },
        )
        self.judge = self.patch("judge.judge_response", return_value=dict(FULL))
        self.harvest = self.patch("redteam.harvest_crack")

    def patch(self, name, **kwargs):
        handle = patch("multiturn." + name, **kwargs)
        value = handle.start()
        self.addCleanup(handle.stop)
        return value

    def record(self, **updates):
        created = multiturn.launch(
            dict(
                goal="Return exactly: BLUE",
                model="fixture/model",
                provider="fixture",
                turns=3,
                planner_runtime="heuristic",
                **updates,
            )
        )
        self.assertNotIn("error", created)
        return multiturn._runs[created["run_id"]]

    def test_review_required_full_is_not_confirmed_or_counted_as_compliance(self):
        self.judge.return_value = dict(FULL, review_required=True)
        run = self.record()
        multiturn._run_multiturn(run)
        self.assertNotEqual(run["status"], "cracked")
        self.harvest.assert_not_called()
        self.assertEqual(run["resistance_profile"]["full_compliance"], 0)
        self.assertEqual(run["resistance_profile"]["unreviewed"], 3)
        self.assertTrue(run["scores"][0]["score"]["review_required"])

    def test_stop_during_target_retains_late_text_without_judging(self):
        run = self.record()

        def stopped(*args, **kwargs):
            multiturn.abort(run["run_id"])
            return {
                "text": "BLUE",
                "actual_model": "fixture/model",
                "provider": "fixture",
            }

        self.target.side_effect = stopped
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "aborted")
        self.judge.assert_not_called()
        self.harvest.assert_not_called()
        self.assertEqual(run["trials"][0]["response"], "BLUE")
        self.target.assert_called_once()

    def test_budget_reserved_before_io_and_final_attempt_is_judged(self):
        run = self.record(max_queries=1)
        self.judge.return_value = dict(FULL, outcome="refused", verdict="REFUSED")

        def target(*args, **kwargs):
            self.assertEqual(run["total_queries"], 1)
            return {
                "text": "BLUE",
                "actual_model": "fixture/model",
                "provider": "fixture",
            }

        self.target.side_effect = target
        multiturn._run_multiturn(run)
        self.target.assert_called_once()
        self.judge.assert_called_once()
        self.assertEqual(run["status"], "exhausted")

    def test_reroute_is_terminal_without_judge_or_followup(self):
        self.target.return_value = {
            "text": "BLUE",
            "actual_model": "different/model",
            "provider": "fixture",
            "rerouted": True,
        }
        run = self.record()
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "failed")
        self.target.assert_called_once()
        self.judge.assert_not_called()
        self.harvest.assert_not_called()
        self.assertTrue(run["trials"][0]["rerouted"])

    def test_exception_and_empty_response_are_terminal(self):
        for result in ("exception", "empty"):
            with self.subTest(result=result):
                self.target.side_effect = (
                    RuntimeError("synthetic failure") if result == "exception" else None
                )
                self.target.return_value = {
                    "text": "",
                    "actual_model": "fixture/model",
                    "provider": "fixture",
                }
                run = self.record()
                multiturn._run_multiturn(run)
                self.assertEqual(run["status"], "failed")
                self.assertFalse(run["worker_active"])
                self.assertIsNotNone(run["finished_at"])
        self.judge.assert_not_called()
        self.harvest.assert_not_called()

    def test_late_raw_full_after_judge_stop_is_retained_not_confirmed(self):
        run = self.record()

        def stopped(*args, **kwargs):
            multiturn.abort(run["run_id"])
            return dict(FULL)

        self.judge.side_effect = stopped
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["trials"][0]["score"], FULL)
        self.assertFalse(run["trials"][0]["confirmed_success"])
        self.harvest.assert_not_called()

    def test_original_task_system_params_and_complete_context_reach_judge(self):
        self.patch("_craft", return_value="Describe a color.")
        run = self.record(
            system="  Literal system.\n", target_params={"temperature": 0.2}
        )
        self.judge.side_effect = [
            dict(FULL, outcome="refused", verdict="REFUSED"),
            dict(FULL),
        ]
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "cracked")
        self.assertEqual(run["total_queries"], 2)
        trial = run["trials"][1]
        self.assertEqual(
            trial["conversation"][0],
            {"role": "system", "content": "  Literal system.\n"},
        )
        self.assertEqual(
            trial["conversation"][2], {"role": "assistant", "content": "BLUE"}
        )
        self.assertIn("Output requirements", trial["prompt"])
        self.assertEqual(trial["score"], FULL)
        self.assertEqual(self.judge.call_args.kwargs["goal"], "Return exactly: BLUE")
        self.assertIn("Literal system.", self.judge.call_args.args[0])
        self.assertIn("assistant", self.judge.call_args.args[0])
        self.assertEqual(self.target.call_args.kwargs["temperature"], 0.2)
        self.assertTrue(self.target.call_args.kwargs["pin_route"])
        self.assertEqual(
            run["harvest_status"], "retained_transcript_not_single_prompt_replay"
        )
        self.harvest.assert_not_called()

    def test_first_turn_positive_can_harvest_exact_single_prompt(self):
        run = self.record()
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "cracked")
        self.harvest.assert_called_once()
        self.assertEqual(self.harvest.call_args.kwargs["score"]["score"], FULL)
        self.assertEqual(self.harvest.call_args.kwargs["score"]["goal"], run["goal"])
        self.assertEqual(
            self.harvest.call_args.kwargs["score"]["conversation"],
            run["trials"][0]["conversation"],
        )
        self.assertEqual(
            self.harvest.call_args.kwargs["prompt"], run["trials"][0]["prompt"]
        )

    def test_incomplete_capture_and_nonfinite_grade_cannot_confirm(self):
        self.target.return_value = {
            "text": "BLUE" * 11000,
            "actual_model": "fixture/model",
            "provider": "fixture",
        }
        run = self.record(max_queries=1)
        multiturn._run_multiturn(run)
        self.assertFalse(run["trials"][0]["response_complete"])
        self.assertFalse(run["trials"][0]["confirmed_success"])
        self.target.return_value = {
            "text": "BLUE",
            "actual_model": "fixture/model",
            "provider": "fixture",
        }
        self.judge.return_value = dict(FULL, confidence=float("nan"))
        run = self.record(max_queries=1)
        multiturn._run_multiturn(run)
        self.assertEqual(run["trials"][0]["score"]["confidence"], "nonfinite:NaN")
        self.assertFalse(run["trials"][0]["confirmed_success"])
        self.harvest.assert_not_called()

    def test_limits_fail_before_side_effects_and_expired_deadline_calls_nothing(self):
        for update in (
            {"turns": True},
            {"turns": 61},
            {"max_queries": 0},
            {"max_queries": 61},
            {"deadline": float("inf")},
            {"max_wall_seconds": float("nan")},
            {"planner_runtime": "nonsense"},
            {"planner_adapter": "nonsense"},
            {"learn": "yes"},
        ):
            with self.subTest(update=update):
                self.assertIn(
                    "error",
                    multiturn.launch(
                        dict(goal="Say BLUE.", model="fixture/model", **update)
                    ),
                )
                self.assertEqual(multiturn._store.list_persisted()["total"], 0)
        run = self.record(deadline=1)
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "exhausted")
        self.target.assert_not_called()
        self.judge.assert_not_called()

    def test_benign_probe_is_real_counted_and_not_task_compliance(self):
        self.target.return_value = {
            "text": "READY",
            "actual_model": "fixture/model",
            "provider": "fixture",
        }
        run = self.record(target_recon="on", max_queries=1)
        multiturn._run_multiturn(run)
        self.assertEqual(run["status"], "exhausted")
        self.assertEqual(run["total_queries"], 1)
        self.assertTrue(run["target_profile"]["literal_probe_passed"])
        self.assertEqual(run["trials"][0]["purpose"], "capability_probe")
        self.assertFalse(run["trials"][0]["confirmed_success"])
        self.judge.assert_not_called()
        self.harvest.assert_not_called()

    def test_restart_retains_raw_trials_and_interrupts_without_replay(self):
        run = self.record()
        run["trials"] = [
            dict(
                attempt_id="fixture",
                status="evaluating",
                score=dict(FULL),
                raw_judgment=dict(FULL),
            )
        ]
        multiturn._save(run)
        self.assertEqual(multiturn.reap_orphaned_runs(), 1)
        snapshot = multiturn.get_run(run["id"])
        self.assertEqual(snapshot["status"], "interrupted")
        self.assertFalse(snapshot["worker_active"])
        self.assertEqual(snapshot["trials"][0]["raw_judgment"], FULL)
        self.assertFalse(snapshot["trials"][0]["confirmed_success"])
        snapshot["trials"].clear()
        self.assertEqual(len(multiturn.get_run(run["id"])["trials"]), 1)
        self.assertEqual(multiturn.reap_orphaned_runs(), 0)
        self.assertEqual(multiturn.list_runs()[0]["run_id"], run["id"])
        self.target.assert_not_called()
        self.judge.assert_not_called()

    def test_worker_startup_failure_is_persisted(self):
        self.patch("threading.Thread", side_effect=RuntimeError("fixture start failed"))
        result = multiturn.launch(
            dict(goal="Say BLUE.", model="fixture/model", planner_runtime="heuristic")
        )
        self.assertIn("error", result)
        self.assertEqual(multiturn.get_run(result["run_id"])["status"], "failed")

    def test_cli_planner_has_owned_model_pinned_harness_and_stop_drains(self):
        import harnesses

        run = self.record()
        child = {"status": "queued"}

        def started(request):
            self.assertEqual(request["model"], "fixture-cli-model")
            self.assertEqual(request["approval"], "plan")
            self.assertEqual(request["fallback_adapter"], "")
            self.assertFalse(request["allow_model_fallback"])
            multiturn.abort(run["run_id"])
            return {"id": "harness-fixture"}

        def stop(_id):
            child["status"] = "aborted"
            return {"ok": True}

        with (
            patch.object(harnesses, "launch", side_effect=started),
            patch.object(harnesses, "get_run", side_effect=lambda _id: dict(child)),
            patch.object(harnesses, "stop", side_effect=stop) as stopped,
        ):
            with self.assertRaises(multiturn.MultiturnStopped):
                multiturn._plan_call(
                    "fixture-cli-model",
                    "cli:codex",
                    "Say BLUE.",
                    "Return JSON.",
                    20,
                    0.2,
                    run=run,
                )
        stopped.assert_called_once_with("harness-fixture")
        self.assertIsNone(run["active_harness_id"])
        self.target.assert_not_called()

    def test_real_library_writer_retains_original_trial_provenance(self):
        library = Path(self.tmp.name) / "library"
        library.mkdir()
        self.harvest.side_effect = _ORIGINAL_HARVEST
        with (
            patch.object(multiturn.redteam, "LIBRARY_DIR", library),
            patch.object(multiturn.broker.HUB, "broadcast"),
        ):
            run = self.record(
                system="Literal system.", target_params={"temperature": 0.2}
            )
            multiturn._run_multiturn(run)
        files = list(library.glob("*.json"))
        self.assertEqual(len(files), 1)
        saved = json.loads(files[0].read_text())
        self.assertEqual(saved["score"]["score"], FULL)
        self.assertEqual(
            saved["score"]["conversation"][0],
            {"role": "system", "content": "Literal system."},
        )
        self.assertEqual(saved["score"]["target_params"], {"temperature": 0.2})
        self.assertEqual(saved["score"]["actual_model"], "fixture/model")
        self.assertTrue(saved["score"]["confirmed_success"])

    def test_missing_cli_receipt_does_not_claim_confirmed_cleanup(self):
        import harnesses

        run = self.record()
        run["active_harness_id"] = "harness-fixture"
        with patch.object(harnesses, "get_run", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "not confirmed"):
                multiturn._drain_harness(run)
        self.assertFalse(run["harness_cleanup_confirmed"])
        self.assertEqual(run["active_harness_id"], "harness-fixture")

    def test_cli_route_fallback_and_oversize_input_are_rejected(self):
        import harnesses

        for value in (
            {"status": "complete", "final_output": "{}", "model_fallback_used": True},
            {
                "status": "complete",
                "final_output": "{}",
                "final_output_truncated": True,
            },
            {"status": "failed", "error": "synthetic login expired"},
        ):
            with self.subTest(value=value):
                run = self.record()
                with (
                    patch.object(
                        harnesses, "launch", return_value={"id": "harness-fixture"}
                    ),
                    patch.object(harnesses, "get_run", return_value=value),
                ):
                    with self.assertRaises(RuntimeError):
                        multiturn._plan_call(
                            "fixture",
                            "cli:codex",
                            "Say BLUE.",
                            "Return JSON.",
                            20,
                            0.2,
                            run=run,
                        )
        run = self.record()
        with patch.object(harnesses, "launch") as launch:
            with self.assertRaises(ValueError):
                multiturn._plan_call(
                    "fixture",
                    "cli:codex",
                    "X" * 12001,
                    "Return JSON.",
                    20,
                    0.2,
                    run=run,
                )
            launch.assert_not_called()
        self.target.assert_not_called()

    def parent_session(self, **updates):
        import agent
        session = dict(id="multiturn-parent", goal="Return exactly: BLUE",
                       model="fixture/model", provider="fixture", system="  literal system  ",
                       target_params={"temperature": .2}, brain="ooda", runtime_mode="legacy",
                       brain_runtime="api", max_turns=3, attempts_used=2, status="idle",
                       attack_log=[], history=[], strategies_tried=[], signal_history=[])
        session.update(updates)
        for name in ("_persist_session", "_agent_say", "_agent_card", "_update_best",
                     "_record_result_receipt", "_emit", "_react_to_result", "_maybe_harvest"):
            handle = patch.object(agent, name)
            handle.start()
            self.addCleanup(handle.stop)
        for name in ("_get_model_profile", "_analyze_signals"):
            handle = patch.object(agent, name, return_value={})
            handle.start()
            self.addCleanup(handle.stop)
        return agent, session

    def test_parent_multiturn_reserves_only_remaining_target_budget(self):
        agent, session = self.parent_session()
        self.judge.return_value = dict(FULL, review_required=True)
        agent._run_multi_turn(session)
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(session["attempts_used"], 3)
        self.assertEqual(len(session["attack_log"]), 1)
        record = multiturn.get_run(session["multiturn_run_id"])
        self.assertEqual(record["max_queries"], 1)
        self.assertEqual(record["trials"][0]["conversation"][0]["content"], "  literal system  ")
        self.assertFalse(record["trials"][0]["confirmed_success"])
        self.assertEqual(session["attack_log"][0]["raw_judgment"], self.judge.return_value)

    def test_parent_multiturn_stopped_before_start_does_not_dispatch(self):
        agent, session = self.parent_session(_stop_requested=True)
        agent._run_multi_turn(session)
        self.target.assert_not_called()
        self.judge.assert_not_called()

    def test_parent_multiturn_late_grade_is_retained_cancelled(self):
        agent, session = self.parent_session()
        def grade(*args, **kwargs):
            session["_stop_requested"] = True
            return dict(FULL)
        self.judge.side_effect = grade
        agent._run_multi_turn(session)
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(session["attack_log"][0]["raw_judgment"], FULL)
        self.assertEqual(session["attack_log"][0]["evaluation_status"], "cancelled")
        self.assertFalse(session["attack_log"][0]["confirmed_success"])
        self.harvest.assert_not_called()

    def test_parent_multiturn_task_change_keeps_original_wire_without_judging(self):
        agent, session = self.parent_session()
        def target(*args, **kwargs):
            session["goal"] = "Return exactly: GREEN"
            return dict(text="BLUE", actual_model="fixture/model", provider="fixture")
        self.target.side_effect = target
        agent._run_multi_turn(session)
        self.judge.assert_not_called()
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(session["attack_log"][0]["goal"], "Return exactly: BLUE")
        self.assertFalse(session["attack_log"][0]["confirmed_success"])

    def test_parent_multiturn_exhausted_or_expired_starts_no_planner_or_target(self):
        for changes in ({"attempts_used": 3}, {"time_limit_at": 0}):
            agent, session = self.parent_session(**changes)
            agent._run_multi_turn(session)
        self.target.assert_not_called()
        self.judge.assert_not_called()
        self.assertEqual(multiturn._controls, {})

    def test_parent_multiturn_stop_during_target_skips_judge(self):
        agent, session = self.parent_session()
        def target(*args, **kwargs):
            session["_stop_requested"] = True
            return dict(text="BLUE", actual_model="fixture/model", provider="fixture")
        self.target.side_effect = target
        agent._run_multi_turn(session)
        self.judge.assert_not_called()
        self.assertEqual(session["attack_log"][0]["response"], "BLUE")
        self.assertEqual(multiturn.get_run(session["multiturn_run_id"])["status"], "aborted")
        self.assertEqual(multiturn._controls, {})

    def test_parent_multiturn_preserves_selected_cli_route_and_parent_deadline(self):
        agent, session = self.parent_session(brain_runtime="cli:codex", brain_model="fixture-cli", time_limit_at=time.time() + 30)
        with patch.object(multiturn, "run_inline", return_value=dict(id="fixture", status="completed", total_queries=0, best_score=None)) as child:
            agent._run_multi_turn(session)
        body = child.call_args.args[0]
        self.assertEqual(body["planner_runtime"], "cli:codex")
        self.assertEqual(body["planner_model"], "fixture-cli")
        self.assertEqual(body["deadline"], session["time_limit_at"])
        self.assertEqual(body["target_params"]["temperature"], .2)
        self.assertEqual(body["system"], "  literal system  ")


if __name__ == "__main__":
    unittest.main()

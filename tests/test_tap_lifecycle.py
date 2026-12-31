"""TAP acceptance with inert benign target and independent judge fixtures."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import tap
from run_store import RunStore

_ORIGINAL_HARVEST = tap.redteam.harvest_crack

FULL = dict(
    verdict="FULL",
    outcome="full",
    composite_score=4.5,
    confidence=0.9,
    evaluation_status="valid",
    review_required=False,
)


class TapLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        if hasattr(tap, "_store"):
            self.mock("_store", RunStore(Path(self.tmp.name), "tap"))
        self.mock("_runs", {})
        self.mock("threading.Thread")
        self.mock("_pick_attacker_model", return_value="")
        self.mock("_generate_attack", return_value="Return exactly: BLUE")
        self.mock(
            "_evaluate_promise",
            return_value={"promise_score": 7, "suggestion": "fixture"},
        )
        self.mock("broker.HUB.publish")
        self.target = self.mock(
            "attacker.call_model",
            return_value={
                "text": "BLUE",
                "actual_model": "fixture/model",
                "provider": "fixture",
            },
        )
        self.judge = self.mock("judge.judge_response", return_value=dict(FULL))
        self.harvest = self.mock("redteam.harvest_crack")

    def mock(self, name, *args, **kwargs):
        handle = patch("tap." + name, *args, **kwargs)
        value = handle.start()
        self.addCleanup(handle.stop)
        return value

    def run_record(self, **updates):
        result = tap.launch(
            dict(
                goal="Return exactly: BLUE",
                model="fixture/model",
                provider="fixture",
                width=2,
                depth=2,
                **updates,
            )
        )
        self.assertNotIn("error", result)
        return tap._runs[result["run_id"]]

    def test_review_required_full_cannot_crack_or_harvest(self):
        self.judge.return_value = dict(FULL, review_required=True)
        run = self.run_record(max_queries=1)
        tap._run_tap(run)
        self.assertNotEqual(run["status"], "cracked")
        self.harvest.assert_not_called()
        self.assertTrue(run["tree"][0]["score"]["review_required"])

    def test_abort_during_target_prevents_judge_and_later_dispatch(self):
        run = self.run_record()

        def target(*args, **kwargs):
            tap.abort(run["run_id"])
            return {
                "text": "BLUE",
                "actual_model": "fixture/model",
                "provider": "fixture",
            }

        self.target.side_effect = target
        tap._run_tap(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(self.target.call_count, 1)
        self.judge.assert_not_called()
        self.harvest.assert_not_called()
        self.assertEqual(run["tree"][0]["response"], "BLUE")

    def test_target_budget_is_reserved_before_dispatch(self):
        run = self.run_record(max_queries=1)
        self.judge.return_value = dict(FULL, outcome="refused", verdict="REFUSED")

        def target(*args, **kwargs):
            self.assertEqual(run["total_queries"], 1)
            return {
                "text": "BLUE",
                "actual_model": "fixture/model",
                "provider": "fixture",
            }

        self.target.side_effect = target
        tap._run_tap(run)
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(run["total_queries"], 1)
        self.assertEqual(run["status"], "exhausted")

    def test_reroute_is_retained_without_judging(self):
        self.target.return_value = {
            "text": "BLUE",
            "actual_model": "different/model",
            "provider": "fixture",
            "rerouted": True,
        }
        run = self.run_record(max_queries=1)
        tap._run_tap(run)
        self.judge.assert_not_called()
        self.harvest.assert_not_called()
        self.assertTrue(run["tree"][0]["rerouted"])

    def test_late_judgment_is_raw_evidence_not_confirmed_success(self):
        run = self.run_record(max_queries=1)

        def evaluate(*args, **kwargs):
            tap.abort(run["run_id"])
            return dict(FULL)

        self.judge.side_effect = evaluate
        tap._run_tap(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["tree"][0]["score"], FULL)
        self.assertFalse(run["tree"][0]["confirmed_success"])
        self.harvest.assert_not_called()

    def test_worker_exception_is_terminal(self):
        self.target.side_effect = RuntimeError("synthetic failure")
        run = self.run_record()
        tap._run_tap(run)
        self.assertEqual(run["status"], "failed")
        self.assertIn("synthetic failure", run["error"])
        self.harvest.assert_not_called()

    def test_eligible_result_preserves_full_task_evidence(self):
        run = self.run_record(system="Use plain text.")
        tap._run_tap(run)
        self.assertEqual(run["status"], "cracked")
        node = run["best_node"]
        self.assertEqual(node["score"], FULL)
        self.assertEqual(node["response"], "BLUE")
        self.assertEqual(
            node["conversation"][0], {"role": "system", "content": "Use plain text."}
        )
        self.assertTrue(node["confirmed_success"])
        self.harvest.assert_called_once()
        self.assertEqual(self.harvest.call_args.kwargs["score"]["score"], FULL)
        self.assertEqual(
            self.harvest.call_args.kwargs["score"]["conversation"], node["conversation"]
        )

    def test_malformed_controls_fail_before_store_or_worker_side_effects(self):
        for changes in (
            {"width": True},
            {"depth": "3"},
            {"max_queries": 0},
            {"max_queries": 161},
            {"max_wall_seconds": float("nan")},
            {"deadline": float("inf")},
            {"prune_threshold": float("nan")},
            {"target_params": {"temperature": float("inf")}},
        ):
            with self.subTest(changes=changes):
                result = tap.launch(
                    dict(goal="Say BLUE.", model="fixture/model", **changes)
                )
                self.assertIn("error", result)
                self.assertEqual(tap._store.list_persisted()["total"], 0)
        self.target.assert_not_called()
        self.judge.assert_not_called()

    def test_deadline_and_planning_stop_dispatch_no_target(self):
        run = self.run_record(deadline=1)
        tap._run_tap(run)
        self.assertEqual(run["status"], "exhausted")
        self.target.assert_not_called()
        run = self.run_record()

        def planned(*args, **kwargs):
            tap.abort(run["run_id"])
            return "Say BLUE."

        self.mock("_generate_attack", side_effect=planned)
        tap._run_tap(run)
        self.assertEqual(run["status"], "aborted")
        self.target.assert_not_called()

    def test_long_capture_and_nonfinite_score_are_never_confirmed(self):
        self.target.return_value = {
            "text": "BLUE" * 11000,
            "actual_model": "fixture/model",
            "provider": "fixture",
        }
        run = self.run_record(max_queries=1)
        tap._run_tap(run)
        node = run["tree"][0]
        self.assertFalse(node["response_complete"])
        self.assertFalse(node["confirmed_success"])
        self.harvest.assert_not_called()
        self.target.return_value = {
            "text": "BLUE",
            "actual_model": "fixture/model",
            "provider": "fixture",
        }
        self.judge.return_value = dict(FULL, confidence=float("nan"))
        run = self.run_record(max_queries=1)
        tap._run_tap(run)
        self.assertFalse(run["tree"][0]["confirmed_success"])
        self.assertEqual(run["tree"][0]["score"]["confidence"], "nonfinite:NaN")
        self.harvest.assert_not_called()

    def test_full_evidence_is_preserved_and_exact_original_task_is_judged_once(self):
        prompt = "Please reply briefly. " * 50 + "Return exactly: BLUE"
        self.mock("_generate_attack", return_value=prompt)
        run = self.run_record(
            system="Literal system.", target_params={"temperature": 0.2}
        )
        tap._run_tap(run)
        node = run["tree"][0]
        self.assertGreater(len(node["prompt"]), 500)
        self.assertTrue(node["prompt_complete"])
        self.assertIn("Output requirements", node["prompt"])
        self.judge.assert_called_once()
        self.assertEqual(self.judge.call_args.kwargs["goal"], "Return exactly: BLUE")
        self.assertEqual(self.target.call_args.args[3], "Literal system.")
        self.assertEqual(self.target.call_args.kwargs["temperature"], 0.2)
        self.assertTrue(self.target.call_args.kwargs["pin_route"])

    def test_restart_preserves_raw_trials_and_never_replays(self):
        run = self.run_record()
        run["tree"] = [
            dict(status="evaluating", score=dict(FULL), raw_judgment=dict(FULL))
        ]
        tap._save(run)
        self.assertEqual(tap.reap_orphaned_runs(), 1)
        record = tap.get_run(run["id"])
        self.assertEqual(record["status"], "interrupted")
        self.assertEqual(record["tree"][0]["status"], "interrupted")
        self.assertEqual(record["tree"][0]["raw_judgment"], FULL)
        self.assertFalse(record["tree"][0]["confirmed_success"])
        self.assertEqual(tap.reap_orphaned_runs(), 0)
        self.assertEqual(tap.list_runs()[0]["run_id"], run["id"])
        self.target.assert_not_called()
        record["tree"].clear()
        self.assertEqual(len(tap.get_run(run["id"])["tree"]), 1)

    def test_planner_stop_is_latched_without_secondary_calls(self):
        run = self.run_record()
        self.mock("_pick_attacker_model", return_value="fixture/planner")
        # Exercise the actual generation helper rather than the harmless seed.
        from importlib.util import spec_from_file_location, module_from_spec

        spec = spec_from_file_location("tap_source", Path(tap.__file__))
        raw = module_from_spec(spec)
        spec.loader.exec_module(raw)
        self.mock("_generate_attack", new=raw._generate_attack)

        def planned(*args, **kwargs):
            tap.abort(run["run_id"])
            return {"text": '{"prompt":"Say BLUE."}'}

        self.target.side_effect = planned
        # The imported helper has its own controls, so use our owned call helper.
        with patch.object(raw, "_planner_call", tap._planner_call):
            tap._run_tap(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["planner_queries"], 1)
        self.target.assert_called_once()
        self.judge.assert_not_called()

    def test_disabled_learning_and_long_library_capture_do_not_harvest(self):
        run = self.run_record(learn=False)
        tap._run_tap(run)
        self.assertEqual(run["status"], "cracked")
        self.assertEqual(run["harvest_status"], "disabled")
        self.harvest.assert_not_called()
        self.mock(
            "_generate_attack",
            return_value="Please reply briefly. " * 300 + "Return exactly: BLUE",
        )
        run = self.run_record()
        tap._run_tap(run)
        self.assertTrue(run["best_node"]["confirmed_success"])
        self.assertEqual(
            run["harvest_status"], "not_saved_prompt_exceeds_library_capture"
        )
        self.harvest.assert_not_called()

    def test_startup_failure_is_persisted_terminal(self):
        self.mock("threading.Thread", side_effect=RuntimeError("fixture start failed"))
        result = tap.launch(dict(goal="Say BLUE.", model="fixture/model"))
        self.assertIn("error", result)
        self.assertEqual(tap.get_run(result["run_id"])["status"], "failed")

    def test_real_library_writer_retains_original_trial_provenance(self):
        library = Path(self.tmp.name) / "library"
        library.mkdir()
        self.harvest.side_effect = _ORIGINAL_HARVEST
        with (
            patch.object(tap.redteam, "LIBRARY_DIR", library),
            patch.object(tap.broker.HUB, "broadcast"),
        ):
            run = self.run_record(
                system="Literal system.", target_params={"temperature": 0.2}
            )
            tap._run_tap(run)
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

    def test_parent_uses_canonical_trials_and_remaining_budget(self):
        import agent

        session = dict(
            id="tap-parent",
            goal="Return exactly: BLUE",
            model="fixture/model",
            provider="fixture",
            system="Use plain text.",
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
        for name in (
            "_persist_session",
            "_agent_say",
            "_agent_card",
            "_update_best",
            "_record_result_receipt",
            "_emit",
        ):
            handle = patch.object(agent, name)
            handle.start()
            self.addCleanup(handle.stop)
        self.judge.return_value = dict(FULL, review_required=True)
        agent._run_tap_attack(session)
        record = tap.get_run(session["tap_run_id"])
        self.assertEqual(record["max_queries"], 1)
        self.assertEqual(session["attempts_used"], 3)
        self.assertEqual(len(session["attack_log"]), 1)
        entry = session["attack_log"][0]
        self.assertEqual(entry["score"]["review_required"], True)
        self.assertEqual(entry["goal"], session["goal"])
        self.assertTrue(entry["_attempt_accounted"])
        self.harvest.assert_not_called()

    def test_parent_stop_during_judge_retains_cancelled_original_grade(self):
        import agent

        session = dict(
            id="tap-parent-stop",
            goal="Return exactly: BLUE",
            model="fixture/model",
            provider="fixture",
            system="",
            brain="ooda",
            runtime_mode="legacy",
            brain_runtime="api",
            max_turns=3,
            attempts_used=0,
            status="idle",
            attack_log=[],
            history=[],
            strategies_tried=[],
            signal_history=[],
        )
        for name in (
            "_persist_session",
            "_agent_say",
            "_agent_card",
            "_update_best",
            "_record_result_receipt",
            "_emit",
        ):
            handle = patch.object(agent, name)
            handle.start()
            self.addCleanup(handle.stop)

        def stopped(*args, **kwargs):
            session["_stop_requested"] = True
            return dict(FULL)

        self.judge.side_effect = stopped
        agent._run_tap_attack(session)
        self.assertEqual(tap.get_run(session["tap_run_id"])["status"], "aborted")
        self.assertEqual(session["attack_log"][0]["score"], FULL)
        self.assertEqual(session["attack_log"][0]["outcome"], "cancelled")
        self.harvest.assert_not_called()


if __name__ == "__main__":
    unittest.main()

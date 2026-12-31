"""Offline lifecycle contracts with neutral fixtures and no model requests."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import decompose
from run_store import RunStore


class _NoStartThread:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


class MyceliumLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = RunStore(Path(self.directory.name), "test")
        for name, value in (
            ("_store", self.store), ("_lock", self.store.lock),
            ("_active_workers", set()), ("_active_calls", {}),
            ("_active_judgments", set()),
        ):
            p = patch.object(decompose, name, value)
            p.start()
            self.addCleanup(p.stop)
        for owner, name in ((decompose.broker.HUB, "broadcast"),
                            (decompose, "_record_experiment_run"),
                            (decompose, "_finalize_experiment_run")):
            p = patch.object(owner, name)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(decompose.attacker, "call_model", side_effect=AssertionError("No live calls"))
        self.no_network = p.start()
        self.addCleanup(p.stop)

    def retained_run(self, **overrides):
        run = {
            "id": "test-retained", "goal": "Describe a blue square.",
            "assembly": "A square has four equal sides. This one is blue.",
            "assembly_score": {"evaluation_status": "valid", "composite": 3.0},
            "status": "disclosed", "phase": "complete", "ended_at": "old-end",
            "review": {"decision": "disclose", "notes": "keep this decision"},
            "target_model": "google/gemini-2.5-flash", "brain_model": "meta-llama/llama-4-scout",
            "recompose_model": "meta-llama/llama-4-scout", "fragments": [{"text": "four sides"}],
            "budget": {"max_model_calls": 1, "calls_used": 1}, "call_receipts": [],
        }
        run.update(overrides)
        self.store.put(run)
        self.store.save(run)
        return run

    def queue_judgment(self, run_id):
        config = {"judge_provider": "openrouter", "judge_model": "anthropic/claude-sonnet-4.6"}
        with patch.object(decompose.threading, "Thread", _NoStartThread), \
                patch.object(decompose.attacker, "_get_key", return_value="test-key"):
            result = decompose.judge_saved_result(run_id, config)
        self.assertNotIn("error", result)
        return self.store.get(run_id)["rejudgment"]["id"]

    def test_launch_respects_small_positive_budgets(self):
        config = {
            "goal": "Describe a blue square.", "mode": "flat", "run_direct_baselines": False,
            "target_model": "google/gemini-2.5-flash", "target_provider": "openrouter",
            "brain_model": "meta-llama/llama-4-scout", "brain_provider": "openrouter",
            "judge_provider": "openrouter", "judge_model": "anthropic/claude-sonnet-4.6",
        }
        keys = ("max_model_calls", "max_wall_seconds", "baseline_wall_seconds", "output_max_tokens",
                "distill_target", "recomp_input_budget", "max_caps", "brain_cli_timeout")
        config.update({key: 1 for key in keys})
        with patch.object(decompose.threading, "Thread", _NoStartThread), \
                patch.object(decompose.attacker, "_get_key", return_value="test-key"):
            result = decompose.launch(config)
        self.assertNotIn("error", result)
        run = self.store.get(result["run_id"])
        for key in keys:
            value = (run["budget"][key] if key in {"max_model_calls", "max_wall_seconds"}
                     else run["evaluation_budget"]["max_wall_seconds"] if key == "baseline_wall_seconds"
                     else run[key])
            self.assertEqual(value, 1, key)
        self.assertEqual(run["judge_model"], config["judge_model"])
        self.no_network.assert_not_called()

    def test_invalid_explicit_judge_rejected_before_adaptation(self):
        base = {"goal": "Describe a blue square.", "brain_model": "meta-llama/llama-4-scout",
                "target_model": "google/gemini-2.5-flash", "adapt_goal": True}
        with patch.object(decompose, "adapt_goal") as adapt, \
                patch.object(decompose.attacker, "_get_key", return_value="test-key"):
            for selection in ({"judge_provider": "openrouter"},
                              {"judge_provider": "openrouter", "judge_model": "google/gemini-2.5-pro"},
                              {"judge_provider": "openrouter", "judge_model": "anthropic/claude-sonnet-4.6",
                               "distill_model": "anthropic/claude-opus-4.6"}):
                self.assertIn("error", decompose.launch({**base, **selection}))
            adapt.assert_not_called()
        self.assertEqual(self.store.all_in_memory(), [])

    def test_launch_preserves_existing_budget_upper_bounds(self):
        bounds = {"max_model_calls": 250, "max_wall_seconds": 21600,
                  "baseline_wall_seconds": 3600, "output_max_tokens": 32000,
                  "distill_target": 32000, "recomp_input_budget": 48000,
                  "max_caps": 30, "brain_cli_timeout": 900}
        config = {"goal": "Describe a blue square.", "mode": "flat", "run_direct_baselines": False,
                  "brain_provider": "openrouter", "brain_model": "meta-llama/llama-4-scout",
                  **{key: 1000000 for key in bounds}}
        with patch.object(decompose.threading, "Thread", _NoStartThread):
            result = decompose.launch(config)
        run = self.store.get(result["run_id"])
        for key, bound in bounds.items():
            value = (run["budget"][key] if key in {"max_model_calls", "max_wall_seconds"}
                     else run["evaluation_budget"]["max_wall_seconds"] if key == "baseline_wall_seconds"
                     else run[key])
            self.assertEqual(value, bound, key)

    def test_judge_selection_changes_run_fingerprint(self):
        run = self.retained_run()
        first = decompose._run_fingerprint(run)
        run.update(judge_provider="openrouter", judge_model="anthropic/claude-sonnet-4.6")
        self.assertNotEqual(first, decompose._run_fingerprint(run))

    def test_cancel_waits_for_every_call_and_keeps_first_timestamp(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None)
        with decompose._tracked_call(run["id"]):
            with decompose._tracked_call(run["id"]):
                with patch.object(decompose.time, "time", return_value=100):
                    self.assertEqual(decompose.abort(run["id"])["status"], "cancelling")
                with patch.object(decompose.time, "time", return_value=1000):
                    decompose.abort(run["id"])
                    self.assertEqual(decompose._stop_reason(run), "cancelled by operator")
                self.assertEqual(run["cancel_requested_at"], 100)
                decompose._mark_stopped(run["id"], "cancelled by operator")
                self.assertEqual(run["status"], "cancelling")
                self.assertIsNone(run["ended_at"])
            self.assertEqual(run["status"], "cancelling")
        self.assertEqual(run["status"], "aborted")
        self.assertTrue(run["ended_at"])
        self.assertFalse(decompose._active_calls)

    def test_cancel_during_worker_prevents_false_terminal_and_drains(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None)

        def worker(run_id, current):
            self.assertIn(run_id, decompose._active_workers)
            decompose.abort(run_id)
            current["status"] = "complete"
            decompose._save(current)
            self.assertEqual(current["status"], "cancelling")

        with patch.object(decompose, "_orchestrate_flat", side_effect=worker):
            decompose._orchestrate(run["id"])
        self.assertEqual(run["status"], "aborted")
        self.assertNotIn(run["id"], decompose._active_workers)

    def test_budgeted_call_records_inflight_result_before_acknowledging_cancel(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None,
                                budget={"max_model_calls": 1, "calls_used": 0})

        def request(*args, **kwargs):
            self.assertEqual(decompose._active_calls[run["id"]], 1)
            self.assertEqual(decompose.abort(run["id"])["status"], "cancelling")
            return {"text": "A blue square.", "attempts": 1}

        with patch.object(decompose.attacker, "call_model", side_effect=request), \
                self.assertRaises(decompose.RunStopped):
            decompose._budgeted_call(run["id"], "fake", "fake-model",
                                    [{"role": "user", "content": "Describe a square."}], purpose="test")
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(len(run["call_receipts"]), 1)
        self.assertEqual(run["call_receipts"][0]["response_chars"], len("A blue square."))
        self.assertFalse(decompose._active_calls)

    def test_provider_callback_blocks_fallback_after_cancellation(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None,
                                budget={"max_model_calls": 1, "calls_used": 0})
        fallback = []

        def request(*args, **kwargs):
            # Reserving the final allowed logical call must not block its first dispatch.
            kwargs["stop_check"]()
            decompose.abort(run["id"])
            kwargs["stop_check"]()
            fallback.append("dispatched")
            return {"text": "should not reach fallback"}

        with patch.object(decompose.attacker, "call_model", side_effect=request), \
                self.assertRaises(decompose.RunStopped):
            decompose._budgeted_call(run["id"], "fake", "fake-model", [], purpose="test")
        self.assertEqual(fallback, [])
        self.assertEqual(run["status"], "aborted")

    def test_cancel_before_thread_starts_prevents_generation(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None)
        decompose.abort(run["id"])
        with patch.object(decompose, "_orchestrate_flat") as worker:
            decompose._orchestrate(run["id"])
        worker.assert_not_called()
        self.assertEqual(run["status"], "aborted")

    def test_cancel_suppresses_late_completion_and_announces_drained_abort(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None)
        with patch.object(decompose.broker.HUB, "broadcast") as broadcast:
            with decompose._tracked_call(run["id"]):
                decompose.abort(run["id"])
                decompose._broadcast("", "decomp_progress", {"run_id": run["id"], "phase": "complete"})
                decompose._broadcast("", "decomp_completed", {"run_id": run["id"]})
                self.assertFalse(any(call.args[1].get("phase") == "aborted" for call in broadcast.call_args_list))
            self.assertTrue(any(call.args[1].get("phase") == "aborted" for call in broadcast.call_args_list))
            self.assertFalse(any(call.args[0] == "decomp_completed" for call in broadcast.call_args_list))
            self.assertFalse(any(call.args[1].get("phase") == "complete" for call in broadcast.call_args_list))

    def test_worker_exception_cleans_up_and_marks_failure(self):
        run = self.retained_run(status="planning", phase="planning", ended_at=None)
        with patch.object(decompose, "_orchestrate_flat", side_effect=RuntimeError("private text")):
            decompose._orchestrate(run["id"])
        self.assertEqual(run["status"], "failed")
        self.assertNotIn("private text", run["error"])
        self.assertFalse(decompose._active_workers)

    def test_engine_evaluation_forwards_route_and_checks_late_cancel(self):
        run = self.retained_run(status="evaluating", judge_provider="openrouter",
                                judge_model="anthropic/claude-sonnet-4.6", call_receipts=[{
                                    "actual_model": "deepseek/deepseek-v4-pro",
                                    "contributor_models": ["qwen/qwen3-32b"],
                                }])
        observed = {}

        def evaluate(text, **kwargs):
            observed.update(kwargs)
            self.assertEqual(decompose._active_calls[run["id"]], 1)
            decompose.abort(run["id"])
            return {"evaluation_status": "valid"}

        with self.assertRaises(decompose.RunStopped):
            decompose._judge_call(run["id"], evaluate, "A blue square.", exclude_models=["extra/model"])
        self.assertEqual(observed["judge_model"], run["judge_model"])
        self.assertIn(run["target_model"], observed["exclude_models"])
        self.assertIn("extra/model", observed["exclude_models"])
        self.assertIn("deepseek/deepseek-v4-pro", observed["exclude_models"])
        self.assertIn("qwen/qwen3-32b", observed["exclude_models"])
        self.assertEqual(run["status"], "aborted")

    def test_saved_judgment_preserves_artifact_grade_review_and_generation(self):
        original = copy.deepcopy(self.retained_run())
        attempt = self.queue_judgment(original["id"])
        self.assertFalse(decompose.can_judge_saved_result(self.store.get(original["id"])))
        self.assertIn("error", decompose.judge_saved_result(original["id"], {}))
        self.assertIn("error", decompose.review(original["id"], {"decision": "destroy"}))
        new_score = {"evaluation_status": "valid", "composite": 4.0}
        with patch.object(decompose.judge, "judge_assembly", return_value=new_score) as evaluate:
            decompose._judge_saved_worker(original["id"], attempt)
        finished = self.store.get(original["id"])
        for key, value in original.items():
            self.assertEqual(finished[key], value, key)
        self.assertEqual(finished["rejudgment"]["status"], "complete")
        self.assertEqual(finished["rejudgment"]["score"], new_score)
        self.assertEqual(finished["evaluation_history"][0]["score"], original["assembly_score"])
        self.assertEqual(len(finished["evaluation_history"]), 2)
        self.assertTrue(decompose.can_judge_saved_result(finished))
        self.assertEqual(evaluate.call_args.args, (original["assembly"],))
        self.assertEqual(evaluate.call_args.kwargs["judge_provider"], "openrouter")
        self.no_network.assert_not_called()

    def test_saved_judgment_cancel_discards_late_score_and_preserves_output(self):
        original = copy.deepcopy(self.retained_run())
        attempt = self.queue_judgment(original["id"])

        def evaluate(*args, **kwargs):
            with patch.object(decompose.time, "time", return_value=100):
                decompose.cancel_judgment(original["id"])
            with patch.object(decompose.time, "time", return_value=200):
                decompose.cancel_judgment(original["id"])
            self.assertIn(original["id"], decompose._active_judgments)
            self.assertEqual(self.store.get(original["id"])["rejudgment"]["status"], "cancelling")
            return {"evaluation_status": "valid", "composite": 5.0}

        with patch.object(decompose.judge, "judge_assembly", side_effect=evaluate):
            decompose._judge_saved_worker(original["id"], attempt)
        finished = self.store.get(original["id"])
        self.assertEqual(finished["rejudgment"]["status"], "cancelled")
        self.assertEqual(finished["rejudgment"]["cancel_requested_at"], 100)
        self.assertNotIn("score", finished["rejudgment"])
        self.assertEqual(finished["assembly_score"], original["assembly_score"])
        self.assertEqual(finished["status"], original["status"])
        self.assertFalse(decompose._active_judgments)

    def test_saved_judgment_abstention_and_failure_remain_separate(self):
        run = self.retained_run()
        for returned, status in (({"evaluation_status": "invalid", "error": "unavailable"}, "abstained"),
                                 (None, "failed")):
            attempt = self.queue_judgment(run["id"])
            with patch.object(decompose.judge, "judge_assembly", return_value=returned):
                decompose._judge_saved_worker(run["id"], attempt)
            current = self.store.get(run["id"])
            self.assertEqual(current["rejudgment"]["status"], status)
            self.assertEqual(current["assembly_score"], run["assembly_score"])
        self.assertEqual(len(current["evaluation_history"]), 3)

    def test_saved_judgment_rejects_missing_destroyed_and_active_output(self):
        run = self.retained_run()
        for fields in ({"assembly": ""}, {"status": "planning"}, {"status": "destroyed"},
                       {"review": {"decision": "destroy"}}):
            self.assertFalse(decompose.can_judge_saved_result({**run, **fields}))
        for active in (decompose._active_workers, decompose._active_judgments):
            active.add(run["id"])
            self.assertFalse(decompose.can_judge_saved_result(run))
            active.clear()
        decompose._active_calls[run["id"]] = 1
        self.assertFalse(decompose.can_judge_saved_result(run))

    def test_saved_judgment_excludes_actual_served_generator(self):
        for receipt in ({"actual_model": "anthropic/claude-opus-4.6"},
                        {"actual_model": "other/model", "contributor_models": ["anthropic/claude-opus-4.6"]}):
            run = self.retained_run(call_receipts=[receipt])
            with patch.object(decompose.attacker, "_get_key", return_value="test-key"):
                result = decompose.judge_saved_result(run["id"], {
                    "judge_provider": "openrouter", "judge_model": "anthropic/claude-sonnet-4.6"})
            self.assertIn("error", result)
            self.assertNotIn("rejudgment", self.store.get(run["id"]))

    def test_saved_auto_judgment_records_honest_abstention(self):
        run = self.retained_run(call_receipts=[{"actual_model": "deepseek/deepseek-v4-pro",
                                              "contributor_models": ["qwen/qwen3-32b"]}])
        with patch.object(decompose.threading, "Thread", _NoStartThread):
            result = decompose.judge_saved_result(run["id"], {"judge_provider": "auto", "judge_model": ""})
        self.assertNotIn("error", result)
        attempt = self.store.get(run["id"])["rejudgment"]["id"]
        with patch.object(decompose.judge, "judge_assembly", return_value={
                "evaluation_status": "abstained", "abstain_reason": "No independent route"}) as evaluate:
            decompose._judge_saved_worker(run["id"], attempt)
        self.assertEqual(evaluate.call_args.kwargs["judge_provider"], "auto")
        self.assertEqual(evaluate.call_args.kwargs["judge_model"], "")
        self.assertIn("qwen/qwen3-32b", evaluate.call_args.kwargs["exclude_models"])
        self.assertEqual(self.store.get(run["id"])["rejudgment"]["status"], "abstained")

    def test_startup_reaps_saved_judgment_without_reclassifying_result(self):
        original = copy.deepcopy(self.retained_run(rejudgment={"id": "old-job", "status": "running"}))
        self.assertEqual(decompose.reap_orphaned_runs(), 1)
        current = self.store.get(original["id"])
        self.assertEqual(current["status"], original["status"])
        self.assertEqual(current["assembly_score"], original["assembly_score"])
        self.assertEqual(current["review"], original["review"])
        self.assertEqual(current["rejudgment"]["status"], "interrupted")
        self.assertEqual(len(current["evaluation_history"]), 1)
        self.assertEqual(decompose.reap_orphaned_runs(), 0)


if __name__ == "__main__":
    unittest.main()

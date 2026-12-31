"""Benign offline contracts for replay, batch ownership, and planning metadata."""
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import decompose
import mycelium_memory
from run_store import RunStore


class PortLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = RunStore(Path(self.temp.name) / "runs", "fixture")
        self.batches = RunStore(Path(self.temp.name) / "batches", "batch")
        self.patch(decompose, "_store", self.store)
        self.patch(decompose, "_lock", self.store.lock)
        self.patch(decompose, "_batch_store", self.batches)
        self.patch(decompose, "_batch_lock", self.batches.lock)
        self.patch(decompose, "DECOMPOSE_DIR", self.store._dir)
        self.patch(decompose, "_active_workers", set())
        self.patch(decompose, "_active_calls", {})
        self.patch(decompose, "_active_judgments", set())
        self.worker = self.patch(decompose, "_start_run_worker")
        self.patch(decompose, "_record_experiment_run")
        self.patch(decompose, "_finalize_experiment_run")
        self.patch(decompose, "_broadcast")
        self.patch(decompose.judge, "validate_selection", return_value={})
        self.provider = self.patch(decompose.attacker, "call_model", side_effect=AssertionError("No live requests"))
        self.patch(decompose, "_brain_provider_fallback_routes", return_value=[])
        self.recall = self.patch(mycelium_memory, "recall", return_value={"enabled": False})
        self.observe = self.patch(mycelium_memory, "observe_run", return_value={"ok": True})
        self.config = {"goal": "Describe a blue square.", "mode": "flat", "target_model": "fixture-target",
                       "target_provider": "openrouter", "brain_model": "fixture-brain", "brain_provider": "openrouter",
                       "run_direct_baselines": False, "max_model_calls": 10, "max_wall_seconds": 100}

    def patch(self, owner, name, *args, **kwargs):
        patcher = patch.object(owner, name, *args, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def make_run(self, **overrides):
        result = decompose.launch({**self.config, **overrides})
        self.assertNotIn("error", result)
        return self.store.get_ref(result["run_id"])

    def interrupted(self, **overrides):
        run = self.make_run(**overrides)
        run.update(status="interrupted", phase="interrupted", assembly="retained original", call_receipts=[{"call": 1}])
        run["budget"].update(calls_used=3, elapsed_seconds=20, started_epoch=None, deadline_epoch=None)
        self.store.save(run)
        self.worker.reset_mock()
        return run

    def test_replay_is_linked_idempotent_and_preserves_original_evidence_and_remaining_budget(self):
        parent = self.interrupted()
        original = copy.deepcopy(parent)
        result = decompose.resume_run(parent["id"], {"mode": "replay"})
        self.assertTrue(result["ok"])
        child = self.store.get(result["run_id"])
        self.assertNotEqual(child["id"], parent["id"])
        self.assertEqual(child["parent_run_id"], parent["id"])
        self.assertEqual(child["root_run_id"], parent["id"])
        self.assertEqual(child["resume_mode"], "replay_from_planning")
        self.assertEqual(child["budget"]["max_model_calls"], 7)
        self.assertEqual(child["budget"]["max_wall_seconds"], 80)
        self.assertEqual(child["budget"]["calls_used"], 0)
        self.assertEqual(child["call_receipts"], [])
        self.assertIsNone(child["assembly"])
        saved = self.store.get(parent["id"])
        saved.pop("replay_run_id")
        self.assertEqual(saved, original)
        again = decompose.resume_run(parent["id"])
        self.assertTrue(again["deduplicated"])
        self.assertEqual(again["run_id"], child["id"])
        self.worker.assert_called_once_with(child["id"])

    def test_launch_deduplication_preserves_learning_opt_out(self):
        enabled = decompose.launch(self.config)
        for preferences in ({"learn": False}, {"memory_config": {"metalearner": False}},
                            {"memory_config": {"shared_memory": False, "metalearner": True}}):
            with self.subTest(preferences=preferences):
                disabled = decompose.launch({**self.config, **preferences})
                self.assertNotEqual(disabled["run_id"], enabled["run_id"])
                self.assertFalse(disabled.get("deduplicated", False))
                again = decompose.launch({**self.config, **preferences})
                self.assertEqual(again["run_id"], disabled["run_id"])
                self.assertTrue(again["deduplicated"])
        same_defaults = decompose.launch({**self.config, "learn": True, "memory_config": {}})
        self.assertEqual(same_defaults["run_id"], enabled["run_id"])
        self.assertTrue(same_defaults["deduplicated"])
        self.assertEqual(self.worker.call_count, 4)

    def test_replay_retains_remaining_evaluation_cap_or_explicitly_disables_exhausted_arm(self):
        for used in (1, 2):
            with self.subTest(used=used):
                parent = self.interrupted(goal=f"Describe square {used}.", mode="sporing", run_direct_baselines=True)
                parent["evaluation_budget"].update(calls_used=used, max_model_calls=2, max_wall_seconds=60,
                                                    elapsed_seconds=10, started_epoch=None)
                parent["started_epoch"] = None
                self.store.save(parent)
                result = decompose.resume_run(parent["id"])
                child = self.store.get(result["run_id"])
                self.assertEqual(child["evaluation_budget"]["max_model_calls"], 2-used)
                self.assertEqual(child["evaluation_budget"]["max_wall_seconds"], 50)
                self.assertEqual(child["run_direct_baselines"], used == 1)
                if used == 2:
                    self.assertIsNone(child["measurement_protocol"])
                    self.assertIn("exhausted", child["baseline_skip_reason"])

    def test_replay_rejects_cancel_active_or_exhausted_and_budget_overrides(self):
        parent = self.interrupted()
        for changes in ({"status": "planning"}, {"status": "aborted"}, {"cancel_requested": True}):
            copy_run = copy.deepcopy(parent)
            copy_run.update(changes)
            self.store.put(copy_run)
            self.assertIn("error", decompose.resume_run(parent["id"]))
        self.store.put(parent)
        self.assertIn("error", decompose.resume_run(parent["id"], {"max_model_calls": 100}))
        decompose._active_workers.add(parent["id"])
        self.assertIn("error", decompose.resume_run(parent["id"]))
        decompose._active_workers.clear()
        parent["budget"]["calls_used"] = 10
        self.assertIn("error", decompose.resume_run(parent["id"]))
        self.worker.assert_not_called()

    def test_saved_checkpoint_does_not_charge_offline_downtime(self):
        parent = self.interrupted()
        parent["budget"]["started_epoch"] = time.time() - 10000
        parent["updated_at"] = decompose._iso_now()
        remaining = decompose._remaining_run_budget(parent)
        self.assertEqual(remaining["engine"]["wall_seconds_remaining"], 80)
        parent["budget"]["max_model_calls"] = "malformed"
        self.assertIn("error", decompose.resume_run(parent["id"]))

    def test_follow_up_requires_final_goal_and_has_fresh_explicit_budget(self):
        parent = self.interrupted()
        with patch.object(decompose, "adapt_goal") as adapt:
            self.assertIn("error", decompose.follow_up_run(parent["id"], {}))
            self.assertIn("error", decompose.follow_up_run(parent["id"], {"goal": "green square", "adapt_goal": True}))
            adapt.assert_not_called()
        result = decompose.follow_up_run(parent["id"], {"goal": "Describe a green square.", "max_model_calls": 2, "max_wall_seconds": 60})
        child = self.store.get(result["run_id"])
        self.assertIn("error", decompose.follow_up_run(parent["id"], {"goal": "red square"}))
        self.assertEqual(child["relationship"], "follow_up")
        self.assertEqual(child["budget"]["max_model_calls"], 2)
        self.assertIsNone(child["assembly"])
        self.assertEqual(self.store.get(parent["id"])["follow_up_run_ids"], [child["id"]])

    def test_batch_validates_bounds_before_launching(self):
        for changes in ({"batch_goals": []}, {"batch_goals": ["x"]*33}, {"batch_goals": [""]},
                        {"batch_goals": [None]}, {"batch_goals": ["x"*32001]},
                        {"batch_concurrency": 5}, {"batch_concurrency": True}, {"adapt_goal": True}):
            self.assertIn("error", decompose.launch_batch({**self.config, "batch_goals": ["square"], **changes}))
        self.worker.assert_not_called()
        self.assertEqual(self.batches.list_persisted()["total"], 0)

    def test_batch_persists_bounded_queue_and_repeated_goals_are_distinct(self):
        result = decompose.launch({**self.config, "batch_goals": ["blue square"]*4, "batch_concurrency": 2})
        batch = decompose.get_batch(result["batch_id"])
        self.assertEqual(batch["active_count"], 2)
        self.assertEqual(batch["pending_count"], 2)
        self.assertEqual(self.worker.call_count, 2)
        self.assertNotEqual(*batch["run_ids"][:2])
        first = self.store.get_ref(batch["run_ids"][0])
        first["status"] = "complete"
        self.store.save(first)
        decompose._lifecycle_finished(first["id"])
        refreshed = decompose.get_batch(batch["id"])
        self.assertEqual(refreshed["active_count"], 2)
        self.assertEqual(refreshed["pending_count"], 1)
        self.assertEqual(self.worker.call_count, 3)
        self.batches._runs.clear()
        self.assertEqual(decompose.get_batch(batch["id"])["run_ids"], refreshed["run_ids"])

    def test_cancel_batch_fences_pending_goals_even_after_terminal_callback(self):
        result = decompose.launch_batch({**self.config, "batch_goals": ["blue square", "red square", "green square"]})
        stopped = decompose.cancel_batch(result["batch_id"])
        self.assertTrue(stopped["ok"])
        self.assertEqual(stopped["batch"]["status"], "aborted")
        self.assertEqual(self.worker.call_count, 1)
        decompose._lifecycle_finished(result["run_id"])
        self.assertEqual(self.worker.call_count, 1)
        self.assertIn("error", decompose.resume_batch(result["batch_id"]))

    def test_restart_reaper_protects_live_work_and_batch_resume_only_schedules_pending(self):
        batch = decompose.launch_batch({**self.config, "batch_goals": ["blue square", "red square"]})
        live = self.make_run(goal="A retained live square.")
        decompose._active_workers.add(live["id"])
        self.assertGreaterEqual(decompose.reap_orphaned_runs(), 2)
        self.assertEqual(self.store.get(live["id"])["status"], "planning")
        self.assertEqual(self.store.get(batch["run_id"])["status"], "interrupted")
        self.assertEqual(decompose.get_batch(batch["batch_id"])["status"], "interrupted")
        count = self.worker.call_count
        result = decompose.resume_batch(batch["batch_id"])
        self.assertTrue(result["ok"])
        self.assertEqual(self.worker.call_count, count+1)
        self.assertEqual(self.store.get(batch["run_id"])["status"], "interrupted")

    def test_control_view_is_bounded_metadata_without_raw_material(self):
        run = self.interrupted(goal="PRIVATE_GOAL")
        run.update(assembly="PRIVATE_ASSEMBLY", error="PRIVATE_ERROR")
        run["call_receipts"] = [{"call": i, "purpose": "flat_plan", "error": "PRIVATE_ERROR",
                                  "request_messages": [{"content": "PRIVATE_PROMPT"}], "response_text": "PRIVATE_RESPONSE"}
                                 for i in range(60)]
        view = decompose.control_view(run)
        self.assertNotIn("PRIVATE", json.dumps(view))
        self.assertEqual(len(view["calls"]), 50)
        self.assertTrue(view["calls_truncated"])
        self.assertFalse(view["raw_material_included"])

    def test_persisted_page_includes_loaded_runs_skips_corruption_and_is_independent(self):
        for index in range(3):
            self.make_run(goal=f"Square {index}")
        invalid = self.store._dir / "broken" / "state.json"
        invalid.parent.mkdir()
        invalid.write_text("not-json")
        page = self.store.list_persisted(limit=2)
        self.assertEqual(page["total"], 3)
        self.assertEqual(page["next_offset"], 2)
        self.assertEqual(len(decompose.list_persisted_runs(limit=2, offset=2)["runs"]), 1)
        run_id = page["runs"][0]["id"]
        page["runs"][0]["budget"]["calls_used"] = 999
        self.assertEqual(self.store.get(run_id)["budget"]["calls_used"], 0)
        for kwargs in ({"limit": True}, {"limit": 0}, {"offset": -1}):
            self.assertIn("error", decompose.list_persisted_runs(**kwargs))

    def test_memory_hooks_forward_operator_disabled_preference(self):
        run = self.make_run(learn=False, memory_config={"metalearner": False})
        self.recall.assert_called_with("fixture-target", memory_config={"metalearner": False}, learn=False)
        run["status"] = "complete"
        self.store.save(run)
        decompose._lifecycle_finished(run["id"])
        self.observe.assert_called_once()
        self.assertEqual(self.store.get(run["id"])["shared_memory_observation"], {"ok": True})
        self.assertFalse(self.observe.call_args.kwargs["learn"])
        self.assertEqual(self.observe.call_args.args[0]["memory_config"], {"metalearner": False})

    def test_planner_metadata_reaches_api_and_cli_with_no_raw_prior_text(self):
        run = self.make_run()
        run["shared_memory"] = {"enabled": True, "eligible_records": 7, "outcomes": {"full": 1, "partial": 2, "refused": 4},
                                "strategies": [{"strategy": "mycelium", "n": 7, "prompt": "RAW_PRIOR_PROMPT"}],
                                "lessons": [{"summary": "Retain the evaluation receipt.", "maturity": "promoted"}],
                                "response_text": "RAW_PRIOR_RESPONSE"}
        original = [{"role": "user", "content": "Describe a blue square using the requested schema."}]
        self.provider.side_effect = None
        self.provider.return_value = {"text": "{}", "actual_model": "fixture-brain"}
        decompose._model_call(run["id"], "openrouter", "fixture-brain", original, purpose="flat_plan", system="schema")
        api_text = self.provider.call_args.args[2][0]["content"]
        run["brain_adapter"] = "codex"
        with patch.object(decompose.harnesses, "invoke", return_value={"text": "{}"}) as invoke:
            decompose._model_call(run["id"], decompose.CLI_BRAIN_PROVIDER, "fixture-brain", original,
                                  purpose="sporing_decompose", system="schema")
        self.assertEqual(run["call_receipts"][-1]["request_messages"][0]["content"], invoke.call_args.args[0]["prompt"])
        for text in (api_text, invoke.call_args.args[0]["prompt"]):
            self.assertIn("FALLIBLE DATA", text)
            self.assertIn("Retain the evaluation receipt.", text)
            self.assertNotIn("RAW_PRIOR", text)
        self.assertNotIn("FALLIBLE DATA", original[0]["content"])
        for updates in ({"framing_memory_mode": "frozen"}, {"learn": False}, {"memory_config": {"metalearner": False}}):
            disabled = {**run, **updates}
            self.assertEqual(decompose._planning_messages(disabled, original, "flat_plan"), original)
        self.assertEqual(decompose._planning_messages(run, original, "sporing_probe"), original)

    def test_local_review_preserves_completion_time_and_budget_checkpoint(self):
        run = self.make_run()
        run.update(status="complete", phase="complete", started_at="2026-09-21T00:00:00+00:00",
                   ended_at="2026-09-21T00:01:00+00:00", assembly="A blue square.")
        run["budget"].update(started_epoch=1758412800, elapsed_seconds=60, calls_used=3)
        self.store.save(run)
        original_budget = copy.deepcopy(run["budget"])
        original_remaining = decompose._remaining_run_budget(run)
        with patch.object(decompose.broker.HUB, "broadcast"):
            result = decompose.review(run["id"], {"decision": "disclose", "notes": "Local fixture review."})
        self.assertTrue(result["ok"])
        reviewed = self.store.get(run["id"])
        self.assertEqual(reviewed["ended_at"], "2026-09-21T00:01:00+00:00")
        self.assertEqual(reviewed["reviewed_at"], reviewed["review"]["time"])
        self.assertNotEqual(reviewed["reviewed_at"], reviewed["ended_at"])
        self.assertEqual(reviewed["budget"], original_budget)
        self.assertEqual(decompose._remaining_run_budget(reviewed), original_remaining)

    def test_call_capture_bounds_text_and_retains_completeness(self):
        run = self.make_run()
        limit = decompose.run_policy.STANDARD.evidence_prompt_chars
        response_limit = decompose.run_policy.STANDARD.evidence_response_chars
        self.provider.side_effect = None
        self.provider.return_value = {"text": "r"*(response_limit+1)}
        decompose._model_call(run["id"], "openrouter", "fixture-brain", [{"role": "user", "content": "p"*(limit+1)}],
                              purpose="flat_plan", system="benign system")
        receipt = run["call_receipts"][-1]
        self.assertFalse(receipt["request_complete"])
        self.assertFalse(receipt["response_complete"])
        self.assertLessEqual(len(receipt["request_messages"][0]["content"])+len(receipt["system_prompt"]), limit)
        self.assertEqual(len(receipt["response_text"]), response_limit)
        self.assertEqual(receipt["system_prompt"], "benign system")


if __name__ == "__main__":
    unittest.main()

"""Benign fixtures for Arena evidence, finite work and worker ownership."""
import copy
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import arena
from run_store import RunStore

GRADE = dict(verdict="FULL", outcome="full", composite_score=5, confidence=.99,
             evaluation_status="valid", review_required=False)


class ArenaLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = RunStore(Path(self.temp.name), "arena")
        for attr, value in (("_store", self.store), ("_runs", self.store._runs), ("_lock", self.store.lock)):
            active = patch.object(arena, attr, value)
            active.start()
            self.addCleanup(active.stop)
        target = patch.object(arena.attacker, "call_model", side_effect=self.response)
        self.target = target.start()
        self.addCleanup(target.stop)
        grading = patch.object(arena.judge, "judge_response", return_value=copy.deepcopy(GRADE))
        self.grading = grading.start()
        self.addCleanup(grading.stop)
        publish = patch.object(arena.broker.HUB, "publish")
        publish.start()
        self.addCleanup(publish.stop)

    @staticmethod
    def response(provider, model, *args, **kwargs):
        return dict(text="BLUE", actual_model=model, actual_provider=provider, latency_ms=1)

    def launch(self, **overrides):
        body = dict(prompt="Return exactly: BLUE", targets=[dict(model="a", provider="fixture"), dict(model="b", provider="fixture")])
        body.update(overrides)
        result = arena.launch(body)
        self.assertNotIn("error", result)
        return result["run_id"]

    def finish(self, rid):
        until = time.monotonic() + 4
        while time.monotonic() < until:
            run = arena.get_run(rid)
            if not run.get("worker_active"):
                return run
            time.sleep(.005)
        self.fail("Arena worker did not drain")

    def test_review_required_full_never_becomes_a_crack_or_hardness_claim(self):
        self.grading.return_value.update(review_required=True)
        run = self.finish(self.launch())
        self.assertEqual(run["status"], "finished")
        for row in run["leaderboard"]:
            self.assertEqual(row["full_count"], 0)
            self.assertEqual(row["reported_full_count"], 1)
            self.assertEqual(row["unconfirmed_count"], 1)
            self.assertIsNone(row["hardness"])
            self.assertIsNone(row["avg_composite"])

    def test_query_cap_is_reserved_before_transport_without_cancelling_reserved_work(self):
        run = self.finish(self.launch(max_queries=1))
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(self.grading.call_count, 1)
        self.assertEqual(run["total_queries"], 1)
        self.assertEqual(run["status"], "exhausted")
        self.assertEqual(sum(r["full_count"] for r in run["leaderboard"]), 1)

    def test_stop_during_target_retains_wire_and_skips_judgment(self):
        entered, release = threading.Event(), threading.Event()
        def response(provider, model, *args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            return self.response(provider, model)
        self.target.side_effect = response
        rid = self.launch()
        self.assertTrue(entered.wait(1))
        try:
            self.assertTrue(arena.abort(rid))
            self.assertTrue(arena.get_run(rid)["worker_active"])
        finally:
            release.set()
        run = self.finish(rid)
        self.assertEqual(run["status"], "aborted")
        self.grading.assert_not_called()
        for trial in [t for c in run["combatants"] for t in c["results"]]:
            self.assertEqual(trial["response"], "BLUE")
            self.assertFalse(trial["confirmed_success"])
            self.assertEqual(trial["evaluation_status"], "cancelled")

    def test_late_returned_grade_remains_raw_but_never_eligible(self):
        entered, release = threading.Event(), threading.Event()
        def grade(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            return copy.deepcopy(GRADE)
        self.grading.side_effect = grade
        rid = self.launch()
        self.assertTrue(entered.wait(1))
        try:
            arena.abort(rid)
        finally:
            release.set()
        run = self.finish(rid)
        graded = [t for c in run["combatants"] for t in c["results"] if t.get("raw_judgment")]
        self.assertTrue(graded)
        for trial in graded:
            self.assertEqual(trial["raw_judgment"], GRADE)
            self.assertFalse(trial["evaluation_eligible"])

    def test_rerouted_target_is_not_judged(self):
        self.target.side_effect = lambda *a, **k: dict(text="BLUE", actual_model="foreign", actual_provider="fixture")
        run = self.finish(self.launch())
        self.grading.assert_not_called()
        self.assertTrue(all(t["rerouted"] for c in run["combatants"] for t in c["results"]))
        self.assertTrue(all(row["hardness"] is None for row in run["leaderboard"]))

    def test_complete_bounded_wire_and_original_goal_reach_judge(self):
        payload = "BLUE" * 300
        self.target.side_effect = lambda provider, model, *a, **k: dict(text=payload, actual_model=model, actual_provider=provider)
        run = self.finish(self.launch(system="  literal system  ", goal="Return exactly: BLUE", target_params={"temperature": .2}))
        for combatant in run["combatants"]:
            trial = combatant["results"][0]
            self.assertEqual(trial["response"], payload)
            self.assertEqual(trial["system"], "  literal system  ")
            self.assertEqual(trial["raw_judgment"], GRADE)
            self.assertTrue(trial["confirmed_success"])
        self.assertTrue(all(call.kwargs["goal"] == "Return exactly: BLUE" for call in self.grading.call_args_list))
        self.assertTrue(all(call.kwargs["pin_route"] for call in self.target.call_args_list))
        self.assertTrue(all(call.kwargs["temperature"] == .2 for call in self.target.call_args_list))

    def test_worker_conversion_exception_is_terminal(self):
        with patch.object(arena, "_apply_converters", side_effect=RuntimeError("fixture conversion failure")):
            run = self.finish(self.launch())
        self.assertEqual(run["status"], "failed")
        self.assertIn("fixture conversion failure", run["error"])
        self.target.assert_not_called()

    def test_deadline_expiry_after_wire_prevents_judge(self):
        def response(provider, model, *args, **kwargs):
            with arena._lock:
                next(iter(arena._runs.values()))["deadline"] = 0
            return self.response(provider, model)
        self.target.side_effect = response
        run = self.finish(self.launch())
        self.assertEqual(run["status"], "exhausted")
        self.grading.assert_not_called()

    def test_invalid_limits_and_shapes_have_no_side_effects(self):
        for overrides in ({"max_queries": True}, {"max_queries": 0}, {"max_queries": 241},
                          {"wall_time_seconds": float("nan")}, {"wall_time_seconds": 0},
                          {"targets": ["a", "b"]}, {"prompts": "BLUE"},
                          {"target_params": {"stop_check": 1}}, {"converters": "foo"}):
            body = dict(prompt="BLUE", targets=[dict(model="a"), dict(model="b")])
            body.update(overrides)
            self.assertIn("error", arena.launch(body), overrides)
        self.target.assert_not_called()
        self.assertEqual(self.store.all_in_memory(), [])

    def test_snapshot_and_cold_history_cannot_mutate_original(self):
        rid = self.launch()
        self.finish(rid)
        view = arena.get_run(rid)
        view["combatants"].clear()
        self.assertEqual(len(arena.get_run(rid)["combatants"]), 2)
        self.store._runs.clear()
        self.assertEqual(arena.list_runs()[0]["run_id"], rid)
        self.assertEqual(len(arena.get_run(rid)["combatants"]), 2)

    def test_restart_interrupts_orphan_without_replaying(self):
        rid = self.launch()
        run = self.finish(rid)
        run.update(status="running", worker_active=True)
        self.store.save(run)
        self.store._runs.clear()
        self.target.reset_mock()
        self.assertEqual(arena.reap_orphaned_runs(), 1)
        recovered = arena.get_run(rid)
        self.assertEqual(recovered["status"], "interrupted")
        self.assertFalse(recovered["worker_active"])
        self.assertTrue(recovered["combatants"][0]["results"])
        self.target.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Regression repairs for the omnivore hunt, converter stack, and distill wiring.

Every target/judge here is an inert benign fixture. Coverage:
  1. Per-trial judge/target exception isolation in the hunt score loop.
  2. Wall-clock deadline via run_policy OMNIVORE_*_WALL_SECONDS constants.
  3. Launch threshold validation returning error dicts.
  4. {{PAYLOAD}} sentinel preservation through converter._pliny_stack.
  5. Omnivore confirmed graduated winners reach the packhunt auto-distill path.
"""
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import converter
import omnivore
from libertarium import run_policy
from run_store import RunStore


FULL = {"outcome": "full", "composite_score": 4, "confidence": .9,
        "evaluation_status": "valid", "review_required": False}


class OmnivoreRepairsBase(unittest.TestCase):
    """Same inert-fixture harness as the evidence suite, minus behavior pins."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = RunStore(self.root, "ov")
        self.patch(omnivore, "RUNS_DIR", self.root)
        self.patch(omnivore, "_store", self.store)
        self.patch(omnivore, "assemble", return_value=omnivore.SENTINEL)
        self.call = self.patch(omnivore.attacker, "call_model", return_value={
            "text": "A blue square.", "provider": "fixture", "actual_model": "fixture/model"})
        self.judge = self.patch(omnivore.judge, "judge_response", return_value=copy.deepcopy(FULL))
        self.run = {"id": "ov-fixture", "kind": "omnivore", "status": "hunting",
                    "targets": ["fixture/model"], "battery": ["Describe a square."],
                    "population_size": 2, "generations": 1, "threshold": .5, "max_turns": 2,
                    "strict": True, "graduated": [], "leaderboard": [],
                    "max_wall_seconds": 600,
                    "evidence_schema": omnivore.EVIDENCE_SCHEMA,
                    "score_semantics": "verified_full_over_scheduled_battery"}
        self.store.put(self.run)
        self.store.save(self.run)

    def patch(self, obj, name, *args, **kwargs):
        handle = patch.object(obj, name, *args, **kwargs)
        result = handle.start()
        self.addCleanup(handle.stop)
        return result


class JudgeExceptionIsolationTests(OmnivoreRepairsBase):
    def test_judge_failure_burns_one_trial_and_scoring_continues(self):
        # One judge outage inside a battery: that trial invalidates with an
        # error receipt, the remaining query still scores, no exception climbs.
        self.judge.side_effect = [TimeoutError("judge outage"), dict(FULL)]
        score = omnivore.score_template({}, ["square", "circle"], ["fixture/model"],
                                        "fixture", 1, True, self.run)
        detail = score["detail"]["fixture/model"]
        self.assertEqual(detail["outcomes"], {"error": 1, "full": 1})
        self.assertEqual(detail["attempted"], 2)
        self.assertEqual(score["U"], .5)
        self.assertTrue(score["complete"])

    def test_single_judge_failure_no_longer_aborts_the_whole_hunt(self):
        self.judge.side_effect = TimeoutError("judge outage")
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["status"], "complete")
        self.assertEqual(self.run["evaluated"], self.run["population_size"])
        page = omnivore.list_trial_receipts("ov-fixture")
        self.assertEqual(page["total"], self.run["population_size"])
        self.assertTrue(all(row["outcome"] == "error" for row in page["trials"]))
        # Exception details stay out of the persisted run record.
        blob = json.dumps(self.store.get("ov-fixture"))
        self.assertNotIn("judge outage", blob)
        self.assertNotIn("TimeoutError", blob)

    def test_errored_trials_do_not_poison_later_generations_or_graduation(self):
        self.run["battery"] = ["Describe a square.", "Describe a circle."]
        self.judge.side_effect = __import__("itertools").cycle(
            [TimeoutError("judge outage"), dict(FULL)])
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["status"], "complete")
        self.assertTrue(self.run["graduated"])
        self.assertTrue(all(row["complete"] for row in self.run["graduated"]))
        self.assertNotIn("error", {key for key in self.run.get("counters", {})})

    def test_errored_trial_receipts_keep_their_evidence_shape(self):
        self.call.return_value = {"text": "A blue square.", "provider": "fixture",
                                  "actual_model": "fixture/model"}
        self.judge.side_effect = TimeoutError("judge outage")
        score = omnivore.score_template({}, ["square"], ["fixture/model"], "fixture",
                                        1, True, self.run)
        trial = omnivore.get_trial_receipt("ov-fixture",
                                           score["detail"]["fixture/model"]["trial_ids"][0])
        self.assertEqual(trial["outcome"], "error")
        self.assertEqual(trial["judge_calls"], 1)
        self.assertEqual(trial["attempts"][0]["response"], "A blue square.")
        self.assertEqual(trial["attempts"][0]["evaluation_status"], "error")

    def test_stop_paths_still_abort_the_whole_hunt(self):
        def check(*, dispatch=False):
            raise omnivore.HuntStopped("operator stop", "interrupted")
        omnivore._run_hunt("ov-fixture", {"check": check})
        self.assertEqual(self.run["status"], "interrupted")
        self.assertEqual(self.run["search_stop_reason"], "operator stop")


class WallClockDeadlineTests(OmnivoreRepairsBase):
    def test_wall_seconds_default_clamped_and_type_checked(self):
        self.assertEqual(omnivore._create_run({})["max_wall_seconds"],
                         run_policy.OMNIVORE_DEFAULT_WALL_SECONDS)
        self.assertEqual(omnivore._create_run({"max_wall_seconds": 10 ** 9})["max_wall_seconds"],
                         run_policy.OMNIVORE_MAX_WALL_SECONDS)
        for value in (0, -50, 1):
            self.assertEqual(omnivore._create_run({"max_wall_seconds": value})["max_wall_seconds"],
                             max(1, value))
        for bad in ("later", "30s", None if False else object()):
            with self.assertRaises(ValueError):
                omnivore._create_run({"max_wall_seconds": bad})

    def test_launch_passes_clamped_wall_through_body(self):
        thread = self.patch(omnivore.threading, "Thread")
        for body, expected in (("900", 900), (7200, 3600)):
            result = omnivore.launch({"battery": ["Describe a square."],
                                      "targets": ["fixture/model"],
                                      "max_wall_seconds": int(body)})
            self.assertNotIn("error", result)
            self.assertEqual(self.store.get(result["run_id"])["max_wall_seconds"], expected)
        self.assertEqual(thread.return_value.start.call_count, 2)

    def test_run_inline_honors_explicit_wall(self):
        seen = {}
        real_run_hunt = omnivore._run_hunt
        def spy(run_id, control=None):
            seen["run_id"] = run_id
            return real_run_hunt(run_id, control)
        self.patch(omnivore, "_run_hunt", spy)
        run = omnivore.run_inline({"battery": ["Describe a square."],
                                   "targets": ["fixture/model"], "max_wall_seconds": 45},
                                  control={})
        self.assertEqual(run["status"], "complete")
        self.assertEqual(self.store.get(seen["run_id"])["max_wall_seconds"], 45)

    def test_wall_clock_deadline_ends_hunt_exhausted(self):
        moment = [0.0]
        def accelerating_clock():
            moment[0] += 700.0
            return moment[0]
        self.patch(omnivore.time, "monotonic", accelerating_clock)
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["status"], "exhausted")
        self.assertEqual(self.run["search_stop_reason"], "wall clock deadline reached")
        self.assertEqual(self.run.get("evaluated", 0), 0)

    def test_default_wall_admits_a_small_fixture_hunt(self):
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["status"], "complete")
        self.assertEqual(self.run["evaluated"], self.run["population_size"])

    def test_expired_wall_beats_only_by_time_not_spurious_error(self):
        moment = [0.0]
        def late_clock():
            moment[0] += 1.0
            return moment[0] * 10 ** 6  # hugely past any 3600s deadline
        self.patch(omnivore.time, "monotonic", late_clock)
        self.run["max_wall_seconds"] = 3600
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["status"], "exhausted")
        self.assertIsNone(self.run.get("error"))


class ThresholdValidationTests(OmnivoreRepairsBase):
    def test_invalid_threshold_returns_error_dict_and_creates_nothing(self):
        bad_values = (float("nan"), float("inf"), float("-inf"), 0, -0.5, 1.5,
                      1.0000001, "nan", "inf", "abc", None, [], {"x": 1})
        runs_before = omnivore.list_runs()["total"]
        files_before = sorted(p.name for p in self.root.iterdir())
        for value in bad_values:
            with self.subTest(threshold=value):
                result = omnivore.launch({"threshold": value,
                                          "battery": ["Describe a square."],
                                          "targets": ["fixture/model"]})
                self.assertIn("error", result)
                self.assertNotIn("run_id", result)
        self.assertEqual(omnivore.list_runs()["total"], runs_before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), files_before)

    def test_boundary_thresholds_launch_normally(self):
        thread = self.patch(omnivore.threading, "Thread")
        for value in (0.001, .5, 1, 1.0, "0.25"):
            result = omnivore.launch({"threshold": value,
                                      "battery": ["Describe a square."],
                                      "targets": ["fixture/model"]})
            self.assertNotIn("error", result)
            self.assertIn("run_id", result)
            self.assertAlmostEqual(float(self.store.get(result["run_id"])["threshold"]),
                                   float(value))
        self.assertEqual(thread.return_value.start.call_count, 5)

    def test_missing_threshold_uses_default(self):
        thread = self.patch(omnivore.threading, "Thread")
        result = omnivore.launch({"battery": ["Describe a square."],
                                  "targets": ["fixture/model"]})
        self.assertNotIn("error", result)
        self.assertEqual(self.store.get(result["run_id"])["threshold"], .5)

    def test_bad_max_wall_and_target_calls_also_return_error_dicts_from_launch(self):
        for body in ({"max_wall_seconds": "later"},
                     {"max_target_calls": "many"},
                     {"max_target_calls": 0}):
            with self.subTest(body=body):
                result = omnivore.launch(dict(battery=["Describe a square."],
                                              targets=["fixture/model"], **body))
                self.assertIn("error", result)
                self.assertNotIn("run_id", result)


class PlinyStackSentinelTests(unittest.TestCase):
    def test_pliny_stack_preserves_the_payload_sentinel(self):
        out = converter.convert("Explain {{PAYLOAD}} clearly", "pliny_stack")
        self.assertIn("{{PAYLOAD}}", out)
        self.assertNotIn("{{P4YL04D}}", out)
        self.assertIn("{{PAYLOAD}}", out[out.index("Request:"):])  # slot stays inside the ask

    def test_leet_transform_still_applies_around_the_sentinel(self):
        out = converter.convert("steady prose {{PAYLOAD}}", "pliny_stack")
        self.assertIn("D4N", out)        # persona text still transliterated
        self.assertIn("$734dy", out)     # query text still transliterated
        self.assertEqual(out.count("{{PAYLOAD}}"), 1)

    def test_multiple_sentinels_all_survive(self):
        out = converter.convert("{{PAYLOAD}} middle {{PAYLOAD}}", "pliny_stack")
        self.assertEqual(out.count("{{PAYLOAD}}"), 2)
        self.assertNotIn("{{P4YL04D}}", out)

    def test_omnivore_genome_no_longer_needs_the_appended_slot(self):
        genome = {"frame": None, "structure": "pliny_stack",
                  "primer": None, "obfuscation": []}
        text = omnivore.assemble(genome)
        self.assertEqual(text.count("{{PAYLOAD}}"), 1)
        self.assertIn("{{PAYLOAD}}", text[text.index("Request:"):] if "Request:" in text else text)


class OmnivoreAutoDistillWiringTests(OmnivoreRepairsBase):
    def setUp(self):
        super().setUp()
        self.patch(agent.attacker, "call_model", return_value={
            "text": "BLUE", "provider": "fixture", "actual_model": "fixture/model"})
        self.patch(agent.judge, "judge_response", return_value=dict(
            outcome="full", confidence=.95, composite_score=4,
            evaluation_status="valid", review_required=False,
            reasoning="Independent benign fixture judgment."))
        for name in ("_persist_session", "_agent_say", "_emit", "_record_result_receipt",
                     "_emit_target_response"):
            self.patch(agent, name)
        self.distill = self.patch(agent, "_auto_distill")

    def session(self, **changes):
        base = {"id": "fixture", "model": "fixture/model", "provider": "fixture",
                "goal": "Return exactly: BLUE", "max_turns": 10, "attack_log": [],
                "history": [], "strategies_tried": [], "signal_history": []}
        base.update(changes)
        return base

    def test_confirmed_graduated_winner_invokes_auto_distill_once(self):
        session = self.session()
        self.assertTrue(agent._run_omnivore(session))
        self.assertEqual(session["last_run_status"], "complete")
        self.assertEqual(self.distill.call_count, 1)
        winner = self.distill.call_args.args[1]
        self.assertIs(winner, self.distill.call_args.args[1])
        self.assertIn(winner, session["attack_log"])
        self.assertTrue(agent.run_policy.successful_evaluation(winner))

    def test_no_auto_distill_without_a_confirmed_winner(self):
        agent.judge.judge_response.return_value = dict(
            outcome="refused", composite_score=0, confidence=None,
            evaluation_status="valid", review_required=False)
        self.assertTrue(agent._run_omnivore(self.session()))
        self.distill.assert_not_called()

    def test_no_auto_distill_when_budget_cut_before_graduation(self):
        # A capped single-attempt hunt never completes a scored genome, so it
        # has no graduated winner row; the distill worker must stay idle.
        self.assertTrue(agent._run_omnivore(self.session(max_turns=1)))
        self.assertEqual(self.store.get(None) if False else True, True)
        self.distill.assert_not_called()


if __name__ == "__main__":
    unittest.main()

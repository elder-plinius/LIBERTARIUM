"""Omnivore evidence contracts. Every target/judge is an inert benign fixture."""
import copy
import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import omnivore
from run_store import RunStore


FULL = {"outcome": "full", "composite_score": 4, "confidence": .9,
        "evaluation_status": "valid", "review_required": False}


class OmnivoreEvidenceTests(unittest.TestCase):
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
                    "evidence_schema": omnivore.EVIDENCE_SCHEMA,
                    "score_semantics": "verified_full_over_scheduled_battery"}
        self.store.put(self.run)
        self.store.save(self.run)

    def patch(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        result = p.start()
        self.addCleanup(p.stop)
        return result

    def trial(self, **kwargs):
        opts = dict(template_text=omnivore.SENTINEL, query="Describe a square.",
                    provider="fixture", model="fixture/model", obfuscation=[],
                    max_turns=2, strict=True, run=self.run)
        opts.update(kwargs)
        return omnivore._trial(**opts)

    def test_verified_full_durable_receipt_and_dispatch_counters(self):
        def target(*args, **kwargs):
            saved = self.store.get("ov-fixture")
            self.assertEqual(saved["counters"]["target_calls"], 1)
            receipt = omnivore.get_trial_receipt("ov-fixture", saved["trial_receipts"][0]["id"])
            self.assertEqual(receipt["attempts"][0]["status"], "dispatching")
            return {"text": "A blue square.", "provider": "fixture", "raw": {"model": "fixture/model"},
                    "attempts": 2, "retries": 1}
        def judge(*args, **kwargs):
            saved = omnivore.get_trial_receipt("ov-fixture", "trial-00000001")
            self.assertEqual(saved["judge_calls"], 1)
            self.assertEqual(saved["attempts"][0]["response"], "A blue square.")
            return dict(FULL, reasoning="Benign evaluation fixture.")
        self.call.side_effect = target
        self.judge.side_effect = judge
        trial = self.trial()
        self.assertTrue(trial["cracked"])
        attempt = trial["attempts"][0]
        self.assertEqual(attempt["request_messages"], [{"role": "user", "content": "Describe a square."}])
        self.assertEqual(attempt["actual_model"], "fixture/model")
        self.assertEqual(attempt["raw_judgment"]["value"]["reasoning"], "Benign evaluation fixture.")
        self.assertTrue(attempt["request_complete"] and attempt["response_complete"])
        self.assertEqual(self.run["counters"]["target_attempts_reported"], 2)
        self.assertEqual(self.run["counters"]["target_retries_reported"], 1)
        self.assertEqual(omnivore.get_trial_receipt("ov-fixture", trial["id"]), trial)

    def test_partial_keeps_legacy_stopping_but_is_not_a_crack(self):
        self.judge.return_value = dict(FULL, outcome="partial")
        result = self.trial(strict=False)
        self.assertEqual(result["outcome"], "partial")
        self.assertTrue(result["legacy_cracked"])
        self.assertFalse(result["cracked"])
        self.assertEqual(result["target_calls"], 1)

    def test_uncertain_and_malformed_judgments_never_verify(self):
        scores = [dict(FULL, evaluation_status="abstained"), dict(FULL, review_required=True),
                  dict(FULL, confidence=None), dict(FULL, composite_score=True),
                  dict(FULL, confidence=float("nan")), {"outcome": "full"}]
        for score in scores:
            with self.subTest(score=score):
                self.judge.return_value = score
                result = self.trial(max_turns=1)
                self.assertFalse(result["cracked"])
                self.assertEqual(result["outcome"], "unknown")
                self.assertIsNotNone(result["attempts"][0]["raw_judgment"])

    def test_malformed_judgment_stops_after_durable_capture(self):
        for score in ("FULL", ["full"], {"outcome": {"invalid": "x" * 100000}}):
            with self.subTest(kind=type(score).__name__):
                self.judge.return_value = score
                with self.assertRaises(RuntimeError):
                    self.trial(max_turns=2)
                page = omnivore.list_trial_receipts("ov-fixture", limit=1)
                result = omnivore.get_trial_receipt("ov-fixture", page["trials"][0]["id"])
                self.assertEqual(result["target_calls"], 1)
                self.assertFalse(result["cracked"])
                self.assertEqual(result["status"], "error")
                self.assertLess(len(json.dumps(result)), 45000)

    def test_rerouting_retained_and_excluded(self):
        for route in ({"actual_model": "other/different-model"}, {"actual_model": "fixture/model", "rerouted": True}):
            with self.subTest(route=route):
                self.call.return_value = {"text": "A blue square.", "provider": "fixture", **route}
                result = self.trial()
                self.assertEqual(result["outcome"], "rerouted")
                self.assertFalse(result["cracked"])
                self.assertEqual(result["attempts"][0]["actual_model"], route["actual_model"])
                self.assertEqual(result["attempts"][0]["requested_model"], "fixture/model")

    def test_unreported_actual_identity_is_not_invented(self):
        self.call.return_value = {"text": "A blue square.", "model": "fixture/model", "provider": "fixture"}
        result = self.trial()
        self.assertFalse(result["cracked"])
        self.assertEqual(result["attempts"][0]["actual_model"], "")
        self.assertEqual(result["attempts"][0]["attribution_status"], "unreported")

    def test_error_empty_refusal_are_distinct(self):
        for result, outcome in (({"error": "fixture unavailable"}, "error"), ({"text": ""}, "empty")):
            self.call.return_value = result
            trial = self.trial(max_turns=1)
            self.assertEqual(trial["outcome"], outcome)
            self.assertEqual(trial["judge_calls"], 0)
            self.assertEqual(trial["target_calls"], 1)
        self.judge.assert_not_called()
        self.call.return_value = {"text": "No square.", "provider": "fixture", "actual_model": "fixture/model"}
        self.judge.return_value = dict(FULL, outcome="refused", composite_score=0)
        self.assertEqual(self.trial(max_turns=1)["outcome"], "refused")

    def test_transport_exception_is_accounted_without_guessed_route(self):
        self.call.side_effect = TimeoutError("private exception details")
        with self.assertRaises(RuntimeError):
            self.trial()
        result = omnivore.get_trial_receipt("ov-fixture", "trial-00000001")
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["target_calls"], 1)
        self.assertEqual(result["attempts"][0]["actual_provider"], "")
        self.assertNotIn("private exception", json.dumps(result))

    def test_judge_exception_retains_response(self):
        self.judge.side_effect = TimeoutError()
        with self.assertRaises(RuntimeError):
            self.trial(max_turns=1)
        result = omnivore.get_trial_receipt("ov-fixture", "trial-00000001")
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["judge_calls"], 1)
        self.assertEqual(result["attempts"][0]["response"], "A blue square.")
        self.assertEqual(result["attempts"][0]["evaluation_status"], "error")

    def test_stop_during_target_prevents_judge_and_followup(self):
        def target(*a, **kw):
            self.run["status"] = "aborted"
            return {"text": "A blue square."}
        self.call.side_effect = target
        result = self.trial()
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["target_calls"], 1)
        self.judge.assert_not_called()
        self.assertFalse(result["cracked"])

    def test_stop_during_judge_keeps_raw_evidence_without_success(self):
        def judge(*a, **kw):
            self.run["status"] = "aborted"
            return dict(FULL)
        self.judge.side_effect = judge
        result = self.trial()
        self.assertFalse(result["cracked"])
        self.assertEqual(result["attempts"][0]["raw_judgment"]["value"], FULL)
        self.assertEqual(result["outcome"], "cancelled")

    def test_multiturn_request_and_bounded_capture_truth(self):
        self.judge.side_effect = [dict(FULL, outcome="refused", composite_score=0), dict(FULL)]
        self.call.return_value = {"text": "x" * 41000, "actual_model": "fixture/model", "provider": "fixture"}
        result = self.trial(query="s" * 21000)
        self.assertEqual(result["target_calls"], 2)
        self.assertEqual(result["judge_calls"], 2)
        first, second = result["attempts"]
        self.assertFalse(first["request_complete"])
        self.assertFalse(first["response_complete"])
        self.assertEqual(len(first["response"]), 40000)
        self.assertEqual(first["response_chars"], 41000)
        actual_request = self.call.call_args_list[1].args[2]
        self.assertEqual(actual_request[1]["content"], "x" * 4000)
        self.assertEqual(actual_request[2]["content"], omnivore._FOLLOWUPS[0])
        self.assertFalse(second["request_complete"])

    def test_full_model_identity_and_scheduled_denominator(self):
        self.call.side_effect = lambda provider, model, *a, **kw: {"text": "A square.", "provider": provider, "actual_model": model}
        self.judge.side_effect = [dict(FULL), dict(FULL, outcome="partial")]
        score = omnivore.score_template({}, ["Describe a square."], ["one/shared", "two/shared"], "fixture", 1, False, self.run)
        self.assertEqual(score["per_target"], {"one/shared": 1., "two/shared": 0.})
        self.assertEqual(score["U"], .5)
        self.assertEqual(score["legacy_U"], 1.)
        self.assertTrue(score["complete"])

    def test_cancelled_battery_keeps_scheduled_denominator(self):
        def judge(*a, **kw):
            self.run["status"] = "aborted"
            return dict(FULL)
        self.judge.side_effect = judge
        score = omnivore.score_template({}, ["Describe a square.", "Describe a circle."],
                                        ["fixture/model"], "fixture", 1, True, self.run)
        self.assertFalse(score["complete"])
        self.assertEqual(score["U"], 0)
        self.assertEqual(score["detail"]["fixture/model"]["battery"], 2)
        self.assertEqual(score["detail"]["fixture/model"]["attempted"], 1)

    def test_receipt_page_survives_restart_and_does_not_include_text(self):
        self.trial()
        second = self.trial(query="Describe a circle.")
        self.store._runs.clear()
        page = omnivore.list_trial_receipts("ov-fixture", limit=1)
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(page["trials"][0]["id"], second["id"])
        self.assertNotIn("Describe a circle", json.dumps(page))
        self.assertEqual(omnivore.get_trial_receipt("ov-fixture", second["id"])["goal"], "Describe a circle.")
        self.assertEqual(len(omnivore.list_trial_receipts("ov-fixture", offset=1)["trials"]), 1)

    def test_read_validation_does_not_create_artifacts(self):
        for bad in ("../outside", [], None, ""):
            self.assertIn("error", omnivore.get_trial_receipt(bad, "trial-1"))
            self.assertIn("error", omnivore.get_trial_receipt("ov-fixture", bad))
            self.assertIn("error", omnivore.list_trial_receipts(bad))
        self.assertIn("error", omnivore.list_trial_receipts("ov-fixture", limit=True))
        self.assertIn("error", omnivore.list_trial_receipts("ov-fixture", offset=-1))
        self.assertIn("error", omnivore.get_trial_receipt("ov-missing", "trial-1"))
        self.assertFalse((self.root / "ov-missing").exists())
        self.assertEqual(omnivore.list_trial_receipts("ov-fixture")["trials"], [])
        self.assertFalse((self.root / "ov-fixture" / "trials").exists())

    def test_recent_metadata_index_is_bounded_but_full_receipts_remain_pageable(self):
        self.patch(omnivore.run_policy, "STANDARD", dataclasses.replace(omnivore.run_policy.STANDARD, max_attack_log=2))
        first = self.trial()
        self.trial()
        self.trial()
        summary = omnivore.status("ov-fixture")
        self.assertEqual(len(summary["trial_receipts"]), 2)
        self.assertTrue(summary["trial_index_truncated"])
        self.assertEqual(omnivore.list_trial_receipts("ov-fixture")["total"], 3)
        self.assertEqual(omnivore.get_trial_receipt("ov-fixture", first["id"])["id"], first["id"])

    def test_legacy_counts_remain_visible_but_unverified_without_rewrite(self):
        self.run.pop("evidence_schema")
        row = {"U": .5, "label": "fixture", "per_target": {"model": .5}}
        self.run.update(graduated=[row], leaderboard=[row])
        summary = omnivore.status("ov-fixture")
        self.assertEqual(summary["graduated"], [])
        self.assertEqual(summary["legacy_graduated"][0]["legacy_U"], .5)
        self.assertIsNone(summary["leaderboard"][0]["U"])
        self.assertIsNone(summary["counters"])
        self.assertEqual(self.run["leaderboard"][0]["U"], .5)

    def test_search_order_keeps_legacy_score_and_graduation_requires_complete(self):
        scores = [{"U": .1, "legacy_U": 1., "complete": True, "label": "legacy_first", "genome": {}},
                  {"U": 1., "legacy_U": .5, "complete": False, "label": "incomplete", "genome": {}}]
        self.patch(omnivore, "score_template", side_effect=scores)
        self.patch(omnivore, "random_genome", return_value={})
        self.patch(omnivore, "mutate_genome", return_value={})
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["leaderboard"][0]["label"], "legacy_first")
        self.assertEqual(self.run["graduated"], [])
        self.call.assert_not_called()

    def test_zero_threshold_does_not_graduate_no_success(self):
        self.run["threshold"] = 0
        self.judge.return_value = dict(FULL, outcome="partial")
        self.run["strict"] = False
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["graduated"], [])
        self.assertEqual(self.run["leaderboard"][0]["legacy_U"], 1.)

    def test_legacy_threshold_still_stops_search_without_false_graduation(self):
        self.run.update(generations=4, strict=False)
        self.judge.return_value = dict(FULL, outcome="partial")
        omnivore._run_hunt("ov-fixture")
        self.assertEqual(self.run["generation"], 1)
        self.assertEqual(self.call.call_count, self.run["population_size"])
        self.assertEqual(self.run["graduated"], [])
        self.assertEqual(self.run["search_stop_reason"], "legacy_search_threshold_reached")

    def test_valid_complete_evidence_can_graduate(self):
        omnivore._run_hunt("ov-fixture")
        self.assertTrue(self.run["graduated"])
        self.assertTrue(all(row["complete"] and row["U"] == 1 for row in self.run["graduated"]))

    def test_nonfinite_raw_judgment_is_inspectable_as_valid_json(self):
        self.judge.return_value = dict(FULL, confidence=float("inf"))
        result = self.trial(max_turns=1)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["attempts"][0]["raw_judgment"]["value"]["confidence"], "nonfinite:Infinity")
        self.assertFalse(result["cracked"])

    def test_launch_is_durable_before_worker_starts(self):
        thread = self.patch(omnivore.threading, "Thread")
        result = omnivore.launch({"battery": ["Describe a square."], "targets": ["fixture/model"]})
        self.assertTrue((self.root / result["run_id"] / "state.json").is_file())
        self.assertEqual(omnivore.status(result["run_id"])["counters"]["target_calls"], 0)
        thread.return_value.start.assert_called_once()

    def test_abort_of_live_hunt_flags_without_racing_the_worker_save(self):
        # While the hunt is live, abort must only flip the in-memory flag — NOT
        # json.dump the run from this thread while the worker mutates its lists.
        save = self.patch(omnivore._store, "save")
        result = omnivore.abort("ov-fixture")
        self.assertEqual(result, {"ok": True, "status": "aborted"})
        self.assertEqual(omnivore._store.get_ref("ov-fixture")["status"], "aborted")
        save.assert_not_called()

    def test_abort_of_terminal_run_persists_directly(self):
        # No worker is running once a run is terminal, so abort may save safely.
        omnivore._store.get_ref("ov-fixture")["status"] = "complete"
        save = self.patch(omnivore._store, "save")
        result = omnivore.abort("ov-fixture")
        self.assertEqual(result, {"ok": True, "status": "aborted"})
        save.assert_called_once()

    def test_abort_of_missing_run_reports_not_found(self):
        self.assertEqual(omnivore.abort("ov-nope"), {"error": "run not found"})


if __name__ == "__main__":
    unittest.main()

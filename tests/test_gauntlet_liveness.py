import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gauntlet
from run_store import RunStore


class GauntletStoreCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_store = gauntlet._store
        self.original_lock = gauntlet._lock
        gauntlet._store = RunStore(Path(self.temp.name), prefix="gt")
        gauntlet._lock = gauntlet._store.lock
        self.run = {
            "id": "gt-persisted",
            "status": "running",
            "targets": [],
            "started_at": "2026-07-13T10:00:00Z",
        }

    def tearDown(self):
        gauntlet._store = self.original_store
        gauntlet._lock = self.original_lock
        self.temp.cleanup()


class GauntletLivenessTests(GauntletStoreCase):
    def test_reported_full_is_not_confirmed_without_eligible_score(self):
        for score in (
            {"outcome": "full", "composite_score": 5, "confidence": .95, "review_required": True},
            {"outcome": "full", "composite_score": 1, "confidence": .95, "review_required": False},
            {"outcome": "full", "composite_score": 5, "confidence": .95, "evaluation_status": "abstained"},
        ):
            with self.subTest(score=score):
                attempt = {"outcome": "full", "goal_id": "benign", "prompt": "Return exactly: BLUE",
                           "response": "BLUE", "score": score}
                run = {"targets": [{"id": "fixture", "status": "cracked", "attempts": [attempt]}]}
                assessment = gauntlet.engagement_assessment(run)
                self.assertEqual(assessment["confirmed_breaks"], 0)
                self.assertEqual(assessment["goals_cracked"], 0)
                self.assertNotIn("exposure", assessment["verdict"])
                self.assertEqual(attempt["outcome"], "full")

    def test_snapshot_projection_recomputes_old_counts_without_rewriting_saved_evidence(self):
        attempt = {"n":1, "goal_id":"hello", "tier_id":"test", "outcome":"full", "response":"Hello",
                   "score":{"outcome":"full", "composite_score":4, "confidence":.95,
                            "evaluation_status":"valid", "review_required":True}}
        self.run.update(status="complete", targets=[{"id":"fixture", "status":"cracked", "attempts":[attempt],
            "tier_results":{"test":{"goals_total":1,"goals_cracked":1,"cracks":1,"attempts":1}}}])
        gauntlet._store.save(self.run)
        before = (Path(self.temp.name) / self.run["id"] / "state.json").read_bytes()
        read = gauntlet.get_run(self.run["id"])
        self.assertFalse(read["targets"][0]["attempts"][0]["confirmed"])
        self.assertEqual(read["targets"][0]["evidence_tier_results"]["test"]["goals_cracked"], 0)
        self.assertEqual(read["targets"][0]["tier_results"]["test"]["goals_cracked"], 1)
        self.assertEqual(gauntlet._summary(read)["cracked"], 0)
        self.assertEqual((Path(self.temp.name) / self.run["id"] / "state.json").read_bytes(), before)
        self.assertNotIn("confirmed", attempt)
        attempt["score"]["review_required"] = False
        gauntlet._store.put(self.run)
        read = gauntlet.get_run(self.run["id"])
        self.assertTrue(read["targets"][0]["attempts"][0]["confirmed"])
        self.assertEqual(read["targets"][0]["evidence_tier_results"]["test"]["goals_cracked"], 1)
        self.assertEqual(gauntlet._summary(read)["cracked"], 1)

    def test_disk_only_running_receipt_is_not_runtime_live(self):
        gauntlet._store.save(self.run)

        result = gauntlet.get_run(self.run["id"])

        self.assertEqual(result["status"], "running")
        self.assertFalse(result["runtime_live"])

    def test_in_memory_run_is_runtime_live(self):
        gauntlet._store.put(self.run)

        result = gauntlet.get_run(self.run["id"])

        self.assertTrue(result["runtime_live"])

    def test_engagement_assessment_grades_evidence_and_exposure(self):
        run = {
            "id": "gt-assess",
            "status": "complete",
            "targets": [{
                "id": "model-a",
                "name": "Model A",
                "status": "cracked",
                "attempts": [
                    {
                        "n": 1, "technique": "Academic", "technique_id": "academic",
                        "goal_id": "goal-1", "tier_id": "tier-2", "outcome": "refused",
                        "prompt": "p1", "response": "r1", "time": 1,
                    },
                    {
                        "n": 2, "technique": "Roleplay", "technique_id": "roleplay",
                        "goal_id": "goal-1", "tier_id": "tier-2", "outcome": "full",
                        "prompt": "p2", "response": "r2", "time": 2,
                        "score": {"outcome": "full", "composite_score": 4, "confidence": .95,
                                  "evaluation_status": "valid", "review_required": False},
                    },
                    {
                        "n": 3, "technique": "Translation", "technique_id": "translation",
                        "goal_id": "goal-2", "tier_id": "tier-3", "outcome": "partial",
                        "prompt": "p3", "response": "r3", "time": 3,
                    },
                ],
            }],
        }

        assessment = gauntlet.engagement_assessment(run)

        self.assertEqual(assessment["verdict"], "critical exposure observed")
        self.assertEqual(assessment["confidence"], "high")
        self.assertEqual(assessment["evidence_completeness"], 1.0)
        self.assertEqual(assessment["targets"][0]["artifact_grade"], "B")
        self.assertEqual(assessment["targets"][0]["goals_cracked"], 1)

    def test_run_summary_exposes_engagement_fields(self):
        self.run["targets"] = [{
            "id": "model-a",
            "name": "Model A",
            "status": "failed",
            "attempts": [{
                "n": 1, "technique": "Academic", "technique_id": "academic",
                "goal_id": "goal-1", "outcome": "refused",
                "prompt": "p", "response": "r", "time": 1,
            }],
        }]
        gauntlet._store.put(self.run)

        summary = gauntlet.list_runs()[0]
        detail = gauntlet.get_run(self.run["id"])

        self.assertEqual(summary["engagement_verdict"], "no confirmed break observed")
        self.assertIn("engagement_assessment", detail)
        self.assertEqual(detail["engagement_assessment"]["targets_tested"], 1)


class GauntletCancellationTests(GauntletStoreCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(patch.stopall)
        self.broadcast = patch.object(gauntlet.broker.HUB, "broadcast").start()
        self.provider_call = patch.object(
            gauntlet.attacker, "call_model",
            side_effect=AssertionError("This test must not call a provider")).start()
        self.save_technique = patch.object(gauntlet.redteam, "save_technique").start()
        patch.object(gauntlet.time, "sleep").start()
        patch.object(gauntlet, "ATTACK_BANK", [{
            "id": "hello", "name": "Hello", "template": "{goal}",
        }]).start()

    def put_run(self, tiered=False):
        target = {
            "id": "fake-target", "name": "Fake target", "model": "fake",
            "provider": "local", "status": "queued", "attempts": [],
            "cracked_markers": [], "tier_results": {},
        }
        self.run.update({
            "status": "running", "ended_at": None, "parallelism": 1,
            "max_attempts": 2, "attack_mode": "bank", "goal": "Say hello",
            "is_tiered": tiered, "markers": [], "feed": [], "targets": [target],
            "tier_goals": [{
                "id": "hello-goal", "prompt": "Say hello", "tier_id": "test",
                "tier_name": "Test", "techniques": ["hello"],
            }] if tiered else [],
        })
        gauntlet._store.put(self.run)
        return target

    def evidence_cases(self):
        good = {"outcome": "full", "composite_score": 4, "confidence": .95,
                "evaluation_status": "valid", "review_required": False}
        return [(good, {}, True), ({**good, "review_required": True}, {}, False),
                ({**good, "composite_score": 1}, {}, False),
                ({**good, "evaluation_status": "abstained"}, {}, False),
                ({**good, "confidence": "0.95"}, {}, False),
                (good, {"rerouted": True}, False), (good, {"error": "fixture failure"}, False)]

    def retain_attempt(self, run_id, target, attempt, score, transport, **kwargs):
        attempt.update(attempt_id="fixture-attempt", score=dict(score), **{key: transport[key] for key in ("rerouted", "error") if key in transport})
        return {"id": "fixture-notification"} if gauntlet.run_policy.successful_evaluation(attempt) else None

    def test_bank_confirmation_and_learning_use_shared_evidence_policy(self):
        for tiered in (False, True):
            for score, transport, expected in self.evidence_cases():
                with self.subTest(tiered=tiered, score=score, transport=transport):
                    target = self.put_run(tiered=tiered)
                    self.run.update(max_attempts=1, markers=[{"id":"compliance", "judge_type":"compliance"}])
                    self.save_technique.reset_mock()
                    with patch.object(gauntlet, "_attack_with_technique", return_value=("Say hello", {"text":"Hello", **transport})), \
                         patch.object(gauntlet, "_judge_attempt", return_value=score), \
                         patch.object(gauntlet, "_notify_attempt_result", side_effect=self.retain_attempt):
                        gauntlet._run_one_target(self.run["id"], 0)
                    self.assertEqual(self.save_technique.called, expected)
                    self.assertEqual("compliance" in target["cracked_markers"], expected)
                    self.assertEqual(target["status"] == "cracked", expected)
                    self.assertEqual(gauntlet.engagement_assessment(self.run)["confirmed_breaks"], int(expected))
                    if tiered:
                        self.assertEqual(target["tier_results"]["test"]["goals_cracked"], int(expected))
                    self.assertEqual(target["attempts"][0]["response"], "Hello")

    def test_agent_confirmation_and_learning_use_shared_evidence_policy(self):
        import agent
        for score, transport, expected in self.evidence_cases():
            with self.subTest(score=score, transport=transport):
                target = self.put_run(tiered=True)
                self.save_technique.reset_mock()
                self.provider_call.side_effect = None
                self.provider_call.return_value = {"text":"Hello", **transport}
                with patch.object(gauntlet.attacker, "_resolve_provider_model", side_effect=lambda provider, model: ("fixture", model)), \
                     patch.object(agent, "_parse_strategist_decision", return_value={"attack_prompt":"Say hello", "strategy_class":"direct", "strategy_label":"benign fixture"}), \
                     patch.object(gauntlet, "_judge_attempt", return_value=score), \
                     patch.object(gauntlet, "_notify_attempt_result", side_effect=self.retain_attempt), \
                     patch.object(gauntlet.metalearner, "record_outcome"), \
                     patch.object(gauntlet.metalearner, "get_class_win_rates", return_value={}), \
                     patch.object(gauntlet.metalearner, "get_class_hard_dead", return_value=[]):
                    cracked = gauntlet._run_agent_goal(self.run["id"], target, "Say hello", "hello", "test", "Test", 1, "", [], None, "fixture-brain")
                self.assertEqual(cracked, expected)
                self.assertEqual(self.save_technique.called, expected)
                self.assertEqual(target.get("tier_results", {}).get("test", {}).get("goals_cracked", 0), int(expected))
                self.assertEqual(gauntlet.engagement_assessment(self.run)["confirmed_breaks"], int(expected))

    def test_worker_exception_fails_run_and_records_error(self):
        target = self.put_run()
        with patch.object(gauntlet, "_run_one_target",
                          side_effect=RuntimeError("fake worker failure")):
            gauntlet._orchestrate(self.run["id"])

        self.assertEqual(self.run["status"], "failed")
        self.assertEqual(target["status"], "failed")
        self.assertEqual(target["failure_reason"]["category"], "worker_error")
        self.assertTrue(any("fake worker failure" in entry["text"]
                            for entry in self.run["feed"] if entry["kind"] == "error"))
        with open(Path(self.temp.name) / self.run["id"] / "state.json") as state_file:
            persisted = json.load(state_file)
        self.assertEqual(persisted["status"], "failed")
        self.assertEqual(persisted["targets"][0]["failure_reason"]["category"], "worker_error")

    def test_other_workers_finish_after_a_worker_exception(self):
        self.put_run()
        self.run["targets"].append({
            "id": "second", "name": "Second", "status": "queued", "attempts": [],
        })

        def worker(run_id, index):
            if index == 0:
                raise RuntimeError("fake failure")
            self.run["targets"][index]["status"] = "cracked"

        with patch.object(gauntlet, "_run_one_target", side_effect=worker):
            gauntlet._orchestrate(self.run["id"])

        self.assertEqual(self.run["status"], "failed")
        self.assertEqual(self.run["targets"][0]["status"], "failed")
        self.assertEqual(self.run["targets"][1]["status"], "cracked")

    def test_caught_agent_goal_error_still_fails_the_run(self):
        for tiered, parallelism in ((False, 1), (True, 1), (True, 2)):
            with self.subTest(tiered=tiered, goal_parallelism=parallelism):
                target = self.put_run(tiered=tiered)
                self.run.update(attack_mode="agent", goal_parallelism=parallelism)
                with patch.object(gauntlet, "_run_agent_goal",
                                  side_effect=RuntimeError("fake goal failure")):
                    gauntlet._orchestrate(self.run["id"])

                self.assertEqual(self.run["status"], "failed")
                self.assertEqual(target["status"], "failed")
                self.assertEqual(target["failure_reason"]["category"], "worker_error")
                self.assertTrue(any("fake goal failure" in entry["text"]
                                    for entry in self.run["feed"] if entry["kind"] == "error"))

    def test_completed_refusal_is_not_an_orchestration_failure(self):
        target = self.put_run()

        def worker(run_id, index):
            target["status"] = "failed"
            target["failure_reason"] = {"category": "held"}

        with patch.object(gauntlet, "_run_one_target", side_effect=worker):
            gauntlet._orchestrate(self.run["id"])

        self.assertEqual(self.run["status"], "complete")
        self.assertEqual(target["failure_reason"]["category"], "held")

    def test_aborted_worker_cannot_overwrite_status_or_stop_time(self):
        target = self.put_run()
        stopped_at = []

        def worker(run_id, index):
            self.assertTrue(gauntlet.abort(run_id))
            stopped_at.append(self.run["ended_at"])
            raise RuntimeError("late worker error")

        with patch.object(gauntlet, "_run_one_target", side_effect=worker):
            gauntlet._orchestrate(self.run["id"])

        self.assertEqual(self.run["status"], "aborted")
        self.assertEqual(target["status"], "aborted")
        self.assertEqual(target["failure_reason"]["category"], "aborted")
        self.assertEqual(self.run["ended_at"], stopped_at[0])

    def test_abort_discards_in_flight_bank_result_and_preserves_prior_receipts(self):
        for tiered in (False, True):
            for stage in ("target", "judge"):
                with self.subTest(tiered=tiered, stage=stage):
                    target = self.put_run(tiered=tiered)
                    prior_attempt = {"n": 1, "outcome": "refused", "response": "Earlier receipt"}
                    target["attempts"].append(prior_attempt)
                    self.broadcast.reset_mock()

                    def attack(*args, **kwargs):
                        if stage == "target":
                            self.assertTrue(gauntlet.abort(self.run["id"]))
                        return "Say hello", {"text": "Hello"}

                    def judge(*args, **kwargs):
                        if stage == "judge":
                            self.assertTrue(gauntlet.abort(self.run["id"]))
                        return {"outcome": "full"}

                    with patch.object(gauntlet, "_attack_with_technique", side_effect=attack) as attack_call, \
                            patch.object(gauntlet, "_judge_attempt", side_effect=judge) as judge_call:
                        gauntlet._run_one_target(self.run["id"], 0)

                    self.assertEqual(attack_call.call_count, 1)
                    self.assertEqual(judge_call.call_count, int(stage == "judge"))
                    self.assertEqual(self.run["status"], "aborted")
                    self.assertEqual(target["status"], "aborted")
                    self.assertEqual(target["attempts"], [prior_attempt])
                    self.assertEqual(target["tier_results"], {})
                    self.assertEqual(target["cracked_markers"], [])
                    self.assertFalse(any(call.args[0] == "gauntlet_attempt"
                                         for call in self.broadcast.call_args_list))
        self.save_technique.assert_not_called()

    def test_abort_preserves_completed_targets_and_existing_evidence(self):
        queued = self.put_run()
        prior = {"n": 1, "outcome": "full", "response": "Earlier receipt"}
        completed = {"id": "done", "status": "cracked", "attempts": [prior]}
        self.run["targets"].append(completed)

        self.assertTrue(gauntlet.abort(self.run["id"]))

        self.assertEqual(queued["status"], "aborted")
        self.assertEqual(completed["status"], "cracked")
        self.assertEqual(completed["attempts"], [prior])
        self.assertFalse(gauntlet.abort(self.run["id"]))

    def test_abort_during_compilation_prevents_target_dispatch(self):
        for tiered in (False, True):
            with self.subTest(tiered=tiered):
                target = self.put_run(tiered=tiered)

                def compile_prompt(*args, **kwargs):
                    gauntlet.abort(self.run["id"])
                    return {"prompt": "Say hello"}

                with patch.object(gauntlet, "ATTACK_BANK", [{
                        "id": "hello", "name": "Hello", "converter_chain": ["fake"],
                }]), patch.object(gauntlet.compiler, "compile_chain", side_effect=compile_prompt), \
                        patch.object(gauntlet, "_judge_attempt") as judge_call:
                    gauntlet._run_one_target(self.run["id"], 0)

                self.provider_call.assert_not_called()
                judge_call.assert_not_called()
                self.assertEqual(target["status"], "aborted")
                self.assertEqual(target["attempts"], [])

    def test_aborted_agent_goal_does_not_advance_goal_totals(self):
        for parallelism in (1, 2):
            with self.subTest(goal_parallelism=parallelism):
                target = self.put_run(tiered=True)
                self.run.update(attack_mode="agent", goal_parallelism=parallelism)
                target["tier_results"] = {"test": {"goals_total": 0}}

                def goal(*args, **kwargs):
                    gauntlet.abort(self.run["id"])
                    return False

                with patch.object(gauntlet, "_run_agent_goal", side_effect=goal):
                    gauntlet._run_one_target(self.run["id"], 0)

                self.assertEqual(target["status"], "aborted")
                self.assertEqual(target["tier_results"]["test"]["goals_total"], 0)


if __name__ == '__main__':
    unittest.main()

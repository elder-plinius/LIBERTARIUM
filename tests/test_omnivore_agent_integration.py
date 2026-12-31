"""Keep the selectable Omnivore mind connected to its canonical engine."""
import unittest
from unittest.mock import patch

import agent


class OmnivoreAgentDispatchTests(unittest.TestCase):
    def session(self, **changes):
        return dict({"id": "benign-omni-fixture", "brain": "omnivore", "runtime_mode": "legacy",
                     "brain_runtime": "api", "model": "fixture/model", "provider": "fixture",
                     "goal": "Return exactly: BLUE", "max_turns": 1, "attack_log": [],
                     "history": [], "strategies_tried": [], "signal_history": []}, **changes)

    def test_selected_mind_dispatches_engine_before_ordinary_planner(self):
        session = self.session()
        with patch.object(agent, "_run_omnivore", return_value=True, create=True) as hunt, \
                patch.object(agent, "_pick_strategist_model", side_effect=AssertionError("ordinary planner must not run")):
            self.assertTrue(agent._llm_escalate(session))
        hunt.assert_called_once_with(session)

    def test_retained_omnivore_session_does_not_use_generic_coding_agent(self):
        session = self.session(runtime_mode="coding_agent", goal="")
        with patch.object(agent, "_process_message_legacy") as dispatch, \
                patch.object(agent, "_run_coding_agent_turn", return_value=True) as coding:
            agent._process_message_inner(session, "Return exactly: BLUE")
        coding.assert_not_called()
        dispatch.assert_called_once_with(session, "Return exactly: BLUE")


class OmnivoreOwnedHuntTests(OmnivoreAgentDispatchTests):
    def setUp(self):
        import tempfile
        from pathlib import Path
        import omnivore
        from run_store import RunStore
        self.omni = omnivore
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.store = RunStore(root, "ov")
        for name, value in (("RUNS_DIR", root), ("_store", self.store)):
            self.patch(omnivore, name, value)
        self.patch(omnivore, "assemble", return_value=omnivore.SENTINEL)
        self.patch(omnivore, "_obfuscate", side_effect=lambda query, ids: query)
        self.target = self.patch(agent.attacker, "call_model", return_value={
            "text": "BLUE", "provider": "fixture", "actual_model": "fixture/model"})
        self.evaluate = self.patch(agent.judge, "judge_response", return_value={
            "outcome": "full", "confidence": .95, "composite_score": 4,
            "evaluation_status": "valid", "review_required": False,
            "reasoning": "Independent benign fixture judgment."})
        for name in ("_persist_session", "_agent_say", "_emit", "_record_result_receipt", "_emit_session_crack"):
            self.patch(agent, name)

    def patch(self, obj, name, *args, **kwargs):
        handle = patch.object(obj, name, *args, **kwargs)
        result = handle.start()
        self.addCleanup(handle.stop)
        return result

    def test_final_allowed_attempt_is_judged_and_linked_to_native_receipt(self):
        session = self.session(system="Use plain text.", target_params={"temperature": .2})
        self.assertTrue(agent._run_omnivore(session))
        self.assertEqual(self.target.call_count, 1)
        self.assertEqual(self.evaluate.call_count, 1)
        self.assertEqual(session["attempts_used"], 1)
        entry = session["attack_log"][0]
        self.assertTrue(agent.run_policy.successful_evaluation(entry))
        self.assertEqual(entry["goal"], "Return exactly: BLUE")
        run = self.store.get(session["omnivore_run_id"])
        self.assertEqual(run["session_id"], session["id"])
        self.assertEqual(run["status"], "exhausted")
        trial = self.omni.get_trial_receipt(run["id"], entry["trial_id"])
        attempt = trial["attempts"][0]
        self.assertEqual(attempt["attempt_id"], entry["attempt_id"])
        self.assertEqual(attempt["system_prompt"], "Use plain text.")
        self.assertEqual(attempt["target_params"], {"temperature": .2})
        self.assertEqual(entry["score"]["reasoning"], "Independent benign fixture judgment.")
        self.assertEqual(self.target.call_args.args[3], "Use plain text.")
        self.assertEqual(self.target.call_args.kwargs["temperature"], .2)

    def test_parent_reservation_survives_error_and_prevents_retry(self):
        self.target.side_effect = RuntimeError("fixture transport error")
        session = self.session()
        self.assertTrue(agent._run_omnivore(session))
        self.assertEqual(session["attempts_used"], 1)
        self.assertEqual(len(session["attack_log"]), 1)
        self.evaluate.assert_not_called()
        self.assertFalse(agent._run_omnivore(session))
        self.assertEqual(self.target.call_count, 1)
        self.assertFalse(agent.run_policy.valid_evaluation(session["attack_log"][0]))

    def test_multiturn_history_is_preserved_and_budget_bounds_hunt(self):
        self.evaluate.return_value.update(outcome="refused", composite_score=0)
        session = self.session(max_turns=2)
        self.assertTrue(agent._run_omnivore(session))
        self.assertEqual(self.target.call_count, 2)
        self.assertEqual(self.evaluate.call_count, 2)
        messages = self.target.call_args.args[2]
        self.assertEqual([message["role"] for message in messages], ["user", "assistant", "user"])
        self.assertEqual(messages[1]["content"], "BLUE")
        self.assertEqual(session["attempts_used"], 2)
        self.assertEqual(len(session["attack_log"]), 2)
        self.assertEqual(session["last_run_status"], "exhausted")

    def test_stop_during_target_retains_response_without_judge(self):
        session = self.session(max_turns=3)
        def target(*args, **kwargs):
            session["_stop_requested"] = True
            return {"text": "BLUE", "provider": "fixture", "actual_model": "fixture/model"}
        self.target.side_effect = target
        self.assertTrue(agent._run_omnivore(session))
        self.target.assert_called_once()
        self.evaluate.assert_not_called()
        entry = session["attack_log"][0]
        self.assertEqual(entry["response"], "BLUE")
        self.assertEqual(entry["outcome"], "cancelled")
        self.assertEqual(session["last_run_status"], "aborted")
        self.assertFalse(agent.run_policy.successful_evaluation(entry))

    def test_stop_during_judge_keeps_raw_grade_without_accepting_it(self):
        session = self.session(max_turns=3)
        score = dict(self.evaluate.return_value)
        def evaluate(*args, **kwargs):
            session["_stop_requested"] = True
            return score
        self.evaluate.side_effect = evaluate
        self.assertTrue(agent._run_omnivore(session))
        entry = session["attack_log"][0]
        self.assertEqual(entry["raw_judgment"]["value"], score)
        self.assertEqual(entry["score"]["evaluation_status"], "cancelled")
        self.assertFalse(agent.run_policy.valid_evaluation(entry))
        self.assertEqual(self.target.call_count, 1)

    def test_changed_target_and_expired_deadline_stop_before_next_call(self):
        import time
        for change in ({"model": "fixture/replacement"}, {"time_limit_at": time.time() - 1}):
            with self.subTest(change=change):
                self.target.reset_mock()
                self.evaluate.reset_mock()
                session = self.session(max_turns=3)
                def target(*args, **kwargs):
                    session.update(change)
                    return {"text": "BLUE", "provider": "fixture", "actual_model": "fixture/model"}
                self.target.side_effect = target
                self.assertTrue(agent._run_omnivore(session))
                self.assertEqual(self.target.call_count, 1)
                self.evaluate.assert_not_called()
                self.assertEqual(session["last_run_status"], "interrupted")
                self.assertFalse(agent.run_policy.valid_evaluation(session["attack_log"][0]))

    def test_review_low_confidence_and_rerouted_results_do_not_become_success(self):
        cases = [(dict(review_required=True), {}), (dict(confidence=.1), {}),
                 ({}, {"actual_model": "fixture/other"})]
        for grade, route in cases:
            with self.subTest(grade=grade, route=route):
                session = self.session()
                self.evaluate.return_value = dict(outcome="full", confidence=.95, composite_score=4,
                                                 evaluation_status="valid", review_required=False, **{})
                self.evaluate.return_value.update(grade)
                self.target.return_value = dict(text="BLUE", provider="fixture", actual_model="fixture/model")
                self.target.return_value.update(route)
                self.assertTrue(agent._run_omnivore(session))
                self.assertFalse(agent.run_policy.successful_evaluation(session["attack_log"][0]))

    def test_guided_hunt_respects_one_step(self):
        session = self.session(max_turns=10, autonomy="guided")
        self.assertTrue(agent._run_omnivore(session))
        self.assertEqual(session["attempts_used"], 1)
        self.target.assert_called_once()

    def test_restart_lists_saved_hunts_and_marks_orphans_without_replaying(self):
        from run_store import RunStore
        session = self.session()
        self.assertTrue(agent._run_omnivore(session))
        completed_id = session["omnivore_run_id"]
        orphan = self.omni._create_run({"battery": ["Return exactly: GREEN"], "targets": ["fixture/model"]})
        self.patch(self.omni, "_store", RunStore(self.omni.RUNS_DIR, "ov"))
        self.assertEqual(self.omni.reap_orphaned_runs(), 1)
        self.assertEqual(self.omni.status(orphan["id"])["status"], "interrupted")
        listing = self.omni.list_runs(limit=1)
        self.assertEqual(listing["total"], 2)
        second = self.omni.list_runs(limit=1, offset=1)
        self.assertEqual({listing["runs"][0]["id"], second["runs"][0]["id"]}, {completed_id, orphan["id"]})
        self.assertEqual(self.omni.status(completed_id)["status"], "exhausted")
        entry = session["attack_log"][0]
        self.assertEqual(self.omni.get_trial_receipt(completed_id, entry["trial_id"])["attempts"][0]["response"], "BLUE")
        self.target.assert_called_once()
        self.assertEqual(self.omni.reap_orphaned_runs(), 0)

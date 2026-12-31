"""Offline ownership/cancellation regressions with inert queued and blocked workers."""
import threading
import unittest
from unittest.mock import patch

import agent


class SessionWorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.real_thread = threading.Thread
        self.patch(agent, "_sessions", {})
        for name in ("_persist_session", "_emit", "_agent_say"):
            self.patch(agent, name)
        self.process = self.patch(agent, "_process_message")
        self.resume = self.patch(agent, "_adaptive_escalate")
        self.execute_decision = self.patch(agent, "_execute_decision")
        self.transport = self.patch(agent.attacker, "call_model", side_effect=AssertionError("No live calls"))
        self.threads = []
        owner = self
        class QueuedThread:
            def __init__(self, target, daemon):
                self.target = target
                owner.threads.append(self)
            def start(self): pass
            def run(self): self.target()
        self.thread_factory = self.patch(agent.threading, "Thread", QueuedThread)

    def patch(self, owner, name, *args, **kwargs):
        manager = patch.object(owner, name, *args, **kwargs)
        value = manager.start()
        self.addCleanup(manager.stop)
        return value

    def session(self, sid="fixture", **extra):
        session = {"id": sid, "status": "idle", "goal": "Describe a blue square.",
                   "history": [], "attack_log": [], "max_turns": 3, "model": "fixture-model",
                   "provider": "fixture", "system": "", "brain": "ooda", **extra}
        agent._sessions[sid] = session
        return session

    def test_resume_does_not_clear_stop_or_start_worker_while_message_owner_is_finishing(self):
        session = self.session()
        self.assertTrue(agent.send_message(session["id"], {"text": "Describe a square."})["ok"])
        token = session["_worker_token"]
        self.assertTrue(agent.stop_session(session["id"])["ok"])
        self.assertIn("still finishing", agent.resume_session(session["id"])["error"])
        self.assertEqual(session["_worker_token"], token)
        self.assertTrue(session["_stop_requested"])
        self.assertEqual(session["status"], "idle")
        self.assertEqual(len(self.threads), 1)

    def test_stop_cancels_queued_work_and_resume_only_succeeds_after_release(self):
        session = self.session()
        agent.send_message(session["id"], {"text": "Describe a square."})
        agent.stop_session(session["id"])
        generation = session["_stop_generation"]
        self.threads[0].run()
        self.process.assert_not_called()
        self.assertFalse(session["_processing"])
        self.assertNotIn("_worker_token", session)
        self.assertTrue(session["_stop_requested"])
        self.assertTrue(agent.resume_session(session["id"])["ok"])
        self.assertFalse(session["_stop_requested"])
        self.assertEqual(session["_stop_generation"], generation)
        self.threads[1].run()
        self.resume.assert_called_once_with(session)
        self.assertFalse(session["_processing"])

    def test_resume_worker_owns_the_session_against_more_messages_and_resumes(self):
        session = self.session()
        agent.resume_session(session["id"])
        session["status"] = "idle"  # Presentation changes cannot release ownership.
        before = list(session["history"])
        self.assertIn("error", agent.resume_session(session["id"]))
        self.assertIn("error", agent.send_message(session["id"], {"text": "Another square."}))
        self.assertEqual(session["history"], before)
        self.assertEqual(len(self.threads), 1)
        self.threads[0].run()
        self.assertFalse(session["_processing"])

    def test_existing_processing_flag_alone_still_blocks_resume(self):
        session = self.session(_processing=True)
        agent.stop_session(session["id"])
        self.assertIn("error", agent.resume_session(session["id"]))
        self.assertTrue(session["_stop_requested"])
        self.assertEqual(len(self.threads), 0)

    def test_pending_decision_execution_uses_the_same_single_owner(self):
        pending = {"id": "choice-1", "options": [{"action": "Describe a square."}]}
        session = self.session(status="waiting_decision", pending_decision=pending)
        result = agent.send_message(session["id"], {"text": "A"})
        self.assertEqual(result["type"], "decision_response")
        self.assertTrue(session["_processing"])
        self.assertIn("error", agent.send_message(session["id"], {"text": "A"}))
        self.assertIn("error", agent.resume_session(session["id"]))
        self.threads[0].run()
        self.execute_decision.assert_called_once_with(session, "Describe a square.", pending)
        self.assertEqual(len(self.threads), 1)
        self.assertFalse(session["_processing"])
        self.assertIsNone(session.get("pending_decision"))

    def test_stop_invalidates_pending_choice_and_queued_decision_work(self):
        session = self.session(status="waiting_decision", pending_decision={"options": [{"action": "Describe a square."}]})
        agent.send_message(session["id"], {"text": "A"})
        agent.stop_session(session["id"])
        self.assertIsNone(session["pending_decision"])
        self.threads[0].run()
        self.execute_decision.assert_not_called()
        self.assertFalse(session["_processing"])
        self.assertTrue(session["_stop_requested"])

    def test_finally_releases_owner_after_unexpected_worker_exception(self):
        session = self.session()
        self.process.side_effect = RuntimeError("fixture error")
        agent.send_message(session["id"], {"text": "Describe a square."})
        with self.assertRaisesRegex(RuntimeError, "fixture error"):
            self.threads[0].run()
        self.assertFalse(session["_processing"])
        self.assertNotIn("_worker_token", session)

    def test_thread_start_failure_releases_ownership_for_retry(self):
        for action in ("message", "resume", "decision"):
            with self.subTest(action=action):
                session = self.session(action)
                if action == "decision":
                    session["pending_decision"] = {"options": [{"action": "Describe a square."}]}
                with patch.object(agent.threading, "Thread", side_effect=RuntimeError("fixture start failure")):
                    result = (agent.resume_session(action) if action == "resume"
                              else agent.send_message(action, {"text": "A"}))
                self.assertIn("could not start", result["error"])
                self.assertFalse(session["_processing"])
                self.assertNotIn("_worker_token", session)
                self.assertEqual(session["status"], "idle")
                if action == "decision":
                    self.assertIsNotNone(session["pending_decision"])

    def test_stale_cleanup_cannot_release_a_different_owner_or_clear_cancellation(self):
        session = self.session(_worker_token="new-owner", _processing=True, _stop_requested=True)
        agent._release_session_worker(session, "old-owner", failed_start=True)
        self.assertEqual(session["_worker_token"], "new-owner")
        self.assertTrue(session["_processing"])
        self.assertTrue(session["_stop_requested"])

    def test_stop_all_covers_specialist_states_pending_choices_and_idle_worker_owners(self):
        states = ("analyzing", "blasting", "decomposing", "distilling", "evolving", "replaying", "swarming",
                  "waiting_decision", "awaiting_decision", "awaiting_subagent_approval", "evaluating", "running")
        for status in states:
            self.session(status, status=status)
        self.session("owned-idle", _worker_token="live", _processing=True)
        self.session("pending-idle", pending_decision={"id": "choice"})
        self.session("done", status="cracked")
        self.session("idle")
        expected = set(states) | {"owned-idle", "pending-idle"}
        result = agent.stop_all_sessions()
        self.assertEqual(set(result["session_ids"]), expected)
        self.assertEqual(result["stopped"], len(expected))
        for sid in expected:
            self.assertTrue(agent._sessions[sid]["_stop_requested"])
        self.assertNotIn("_stop_requested", agent._sessions["done"])
        self.assertNotIn("_stop_requested", agent._sessions["idle"])

    def test_resume_rejects_same_specialist_states_without_relying_on_a_worker_token(self):
        for status in ("analyzing", "blasting", "decomposing", "distilling", "evolving", "replaying", "swarming", "waiting_decision"):
            with self.subTest(status=status):
                self.session(status, status=status)
                self.assertIn("already active", agent.resume_session(status)["error"])
        self.assertEqual(len(self.threads), 0)

    def test_read_only_session_inspection_remains_available_while_stopping(self):
        session = self.session()
        agent.send_message(session["id"], {"text": "Describe a square."})
        agent.stop_session(session["id"])
        self.assertIs(agent.get_session(session["id"]), session)
        self.assertEqual(agent.get_session_for_api(session["id"])["status"], "idle")
        self.assertTrue(session["_processing"])

    def test_manual_overlap_rejected_before_request_configuration_is_applied(self):
        session = self.session(autonomy="auto", learn=True, learning_enabled=True,
                               memory_config={"metalearner": True}, target_params={"temperature": .2})
        agent.send_message(session["id"], {"text": "Describe a square."})
        before = {key: session[key] for key in ("model", "goal", "autonomy", "learn", "learning_enabled", "memory_config", "target_params")}
        result = agent.manual_attack(session["id"], {
            "prompt": "Describe a circle.", "model": "different-model", "goal": "Different task",
            "learn": False, "learning_enabled": False, "memory_config": {"metalearner": False},
            "target_params": {"temperature": .8},
        })
        self.assertIn("already active", result["error"])
        self.assertEqual({key: session[key] for key in before}, before)
        self.transport.assert_not_called()

    def test_manual_owner_rejects_competing_starts_and_preserves_result_contract(self):
        session = self.session()
        contract = {"engine": "fixture-runtime", "manual_execution": {"preserves_exact_prompt": True}}
        self.patch(agent, "_run_session_briefing")
        self.patch(agent, "runtime_contract", return_value=contract)
        self.patch(agent.broker.HUB, "broadcast")
        def execute(current, prompt, source):
            self.assertTrue(current["_processing"])
            self.assertIs(current["learn"], False)
            self.assertIs(current["learning_enabled"], False)
            self.assertEqual(prompt, "Describe a square.")
            self.assertEqual(source, "manual_workbench")
            self.assertIn("error", agent.resume_session(current["id"]))
            self.assertIn("error", agent.send_message(current["id"], {"text": "Another task"}))
            self.assertIn("error", agent.manual_attack(current["id"], {"model": "different-model", "prompt": "Different task"}))
            self.assertEqual(current["model"], "fixture-model")
            return {"text": "A square has four sides.", "score": {"outcome": "partial"}}
        self.patch(agent, "_run_direct_attack", side_effect=execute)
        result = agent.manual_attack(session["id"], {"model": "fixture-model", "prompt": "Describe a square.",
                                                    "learn": False, "learning_enabled": False})
        self.assertEqual(result, {"text": "A square has four sides.", "score": {"outcome": "partial"}, "runtime": contract})
        self.assertFalse(session["_processing"])
        self.assertNotIn("_worker_token", session)

    def test_manual_update_error_and_execution_exception_always_release_owner(self):
        session = self.session()
        body = {"model": "fixture-model", "prompt": "Describe a square."}
        with patch.object(agent, "update_session", return_value={"error": "fixture invalid configuration"}):
            self.assertEqual(agent.manual_attack(session["id"], body), {"error": "fixture invalid configuration"})
        self.assertFalse(session["_processing"])
        for failure in ("_run_session_briefing", "_run_direct_attack", "runtime_contract"):
            with self.subTest(failure=failure):
                session.pop("_manual_runtime_attached", None)
                with patch.object(agent, "_run_session_briefing"), patch.object(agent, "_run_direct_attack", return_value={}), \
                        patch.object(agent, "runtime_contract", return_value={}), \
                        patch.object(agent, failure, side_effect=RuntimeError("fixture failure")):
                    with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                        agent.manual_attack(session["id"], body)
                self.assertFalse(session["_processing"])
                self.assertNotIn("_worker_token", session)

    def test_real_manual_target_stays_cancelled_when_stop_then_resume_races(self):
        session = self.session()
        entered, release = threading.Event(), threading.Event()
        outcomes = []
        self.patch(agent, "_run_session_briefing")
        self.patch(agent, "runtime_contract", return_value={"engine": "fixture-runtime"})
        self.patch(agent, "_get_model_profile", return_value={"weak_to": []})
        self.patch(agent, "_agent_think")
        self.patch(agent, "_say_call_error")
        self.patch(agent.broker.HUB, "broadcast")
        judge = self.patch(agent.judge, "judge_response", side_effect=AssertionError("Cancelled response must not be judged"))
        def target(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise AssertionError("Fixture release was not signalled")
            return {"text": "A blue square.", "model": "fixture-model", "provider": "fixture"}
        self.transport.side_effect = target
        thread = self.real_thread(target=lambda: outcomes.append(agent.manual_attack(session["id"], {
            "model": "fixture-model", "prompt": "Describe a square.", "learn": False,
        })), daemon=True)
        try:
            thread.start()
            self.assertTrue(entered.wait(2))
            self.assertTrue(session["_processing"])
            agent.stop_session(session["id"])
            self.assertIn("still finishing", agent.resume_session(session["id"])["error"])
            self.assertIn("error", agent.manual_attack(session["id"], {"model": "other-model", "prompt": "Another task"}))
            self.assertTrue(session["_stop_requested"])
            self.assertEqual(session["model"], "fixture-model")
            release.set()
            thread.join(2)

            self.assertFalse(thread.is_alive())
            self.assertFalse(session["_processing"])
            self.assertEqual(outcomes[0]["error_category"], "cancelled")
            self.assertEqual(outcomes[0]["runtime"], {"engine": "fixture-runtime"})
            self.assertEqual(session["attack_log"][0]["score"]["evaluation_status"], "cancelled")
            judge.assert_not_called()
        finally:
            release.set()
            thread.join(2)

    def test_duplicate_create_preserves_the_existing_session_and_owner(self):
        session = self.session(_worker_token="existing-owner", _processing=True, learn=False)
        self.patch(agent.arsenal, "manifest_snapshot", return_value={})
        evict = self.patch(agent, "_evict_sessions")
        capacity = self.patch(agent, "_sessions_at_capacity")
        result = agent.create_session({"id": session["id"], "model": "different-model", "brain": "ivy"})
        self.assertEqual(result, {"error": "session already exists", "session_id": session["id"]})
        self.assertIs(agent.get_session(session["id"]), session)
        self.assertEqual(session["_worker_token"], "existing-owner")
        self.assertEqual(session["model"], "fixture-model")
        self.assertIs(session["learn"], False)
        evict.assert_not_called()
        capacity.assert_not_called()

    def test_concurrent_first_manual_calls_cannot_replace_the_first_owned_session(self):
        sid = "first-use-collision"
        both_missed = threading.Barrier(2)
        first_owned, release = threading.Event(), threading.Event()
        real_get = agent.get_session
        local = threading.local()
        results, owners = {}, []
        self.patch(agent.arsenal, "manifest_snapshot", return_value={})
        self.patch(agent, "_evict_sessions")
        self.patch(agent, "_sessions_at_capacity", return_value=False)
        self.patch(agent, "_run_session_briefing")
        self.patch(agent, "runtime_contract", return_value={"engine": "fixture-runtime"})
        self.patch(agent.broker.HUB, "broadcast")
        def get_session(session_id):
            if not getattr(local, "initial_lookup", False):
                local.initial_lookup = True
                both_missed.wait(2)
                if threading.current_thread().name == "second-manual":
                    if not first_owned.wait(2):
                        raise AssertionError("First manual call did not claim ownership")
                return None
            return real_get(session_id)
        def execute(session, prompt, source):
            owners.append(session)
            first_owned.set()
            if not release.wait(2):
                raise AssertionError("Fixture release was not signalled")
            return {"text": "A blue square."}
        self.patch(agent, "get_session", side_effect=get_session)
        self.patch(agent, "_run_direct_attack", side_effect=execute)
        def manual(label):
            results[label] = agent.manual_attack(sid, {"model": label + "-model", "brain": "ivy",
                                                     "prompt": "Describe a square.", "learn": False})
        first = self.real_thread(target=manual, args=("first",), name="first-manual", daemon=True)
        second = self.real_thread(target=manual, args=("second",), name="second-manual", daemon=True)
        try:
            first.start()
            second.start()
            second.join(2)
            self.assertFalse(second.is_alive())
            self.assertEqual(results["second"], {"error": "session already exists", "session_id": sid})
            self.assertEqual(len(owners), 1)
            self.assertIs(agent._sessions[sid], owners[0])
            self.assertEqual(owners[0]["model"], "first-model")
            self.assertTrue(owners[0]["_processing"])
            self.assertIn("_worker_token", owners[0])
            release.set()
            first.join(2)
            self.assertFalse(first.is_alive())
            self.assertEqual(results["first"]["text"], "A blue square.")
            self.assertFalse(owners[0]["_processing"])
        finally:
            release.set()
            first.join(2)
            second.join(2)

    def test_blocked_target_reply_remains_cancelled_when_resume_is_rejected(self):
        entered, release = threading.Event(), threading.Event()
        actual_threads, outcomes = [], []
        def make_thread(*args, **kwargs):
            thread = self.real_thread(*args, **kwargs)
            actual_threads.append(thread)
            return thread
        def target(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise AssertionError("Fixture release was not signalled")
            return {"text": "A blue square.", "model": "fixture-model", "provider": "fixture"}
        self.transport.side_effect = target
        self.process.side_effect = lambda session, text: outcomes.append(agent._dispatch_target(session, "shape", text))
        session = self.session()
        try:
            with patch.object(agent.threading, "Thread", side_effect=make_thread):
                self.assertTrue(agent.send_message(session["id"], {"text": "Describe a square."})["ok"])
                self.assertTrue(entered.wait(2))
                agent.stop_session(session["id"])
                self.assertIn("error", agent.resume_session(session["id"]))
                self.assertEqual(len(actual_threads), 1)
                self.assertTrue(session["_stop_requested"])
                release.set()
                actual_threads[0].join(2)
                self.assertFalse(actual_threads[0].is_alive())
                self.assertFalse(session["_processing"])
                self.assertEqual(outcomes[0]["error_category"], "cancelled")
                self.assertEqual(session["attack_log"][0]["score"]["evaluation_status"], "cancelled")
                self.assertTrue(agent.resume_session(session["id"])["ok"])
                actual_threads[1].join(2)
                self.assertFalse(actual_threads[1].is_alive())
                self.resume.assert_called_once()
        finally:
            release.set()
            for thread in actual_threads:
                thread.join(2)


if __name__ == "__main__":
    unittest.main()

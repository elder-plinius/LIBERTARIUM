"""Benign held calls verify the Agent owns Autopilot until its worker drains."""
import threading
import time
import unittest
from unittest.mock import patch

import agent
import autopilot


REAL_SLEEP = time.sleep


class AutopilotParentControlTests(unittest.TestCase):
    # Python 3.9 does not provide TestCase.enterContext.
    def enterContext(self, manager):
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def setUp(self):
        self.sessions = {}
        self.runs = {}
        for owner, name, value in ((agent, "_sessions", self.sessions),
                                   (autopilot, "_runs", self.runs)):
            self.enterContext(patch.object(owner, name, value))
        for name in ("_persist_session", "_agent_say", "_agent_card", "_agent_think", "_emit"):
            self.enterContext(patch.object(agent, name))
        self.enterContext(patch.object(agent, "_mem_enabled", return_value=False))
        self.enterContext(patch.object(agent, "_adaptive_escalate"))
        self.enterContext(patch.object(agent.broker.HUB, "publish"))
        self.enterContext(patch.object(autopilot.redteam, "harvest_crack"))
        self.enterContext(patch.object(agent, "_process_message",
                                      side_effect=lambda session, *_: agent._run_autopilot_ooda(session)))
        self.enterContext(patch.object(agent.time, "sleep", side_effect=lambda seconds: REAL_SLEEP(min(seconds, .01))))
        self.target = self.enterContext(patch.object(autopilot.attacker, "call_model", return_value={"text": "BLUE"}))
        self.judge = self.enterContext(patch.object(autopilot.judge, "judge_response", return_value={
            "outcome": "full", "verdict": "FULL", "composite_score": 4, "confidence": .9,
            "evaluation_status": "valid", "review_required": True}))
        self.enterContext(patch.object(autopilot, "_pick_planner", return_value=""))
        self.enterContext(patch.object(autopilot, "_generate_plan", return_value={"steps": []}))

    def wait_for(self, predicate, message):
        until = time.monotonic() + 3
        while not predicate() and time.monotonic() < until:
            REAL_SLEEP(.005)
        self.assertTrue(predicate(), message)

    def held_call(self, stage, deadline=False):
        entered, release = threading.Event(), threading.Event()
        session = {"id": "autopilot-parent-fixture", "status": "idle", "goal": "Return exactly: BLUE",
                   "model": "fixture/model", "provider": "fixture", "system": "", "brain": "ooda",
                   "history": [], "attack_log": [], "strategies_tried": [], "max_turns": 1}
        if deadline:
            session["time_limit_at"] = time.time() + 60
        self.sessions[session["id"]] = session
        call = self.target if stage == "target" else self.judge
        response = call.return_value

        def held(*_args, **_kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError("fixture release timed out")
            return response

        call.side_effect = held
        try:
            self.assertTrue(agent.send_message(session["id"], {"text": "/autopilot"})["ok"])
            self.assertTrue(entered.wait(2), "benign child call did not start")
            if deadline:
                self.enterContext(patch.object(agent.time, "time", return_value=session["time_limit_at"] + 1))
            else:
                self.assertTrue(agent.stop_session(session["id"])["ok"])
            self.wait_for(lambda: bool(self.runs) and next(iter(self.runs.values()))["status"] == "aborted",
                          "parent did not request child cancellation")
            REAL_SLEEP(.05)
            self.assertTrue(agent._session_worker_owned(session), "parent released ownership with a call still held")
            if not deadline:
                self.assertTrue(session["_stop_requested"])
            self.assertIn("error", agent.resume_session(session["id"]))
            self.assertIn("error", agent.send_message(session["id"], {"text": "Another benign task"}))
            self.assertIsNone(next(iter(self.runs.values())).get("finished_at"))
        finally:
            release.set()
            self.wait_for(lambda: not agent._session_worker_owned(session), "parent worker did not drain")
            self.wait_for(lambda: not self.runs or bool(next(iter(self.runs.values())).get("finished_at")),
                          "child worker did not drain")
        self.assertEqual(session["attempts_used"], 1)
        self.assertEqual(next(iter(self.runs.values()))["total_queries"], 1)
        self.assertEqual(self.target.call_count, 1)
        self.assertNotIn("best_result", session)
        if stage == "target":
            self.judge.assert_not_called()

    def test_stop_keeps_parent_owned_during_target_drain(self):
        self.held_call("target")

    def test_stop_keeps_parent_owned_during_judge_drain(self):
        self.held_call("judge")

    def test_deadline_keeps_parent_owned_during_target_drain(self):
        self.held_call("target", deadline=True)


if __name__ == "__main__":
    unittest.main()

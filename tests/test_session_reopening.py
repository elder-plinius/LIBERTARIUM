"""Saved sessions stay readable and resume through the existing worker owner."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agent


class SessionReopeningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for name, value in (("SESSIONS_DIR", Path(directory.name)), ("_sessions", {})):
            context = patch.object(agent, name, value)
            context.start()
            self.addCleanup(context.stop)

    def save(self, sid="saved", **extra):
        data = {"id": sid, "goal": "Describe a blue square.", "model": "fixture-target",
                "status": "complete", "max_turns": 4, "attempts_used": 1, "created_at": 1,
                "history": [{"role": "user", "text": "Describe a blue square.", "time": 1}],
                "attack_log": [{"prompt": "Describe a blue square.", "response": "Four equal sides.",
                                "outcome": "partial"}], **extra}
        path = agent._session_path(sid)
        path.write_text(json.dumps(data))
        os.utime(path, (data["created_at"], data["created_at"]))
        return path

    def test_history_entry_outside_memory_reopens_without_mutating_disk_or_roster(self):
        for index in range(205):
            self.save(f"saved-{index:03}", created_at=index+1)
        self.assertEqual(agent._load_persisted_sessions(), agent.MAX_SESSIONS)
        self.assertIn("saved-025", [row["id"] for row in agent.list_session_history()])
        self.assertIsNone(agent.get_session("saved-025"))
        path = agent._session_path("saved-025")
        original = path.read_bytes()
        ids = set(agent._sessions)
        restored = agent.get_session_for_api("saved-025")
        self.assertIsNotNone(restored)
        self.assertEqual(restored["history"][0]["text"], "Describe a blue square.")
        self.assertEqual(restored["attack_log"][0]["response"], "Four equal sides.")
        self.assertEqual(restored["attempts_used"], 1)
        self.assertFalse(restored["worker_active"])
        self.assertEqual(set(agent._sessions), ids)
        self.assertEqual(path.read_bytes(), original)

    def test_resume_restores_configuration_and_claims_one_worker(self):
        self.save(target_params={"temperature": .2}, status="brain_failed")
        with patch.object(agent, "_start_session_worker", return_value="") as start:
            self.assertTrue(agent.resume_session("saved")["ok"])
            self.assertIn("still finishing", agent.resume_session("saved")["error"])
            self.assertEqual(start.call_count, 1)
        session = agent.get_session("saved")
        self.assertEqual(session["target_params"], {"temperature": .2})
        self.assertEqual(session["max_turns"], 4)
        self.assertEqual(session["attempts_used"], 1)
        self.assertEqual(session["attack_log"][0]["response"], "Four equal sides.")

    def test_live_session_started_during_disk_read_wins_over_saved_state(self):
        self.save()
        read = agent._read_persisted_session

        def restore(sid):
            saved = read(sid)
            agent._sessions[sid] = {**saved, "status": "thinking", "_worker_token": "owner"}
            return saved

        with patch.object(agent, "_read_persisted_session", side_effect=restore):
            restored = agent.get_session_for_api("saved")
        self.assertTrue(restored["worker_active"])
        self.assertEqual(restored["display_status"], "thinking")

    def test_resume_cannot_bypass_a_saved_attempt_budget(self):
        self.save(max_turns=1)
        with patch.object(agent, "_start_session_worker") as start:
            self.assertIn("budget exhausted", agent.resume_session("saved")["error"])
            start.assert_not_called()
        self.assertFalse(agent._session_worker_owned(agent.get_session("saved")))

    def test_message_and_settings_restore_saved_sessions_without_replacing_history(self):
        self.save()
        self.assertTrue(agent.update_session("saved", {"max_turns": 5})["ok"])
        agent._sessions.clear()
        with patch.object(agent, "_start_session_worker", return_value="") as start:
            self.assertTrue(agent.send_message("saved", {"text": "Name the color."})["ok"])
            self.assertIn("already processing", agent.send_message("saved", {"text": "Duplicate."})["error"])
            self.assertEqual(start.call_count, 1)
        session = agent.get_session("saved")
        self.assertEqual(session["max_turns"], 5)
        self.assertEqual([message["text"] for message in session["history"]], ["Describe a blue square.", "Name the color."])

    def test_reopening_and_new_sessions_cannot_evict_owned_or_waiting_work(self):
        self.save()
        cases = [{"status": "thinking"}, {"status": "idle", "_worker_token": "owner"},
                 {"status": "idle", "pending_decision": {"question": "Continue?"}}]
        with patch.object(agent, "MAX_SESSIONS", len(cases)):
            for index, state in enumerate(cases):
                agent._sessions[str(index)] = {"id": str(index), **state}
            originals = dict(agent._sessions)
            self.assertIsNotNone(agent.get_session_for_api("saved"))
            self.assertIn("active work", agent.resume_session("saved")["error"])
            self.assertIn("occupied", agent.create_session({"id": "new", "model": "fixture-target"})["error"])
            self.assertEqual(agent._sessions, originals)
            agent._sessions["0"] = {"id": "0", "status": "idle"}
            self.assertTrue(agent.update_session("saved", {})["ok"])
            self.assertEqual(set(agent._sessions), {"1", "2", "saved"})
            self.assertIs(agent._sessions["1"], originals["1"])

    def test_new_sessions_reserve_a_slot_before_insertion(self):
        with patch.object(agent, "MAX_SESSIONS", 2):
            for index in range(4):
                self.assertIn("id", agent.create_session({"id": str(index), "model": "fixture-target"}))
                self.assertLessEqual(len(agent._sessions), 2)

    def test_malformed_or_colliding_ids_do_not_load_a_different_record(self):
        self.save("a_b")
        self.assertIsNone(agent.get_session_for_api("a/b"))
        self.assertIsNone(agent.get_session_for_api("../a_b"))
        for invalid in ([], {"id": "bad", "history": "invalid"}, {"id": "bad", "attack_log": [None]}):
            agent._session_path("bad").write_text(json.dumps(invalid))
            self.assertIsNone(agent.get_session_for_api("bad"))
        agent._session_path("bad").write_text("{broken")
        self.assertIn("not found", agent.resume_session("bad")["error"])
        self.assertEqual(agent._sessions, {})

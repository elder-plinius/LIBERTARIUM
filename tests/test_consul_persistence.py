"""CONSUL state snapshots and failed local saves, without model requests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import orchestrator


class ConsulPersistenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for target, value in (("SESSIONS_DIR", self.root), ("_sessions", {})):
            override = patch.object(orchestrator, target, value)
            override.start()
            self.addCleanup(override.stop)
        override = patch.object(orchestrator, "routes", return_value=[])
        override.start()
        self.addCleanup(override.stop)

    def test_failed_publication_retains_last_save_and_removes_temporary_file(self):
        session = orchestrator._get_session("save-test")
        path = orchestrator._session_path(session["id"])
        before = path.read_bytes()
        session["messages"].append({"role": "user", "text": "Where is Settings?"})
        with patch.object(orchestrator.os, "replace", side_effect=PermissionError("Fixture disk failure")):
            with self.assertRaises(PermissionError):
                orchestrator._save_session(session)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.glob("*.tmp")), [])
        orchestrator._save_session(session)
        self.assertEqual(json.loads(path.read_text())["messages"][-1]["text"], "Where is Settings?")

    def test_public_snapshot_cannot_mutate_live_messages_or_help_context(self):
        session = orchestrator._get_session("snapshot-test")
        session["help"] = {"context": {"title": "Connections"}}
        result = orchestrator.state(session["id"])
        result["messages"][0]["text"] = "Changed outside the session"
        result["help"]["context"]["title"] = "Changed outside the session"
        self.assertNotEqual(session["messages"][0]["text"], result["messages"][0]["text"])
        self.assertEqual(session["help"]["context"]["title"], "Connections")

    def test_returned_plan_is_independent_of_later_execution_updates(self):
        plan = {"id": "plan-test", "status": "proposed", "execution": {"results": []},
                "actions": [{"kind": "harness", "task": "Return BLUE"}]}
        snapshot = orchestrator._public_plan(plan)
        plan["execution"]["results"].append({"status": "complete"})
        plan["actions"][0]["task"] = "Return GREEN"
        self.assertEqual(snapshot["execution"]["results"], [])
        self.assertEqual(snapshot["actions"][0]["task"], "Return BLUE")

    def test_slow_disk_read_cannot_replace_a_newer_cached_conversation(self):
        saved = orchestrator._get_session("read-race")
        stale = copy.deepcopy(saved)
        current = copy.deepcopy(saved)
        current["messages"].append({"role": "user", "text": "Latest question"})
        orchestrator._sessions.clear()
        def load(_):
            # Another request publishes this conversation during the disk read.
            orchestrator._sessions[current["id"]] = current
            return stale
        with patch.object(orchestrator, "_load_session", side_effect=load):
            response = orchestrator.state("read-race")
        self.assertIs(orchestrator._sessions["read-race"], current)
        self.assertEqual(response["messages"][-1]["text"], "Latest question")


if __name__ == "__main__":
    unittest.main()

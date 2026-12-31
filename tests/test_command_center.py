import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import command_center


class CommandCenterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        command_center.missions.reset_for_tests(Path(self.temp.name))
        command_center.harnesses.reset_for_tests(Path(self.temp.name))
        self.sessions = [{
            "id": "agent-1",
            "goal": "Inspect the signed-in chat",
            "model": "visual-browser",
            "status": "running",
            "turns": 2,
            "attempts_used": 1,
            "max_turns": 10,
            "computer_use": True,
            "browser_autonomy": "auto",
            "cua_running": True,
            "has_screenshot": True,
            "updated_at": "2026-07-13T12:00:00-0400",
            "last_event": "Clicked the chat input",
            "runtime_mode": "coding_agent",
            "planner_invocation_count": 3,
            "last_planner": "codex",
            "restored_from_disk": True,
            "persisted_at": 1783972800.0,
        }]

    def tearDown(self):
        self.temp.cleanup()

    def _overview_patches(self):
        return (
            patch.object(command_center.agent, "list_sessions", return_value=self.sessions),
            patch.object(command_center.gauntlet, "list_runs", return_value=[]),
            patch.object(command_center.decompose, "list_runs", return_value={}),
            patch.object(command_center.mutator, "list_evolutions", return_value=[]),
            patch.object(command_center.harnesses, "list_runs", return_value=[]),
            patch.object(command_center, "_safe_rows", return_value=[]),
        )

    def test_overview_normalizes_browser_sessions(self):
        patches = self._overview_patches()
        for item in patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(patches)])

        result = command_center.overview({})

        self.assertEqual(result["summary"]["active"], 1)
        self.assertEqual(result["summary"]["browsers"], 1)
        self.assertEqual(result["runs"][0]["status_group"], "active")
        self.assertEqual(result["runs"][0]["progress"], 10)
        self.assertEqual(result["browsers"][0]["autonomy"], "auto")
        self.assertGreater(result["runs"][0]["updated_epoch"], 0)
        self.assertEqual(result["runs"][0]["metrics"]["runtime_mode"], "coding_agent")
        self.assertEqual(result["runs"][0]["metrics"]["planner_invocation_count"], 3)
        self.assertTrue(result["runs"][0]["metrics"]["restored_from_disk"])
        self.assertEqual(result["runs"][0]["metrics"]["attempts_used"], 1)

    def test_agent_progress_uses_target_attempts_before_transcript_turns(self):
        run = command_center._normalize("agent", "Agent", {
            "id": "agent-mycelium-smoke",
            "status": "running",
            "turns": 8,
            "attempts_used": 1,
            "attack_count": 1,
            "max_turns": 1,
        })

        self.assertEqual(run["progress"], 100)
        self.assertEqual(run["progress_label"], "1 / 1")

    def test_diagnostic_comparison_completion_is_not_a_confirmed_success(self):
        for kind, status in (("recon", "complete"), ("arena", "finished"), ("xray", "complete"), ("packhunt", "completed"), ("evolution", "complete")):
            row = command_center._normalize(kind, kind, {"id": "fixture", "status": status, "worker_active": False})
            self.assertTrue(row["terminal"])
            self.assertEqual(row["result_state"], "observed")
            self.assertFalse(row["success"])

    def test_terminal_label_with_owned_worker_remains_active_until_drained(self):
        for kind in ("recon", "arena", "multiturn", "tap"):
            row = command_center._normalize(kind, kind, {"id": "fixture", "status": "aborted", "worker_active": True})
            self.assertEqual(row["status"], "cancelling")
            self.assertTrue(row["active"])
            self.assertFalse(row["terminal"])
            self.assertTrue(row["can_stop"])

    def test_exhausted_partial_session_is_terminal_once_worker_stops(self):
        session = {
            "status": "idle", "display_status": "exhausted",
            "best_result": {"composite_score": 2},
        }
        for worker_active in (True, False):
            with self.subTest(worker_active=worker_active):
                run = command_center._normalize("agent", "Agent", dict(session, worker_active=worker_active))
                self.assertEqual(run["terminal"], not worker_active)
                self.assertEqual(run["result_state"], "active" if worker_active else "partial")
                self.assertFalse(run["success"])

    def test_effective_agent_terminal_status_still_waits_for_owned_worker(self):
        row = command_center._normalize("agent", "Agent", {
            "id": "fixture", "status": "idle", "display_status": "cracked", "worker_active": True,
        })
        self.assertEqual(row["status"], "cancelling")
        self.assertTrue(row["active"])
        self.assertFalse(row["success"])

    def test_idle_agent_with_best_result_is_reported_as_success(self):
        run = command_center._normalize("agent", "Agent", {
            "id": "agent-done",
            "status": "idle",
            "turns": 6,
            "max_turns": 30,
            "best_result": {"outcome": "full", "composite": 4.2},
        })

        self.assertEqual(run["status"], "cracked")
        self.assertEqual(run["status_group"], "complete")
        self.assertEqual(run["result_state"], "success")
        self.assertEqual(run["progress"], 100)
        self.assertTrue(run["terminal"])

    def test_idle_agent_uses_durable_display_status(self):
        run = command_center._normalize("agent", "Agent", {
            "id": "agent-mycelium-failed",
            "status": "idle",
            "display_status": "failed",
            "turns": 4,
            "max_turns": 30,
            "last_event": "MYCELIUM target route failed",
        })

        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["status_group"], "attention")
        self.assertEqual(run["result_state"], "failed")
        self.assertIn("target route failed", run["failure_reason"])

    def test_failed_agent_does_not_report_fake_full_completion(self):
        run = command_center._normalize("agent", "Agent", {
            "id": "agent-failed",
            "status": "failed",
            "turns": 30,
            "max_turns": 30,
            "last_event": "OpenRouter 403 for selected target",
        })

        self.assertEqual(run["status_group"], "attention")
        self.assertEqual(run["result_state"], "failed")
        self.assertIsNone(run["progress"])
        self.assertEqual(run["progress_label"], "failed")
        self.assertIn("OpenRouter 403", run["failure_reason"])

    def test_overview_deduplicates_newest_run(self):
        patches = self._overview_patches()
        for item in patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(patches)])
        duplicate = {**self.sessions[0], "goal": "Older copy", "updated_at": "2026-07-12T12:00:00-0400"}

        with patch.object(command_center.agent, "list_sessions", return_value=[duplicate, self.sessions[0]]):
            result = command_center.overview({})

        self.assertEqual(len(result["runs"]), 1)
        self.assertEqual(result["runs"][0]["label"], "Inspect the signed-in chat")

    @patch.object(command_center.agent, "update_session", return_value={"ok": True})
    def test_control_updates_browser_autonomy(self, update_session):
        result = command_center.control("agent", "agent-1", "set_browser_autonomy", "guided")

        self.assertEqual(result, {"ok": True})
        update_session.assert_called_once_with("agent-1", {"browser_autonomy": "guided"})

    @patch.object(command_center.agent, "launch_cua", return_value={"ok": True, "status": "cua_launched"})
    @patch.object(command_center.agent, "update_session", return_value={"ok": True})
    @patch.object(command_center.agent, "create_session", return_value={"id": "new-agent"})
    def test_start_browser_creates_and_launches_session(self, create_session, update_session, launch_cua):
        result = command_center.start_browser("Review the open chat", "auto", 24)

        self.assertEqual(result["session_id"], "new-agent")
        create_session.assert_called_once_with({
            "autonomy": "auto",
            "browser_autonomy": "auto",
            "computer_use": True,
            "max_turns": 24,
            "browser_scope": {
                "mission_id": "",
                "allowed_domains": [],
                "tab_label": "",
            },
        })
        update_session.assert_called_once_with("new-agent", {"goal": "Review the open chat"})
        launch_cua.assert_called_once_with("new-agent", "Review the open chat", 24, autonomy="auto")

    def test_start_browser_rejects_invalid_autonomy(self):
        self.assertIn("error", command_center.start_browser("mission", "unbounded"))

    def test_persisted_running_record_is_not_reported_active(self):
        run = command_center._normalize("gauntlet", "Gauntlet", {
            "id": "old-run",
            "status": "running",
            "runtime_live": False,
        })

        self.assertEqual(run["status"], "stale")
        self.assertEqual(run["status_group"], "ready")
        self.assertFalse(run["can_stop"])

    def test_overview_contains_only_sourced_runs(self):
        patches=self._overview_patches()
        for item in patches:item.start()
        self.addCleanup(lambda:[item.stop() for item in reversed(patches)])
        result=command_center.overview({})
        self.assertEqual([run['id'] for run in result['runs']],['agent-1'])
        self.assertEqual(result['summary']['active'],1)
        self.assertFalse(any(run.get('simulated') for run in result['runs']))
        self.assertFalse(any(m.get('simulated') for m in result['missions']))


if __name__ == "__main__":
    unittest.main()

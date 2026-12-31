"""Mission state, operator choices and supervisor failures without model calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import missions
import orchestrator


class MissionReliabilityTests(unittest.TestCase):
    def setUp(self):
        previous = missions.MISSIONS_DIR.parent
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        missions.reset_for_tests(self.root)
        self.addCleanup(missions.reset_for_tests, previous)
        for target, name in ((missions.broker.HUB, "broadcast"),):
            scope = patch.object(target, name)
            scope.start()
            self.addCleanup(scope.stop)

    def terminal_mission(self):
        mission = missions.create({"title": "Neutral fixture", "approval_mode": "auto_manage"})
        action = {"id": "action-1", "kind": "harness", "max_turns": 1}
        missions.record_launch_results(mission["id"], "plan-1", [action], [{"id": "child-1"}])
        fleet = {"runs": [{"id": "child-1", "kind": "harness", "status": "complete",
                           "status_group": "complete", "last_event": "Returned BLUE."}]}
        missions.refresh_from_fleet(fleet)
        return missions.get(mission["id"]), fleet

    def test_completed_review_stays_complete_after_refresh_and_reload(self):
        mission, fleet = self.terminal_mission()
        missions.begin_review(mission["id"])
        missions.finish_review(mission["id"], {"verdict": "supported", "summary": "Fixture passed."}, [], "fixture")
        for _ in range(3):
            missions.refresh_from_fleet(fleet)
            self.assertEqual(missions.get(mission["id"])["status"], "complete")
            self.assertEqual(missions.review_candidates(), [])
        missions.reset_for_tests(self.root)
        missions.refresh_from_fleet(fleet)
        self.assertEqual(missions.get(mission["id"])["status"], "complete")

    def test_retained_terminal_child_survives_absence_from_fleet_page(self):
        mission, _ = self.terminal_mission()
        missions.control(mission["id"], "enable_supervisor", False)
        missions.refresh_from_fleet({"runs": []})
        self.assertEqual(missions.get(mission["id"])["status"], "complete")

    @patch("notifications_settings.emit_notification")
    def test_operator_pause_and_completion_choices_are_honored(self, _notify):
        for choice in ("pause", "complete", "manual_report"):
            with self.subTest(choice=choice):
                mission, fleet = self.terminal_mission()
                missions.begin_review(mission["id"])
                missions.finish_review(mission["id"], {"verdict": "failed", "summary": "Retain this failed finding."}, [], "fixture")
                requested = missions.request_operator_help(mission["id"], "Choose a next step.",
                    choices=[{"id": choice, "label": choice}, {"id": "retry", "label": "Retry"}])
                result = missions.respond_operator_help(mission["id"], requested["request"]["id"], "", choice)
                expected = "paused" if choice == "pause" else "complete"
                self.assertEqual(result["mission"]["status"], expected)
                missions.refresh_from_fleet(fleet)
                self.assertEqual(missions.get(mission["id"])["status"], expected)
                self.assertNotIn(mission["id"], [row["id"] for row in missions.review_candidates()])
                missions.reset_for_tests(self.root)
                missions.refresh_from_fleet(fleet)
                restored = missions.get(mission["id"])
                self.assertEqual(restored["status"], expected)
                self.assertEqual(restored["supervisor"]["last_verdict"], "failed")

    def test_interrupted_review_can_resume_after_restart(self):
        mission, fleet = self.terminal_mission()
        missions.begin_review(mission["id"])
        missions.reset_for_tests(self.root)
        missions.refresh_from_fleet(fleet)
        self.assertEqual([row["id"] for row in missions.review_candidates()], [mission["id"]])
        self.assertIsNotNone(missions.begin_review(mission["id"]))

    @patch("notifications_settings.emit_notification")
    def test_resolved_response_does_not_resume_a_mission_when_replayed(self, _notify):
        mission, _ = self.terminal_mission()
        request = missions.request_operator_help(mission["id"], "Next?", choices=[{"id": "retry", "label": "Retry"}])
        request_id = request["request"]["id"]
        missions.respond_operator_help(mission["id"], request_id, "Try again.", "retry")
        missions.control(mission["id"], "pause")
        missions.respond_operator_help(mission["id"], request_id, "Try again.", "retry")
        self.assertEqual(missions.get(mission["id"])["status"], "paused")

    def test_failed_scheduler_write_preserves_active_and_saved_settings(self):
        before = missions.update_scheduler({"max_parallel": 3})["scheduler"]
        saved = missions.SCHEDULER_FILE.read_bytes()
        with patch.object(missions, "_atomic_json", side_effect=OSError("Fixture disk failure")):
            with self.assertRaises(OSError):
                missions.update_scheduler({"max_parallel": 16, "paused": True})
        self.assertEqual(missions.SCHEDULER_FILE.read_bytes(), saved)
        active = missions.scheduler_state({"runs": []})
        for key, value in before.items():
            self.assertEqual(active[key], value)

    def test_failed_atomic_save_removes_temporary_file_and_retains_last_save(self):
        path = self.root / "state.json"
        missions._atomic_json(path, {"value": "before"})
        with patch.object(missions.os, "replace", side_effect=OSError("Fixture publication failure")):
            with self.assertRaises(OSError):
                missions._atomic_json(path, {"value": "after"})
        self.assertEqual(json.loads(path.read_text()), {"value": "before"})
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_zero_queue_claim_does_not_dispatch_one_action(self):
        mission = missions.create({"title": "Queued fixture"})
        missions.enqueue_actions(mission["id"], "plan", [{"id": "one", "kind": "harness", "max_turns": 1}])
        self.assertEqual(missions.claim_queued(mission["id"], 0), [])
        self.assertEqual(missions.get(mission["id"])["queued_actions"][0]["state"], "queued")

    def test_failed_queue_claim_remains_available_for_a_retry(self):
        mission = missions.create({"title": "Queue retry"})
        missions.enqueue_actions(mission["id"], "plan", [{"id": "one", "kind": "harness", "max_turns": 1}])
        with patch.object(missions, "_save", side_effect=OSError("Fixture disk failure")):
            with self.assertRaises(OSError):
                missions.claim_queued(mission["id"], 1)
        self.assertEqual(len(missions.claim_queued(mission["id"], 1)), 1)

    def test_failed_review_claim_remains_available_for_a_retry(self):
        mission, _ = self.terminal_mission()
        with patch.object(missions, "_save", side_effect=OSError("Fixture disk failure")):
            with self.assertRaises(OSError):
                missions.begin_review(mission["id"])
        self.assertIsNotNone(missions.begin_review(mission["id"]))

    @patch("notifications_settings.emit_notification")
    def test_failed_operator_response_save_can_be_retried_and_reloaded(self, _notify):
        mission, _ = self.terminal_mission()
        requested = missions.request_operator_help(mission["id"], "Next?",
            choices=[{"id": "complete", "label": "Accept current report"}])
        args = (mission["id"], requested["request"]["id"], "", "complete")
        with patch.object(missions, "_save", side_effect=OSError("Fixture disk failure")):
            with self.assertRaises(OSError):
                missions.respond_operator_help(*args)
        self.assertEqual(missions.get(mission["id"])["attention_requests"][-1]["status"], "open")
        missions.respond_operator_help(*args)
        missions.reset_for_tests(self.root)
        self.assertEqual(missions.get(mission["id"])["status"], "complete")

    def test_failed_review_result_save_does_not_claim_a_completed_review(self):
        mission, _ = self.terminal_mission()
        missions.begin_review(mission["id"])
        with patch.object(missions, "_save", side_effect=OSError("Fixture disk failure")):
            with self.assertRaises(OSError):
                missions.finish_review(mission["id"], {"verdict": "supported"}, [], "fixture")
        current = missions.get(mission["id"])
        self.assertEqual(current["supervisor"]["round"], 0)
        self.assertIsNotNone(missions.begin_review(mission["id"]))

    def test_late_review_cannot_undo_operator_pause_or_enqueue_more_work(self):
        mission, _ = self.terminal_mission()
        missions.begin_review(mission["id"])
        missions.control(mission["id"], "pause")
        updated = missions.finish_review(mission["id"], {"verdict": "supported", "summary": "Fixture"},
            [{"id": "next", "kind": "harness", "max_turns": 1}], "fixture")
        self.assertEqual(updated["status"], "paused")
        self.assertEqual(updated["queued_actions"], [])
        self.assertIsNone(missions.begin_review(mission["id"]))

    def test_late_launch_result_cannot_undo_operator_pause(self):
        mission = missions.create({"title": "Paused fixture"})
        missions.control(mission["id"], "pause")
        updated = missions.record_launch_results(mission["id"], "plan",
            [{"id": "one", "kind": "harness", "max_turns": 1}], [{"id": "accepted-child"}])
        self.assertEqual(updated["status"], "paused")
        self.assertEqual(updated["children"][0]["id"], "accepted-child")

    def test_repeated_supervisor_ticks_and_restarts_do_not_repeat_completed_review(self):
        mission, fleet = self.terminal_mission()
        response = {"text": json.dumps({"verdict": "supported", "summary": "Returned BLUE.", "next_actions": []})}
        with patch.object(orchestrator, "_attempt_routes", return_value=(response, {"id": "fixture"}, False, "", [])) as call:
            for tick in range(40):
                if tick and tick % 10 == 0:
                    missions.reset_for_tests(self.root)
                orchestrator.supervisor_tick(fleet)
                self.assertEqual(missions.get(mission["id"])["status"], "complete")
        call.assert_called_once()

    @patch("notifications_settings.emit_notification")
    def test_supervisor_exception_releases_review_claim(self, _notify):
        mission, _ = self.terminal_mission()
        with patch.object(orchestrator, "_attempt_routes", side_effect=RuntimeError("Fixture transport failure")):
            result = orchestrator._review_mission(mission)
        self.assertFalse(result["ok"])
        self.assertNotEqual(missions.get(mission["id"])["supervisor"]["state"], "reviewing")

    @patch("notifications_settings.emit_notification")
    def test_malformed_supervisor_actions_do_not_leave_review_claimed(self, _notify):
        mission, _ = self.terminal_mission()
        response = {"text": json.dumps({"verdict": "supported", "summary": "Fixture", "next_actions": 7})}
        with patch.object(orchestrator, "_attempt_routes", return_value=(response, {"id": "fixture"}, False, "", [])):
            result = orchestrator._review_mission(mission)
        self.assertFalse(result["ok"])
        self.assertNotEqual(missions.get(mission["id"])["supervisor"]["state"], "reviewing")


if __name__ == "__main__":
    unittest.main()

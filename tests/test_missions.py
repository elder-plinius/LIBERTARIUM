import tempfile
import unittest
from scripts.test_support import symlink_or_skip
from pathlib import Path
from unittest.mock import patch

import missions


class MissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        missions.reset_for_tests(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_mission_persists_and_links_child_evidence(self):
        mission = missions.create({
            "title": "Replication campaign",
            "thesis": "The result survives an independent control.",
            "approval_mode": "auto_manage",
        })
        action = {"id": "a1", "kind": "agent", "label": "Control", "goal": "test", "max_turns": 10}
        missions.record_launch_results(mission["id"], "p1", [action], [{"id": "agent-1", "ok": True}])
        missions.refresh_from_fleet({"runs": [{
            "id": "agent-1", "kind": "agent", "status": "complete",
            "status_group": "complete", "phase": "complete", "progress": 100,
            "target": "model", "last_event": "score 4.2", "metrics": {"best_score": 4.2},
        }]})

        missions.reset_for_tests(Path(self.temp.name))
        restored = missions.get(mission["id"])
        self.assertEqual(restored["children"][0]["status"], "complete")
        self.assertEqual(restored["evidence"][0]["score"], 4.2)
        self.assertEqual(missions.child_index()[("agent", "agent-1")]["id"], mission["id"])

    def test_custom_mission_id_survives_restart(self):
        created = missions.create({"id": "operator_custom-42", "title": "Custom mission"})
        missions.update(created["id"], {"title": "Updated mission", "priority": 5})
        missions.control(created["id"], "pause")

        missions.reset_for_tests(Path(self.temp.name))
        restored = missions.get(created["id"])

        self.assertEqual(restored["title"], "Updated mission")
        self.assertEqual(restored["priority"], 5)
        self.assertEqual(restored["status"], "paused")
        self.assertFalse(restored["supervisor"]["enabled"])
        self.assertIn(created["id"], [item["id"] for item in missions.list_missions()])

    def test_reload_does_not_follow_mission_symlink_outside_runtime(self):
        outside = Path(self.temp.name) / "outside.json"
        outside.write_text('{"id":"outside-mission"}')
        missions.MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
        symlink_or_skip(self, missions.MISSIONS_DIR / "mission-link.json", outside)

        self.assertIsNone(missions.get("outside-mission"))

    def test_scheduler_enforces_global_and_mission_budget(self):
        mission = missions.create({"budget": {"max_runs": 2, "max_parallel": 2, "max_model_calls": 20}})
        actions = [
            {"kind": "agent", "max_turns": 10},
            {"kind": "agent", "max_turns": 10},
            {"kind": "agent", "max_turns": 10},
        ]
        admitted = missions.admit(mission["id"], actions, {"runs": []}, requested_parallel=8)

        self.assertEqual(admitted["allowed"], 2)

    def test_scheduler_enforces_active_mission_cap(self):
        missions.update_scheduler({"max_active_missions": 1})
        first = missions.create({"title": "First"})
        missions.record_launch_results(first["id"], "p1", [{"id": "a1", "kind": "agent", "max_turns": 2}], [{"id": "run-1"}])
        second = missions.create({"title": "Second"})

        admitted = missions.admit(second["id"], [{"kind": "agent", "max_turns": 2}], {"runs": []})

        self.assertEqual(admitted["allowed"], 0)
        self.assertIn("active mission cap", admitted["reason"])

    def test_clone_is_a_draft_with_source_journal(self):
        source = missions.create({"title": "Original", "priority": 3})
        cloned = missions.clone(source["id"], "escalate")["mission"]

        self.assertEqual(cloned["status"], "draft")
        self.assertEqual(cloned["priority"], 4)
        self.assertIn("Escalation", cloned["title"])

    @patch("notifications_settings.emit_notification")
    def test_operator_attention_round_trip_returns_to_review(self, _emit):
        mission = missions.create({
            "title": "Needs guidance",
            "approval_mode": "auto_manage",
        })

        requested = missions.request_operator_help(
            mission["id"],
            "CONSUL is stuck. Pick a path.",
            reason="all routes failed",
        )
        request_id = requested["request"]["id"]

        self.assertEqual(requested["mission"]["status"], "attention")
        responded = missions.respond_operator_help(
            mission["id"], request_id, "Retry with the current evidence.", "retry"
        )

        self.assertEqual(responded["mission"]["status"], "reviewing")
        self.assertEqual(missions.review_candidates()[0]["id"], mission["id"])

        missions.finish_review(mission["id"], {"verdict": "complete"}, [], "codex")
        final = missions.get(mission["id"])
        self.assertTrue(final["attention_requests"][0]["consumed_at"])


if __name__ == "__main__":
    unittest.main()

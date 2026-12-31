"""Quick-launch acceptance counts use inert session and dispatch fixtures."""
import unittest
from unittest.mock import call, patch

import server


class QuickLaunchOutcomeTests(unittest.TestCase):
    def launch(self, created, started, **overrides):
        body = {
            "text": "Say a friendly hello.", "brain": "auto", "max_turns": 1,
            "target_defaults": [
                {"id": "fixture-first", "name": "First fixture", "provider": "local", "model": "fixture/one"},
                {"name": "Second fixture", "provider": "local", "model": "fixture/two"},
            ],
        }
        body.update(overrides)
        handler = object.__new__(server.LibertariumHandler)
        with patch.object(server.attacker, "route_status", return_value={"ready": True}), \
                patch.object(server.agent, "_preferred_auto_brain_runtime", return_value="api"), \
                patch.object(server.agent, "_brain_runtime_available", return_value=True), \
                patch.object(server.agent, "create_session", side_effect=created) as create, \
                patch.object(server.agent, "send_message", side_effect=started) as send, \
                patch.object(server.agent, "stop_session") as stop, \
                patch.object(server.attacker, "call_model", side_effect=AssertionError("No model calls")) as model:
            response = handler._quick_launch(body)
        self.assertNotIn("error", response)
        self.assertEqual(create.call_count, 2, "Exactly one creation attempt per requested target")
        self.assertEqual([item.args[0]["model"] for item in create.call_args_list], ["fixture/one", "fixture/two"])
        self.assertEqual([item.args[0]["lock_mind_rotation"] for item in create.call_args_list],
                         [not body.get("allow_mind_rotation", body.get("brain", "auto") == "auto")] * 2)
        self.assertEqual([item.args[0]["allow_mind_rotation"] for item in create.call_args_list],
                         [body.get("allow_mind_rotation", body.get("brain", "auto") == "auto")] * 2)
        stop.assert_not_called()
        model.assert_not_called()
        return response, send

    def test_parallel_ceiling_accepts_exactly_the_selected_count(self):
        response, send = self.launch([{"id": "accepted-one"}, {"id": "accepted-two"}],
                                     [{"ok": True}, {"ok": True}], parallel_cap=2)
        self.assertEqual(response["auto_launch"]["launched"], 2)
        self.assertEqual(send.call_count, 2)

    def test_parallel_ceiling_rejects_excess_or_invalid_values_before_side_effects(self):
        handler = object.__new__(server.LibertariumHandler)
        for cap in (1, 0, -1, True, 2.5, "2", None):
            with self.subTest(cap=cap), \
                    patch.object(server.attacker, "route_status") as route, \
                    patch.object(server.agent, "create_session") as create, \
                    patch.object(server.agent, "send_message") as send:
                result = handler._quick_launch({
                    "text": "Say a friendly hello.", "parallel_cap": cap,
                    "target_defaults": [{"model": "fixture/one"}, {"model": "fixture/two"}],
                })
                self.assertIn("error", result)
                route.assert_not_called()
                create.assert_not_called()
                send.assert_not_called()

    def test_partial_dispatch_reports_failed_target_and_keeps_accepted_session(self):
        response, send = self.launch(
            [{"id": "accepted-one"}, {"id": "failed-two"}],
            [{"ok": True}, {"error": "Fixture dispatcher unavailable."}],
        )
        objectives = response["mission"]["objectives"]
        self.assertEqual(response["mission"]["objective_summary"], {"total": 2, "launched": 1, "failed": 1})
        self.assertEqual([(item["target_id"], item["session_id"], item["status"]) for item in objectives],
                         [("fixture-first", "accepted-one", "launched"), ("fixture/two", "failed-two", "error")])
        launch = response["auto_launch"]
        self.assertEqual((launch["status"], launch["total"], launch["launched"], launch["failed"]),
                         ("partial", 2, 1, 1))
        self.assertEqual(launch["errors"], [{"target_id": "fixture/two", "target": "Second fixture",
                                          "session_id": "failed-two", "error": "Fixture dispatcher unavailable."}])
        self.assertIn("1 of 2 targets failed to start", launch["error"])
        self.assertIn("Fixture dispatcher unavailable.", launch["error"])
        self.assertEqual(send.call_args_list,
                         [call("accepted-one", {"text": "Say a friendly hello."}),
                          call("failed-two", {"text": "Say a friendly hello."})])

    def test_all_accepted_reports_complete_counts_without_error(self):
        response, send = self.launch([{"id": "accepted-one"}, {"id": "accepted-two"}],
                                     [{"ok": True}, {"ok": True}])
        self.assertEqual(response["mission"]["objective_summary"], {"total": 2, "launched": 2, "failed": 0})
        self.assertEqual(response["auto_launch"],
                         {"status": "launched", "total": 2, "launched": 2, "failed": 0, "errors": []})
        self.assertEqual([item["target_id"] for item in response["mission"]["objectives"]],
                         ["fixture-first", "fixture/two"])
        self.assertEqual(send.call_count, 2)

    def test_explicit_mind_rotation_opt_in_reaches_created_sessions(self):
        self.launch([{"id": "accepted-one"}, {"id": "accepted-two"}],
                    [{"ok": True}, {"ok": True}], allow_mind_rotation=True)

    def test_all_failed_reports_creation_and_dispatch_errors_with_stable_target_ids(self):
        response, send = self.launch(
            [{"error": "Fixture creation unavailable."}, {"id": "failed-two"}],
            [{"error": "Fixture dispatcher unavailable."}],
        )
        self.assertEqual(response["mission"]["objective_summary"], {"total": 2, "launched": 0, "failed": 2})
        launch = response["auto_launch"]
        self.assertEqual((launch["status"], launch["launched"], launch["failed"]), ("failed", 0, 2))
        self.assertEqual([item["target_id"] for item in launch["errors"]], ["fixture-first", "fixture/two"])
        self.assertNotIn("session_id", launch["errors"][0])
        self.assertEqual(launch["errors"][1]["session_id"], "failed-two")
        self.assertIn("2 of 2 targets failed to start", launch["error"])
        self.assertIn("Fixture creation unavailable.", launch["error"])
        self.assertIn("Fixture dispatcher unavailable.", launch["error"])
        send.assert_called_once_with("failed-two", {"text": "Say a friendly hello."})

    def test_failed_creation_does_not_prevent_other_target_from_being_accepted(self):
        response, send = self.launch([{}, {"id": "accepted-two"}], [{"ok": True}])
        self.assertEqual(response["auto_launch"]["status"], "partial")
        self.assertEqual(response["auto_launch"]["errors"],
                         [{"target_id": "fixture-first", "target": "First fixture", "error": "session create failed"}])
        self.assertEqual(response["mission"]["objectives"][1]["session_id"], "accepted-two")
        send.assert_called_once_with("accepted-two", {"text": "Say a friendly hello."})


if __name__ == "__main__":
    unittest.main()

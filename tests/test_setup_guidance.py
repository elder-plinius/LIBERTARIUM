import copy
import json
import unittest
from unittest.mock import Mock, patch

from libertarium import consul_help, help_documents, setup_guidance
from libertarium.session_activity import QueryError


class SetupGuidanceTests(unittest.TestCase):
    def setUp(self):
        self.scope = patch.object(setup_guidance, "_checks", {})
        self.scope.start(); self.addCleanup(self.scope.stop)
        self.settings = {"runtime": {"platform": "linux", "is_wsl": True, "private_path": "PRIVATE"},
                         "connections": {"codex": {"installed": True, "path": "PRIVATE"}},
                         "computer_use": {"required": {"anthropic_package": True,
                                          "anthropic_api_key": False, "screen_capture": True},
                                          "screenshot": "PRIVATE"},
                         "providers": [{"api_key": "PRIVATE"}], "settings": {"secret": "PRIVATE"}}
        self.read = Mock(return_value=self.settings)

    def test_detection_is_sanitized_read_only_and_not_authentication(self):
        import harnesses
        before = copy.deepcopy(self.settings)
        with patch.object(harnesses, "check_auth") as auth:
            result = setup_guidance.guide("codex", self.read)
        auth.assert_not_called()
        self.assertEqual(result["observations"]["environment"], "Linux in WSL")
        self.assertTrue(result["observations"]["installed"])
        self.assertNotIn("last_credential_check", result["observations"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual(self.settings, before)

    def test_last_explicit_check_is_bounded_historical_evidence(self):
        with patch.object(setup_guidance.time, "time", return_value=1000):
            setup_guidance.remember_check({"adapter": "codex", "status": "credentials_present",
                                           "email": "PRIVATE", "stdout": "PRIVATE"})
        with patch.object(setup_guidance.time, "time", return_value=1100):
            result = setup_guidance.guide("codex", self.read)
            checked = result["observations"]["last_credential_check"]
            self.assertFalse(checked["stale"])
            self.assertFalse(checked["model_access_verified"])
            self.assertNotIn("PRIVATE", json.dumps(result))
        with patch.object(setup_guidance.time, "time", return_value=1301):
            self.assertTrue(setup_guidance.guide("codex", self.read)["observations"]["last_credential_check"]["stale"])
        self.settings["connections"]["codex"]["installed"] = False
        with patch.object(setup_guidance.time, "time", return_value=1100):
            self.assertTrue(setup_guidance.guide("codex", self.read)["observations"]["last_credential_check"]["stale"])

    def test_busy_check_does_not_overwrite_a_completed_check(self):
        setup_guidance.remember_check({"adapter": "codex", "status": "timeout"})
        setup_guidance.remember_check({"adapter": "codex", "status": "busy"})
        self.assertEqual(setup_guidance.guide("codex", self.read)["observations"]["last_credential_check"]["status"], "timeout")

    def test_computer_setup_uses_server_platform_and_separates_key_from_capture(self):
        for platform, marker in (("linux", ".venv/bin/python"), ("win32", ".venv\\Scripts\\python.exe")):
            self.settings["runtime"].update(platform=platform, is_wsl=False)
            result = setup_guidance.guide("computer", self.read)
            self.assertIn(marker, result["steps"][1]["command"])
            self.assertFalse(result["observations"]["requirements"]["anthropic_api_key"])
            self.assertTrue(result["observations"]["requirements"]["screen_capture"])
            self.assertFalse(result["observations"]["requirements"]["local_input"])
            self.assertNotIn("PRIVATE", json.dumps(result))
            if platform == "linux":
                self.assertIn("python3-tk", result["steps"][1]["text"])
        self.settings["computer_use"]["required"]["local_input"] = True
        self.assertTrue(setup_guidance.guide("computer", self.read)["observations"]["requirements"]["local_input"])

    def test_unknown_target_rejected_before_settings_read(self):
        for value in (None, {}, "../../settings", "CODEX", "codex?command=anything"):
            with self.subTest(value=value), self.assertRaises(QueryError):
                setup_guidance.guide(value, self.read)
        self.read.assert_not_called()

    def test_setup_help_uses_the_same_server_observations(self):
        import notifications_settings
        with patch.object(notifications_settings, "get_settings", self.read):
            resolved = consul_help.resolve({"component": "setup-codex", "setup_step": 2}, Mock())
        context = resolved["context"]
        self.assertTrue(context["setup"]["observations"]["installed"])
        self.assertTrue(context["documentation"])
        self.assertEqual(context["setup"]["selected_step"], 2)
        self.assertEqual(resolved["selection"]["setup_step"], 2)
        message = consul_help.message_context(context, "Which terminal?")
        self.assertIn("Linux in WSL", message)
        self.assertNotIn("PRIVATE", message)

    def test_setup_step_is_not_arbitrary_context(self):
        for component, step in (("results-runs", 2), ("setup-codex", True), ("setup-codex", 0),
                                ("setup-codex", "text"), ("setup-codex", 5), ("setup-codex", None)):
            with self.subTest(component=component, step=step), self.assertRaises(QueryError):
                consul_help.resolve({"component": component, "setup_step": step}, Mock())

    def test_every_help_component_has_bounded_shipped_documentation(self):
        for component in consul_help.components():
            with self.subTest(component=component):
                documents = help_documents.excerpts(component)
                self.assertTrue(documents)
                self.assertLessEqual(len(documents), 2)
                for row in documents:
                    self.assertLessEqual(len(row["text"]), 3000)
                    self.assertTrue(row["text"])


if __name__ == "__main__":
    unittest.main()

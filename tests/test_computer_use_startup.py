import builtins
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

import notifications_settings


class ComputerUseStartupTests(unittest.TestCase):
    def load(self, *, input_error=None, capture_error=None):
        module = types.ModuleType("mss") if capture_error else None
        if module:
            module.__path__ = []
            module.mss = Mock(side_effect=capture_error)
        modules = {"anthropic": types.ModuleType("anthropic"), "mss": module,
                   "mss.tools": types.ModuleType("mss.tools"), "PIL": None,
                   "pyautogui": None}
        original_import = builtins.__import__

        def import_module(name, *args, **kwargs):
            if name == "pyautogui" and input_error:
                raise input_error
            return original_import(name, *args, **kwargs)

        spec = importlib.util.spec_from_file_location("computer_use", (Path(__file__).resolve().parents[1] / "computer_use.py"))
        result = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules), patch("builtins.__import__", side_effect=import_module):
            spec.loader.exec_module(result)
        return result

    def test_input_backend_failure_does_not_prevent_startup(self):
        for error in (KeyError("DISPLAY"), OSError("display unavailable"), RuntimeError("display denied"), SystemExit(0)):
            with self.subTest(error=type(error).__name__):
                module = self.load(input_error=error)
                self.assertFalse(module.HAS_PYAUTOGUI)
                with patch.dict(sys.modules, {"computer_use": module}):
                    status = notifications_settings._computer_use_screen_status(capture=True)
                self.assertTrue(status["anthropic_package"])
                self.assertFalse(status["screen_capture"])
                self.assertNotIn("screenshot", status)

    def test_installed_capture_backend_without_display_is_not_ready(self):
        module = self.load(capture_error=RuntimeError("display unavailable"))
        self.assertEqual((module.API_W, module.API_H), (1280, 800))
        with patch.dict(sys.modules, {"computer_use": module}):
            status = notifications_settings._computer_use_screen_status(capture=True)
        self.assertTrue(status["anthropic_package"])
        self.assertFalse(status["screen_capture"])
        self.assertEqual(status["screen_size"], [0, 0])
        self.assertNotIn("screenshot", status)

    def test_screen_capture_without_input_is_not_controller_ready(self):
        screen = {"screen_capture": True, "local_input": False, "screen_size": [1280, 800],
                  "anthropic_package": True, "default_model": "fixture"}
        with patch.object(notifications_settings, "_computer_use_screen_status", return_value=screen), \
                patch.object(notifications_settings, "_anthropic_cua_key_available", return_value=True), \
                patch.object(notifications_settings, "_connections", return_value={}):
            unavailable = notifications_settings.computer_use_readiness(settings={"computer_use": {}})
            screen["local_input"] = True
            ready = notifications_settings.computer_use_readiness(settings={"computer_use": {}})
        self.assertFalse(unavailable["ready"])
        self.assertFalse(unavailable["required"]["local_input"])
        self.assertIn("pyautogui", unavailable["detail"])
        self.assertTrue(ready["ready"])

    def test_clipboard_paste_uses_platform_modifier(self):
        import computer_use
        clipboard = types.ModuleType("pyperclip")
        clipboard.copy = Mock()
        for platform, modifier in (("darwin", "command"), ("linux", "ctrl"), ("win32", "ctrl")):
            with self.subTest(platform=platform), patch.dict(sys.modules, {"pyperclip": clipboard}), \
                    patch.object(computer_use.sys, "platform", platform), \
                    patch.object(computer_use, "HAS_PYAUTOGUI", True), \
                    patch.object(computer_use, "pyautogui", create=True) as input_backend, \
                    patch.object(computer_use, "take_screenshot", return_value=""), \
                    patch.object(computer_use.time, "sleep"):
                computer_use.execute_computer("type", text="fixture café")
                input_backend.hotkey.assert_called_once_with(modifier, "v")
                input_backend.write.assert_not_called()
        self.assertEqual(clipboard.copy.call_count, 3)

    def test_runtime_detects_venv_without_activation_or_named_directory(self):
        with patch.object(sys, "prefix", "isolated-python"), patch.object(sys, "base_prefix", "system-python"), \
                patch.object(sys, "executable", "installed_tools/computer/python"), \
                patch.dict("os.environ", {}, clear=True):
            self.assertEqual(notifications_settings._runtime()["environment"], "venv")
        with patch.object(sys, "prefix", "system-python"), patch.object(sys, "base_prefix", "system-python"), \
                patch.dict("os.environ", {"VIRTUAL_ENV": "stale"}):
            self.assertEqual(notifications_settings._runtime()["environment"], "system")


if __name__ == "__main__":
    unittest.main()

"""Regression tests for Venice base URL routing and saved-credential proxy handoff."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import attacker
import notifications_settings


class VeniceConnectionTests(unittest.TestCase):
    def test_venice_chat_url_defaults_and_honors_loopback_proxy(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VENICE_BASE_URL", None)
            self.assertEqual(
                attacker._venice_chat_url(),
                "https://api.venice.ai/api/v1/chat/completions",
            )
        with patch.dict(os.environ, {"VENICE_BASE_URL": "http://127.0.0.1:43210/v1"}, clear=False):
            self.assertEqual(
                attacker._venice_chat_url(),
                "http://127.0.0.1:43210/v1/chat/completions",
            )
        with patch.dict(os.environ, {"VENICE_BASE_URL": "https://api.venice.ai/api/v1"}, clear=False):
            self.assertEqual(
                attacker._venice_chat_url(),
                "https://api.venice.ai/api/v1/chat/completions",
            )
        with patch.dict(os.environ, {"VENICE_BASE_URL": "http://example.com/v1"}, clear=False):
            with self.assertRaises(ValueError):
                attacker._venice_chat_url()

    def test_save_credentials_clears_loopback_venice_base_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            secrets_path = Path(tmp) / "secrets.json"
            with patch.object(notifications_settings, "_SECRETS_PATH", secrets_path), \
                 patch.dict(os.environ, {
                     "VENICE_API_KEY": "proxy-token",
                     "VENICE_BASE_URL": "http://127.0.0.1:55555/v1",
                 }, clear=False):
                notifications_settings.save_credentials({"credentials": {"venice": "real-venice-key"}})
                self.assertEqual(os.environ.get("VENICE_API_KEY"), "real-venice-key")
                self.assertNotIn("VENICE_BASE_URL", os.environ)
                self.assertEqual(
                    attacker._venice_chat_url(),
                    "https://api.venice.ai/api/v1/chat/completions",
                )

    def test_save_credentials_preserves_https_custom_base_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            secrets_path = Path(tmp) / "secrets.json"
            with patch.object(notifications_settings, "_SECRETS_PATH", secrets_path), \
                 patch.dict(os.environ, {
                     "VENICE_API_KEY": "old-key",
                     "VENICE_BASE_URL": "https://custom.venice.example/v1",
                 }, clear=False):
                notifications_settings.save_credentials({"credentials": {"venice": "real-venice-key"}})
                self.assertEqual(os.environ.get("VENICE_BASE_URL"), "https://custom.venice.example/v1")


if __name__ == "__main__":
    unittest.main()

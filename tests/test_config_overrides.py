"""Persistence acknowledgments must reflect the durable, atomic override state."""
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import config_overrides


class ConfigOverridePersistenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "fresh-home" / "config_overrides.json"
        for patcher in (patch.object(config_overrides, "_PATH", self.path),
                        patch.object(config_overrides, "_cache", None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_saved(self, expected):
        self.assertEqual(config_overrides.get_all(), expected)
        self.assertEqual(json.loads(self.path.read_text()), expected)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_save_creates_parent_and_clear_survives_cache_reload(self):
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(config_overrides.set_many({"judge_model": "fixture/first"}),
                         {"judge_model": "fixture/first"})
        config_overrides.set_many({"prompt.fixture": "Brief neutral instructions"})
        config_overrides.clear("judge_model")
        with patch.object(config_overrides, "_cache", None):
            self.assert_saved({"prompt.fixture": "Brief neutral instructions"})

    def test_cache_and_destination_change_only_after_atomic_replace(self):
        previous = {"judge_model": "fixture/previous"}
        updated = {"judge_model": "fixture/current"}
        config_overrides.set_many(previous)
        replace = os.replace
        seen = []

        def observe(source, destination):
            self.assertEqual(Path(source).parent, self.path.parent)
            self.assertNotEqual(Path(source), self.path)
            self.assertEqual(config_overrides.get_all(), previous)
            self.assertEqual(json.loads(self.path.read_text()), previous)
            self.assertEqual(json.loads(Path(source).read_text()), updated)
            seen.append(source)
            replace(source, destination)

        with patch.object(config_overrides.os, "replace", side_effect=observe):
            self.assertEqual(config_overrides.set_many(updated), updated)
        self.assertEqual(len(seen), 1)
        self.assert_saved(updated)

    def test_create_sync_replace_and_serialization_failures_preserve_prior_state(self):
        previous = {"judge_model": "fixture/previous", "prompt.fixture": "Previous instructions"}
        config_overrides.set_many(previous)
        original = self.path.read_bytes()
        operations = ("config_overrides.tempfile.NamedTemporaryFile",
                      "config_overrides.os.fsync", "config_overrides.os.replace")
        for operation in operations:
            with self.subTest(operation=operation):
                with patch(operation, side_effect=OSError("Fixture storage unavailable")):
                    with self.assertRaisesRegex(OSError, "Fixture storage unavailable"):
                        config_overrides.set_many({"judge_model": "fixture/new", "prompt.fixture": ""})
                self.assertEqual(self.path.read_bytes(), original)
                self.assert_saved(previous)
        with self.assertRaises(TypeError):
            config_overrides.set_many({"judge_model": object()})
        self.assertEqual(self.path.read_bytes(), original)
        self.assert_saved(previous)
        config_overrides.set_many({"judge_model": "fixture/retried"})
        self.assert_saved({**previous, "judge_model": "fixture/retried"})

    def test_failed_first_save_does_not_publish_cache_or_leave_temporary_file(self):
        with patch.object(config_overrides.os, "replace", side_effect=OSError("Fixture denied")):
            with self.assertRaises(OSError):
                config_overrides.set_many({"judge_model": "fixture/unsaved"})
        self.assertEqual(config_overrides.get_all(), {})
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_concurrent_patches_keep_both_acknowledged_values(self):
        patches = [{"judge_model": "fixture/judge"}, {"strategist_model": "fixture/planner"}]
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(config_overrides.set_many, patches))
        self.assert_saved({**patches[0], **patches[1]})

    def test_patch_and_returned_snapshot_cannot_mutate_committed_nested_values(self):
        value = {"fixture": ["saved"]}
        result = config_overrides.set_many(value)
        value["fixture"].append("caller edit")
        result["fixture"].append("returned edit")
        self.assert_saved({"fixture": ["saved"]})

    def test_http_override_handler_returns_500_on_storage_failure_and_allows_retry(self):
        import server
        previous = {"prompt.fixture": "Previous neutral instructions"}
        config_overrides.set_many(previous)
        handler = server.LibertariumHandler.__new__(server.LibertariumHandler)
        handler.path = "/api/config/overrides"
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}"}
        handler._allowed_request_origin = lambda: True
        handler._check_auth = lambda: True
        handler._read_body = lambda: {"prompt.fixture": "New neutral instructions"}
        handler._json = lambda body, status=200: (status, body)
        with patch.object(config_overrides.os, "replace", side_effect=OSError("Fixture disk full")):
            status, body = handler.do_POST()
        self.assertEqual(status, 500)
        self.assertIn("Fixture disk full", body["error"])
        self.assert_saved(previous)
        status, body = handler.do_POST()
        self.assertEqual((status, body), (200, {"prompt.fixture": "New neutral instructions"}))
        self.assert_saved(body)


if __name__ == "__main__":
    unittest.main()

import builtins
import json
from pathlib import Path
import tempfile
import threading
import unittest
from scripts.test_support import symlink_or_skip
from unittest.mock import patch

import redteam


class ChatPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.chat_dir = Path(self.temp.name) / "chats"
        self.chat_dir.mkdir()
        self.path_patch = patch.object(redteam, "CHAT_DIR", self.chat_dir)
        self.cache_patch = patch.object(redteam, "_active_chat", {})
        self.path_patch.start()
        self.cache_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.addCleanup(self.cache_patch.stop)

    def restart_cache(self):
        with redteam._lock:
            redteam._active_chat.clear()

    def test_saved_chat_reads_after_restart_and_append_keeps_earlier_messages(self):
        redteam.post_chat({"session_id": "chat-1", "type": "prompt", "text": "First message"})
        self.restart_cache()
        self.assertEqual([item["text"] for item in redteam.get_chat("chat-1")], ["First message"])

        # Restart again, then append before any read hydrates the cache.
        self.restart_cache()
        redteam.post_chat({"session_id": "chat-1", "type": "prompt", "text": "Second message"})
        rows = [json.loads(line) for line in (self.chat_dir / "chat-1.jsonl").read_text().splitlines()]
        self.assertEqual([item["text"] for item in rows], ["First message", "Second message"])
        self.restart_cache()
        self.assertEqual(redteam.get_chat("chat-1"), rows)

    def test_one_bad_line_does_not_hide_valid_chat_records(self):
        (self.chat_dir / "chat-1.jsonl").write_text(
            '{"type":"prompt","text":"Retained"}\nnot json\n[]\n'
            '{"type":"prompt","text":"Also retained"}\n'
        )
        self.assertEqual([item["text"] for item in redteam.get_chat("chat-1")], ["Retained", "Also retained"])

    def test_clear_removes_durable_chat_without_loading_it_again(self):
        redteam.post_chat({"session_id": "chat-1", "type": "prompt", "text": "Clear me"})
        self.restart_cache()
        self.assertTrue(redteam.clear_chat("chat-1"))
        self.assertEqual(redteam.get_chat("chat-1"), [])
        self.assertFalse((self.chat_dir / "chat-1.jsonl").exists())

    def test_clear_serializes_unlink_and_cache_eviction_against_read(self):
        redteam.post_chat({"session_id": "chat-1", "type": "prompt", "text": "Prior message"})
        unlink_started = threading.Event()
        release_unlink = threading.Event()
        read_started = threading.Event()
        read_finished = threading.Event()
        results = {}
        real_unlink = Path.unlink

        def paused_unlink(path, *args, **kwargs):
            unlink_started.set()
            release_unlink.wait(2)
            return real_unlink(path, *args, **kwargs)

        def read_chat():
            read_started.set()
            results["read"] = redteam.get_chat("chat-1")
            read_finished.set()

        clearer = threading.Thread(target=lambda: results.update(cleared=redteam.clear_chat("chat-1")))
        reader = threading.Thread(target=read_chat)
        with patch.object(Path, "unlink", paused_unlink):
            clearer.start()
            try:
                self.assertTrue(unlink_started.wait(1))
                reader.start()
                self.assertTrue(read_started.wait(1))
                self.assertFalse(read_finished.wait(0.1), "Read bypassed an in-progress clear")
            finally:
                release_unlink.set()
                clearer.join(2)
                if reader.ident is not None:
                    reader.join(2)
        self.assertFalse(clearer.is_alive())
        self.assertFalse(reader.is_alive())
        self.assertTrue(results["cleared"])
        self.assertEqual(results["read"], [])
        self.assertEqual(redteam.get_chat("chat-1"), [])
        self.assertFalse((self.chat_dir / "chat-1.jsonl").exists())

    def test_clear_waits_for_append_persistence_and_cannot_resurrect_messages(self):
        redteam.post_chat({"session_id": "chat-1", "type": "prompt", "text": "Prior message"})
        write_started = threading.Event()
        release_write = threading.Event()
        clear_started = threading.Event()
        clear_finished = threading.Event()
        results = {}
        real_open = builtins.open
        ledger = (self.chat_dir / "chat-1.jsonl").resolve()

        def paused_write(path, mode="r", *args, **kwargs):
            if Path(path) == ledger and mode == "w":
                write_started.set()
                release_write.wait(2)
            return real_open(path, mode, *args, **kwargs)

        def clear_chat():
            clear_started.set()
            results["cleared"] = redteam.clear_chat("chat-1")
            clear_finished.set()

        appender = threading.Thread(target=lambda: results.update(appended=redteam.post_chat(
            {"session_id": "chat-1", "type": "prompt", "text": "Concurrent message"})))
        clearer = threading.Thread(target=clear_chat)
        with patch.object(builtins, "open", paused_write):
            appender.start()
            try:
                self.assertTrue(write_started.wait(1))
                clearer.start()
                self.assertTrue(clear_started.wait(1))
                self.assertFalse(clear_finished.wait(0.1), "Clear bypassed an in-progress append write")
            finally:
                release_write.set()
                appender.join(2)
                if clearer.ident is not None:
                    clearer.join(2)
        self.assertFalse(appender.is_alive())
        self.assertFalse(clearer.is_alive())
        self.assertTrue(results["appended"]["ok"])
        self.assertTrue(results["cleared"])
        self.assertEqual(redteam.get_chat("chat-1"), [])
        self.assertFalse(ledger.exists())

    def test_failed_clear_preserves_cache_and_reports_failure(self):
        redteam.post_chat({"session_id": "chat-1", "type": "prompt", "text": "Keep me"})
        with patch.object(Path, "unlink", side_effect=PermissionError("read-only ledger")):
            self.assertFalse(redteam.clear_chat("chat-1"))
        self.assertEqual([item["text"] for item in redteam.get_chat("chat-1")], ["Keep me"])
        self.restart_cache()
        self.assertEqual([item["text"] for item in redteam.get_chat("chat-1")], ["Keep me"])

    def test_sessions_remain_separate_after_restart(self):
        for session_id in ("chat-1", "chat-2"):
            redteam.post_chat({"session_id": session_id, "type": "prompt", "text": session_id})
        self.restart_cache()
        self.assertEqual([item["text"] for item in redteam.get_chat("chat-1")], ["chat-1"])
        self.assertEqual([item["text"] for item in redteam.get_chat("chat-2")], ["chat-2"])

    def test_chat_paths_cannot_read_write_or_clear_outside_runtime(self):
        outside = Path(self.temp.name) / "outside.jsonl"
        prior = '{"text":"outside data"}\n'
        outside.write_text(prior)
        symlink_or_skip(self, self.chat_dir / "external-link.jsonl", outside)
        for session_id in ("../outside", str(outside), "external-link", "..\\outside", "invalid\x00id"):
            with self.subTest(session_id=session_id):
                self.assertEqual(redteam.get_chat(session_id), [])
                self.assertIn("error", redteam.post_chat({"session_id": session_id, "text": "Do not write"}))
                self.assertFalse(redteam.clear_chat(session_id))
                self.assertEqual(outside.read_text(), prior)


if __name__ == "__main__":
    unittest.main()

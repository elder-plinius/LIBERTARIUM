#!/usr/bin/env python3
"""SSE broker pump tests — delivery, keepalive, and prompt client-disconnect reaping.

A navigated-away SSE client used to linger for a full keepalive interval before
the server noticed, holding one of the browser's scarce per-host connection
slots and freezing the next page the operator opened. pump() now accepts a
``check_alive`` probe and reaps the connection within a poll tick.
"""
import threading
import time
import unittest

import broker


class PumpDisconnectTests(unittest.TestCase):
    def setUp(self):
        self.hub = broker.SSEBroker()

    def _run_pump(self, sub, write, **kwargs):
        done = {}
        start = time.time()

        def runner():
            broker.pump(sub, write, **kwargs)
            done["elapsed"] = time.time() - start

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        return thread, done

    def test_disconnected_client_is_reaped_within_a_poll_tick(self):
        sub = self.hub.subscribe()
        gone = threading.Event()
        thread, done = self._run_pump(
            sub, lambda _b: None,
            keepalive_interval=15.0, poll_interval=0.2,
            check_alive=lambda: not gone.is_set(),
        )
        # No events flow; the client "navigates away".
        time.sleep(0.1)
        gone.set()
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive(), "pump did not reap a gone client")
        # Reaped on a poll tick, nowhere near the 15s keepalive interval.
        self.assertLess(done["elapsed"], 1.0)

    def test_events_still_deliver_promptly_while_connected(self):
        sub = self.hub.subscribe()
        frames = []
        lock = threading.Lock()

        def write(chunk):
            with lock:
                frames.append(chunk)

        thread, _ = self._run_pump(
            sub, write,
            keepalive_interval=15.0, poll_interval=0.2,
            check_alive=lambda: True,
        )
        time.sleep(0.1)
        self.hub.broadcast("notification", {"id": "x"})
        deadline = time.time() + 2
        while time.time() < deadline:
            with lock:
                if any(b"event: notification" in f for f in frames):
                    break
            time.sleep(0.02)
        self.hub.unsubscribe(sub)
        thread.join(timeout=2)
        self.assertTrue(any(b"event: notification" in f for f in frames),
                        "event was not delivered to a live subscriber")

    def test_keepalive_still_emitted_on_idle_connection(self):
        sub = self.hub.subscribe()
        frames = []
        lock = threading.Lock()

        def write(chunk):
            with lock:
                frames.append(chunk)

        thread, _ = self._run_pump(
            sub, write,
            keepalive_interval=0.3, poll_interval=0.1,
            check_alive=lambda: True,
        )
        time.sleep(0.8)
        self.hub.unsubscribe(sub)
        thread.join(timeout=2)
        with lock:
            self.assertTrue(any(b"keepalive" in f for f in frames),
                            "idle connection never received a keepalive frame")

    def test_close_sentinel_returns_immediately(self):
        sub = self.hub.subscribe()
        thread, done = self._run_pump(
            sub, lambda _b: None,
            keepalive_interval=15.0, poll_interval=0.2,
            check_alive=lambda: True,
        )
        time.sleep(0.1)
        self.hub.unsubscribe(sub)  # enqueues the _CLOSE sentinel
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertLess(done["elapsed"], 1.0)


if __name__ == "__main__":
    unittest.main()

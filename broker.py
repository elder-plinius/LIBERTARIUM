#!/usr/bin/env python3
"""SSE broker — thread-safe pub/sub for server-sent events. Pure stdlib."""
from __future__ import annotations

import json
import math
import queue
import threading
import time
from typing import List

MAX_QUEUE = 500
_CLOSE = object()


def _sanitize_json_value(value):
    """Replace non-finite floats with None so SSE frames are strict JSON."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_value(v) for v in value]
    return value


class Subscriber:
    __slots__ = ("queue", "closed", "dropped", "_drop_lock")

    def __init__(self) -> None:
        self.queue: "queue.Queue" = queue.Queue(maxsize=MAX_QUEUE)
        self.closed = False
        self.dropped: int = 0
        self._drop_lock = threading.Lock()

    def record_drop(self) -> None:
        with self._drop_lock:
            self.dropped += 1

    def take_dropped(self) -> int:
        with self._drop_lock:
            count = self.dropped
            self.dropped = 0
            return count


class SSEBroker:
    def __init__(self) -> None:
        self._subs: List[Subscriber] = []
        self._lock = threading.Lock()

    def subscribe(self) -> Subscriber:
        sub = Subscriber()
        with self._lock:
            self._subs.append(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        sub.closed = True
        with self._lock:
            try:
                self._subs.remove(sub)
            except ValueError:
                pass
        try:
            sub.queue.put_nowait(_CLOSE)
        except queue.Full:
            pass

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)

    def publish(self, event_type: str, data) -> None:
        return self.broadcast(event_type, data)

    def broadcast(self, event_type: str, data) -> None:
        payload = (event_type, data)
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            if sub.closed:
                continue
            try:
                sub.queue.put_nowait(payload)
            except queue.Full:
                try:
                    sub.queue.get_nowait()
                except queue.Empty:
                    pass
                else:
                    sub.record_drop()
                    try:
                        sub.queue.put_nowait(payload)
                    except queue.Full:
                        pass

    @staticmethod
    def format_event(event_type: str, data) -> bytes:
        # R11a: strip CR/LF/NUL from the event type so a hostile event name
        # cannot inject extra SSE frames; strict JSON for the payload.
        safe_event = str(event_type or "message").replace("\r", "").replace("\n", "").replace("\x00", "")
        if not safe_event:
            safe_event = "message"
        try:
            data_json = json.dumps(data, allow_nan=False)
        except (TypeError, ValueError):
            try:
                data_json = json.dumps(_sanitize_json_value(data), allow_nan=False, default=str)
            except (TypeError, ValueError):
                data_json = json.dumps({"_repr": repr(data)[:200]})
        return f"event: {safe_event}\ndata: {data_json}\n\n".encode("utf-8", errors="replace")

    @staticmethod
    def keepalive_frame() -> bytes:
        return f": keepalive {int(time.time())}\n\n".encode()


HUB = SSEBroker()


def pump(sub: Subscriber, write_callable, *, keepalive_interval: float = 15.0,
         poll_interval: float = 0.5, check_alive=None) -> None:
    """Drive an SSE stream until the subscriber closes or the client disconnects.

    poll_interval  — how often (seconds) to check check_alive and wake from queue.get.
    check_alive    — optional callable(); return False to stop pumping immediately.
    keepalive_interval — how often (seconds) to send a keepalive comment frame.

    Without check_alive a navigated-away SSE socket lingers until the next
    keepalive write fails (up to keepalive_interval), holding one of the browser's
    handful of per-host connection slots and stalling the next page the operator opens.
    """
    last_ka = time.monotonic()
    while not sub.closed:
        if check_alive is not None and not check_alive():
            return
        try:
            payload = sub.queue.get(timeout=poll_interval)
        except queue.Empty:
            now = time.monotonic()
            if now - last_ka >= keepalive_interval:
                try:
                    write_callable(SSEBroker.keepalive_frame())
                except Exception:
                    return
                last_ka = now
            continue
        if payload is _CLOSE:
            return
        event_type, data = payload
        try:
            write_callable(SSEBroker.format_event(event_type, data))
            dropped = sub.take_dropped()
            if dropped > 0:
                write_callable(SSEBroker.format_event("events_dropped", {"count": dropped}))
        except Exception:
            return

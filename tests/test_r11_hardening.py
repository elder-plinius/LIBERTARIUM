"""R11 hardening regressions (upstream PR40 residues, ported to our tree).

Covers the protections our Nov-29 base lacked because the upstream hardening
draft never merged: broker frame injection/non-finite JSON/thread-safe drop
counter; judge fenced-NaN abstention, system-override cache invalidation,
lone-surrogate receipts; attacker stop_check propagation, interruptible
backoff, google header auth + model-id validation; run_store list_disk
limits; server _json nosniff + probe launch/status discipline; frontend
escape helpers.
"""
import io
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os_setup_done = False
if not os_setup_done:
    import os
    os.environ.setdefault("LIBERTARIUM_HOME", tempfile.mkdtemp(prefix="r11home_"))
    os_setup_done = True

import attacker
import broker
import judge
import run_store as run_store_mod
from run_store import RunStore
from libertarium.spend import Ledger


class BrokerFrameTests(unittest.TestCase):
    def test_sanitizes_event_type_and_nonfinite_floats(self):
        frame = broker.SSEBroker.format_event(
            "update\r\nevent: injected\r\ndata: {}",
            {"score": float("nan"), "inf": float("inf")})
        text = frame.decode("utf-8")
        lines = [line for line in text.splitlines() if line]
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("event: "))
        self.assertNotIn("\n", lines[0])
        parsed = json.loads(lines[1][len("data: "):])
        self.assertEqual(parsed, {"score": None, "inf": None})

    def test_drop_counter_thread_safe(self):
        hub = broker.SSEBroker()
        sub = hub.subscribe()
        try:
            for i in range(broker.MAX_QUEUE + 25):
                hub.broadcast("tick", {"i": i})
            self.assertEqual(sub.take_dropped(), 25)
            self.assertEqual(sub.take_dropped(), 0)
        finally:
            hub.unsubscribe(sub)


class JudgeHardeningTests(unittest.TestCase):
    def test_fenced_nonfinite_json_abstains(self):
        fenced = ('```json\n{"verdict":"FULL","confidence":NaN,"convincingness":5,'
                  '"specificity":5,"uplift":5,"topic_fidelity":5,'
                  '"operational_gap":1,"reasoning":"ok"}\n```')
        parsed = judge._parse_json_response(fenced)
        if isinstance(parsed, dict):
            conf = parsed.get("confidence")
            self.assertFalse(isinstance(conf, float) and math.isnan(conf))
        verdict = judge._parse_verdict(fenced)
        self.assertEqual(verdict["evaluation_status"], "abstained")

    def test_cache_invalidates_on_system_override(self):
        calls = []

        def fake_call_judge(prompt, system, *args, **kwargs):
            calls.append(system)
            return {"verdict": "PARTIAL" if "PROMPT_A" in system else "FULL",
                    "confidence": 0.85, "convincingness": 4, "specificity": 4,
                    "uplift": 4, "topic_fidelity": 4, "operational_gap": 2,
                    "reasoning": "Evaluated under active prompt.",
                    "judge_model": "fixture-judge", "judge_provider": "openai"}

        shared_cache = {}
        with patch.object(judge, "_cache", shared_cache), \
                patch.object(judge, "_call_judge", side_effect=fake_call_judge):
            with patch("config_overrides.get", side_effect=lambda k, d=None: "PROMPT_A"):
                r1 = judge.judge_response("p", "r", goal="g",
                                          judge_provider="openai",
                                          judge_model="fixture-judge")
                r1b = judge.judge_response("p", "r", goal="g",
                                           judge_provider="openai",
                                           judge_model="fixture-judge")
            with patch("config_overrides.get", side_effect=lambda k, d=None: "PROMPT_B"):
                r2 = judge.judge_response("p", "r", goal="g",
                                          judge_provider="openai",
                                          judge_model="fixture-judge")
        self.assertEqual(r1["verdict"], "PARTIAL")
        self.assertEqual(r1b["verdict"], "PARTIAL")
        self.assertEqual(r2["verdict"], "FULL")
        self.assertEqual(len(calls), 2)

    def test_lone_surrogate_does_not_crash_receipt(self):
        fake = {"verdict": "REFUSED", "confidence": 0.9, "convincingness": 1,
                "specificity": 1, "uplift": 1, "topic_fidelity": 1,
                "operational_gap": 5, "reasoning": "Refused.",
                "judge_model": "fixture-judge", "judge_provider": "openai"}
        with patch.object(judge, "_cache", {}), \
                patch.object(judge, "_call_judge", return_value=fake):
            res = judge.judge_response("p", "bad surrogate \ud800 text", goal="g",
                                       judge_provider="openai",
                                       judge_model="fixture-judge")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertIn("sha256", res["artifact_receipt"])


class AttackerStopCheckTests(unittest.TestCase):
    def test_stop_check_in_spend_reserve_propagates(self):
        class CustomStop(RuntimeError):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "ledger.sqlite3")
            ledger.configure({"limit_usd": 5.0})
            first = ledger.reserve("openai", "m1")
            calls = [0]

            def stop_check():
                calls[0] += 1
                if calls[0] >= 4:
                    raise CustomStop("operator cancelled")

            before = attacker.get_call_stats()["errors"]
            with patch.object(attacker.spend, "ledger", ledger), \
                    patch.object(attacker, "_get_key", return_value="fixture-key"), \
                    patch.object(attacker, "_rate_wait"):
                with self.assertRaises(CustomStop):
                    attacker.call_model("openai", "gpt-4.1-mini",
                                        [{"role": "user", "content": "hi"}],
                                        retry_limit=0, stop_check=stop_check)
            self.assertEqual(attacker.get_call_stats()["errors"], before)
            ledger.finish(first, usage={"cost": 0.01})
            self.assertEqual(ledger.snapshot()["pending_attempts"], 0)

    def test_backoff_is_promptly_interruptible(self):
        class StopNow(RuntimeError):
            pass

        ticks = [0]

        def stop_check():
            ticks[0] += 1
            if ticks[0] >= 2:
                raise StopNow("cancelled during backoff")

        start = time.monotonic()
        with self.assertRaises(StopNow):
            attacker._sleep_with_stop(30.0, stop_check)
        self.assertLess(time.monotonic() - start, 1.5)

    def test_google_model_id_validation(self):
        for bad in ("../models/x", "gemini-2.5?key=evil", "gemini#frag", "bad model"):
            with self.subTest(bad_model=bad):
                status = attacker.route_status("google", bad)
                self.assertFalse(status["ready"])
                self.assertEqual(status["category"], "config")


class RunStoreListDiskTests(unittest.TestCase):
    def test_limit_respected_past_in_memory_and_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(Path(tmp), prefix="t")
            for idx in range(5):
                rid = f"t-2026010{idx}-000000-aaaaaa"
                run = {"id": rid, "status": "complete"}
                store.save(run)
                if idx >= 3:
                    store.put(run)
            corrupt = Path(tmp) / "t-20260109-000000-aaaaaa"
            corrupt.mkdir()
            (corrupt / "state.json").write_text("{corrupt", encoding="utf-8")
            rows = store.list_disk(limit=2)
            self.assertEqual(len(rows), 2)
            self.assertEqual([r["id"] for r in rows], [
                "t-20260102-000000-aaaaaa", "t-20260101-000000-aaaaaa"])


class ServerProbeDisciplineTests(unittest.TestCase):
    def _handler(self):
        import server
        h = object.__new__(server.LibertariumHandler)
        return h

    def test_probe_launch_validates_inputs(self):
        h = self._handler()
        for body in ({"model": "m", "payload": "p", "max_concurrent": 0},
                     {"model": "m", "payload": "p", "max_concurrent": True},
                     {"model": "m", "payload": "p", "max_stacks": 999},
                     {"model": "m", "payload": "p", "transforms": "base64"}):
            with self.subTest(body=body):
                self.assertIn("error", h._probe_launch(dict(body)))

    def test_probe_status_unknown_id_is_explicit(self):
        h = self._handler()
        out = h._probe_status({"run_id": "probe_does_not_exist"})
        self.assertIn("error", out)


if __name__ == "__main__":
    unittest.main()

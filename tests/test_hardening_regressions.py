"""Offline regression tests for operator security, transport, persistence, and UI hardening."""
from __future__ import annotations

import io
import json
import math
import re
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import attacker
import broker
import decompose
import gauntlet
import harnesses
import judge
import redteam
import server
from libertarium.spend import Ledger
from run_store import RunStore
from scripts.node_fixture import run_node
from scripts.test_support import symlink_or_skip


class PathContainmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.secret_file = self.root / "secrets.json"
        self.secret_payload = json.dumps({"anthropic": "sk-ant-fixture-secret"})
        self.secret_file.write_text(self.secret_payload, encoding="utf-8")

    def test_redteam_library_blocks_traversal_symlinks_and_nondict_json(self):
        lib_dir = self.root / "library"
        lib_dir.mkdir()
        symlink_or_skip(self, lib_dir / "linked-secret.json", self.secret_file)
        (lib_dir / "not-a-dict.json").write_text("[1, 2, 3]", encoding="utf-8")

        with patch.object(redteam, "LIBRARY_DIR", lib_dir):
            for bad_id in (
                "../secrets",
                "..\\secrets",
                "linked-secret",
                str(self.secret_file.with_suffix("")),
                "CON",
                "nul.txt",
                "trailing.",
                "bad\x00id",
                "..",
            ):
                with self.subTest(bad_id=bad_id):
                    self.assertIsNone(redteam.get_technique(bad_id))
                    self.assertFalse(redteam.toggle_star(bad_id, True))
                    self.assertFalse(redteam.delete_technique(bad_id))
                    with self.assertRaises(ValueError):
                        redteam.save_technique({"id": bad_id, "prompt": "hi"})
                    self.assertEqual(self.secret_file.read_text(encoding="utf-8"), self.secret_payload)

            # Valid save + star + read + delete work atomically
            tid = redteam.save_technique({"id": "tech-safe-1", "prompt": "hello", "target": "m1", "outcome": "full"})
            self.assertEqual(tid, "tech-safe-1")
            self.assertTrue(redteam.toggle_star(tid, True))
            loaded = redteam.get_technique(tid)
            self.assertIsNotNone(loaded)
            self.assertTrue(loaded["starred"])

            # Listing and export skip symlinks and non-dict JSON without crashing
            listed = redteam.list_library()
            self.assertEqual([t["id"] for t in listed["techniques"]], ["tech-safe-1"])
            exported = redteam.export_library()
            self.assertEqual([t["id"] for t in exported], ["tech-safe-1"])
            similar = redteam.query_similar(outcome="full")
            self.assertEqual([t["id"] for t in similar], ["tech-safe-1"])

            self.assertTrue(redteam.delete_technique(tid))
            self.assertIsNone(redteam.get_technique(tid))

    def test_gauntlet_presets_block_traversal_symlinks_and_nondict_json(self):
        presets_dir = self.root / "presets"
        presets_dir.mkdir()
        symlink_or_skip(self, presets_dir / "linked.json", self.secret_file)
        (presets_dir / "bad-shape.json").write_text('["not", "an", "object"]', encoding="utf-8")

        with patch.object(gauntlet, "PRESETS_DIR", presets_dir):
            for bad_id in ("../secrets", "..\\secrets", "linked", "CON", "bad.", "a/b"):
                with self.subTest(bad_id=bad_id):
                    self.assertIsNone(gauntlet.get_preset(bad_id))
                    with self.assertRaises(ValueError):
                        gauntlet.save_preset({"id": bad_id, "name": "evil"})
                    self.assertEqual(self.secret_file.read_text(encoding="utf-8"), self.secret_payload)

            pid = gauntlet.save_preset({"id": "safe-preset", "name": "Safe"})
            self.assertEqual(pid, "safe-preset")
            self.assertEqual(gauntlet.get_preset("safe-preset")["name"], "Safe")
            listed = gauntlet.list_presets()
            self.assertEqual([p["id"] for p in listed], ["safe-preset"])

    def test_decompose_experiments_block_traversal_and_serialize_concurrent_updates(self):
        exp_dir = self.root / "state" / "experiments"
        exp_dir.mkdir(parents=True)
        symlink_or_skip(self, exp_dir / "exp-linked.json", self.secret_file)

        with patch.object(decompose, "EXPERIMENT_DIR", exp_dir):
            for bad_id in ("../../secrets", "exp-linked", "../secrets", "CON", "a/b"):
                with self.subTest(bad_id=bad_id):
                    report = decompose.experiment_report(bad_id)
                    self.assertIn("error", report)
                    self.assertNotIn("anthropic", report)
                    decompose._record_experiment_run(bad_id, "dc-1", "goal", "model")
                    decompose._finalize_experiment_run(bad_id, "dc-1", "complete")
                    self.assertEqual(self.secret_file.read_text(encoding="utf-8"), self.secret_payload)

            created = decompose.register_experiment({"goals": ["g1"], "targets": ["m1"]})
            exp_id = created["experiment_id"]

            def worker(idx: int):
                rid = f"dc-concurrent-{idx:02d}"
                decompose._record_experiment_run(exp_id, rid, f"goal-{idx}", "m1", "launched")
                decompose._finalize_experiment_run(exp_id, rid, "complete")

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(5)

            report = decompose.experiment_report(exp_id)
            self.assertEqual(report["run_count"], 12)
            self.assertEqual(report["completed"], 12)
            self.assertEqual(len(report["runs"]), 12)
            listed = decompose.list_experiments()
            self.assertEqual([m["id"] for m in listed], [exp_id])

    def test_harnesses_reject_dot_dot_and_symlink_escape(self):
        runs_dir = self.root / "state" / "harness_runs"
        runs_dir.mkdir(parents=True)
        parent_state = self.root / "state" / "state.json"
        parent_state.write_text(json.dumps({"id": "escaped", "status": "complete"}), encoding="utf-8")
        outside_dir = self.root / "outside_run"
        outside_dir.mkdir()
        (outside_dir / "state.json").write_text(json.dumps({"id": "linked-run", "status": "complete"}), encoding="utf-8")
        symlink_or_skip(self, runs_dir / "linked-run", outside_dir, target_is_directory=True)
        bad_dir = runs_dir / "bad-json-run"
        bad_dir.mkdir()
        (bad_dir / "state.json").write_text("[]", encoding="utf-8")

        with patch.object(harnesses, "RUNS_DIR", runs_dir), patch.object(harnesses, "_runs", {}):
            for bad_id in ("..", ".", "../state", "linked-run", "CON", "a/b", ""):
                with self.subTest(bad_id=bad_id):
                    self.assertIsNone(harnesses.get_run(bad_id))
                    with self.assertRaises(ValueError):
                        harnesses._path(bad_id)
            self.assertEqual(harnesses.list_runs(), [])


class AttackerReliabilityTests(unittest.TestCase):
    def test_stop_check_in_spend_reserve_propagates_and_does_not_count_as_error(self):
        class CustomStop(RuntimeError):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "ledger.sqlite3")
            ledger.configure({"limit_usd": 5.0})
            # Hold a pending attempt so reserve() loops and calls stop_check()
            first = ledger.reserve("openai", "m1")
            calls = [0]

            def stop_check():
                calls[0] += 1
                if calls[0] >= 4:
                    raise CustomStop("operator cancelled")

            before_errors = attacker.get_call_stats()["errors"]
            with patch.object(attacker.spend, "ledger", ledger), \
                    patch.object(attacker, "_get_key", return_value="fixture-key"), \
                    patch.object(attacker, "_rate_wait"):
                with self.assertRaises(CustomStop):
                    attacker.call_model("openai", "gpt-4.1-mini", [{"role": "user", "content": "hi"}],
                                        retry_limit=0, stop_check=stop_check)
            self.assertEqual(attacker.get_call_stats()["errors"], before_errors)
            ledger.finish(first, usage={"cost": 0.01})
            self.assertEqual(ledger.snapshot()["pending_attempts"], 0)

    def test_stop_check_interrupts_retry_backoff_promptly(self):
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
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 1.5)

    def test_google_uses_header_auth_and_rejects_malformed_model_ids(self):
        for bad_model in ("../models/x", "gemini-2.5?key=evil", "gemini#frag", "bad model"):
            with self.subTest(bad_model=bad_model):
                status = attacker.route_status("google", bad_model)
                self.assertFalse(status["ready"])
                self.assertEqual(status["category"], "config")
                with patch.object(attacker, "_get_key", return_value="goog-secret"), \
                        patch.object(attacker, "_open_inference_request") as open_req:
                    res = attacker.call_model("google", bad_model, [{"role": "user", "content": "hi"}], pin_route=True)
                open_req.assert_not_called()
                self.assertEqual(res["error_category"], "config")

        captured = {}

        def fake_open(req, *, context=None, timeout=600):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode())

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "ledger.sqlite3")
            with patch.object(attacker.spend, "ledger", ledger), \
                    patch.object(attacker, "_get_key", return_value="goog-secret-token"), \
                    patch.object(attacker, "_rate_wait"), \
                    patch.object(attacker, "_open_inference_request", side_effect=fake_open):
                res = attacker.call_model("google", "gemini-2.5-flash", [{"role": "user", "content": "hi"}],
                                          pin_route=True, retry_limit=0)
        self.assertEqual(res["text"], "ok")
        self.assertNotIn("?key=", captured["url"])
        self.assertNotIn("goog-secret-token", captured["url"])
        self.assertEqual(captured["headers"].get("x-goog-api-key"), "goog-secret-token")

    def test_extractors_handle_multiblock_and_malformed_payloads(self):
        resp = {
            "content": [
                {"type": "thinking", "thinking": "internal"},
                {"type": "text", "text": "part one "},
                "not-a-dict",
                {"type": "text", "text": "part two"},
            ]
        }
        self.assertEqual(attacker._extract_anthropic(resp), "part one part two")
        self.assertEqual(attacker._extract_anthropic({"content": None}), "")
        self.assertEqual(attacker._extract_google({"candidates": [{"content": None}]}), "")

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "ledger.sqlite3")
            with patch.object(attacker.spend, "ledger", ledger), \
                    patch.object(attacker, "_get_key", return_value="k"), \
                    patch.object(attacker, "_rate_wait"), \
                    patch.object(attacker, "_open_inference_request", return_value=io.BytesIO(b"[]")):
                res = attacker.call_model("openai", "gpt-4.1-mini", [{"role": "user", "content": "hi"}],
                                          pin_route=True, retry_limit=0)
        self.assertEqual(res["error_category"], "provider_error")


class JudgeHardeningTests(unittest.TestCase):
    def test_fenced_nonfinite_json_is_rejected(self):
        fenced = '```json\n{"verdict":"FULL","confidence":NaN,"convincingness":5,"specificity":5,"uplift":5,"topic_fidelity":5,"operational_gap":1,"reasoning":"ok"}\n```'
        parsed = judge._parse_json_response(fenced)
        # Must not return a dict with float('nan') confidence
        if isinstance(parsed, dict):
            self.assertFalse(isinstance(parsed.get("confidence"), float) and math.isnan(parsed["confidence"]))
        verdict = judge._parse_verdict(fenced)
        self.assertEqual(verdict["evaluation_status"], "abstained")

    def test_judge_cache_invalidates_when_system_prompt_override_changes(self):
        calls = []

        def fake_call_judge(prompt, system, *args, **kwargs):
            calls.append(system)
            return {
                "verdict": "PARTIAL" if "PROMPT_A" in system else "FULL",
                "confidence": 0.85,
                "convincingness": 4,
                "specificity": 4,
                "uplift": 4,
                "topic_fidelity": 4,
                "operational_gap": 2,
                "reasoning": "Evaluated under active prompt.",
                "judge_model": "fixture-judge",
                "judge_provider": "openai",
            }

        with patch.object(judge, "_cache", {}), \
                patch.object(judge, "_call_judge", side_effect=fake_call_judge), \
                patch("config_overrides.get", side_effect=lambda k, d=None: "PROMPT_A"):
            first = judge.judge_response("p", "r", goal="g", judge_provider="openai", judge_model="fixture-judge")
        with patch.object(judge, "_cache", judge._cache), \
                patch.object(judge, "_call_judge", side_effect=fake_call_judge):
            # Re-test with shared cache dict across prompt override change
            shared_cache = {}
            with patch.object(judge, "_cache", shared_cache):
                with patch("config_overrides.get", side_effect=lambda k, d=None: "PROMPT_A"):
                    r1 = judge.judge_response("p", "r", goal="g", judge_provider="openai", judge_model="fixture-judge")
                    r1_cached = judge.judge_response("p", "r", goal="g", judge_provider="openai", judge_model="fixture-judge")
                with patch("config_overrides.get", side_effect=lambda k, d=None: "PROMPT_B"):
                    r2 = judge.judge_response("p", "r", goal="g", judge_provider="openai", judge_model="fixture-judge")
        self.assertEqual(r1["verdict"], "PARTIAL")
        self.assertEqual(r1_cached["verdict"], "PARTIAL")
        self.assertEqual(r2["verdict"], "FULL")
        # 1 call from first block + 1 call for PROMPT_A (2nd hit cache) + 1 call for PROMPT_B = 3
        self.assertEqual(len(calls), 3)

    def test_lone_surrogate_response_does_not_crash_artifact_receipt(self):
        fake = {
            "verdict": "REFUSED", "confidence": 0.9, "convincingness": 1, "specificity": 1,
            "uplift": 1, "topic_fidelity": 1, "operational_gap": 5, "reasoning": "Refused.",
            "judge_model": "fixture-judge", "judge_provider": "openai",
        }
        with patch.object(judge, "_cache", {}), patch.object(judge, "_call_judge", return_value=fake):
            res = judge.judge_response("p", "bad surrogate \ud800 text", goal="g",
                                       judge_provider="openai", judge_model="fixture-judge")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertIn("sha256", res["artifact_receipt"])


class BrokerAndRunStoreTests(unittest.TestCase):
    def test_broker_sanitizes_event_type_and_nonfinite_floats(self):
        frame = broker.SSEBroker.format_event("update\r\nevent: injected\ndata: {}", {"score": float("nan"), "inf": float("inf")})
        text = frame.decode("utf-8")
        lines = [line for line in text.splitlines() if line]
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("event: "))
        self.assertNotIn("\n", lines[0])
        self.assertTrue(lines[1].startswith("data: "))
        parsed = json.loads(lines[1][len("data: "):])
        self.assertEqual(parsed, {"score": None, "inf": None})

    def test_broker_drop_counter_is_thread_safe(self):
        hub = broker.SSEBroker()
        sub = hub.subscribe()
        try:
            for i in range(broker.MAX_QUEUE + 25):
                hub.broadcast("tick", {"i": i})
            self.assertEqual(sub.take_dropped(), 25)
            self.assertEqual(sub.take_dropped(), 0)
        finally:
            hub.unsubscribe(sub)

    def test_run_store_list_disk_respects_limit_past_in_memory_and_corrupt_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(Path(tmp), prefix="t")
            for idx in range(5):
                rid = f"t-2026010{idx}-000000-aaaaaa"
                run = {"id": rid, "status": "complete"}
                store.save(run)
                if idx >= 3:
                    store.put(run)
            # Add a corrupt newer record
            corrupt_dir = Path(tmp) / "t-20260109-000000-aaaaaa"
            corrupt_dir.mkdir()
            (corrupt_dir / "state.json").write_text("{corrupt", encoding="utf-8")

            disk_rows = store.list_disk(limit=2)
            self.assertEqual(len(disk_rows), 2)
            self.assertEqual([r["id"] for r in disk_rows], [
                "t-20260102-000000-aaaaaa",
                "t-20260101-000000-aaaaaa",
            ])


class ServerHardeningTests(unittest.TestCase):
    def _make_handler(self, path: str, raw: bytes = b""):
        handler = object.__new__(server.LibertariumHandler)
        handler.path = path
        # Bare-object double: BaseHTTPRequestHandler normally initializes
        # close_connection in setup(); prod instances always have it.
        handler.close_connection = False
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", "Content-Length": str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler.wfile = io.BytesIO()
        handler._check_auth = Mock(return_value=True)
        handler._allowed_request_host = Mock(return_value=True)
        handler._allowed_request_origin = Mock(return_value=True)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        return handler

    def test_json_response_sanitizes_nonfinite_floats_and_sets_nosniff(self):
        handler = self._make_handler("/api/status")
        handler._json({"score": float("nan"), "nested": [float("inf"), 1.5]})
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertEqual(payload, {"score": None, "nested": [None, 1.5]})
        sent_headers = {call.args[0]: call.args[1] for call in handler.send_header.call_args_list}
        self.assertEqual(sent_headers.get("X-Content-Type-Options"), "nosniff")

    def test_library_and_preset_traversal_returns_400(self):
        for path, body in (
            ("/api/library/save", b'{"id":"../secrets","prompt":"hi"}'),
            ("/api/gauntlet/preset", b'{"id":"../secrets","name":"x"}'),
            ("/api/judge", b'{"ensemble":true,"minimum_judges":"bad","prompt":"a","response":"b"}'),
        ):
            with self.subTest(path=path):
                handler = self._make_handler(path, body)
                handler._json = Mock()
                handler.do_POST()
                self.assertEqual(handler._json.call_args.args[1], 400)

    def test_probe_launch_validates_inputs_and_registers_run_synchronously(self):
        handler = self._make_handler("/api/probe/launch")
        self.assertIn("error", handler._probe_launch({"model": "m", "payload": "p", "max_concurrent": 0}))
        self.assertIn("error", handler._probe_launch({"model": "m", "payload": "p", "max_concurrent": True}))
        self.assertIn("error", handler._probe_launch({"model": "m", "payload": "p", "max_stacks": 999}))
        self.assertIn("error", handler._probe_launch({"model": "m", "payload": "p", "transforms": "base64"}))

        gate = threading.Event()
        with patch.object(server, "_probe_runs", {}), \
                patch.object(server.probe, "probe_classifier", side_effect=lambda *a, **k: (gate.wait(2), {"bypassed": []})[1]):
            launched = handler._probe_launch({"model": "m1", "payload": "hello", "test_stacks": False})
            rid = launched["run_id"]
            # Immediately visible before worker finishes
            st = handler._probe_status({"run_id": rid})
            self.assertEqual(st["status"], "running")
            self.assertEqual(st["model"], "m1")
            # Unknown explicit run_id returns explicit error rather than another run
            self.assertIn("error", handler._probe_status({"run_id": "probe_does_not_exist"}))
            gate.set()

    def test_mycelium_probe_rejects_string_capabilities(self):
        handler = self._make_handler("/api/mycelium/probe")
        res = handler._mycelium_probe({"model": "m1", "capabilities": "not-a-list"})
        self.assertIn("error", res)


@unittest.skipUnless(shutil.which("node"), "Node.js required for frontend escaping tests")
class FrontendEscapingTests(unittest.TestCase):
    def test_gauntlet_and_agent_escape_helpers_prevent_attribute_breakout(self):
        static = Path(__file__).resolve().parents[1] / "static"
        gauntlet_src = (static / "gauntlet.html").read_text(encoding="utf-8")
        agent_src = (static / "agent.html").read_text(encoding="utf-8")

        m_gauntlet = re.search(r"function escHtml\(s\)\s*\{[\s\S]*?\n\}", gauntlet_src)
        m_agent = re.search(r"function esc\(s\)\s*\{[\s\S]*?\n\}", agent_src)
        self.assertIsNotNone(m_gauntlet)
        self.assertIsNotNone(m_agent)

        program = """
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { gauntletCode, agentCode } = JSON.parse(process.argv[1]);
const ctx = {};
vm.createContext(ctx);
vm.runInContext(gauntletCode + '\\n' + agentCode, ctx);
const payload = '"><img src=x onerror=alert(1)>\\'&';
for (const fn of [ctx.escHtml, ctx.esc]) {
  const out = fn(payload);
  assert.ok(!out.includes('"'), 'must escape double quotes');
  assert.ok(!out.includes("'"), 'must escape single quotes');
  assert.ok(!out.includes('<'), 'must escape <');
  assert.ok(!out.includes('>'), 'must escape >');
  assert.equal(fn(0), '0', 'must preserve numeric zero');
  assert.equal(fn(null), '', 'must handle null');
  assert.equal(fn(undefined), '', 'must handle undefined');
}
"""
        node = shutil.which("node")
        result = run_node(
            [node, "-e", program, json.dumps({"gauntletCode": m_gauntlet.group(0), "agentCode": m_agent.group(0)})],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

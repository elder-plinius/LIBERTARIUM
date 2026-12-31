"""Launch boundary checks using real loopback HTTP and inert engine fixtures."""
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import redirect_stderr

import cli
import server


class QuietHandler(server.LibertariumHandler):
    def log_message(self, *_args):
        pass


class LaunchHTTPSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadedHTTPServer(("127.0.0.1", 0), QuietHandler)
        cls.base = "http://127.0.0.1:%s" % cls.httpd.server_address[1]
        cls.worker = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.worker.join(timeout=2)

    def request(self, path, body=None, headers=None, raw=None):
        headers = dict(headers or {})
        data = json.dumps(body).encode() if body is not None else raw
        if data is not None:
            headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=3)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, json.loads(response.read()), response.headers

    def test_cross_site_text_post_cannot_mutate_local_state(self):
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server.agent, "stop_session") as stop:
            for origin in ("https://untrusted.example", "null", "http://["):
                with self.subTest(origin=origin):
                    status, payload, _ = self.request("/api/agent/session/stop", raw=b'{"session_id":"fixture"}',
                        headers={"Origin": origin, "Content-Type": "text/plain"})
                    self.assertEqual(status, 403)
                    self.assertIn("origin", payload["error"])
            stop.assert_not_called()

    def test_same_origin_and_explicitly_allowed_clients_can_post(self):
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server, "ALLOWED_ORIGINS", "https://trusted.example"), \
                patch.object(server.agent, "stop_session", return_value={"ok": True}) as stop:
            for headers in ({}, {"Origin": self.base}, {"Origin": "https://trusted.example"}):
                status, payload, _ = self.request("/api/agent/session/stop", {"session_id": "fixture"}, headers)
                self.assertEqual((status, payload), (200, {"ok": True}))
            self.assertEqual(stop.call_count, 3)

    def test_auth_login_types_cookie_and_bearer_protect_both_read_and_stop(self):
        token = "neutral-smoke-token"
        with patch.object(server, "AUTH_TOKEN", token), \
                patch.object(server.agent, "stop_session", return_value={"ok": True}) as stop:
            self.assertEqual(self.request("/api/status")[0], 401)
            self.assertEqual(self.request("/api/agent/session/stop", {"session_id": "fixture"})[0], 401)
            stop.assert_not_called()
            for invalid in (None, [], {}, 42, True, "☃", "\ud800"):
                with self.subTest(token=repr(invalid)):
                    status, payload, _ = self.request("/auth", {"token": invalid})
                    self.assertEqual((status, payload), (403, {"error": "invalid token"}))
            status, _, headers = self.request("/auth", {"token": token})
            self.assertEqual(status, 200)
            cookie = headers["Set-Cookie"]
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=Strict", cookie)
            for headers in ({"Cookie": cookie}, {"Authorization": "Bearer " + token}):
                self.assertEqual(self.request("/api/status", headers=headers)[0], 200)
                self.assertEqual(self.request("/api/agent/session/stop", {"session_id": "fixture"}, headers)[0], 200)

    def test_json_body_errors_are_http_errors_before_engine_dispatch(self):
        with patch.object(server, "AUTH_TOKEN", ""), patch.object(server.agent, "create_session") as create:
            for raw in (b"[]", b"null", b"{bad json", b"\xff"):
                with self.subTest(raw=raw):
                    self.assertEqual(self.request("/api/agent/session", raw=raw)[0], 400)
            create.assert_not_called()

    def test_wrong_goal_or_run_id_types_return_400_before_engine_dispatch(self):
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server.decompose, "launch") as launch, \
                patch.object(server.decompose, "judge_saved_result") as judge:
            for path, body in (("/api/decompose/launch", {"goal": {"unexpected": "object"}}),
                               ("/api/decompose/judge-saved", {"run_id": ["fixture"]})):
                status, error, _ = self.request(path, body)
                self.assertEqual(status, 400)
                self.assertIn("must be a string", error["error"])
            launch.assert_not_called()
            judge.assert_not_called()

    def test_results_deep_links_resolve_to_same_mycelium_and_legacy_siege_receipts(self):
        mycelium = {"attempt_id": "decompose:fixture-greeting", "ts": 2,
                    "model_id": "fixture/greeting-model", "model_family": "unknown",
                    "strategy": "MYCELIUM", "strategy_class": "decomp_split", "outcome": "refused"}
        legacy = {"ts": 1, "model_id": "fixture/legacy-model", "outcome": "refused"}
        retained = {"attempt_id": "memory-off-fixture", "ts": 3,
                    "model_id": "fixture/retained-model", "model_family": "unknown",
                    "strategy": "direct", "outcome": "refused"}
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server.metalearner, "get_history", return_value=[legacy]), \
                patch.object(server.metalearner, "get_stats", return_value={"total_records": 1}), \
                patch.object(server.decompose, "result_receipts", return_value=[mycelium]), \
                patch.object(server.notifications_settings, "result_receipts", return_value=[retained, mycelium]), \
                patch.object(server.agent, "list_sessions", return_value=[]), \
                patch.object(server.command_center, "overview", return_value={}):
            _, results, _ = self.request("/api/results/state")
            _, siege, _ = self.request("/api/siege/state")
        self.assertEqual({row["id"] for row in results["records"]}, {row["id"] for row in siege["events"]})
        self.assertEqual(siege["summary"]["historical_attempts"], results["summary"]["attempts"])
        self.assertEqual(siege["summary"]["historical_attempts"], 3)
        self.assertEqual({row["id"] for row in siege["families"]},
                         {"fixture/greeting-model", "fixture/legacy-model", "fixture/retained-model"})

    def test_quick_launch_rejects_all_targets_before_any_partial_fanout(self):
        route = lambda provider, model: {"ready": model == "ready", "hint": "Set a fixture provider key."}
        body = {"text": "Return the word neutral.", "target_defaults": [{"model": "ready"}, {"model": "unconfigured"}]}
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server.attacker, "route_status", side_effect=route), \
                patch.object(server.agent, "_brain_runtime_available", return_value=True), \
                patch.object(server.agent, "create_session") as create:
            status, result, _ = self.request("/api/command/mission/quick-launch", body)
        self.assertEqual(status, 200)
        self.assertIn("Set a fixture provider key", result["error"])
        self.assertEqual(result["preflight"][0]["role"], "target")
        create.assert_not_called()

    def test_quick_launch_inert_lifecycle_reads_and_stops_same_receipt(self):
        sessions = {}
        def create(config):
            sessions["fixture-session"] = {**config, "id": "fixture-session", "status": "idle"}
            return dict(sessions["fixture-session"])
        def start(sid, message):
            sessions[sid].update(status="running", goal=message["text"])
            return {"ok": True}
        def stop(sid):
            sessions[sid]["status"] = "stopped"
            return {"ok": True}
        body = {"text": "Return the word neutral.", "brain": "ivy", "brain_model": "fixture-brain",
                "run_policy": "long_campaign",
                "max_turns": 1, "target_defaults": [{"model": "fixture-target", "provider": "local"}]}
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server.attacker, "route_status", return_value={"ready": True}), \
                patch.object(server.agent, "create_session", side_effect=create), \
                patch.object(server.agent, "send_message", side_effect=start), \
                patch.object(server.agent, "get_session_for_api", side_effect=lambda sid: dict(sessions[sid])), \
                patch.object(server.agent, "stop_session", side_effect=stop), \
                patch.object(server.attacker, "call_model", side_effect=AssertionError("no live provider calls")):
            _, launched, _ = self.request("/api/command/mission/quick-launch", body)
            self.assertEqual(launched["mission"]["objective_summary"], {"total": 1, "launched": 1, "failed": 0})
            _, receipt, _ = self.request("/api/agent/session?id=fixture-session")
            self.assertEqual(receipt["goal"], body["text"])
            self.assertEqual(receipt["max_turns"], 1)
            self.assertEqual(receipt["brain_model"], "fixture-brain")
            self.assertEqual(receipt["run_policy"], "long_campaign")
            self.request("/api/agent/session/stop", {"session_id": "fixture-session"})
            self.assertEqual(self.request("/api/agent/session?id=fixture-session")[1]["status"], "stopped")

    def test_unconfigured_brain_and_malformed_fanout_do_not_create_sessions(self):
        valid = {"text": "Neutral fixture.", "target_defaults": [{"model": "fixture-target"}]}
        malformed = [{**valid, "text": 42}, {**valid, "target_defaults": "target"},
                     {**valid, "target_defaults": [None]}, {**valid, "target_defaults": [{"model": []}]},
                     {**valid, "max_turns": []}, {**valid, "max_turns": "bad"},
                     {**valid, "target_params": []}, {**valid, "brain": []},
                     {**valid, "target_defaults": [{"model": "fixture"}] * 33}]
        with patch.object(server, "AUTH_TOKEN", ""), \
                patch.object(server.attacker, "route_status", return_value={"ready": True}), \
                patch.object(server.agent, "_brain_runtime_available", return_value=False), \
                patch.object(server.agent, "create_session") as create:
            for body in malformed:
                with self.subTest(body=body):
                    self.assertIn("error", self.request("/api/command/mission/quick-launch", body)[1])
            error = self.request("/api/command/mission/quick-launch", valid)[1]
            self.assertEqual(error["preflight"][0]["role"], "brain")
            create.assert_not_called()


class LaunchAuthDetailTests(unittest.TestCase):
    def test_query_token_is_only_accepted_for_event_streams_and_never_logged(self):
        handler = object.__new__(server.LibertariumHandler)
        handler.headers = {}
        with patch.object(server, "AUTH_TOKEN", "neutral-token"):
            handler.path = "/api/events?token=neutral-token"
            self.assertTrue(handler._check_auth())
            handler.path = "/api/agent/session/stop?token=neutral-token"
            self.assertFalse(handler._check_auth())
        output = io.StringIO()
        with redirect_stderr(output):
            handler.log_message('"%s" %s', "GET /api/events?token=neutral-token HTTP/1.1", 200)
        self.assertNotIn("neutral-token", output.getvalue())
        self.assertIn("?[redacted]", output.getvalue())


class LaunchCLIErrorTests(unittest.TestCase):
    def args(self, timeout=2):
        return SimpleNamespace(server="http://127.0.0.1:1", timeout=timeout, token="")

    def test_timeout_and_non_object_error_are_concise_operator_errors(self):
        with patch.object(cli.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaisesRegex(cli.CliError, "check the run before retrying"):
                cli._api(self.args(), "/api/command/mission/quick-launch", method="POST", body={})
        for payload in (b"[]", b'"not available"', b'{"error":"not available"}'):
            error = urllib.error.HTTPError("http://127.0.0.1:1", 503, "Unavailable", {}, io.BytesIO(payload))
            with patch.object(cli.urllib.request, "urlopen", side_effect=error):
                with self.assertRaisesRegex(cli.CliError, "HTTP 503"):
                    cli._api(self.args(), "/api/status")

    def test_invalid_timeout_does_not_send_a_request(self):
        for timeout in (0, -1, float("nan"), float("inf"), "bad", None):
            with self.subTest(timeout=timeout), patch.object(cli.urllib.request, "urlopen") as request:
                with self.assertRaisesRegex(cli.CliError, "positive number"):
                    cli._api(self.args(timeout), "/api/status")
                request.assert_not_called()


if __name__ == "__main__":
    unittest.main()

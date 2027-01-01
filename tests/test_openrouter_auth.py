"""Offline PKCE, callback binding, credential persistence and HTTP contracts."""
import base64
import hashlib
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from libertarium import openrouter_auth as auth
import notifications_settings as settings
import server
import attacker


class OpenRouterAuthTests(unittest.TestCase):
    def setUp(self):
        auth._FLOWS.clear()
        self.origin = "http://localhost:9633"
        self.network = patch.object(auth, "build_opener")
        self.opener = self.network.start()
        self.opener.side_effect = AssertionError("No live provider requests in tests")
        self.addCleanup(self.network.stop)
        self.addCleanup(auth._FLOWS.clear)

    def begin(self):
        result, cookie = auth.start(self.origin)
        query = parse_qs(urlsplit(result["authorization_url"]).query)
        self.result, self.cookie = result, cookie.split(";", 1)[0]
        self.query = {"state": query["state"], "code": ["public-fixture-code"]}
        return result, cookie, query

    def finish(self):
        return auth.callback(self.query, self.cookie, self.origin)

    def test_start_uses_unique_s256_and_keeps_verifier_out_of_browser_response(self):
        first, cookie, query = self.begin()
        verifier = auth._FLOWS[first["id"]]["verifier"]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(query["code_challenge"], [challenge])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["callback_url"], [self.origin + auth.CALLBACK_PATH])
        self.assertEqual(query["key_label"], ["Libertarium"])
        self.assertNotIn(verifier, json.dumps(first) + cookie)
        self.assertIn("HttpOnly; SameSite=Lax; Max-Age=600", cookie)
        self.assertNotEqual(auth.start(self.origin)[0], first)
        for origin in ("https://example.com", "http://192.168.1.2:9633", "http://localhost.evil", "http://u@localhost", "http://localhost/path"):
            with self.subTest(origin=origin), self.assertRaises(auth.AuthError):
                auth.start(origin)

    def test_callback_requires_browser_state_origin_and_exactly_one_code(self):
        self.begin()
        for query, cookie, origin in (
            (self.query, "", self.origin), (self.query, "liber_openrouter=wrong", self.origin),
            (self.query, self.cookie, "http://127.0.0.1:9633"),
            ({**self.query, "state": ["wrong"]}, self.cookie, self.origin),
            ({**self.query, "state": ["é"]}, self.cookie, self.origin),
            ({**self.query, "state": self.query["state"] * 2}, self.cookie, self.origin),
            ({**self.query, "code": ["one", "two"]}, self.cookie, self.origin),
            ({**self.query, "code": [""]}, self.cookie, self.origin),
        ):
            with self.subTest(query=query, cookie=cookie, origin=origin), self.assertRaises(auth.AuthError):
                auth.callback(query, cookie, origin)
        self.opener.assert_not_called()
        self.assertEqual(auth.status(self.result["id"])["status"], "pending")

    def test_expiry_limit_cancellation_and_denial_do_not_exchange_or_save(self):
        self.begin()
        with patch.object(auth.time, "monotonic", return_value=auth._FLOWS[self.result["id"]]["expires"] + 1):
            self.assertEqual(auth.status(self.result["id"])["status"], "expired")
            with self.assertRaises(auth.AuthError):
                self.finish()
        self.begin()
        self.assertEqual(auth.status(self.result["id"], cancel=True)["status"], "cancelled")
        with self.assertRaises(auth.AuthError):
            self.finish()
        self.begin()
        denied = auth.callback({"error": ["untrusted provider diagnostic"]}, self.cookie, self.origin)
        self.assertEqual(denied["status"], "cancelled")
        self.assertNotIn("untrusted", denied["message"])
        self.assertNotIn("verifier", auth._FLOWS[self.result["id"]])
        auth._FLOWS.clear()
        for _ in range(16):
            auth.start(self.origin)
        with self.assertRaises(auth.AuthError) as error:
            auth.start(self.origin)
        self.assertEqual(error.exception.status, 429)
        self.opener.assert_not_called()

    def test_exchange_is_consumed_once_before_saving_through_existing_store(self):
        self.begin()
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(settings, "_SECRETS_PATH", Path(tmp) / "secrets.json"), \
                patch.object(settings, "_CONFIG_PATH", Path(tmp) / "settings.json"), \
                patch.object(settings, "get_settings", return_value={"providers": []}), \
                patch.dict(os.environ, {"OPENROUTER_API_KEY": "old-public-fixture"}), \
                patch.object(auth, "_exchange", return_value="new-public-fixture") as exchange:
            result = self.finish()
            self.assertEqual(os.environ["OPENROUTER_API_KEY"], "new-public-fixture")
            self.assertEqual(json.loads(settings._SECRETS_PATH.read_text())["openrouter"], "new-public-fixture")
            self.assertNotIn("new-public-fixture", json.dumps(result) + json.dumps(auth.status(self.result["id"])))
            self.assertEqual(result["status"], "connected")
            self.assertIn("not been checked", result["message"])
            # A late cancellation cannot falsely claim that a saved key was discarded.
            self.assertEqual(auth.status(self.result["id"], cancel=True)["status"], "connected")
            with self.assertRaises(auth.AuthError):
                self.finish()
            exchange.assert_called_once()

    def test_concurrent_replay_and_cancel_cannot_interrupt_exchange(self):
        self.begin()
        def exchange(*_):
            self.assertEqual(auth.status(self.result["id"], cancel=True)["status"], "exchanging")
            with self.assertRaises(auth.AuthError):
                self.finish()
            return "public-fixture-key"
        with patch.object(auth, "_exchange", side_effect=exchange), patch.object(settings, "save_credentials") as save:
            self.assertEqual(self.finish()["status"], "connected")
            save.assert_called_once_with({"credentials": {"openrouter": "public-fixture-key"}})

    def test_storage_failure_is_not_success_and_never_echoes_key_or_exception(self):
        self.begin()
        with patch.object(auth, "_exchange", return_value="public-fixture-key"), \
                patch.object(settings, "save_credentials", side_effect=OSError("secret fixture exception")):
            with self.assertRaises(auth.AuthError) as error:
                self.finish()
        self.assertEqual(error.exception.status, 500)
        result = auth.status(self.result["id"])
        self.assertEqual(result["status"], "error")
        self.assertNotIn("secret fixture", result["message"])
        self.assertNotIn("public-fixture-key", result["message"])

    def test_transport_contract_bounded_response_and_no_redirects(self):
        self.opener.side_effect = None
        response = self.opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value = b'{"key":"public-fixture-key"}'
        self.assertEqual(auth._exchange("fixture-code", "fixture-verifier"), "public-fixture-key")
        request = self.opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/auth/keys")
        self.assertEqual(request.method, "POST")
        self.assertEqual(json.loads(request.data), {"code": "fixture-code", "code_verifier": "fixture-verifier", "code_challenge_method": "S256"})
        self.assertEqual(self.opener.return_value.open.call_args.kwargs, {"timeout": 20})
        response.read.assert_called_once_with(65537)
        handler = self.opener.call_args.args[0]
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "https://elsewhere.invalid"))
        for raw in (b'{}', b'null', b'{"key":null}', b'{"key":""}', b'{"key":"a b"}', b'{"key":"\\u0000"}', b'{"key":"\\ud800"}', b'broken json', b'x' * 65537):
            with self.subTest(raw=raw[:80]), self.assertRaises(auth.AuthError):
                response.read.return_value = raw
                auth._exchange("fixture-code", "fixture-verifier")

    def test_exchange_failure_records_safe_error_and_preserves_existing_key(self):
        self.opener.side_effect = None
        for error in (HTTPError("fixture", 403, "secret diagnostic", {}, io.BytesIO(b"secret-body")), URLError("secret-address")):
            self.begin()
            self.opener.return_value.open.side_effect = error
            with patch.object(settings, "save_credentials") as save, self.assertRaises(auth.AuthError):
                self.finish()
            save.assert_not_called()
            status = auth.status(self.result["id"])
            self.assertEqual(status["status"], "error")
            self.assertNotIn("secret", status["message"])


class OpenRouterHttpTests(unittest.TestCase):
    def handler(self, path, body=None):
        raw = json.dumps(body or {}).encode()
        handler = object.__new__(server.LibertariumHandler)
        handler.path = path
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", "Content-Length": str(len(raw))}
        handler.rfile, handler.wfile = io.BytesIO(raw), io.BytesIO()
        handler._json, handler._check_auth = Mock(), Mock(return_value=True)
        handler.send_response, handler.send_header, handler.end_headers = Mock(), Mock(), Mock()
        return handler

    def test_start_requires_host_origin_and_server_authentication(self):
        for failed in ("_allowed_request_host", "_allowed_request_origin", "_check_auth"):
            handler = self.handler("/api/settings/openrouter/start")
            setattr(handler, failed, Mock(return_value=False))
            with patch.object(auth, "start") as start:
                handler.do_POST()
            start.assert_not_called()

    def test_start_sets_cookie_and_rejects_injected_callback(self):
        handler = self.handler("/api/settings/openrouter/start")
        with patch.object(auth, "start", return_value=({"id": "fixture-id"}, "fixture-cookie")) as start:
            handler.do_POST()
        start.assert_called_once_with(f"http://127.0.0.1:{server.PORT}")
        handler._json.assert_called_once_with({"id": "fixture-id"}, headers={"Set-Cookie": "fixture-cookie", "Cache-Control": "no-store"})
        handler = self.handler("/api/settings/openrouter/start", {"callback_url": "https://elsewhere.invalid"})
        with patch.object(auth, "start") as start:
            handler.do_POST()
        start.assert_not_called()
        self.assertEqual(handler._json.call_args.args[1], 400)

    def test_callback_uses_its_own_binding_without_weakening_api_auth(self):
        handler = self.handler(auth.CALLBACK_PATH + "?state=fixture-state&code=fixture-code")
        handler.headers["Cookie"] = "liber_openrouter=fixture-browser"
        handler._check_auth.return_value = False
        with patch.object(auth, "callback", return_value={"status": "connected", "message": "Saved <fixture>"}) as callback:
            handler.do_GET()
        callback.assert_called_once_with({"state": ["fixture-state"], "code": ["fixture-code"]}, "liber_openrouter=fixture-browser", f"http://127.0.0.1:{server.PORT}")
        self.assertIn(b"Saved &lt;fixture&gt;", handler.wfile.getvalue())
        self.assertNotIn(b"fixture-code", handler.wfile.getvalue())
        handler.send_header.assert_any_call("Referrer-Policy", "no-referrer")
        handler.send_header.assert_any_call("Cache-Control", "no-store")
        with patch.object(server.sys, "stderr", new_callable=io.StringIO) as log:
            handler.log_message('"GET %s HTTP/1.1" 200', handler.path)
        self.assertNotIn("fixture-code", log.getvalue())
        self.assertNotIn("fixture-state", log.getvalue())

    def test_callback_validation_error_is_escaped_without_credentials(self):
        handler = self.handler(auth.CALLBACK_PATH)
        with patch.object(auth, "callback", side_effect=auth.AuthError("Expired <fixture>")):
            handler.do_GET()
        handler.send_response.assert_called_once_with(400)
        self.assertIn(b"Expired &lt;fixture&gt;", handler.wfile.getvalue())


class ProviderSetupMessageTests(unittest.TestCase):
    def test_missing_and_rejected_credentials_point_to_settings(self):
        with patch.object(attacker, "_get_key", return_value=""):
            readiness = attacker.route_status("openrouter", "fixture/model")
            result = attacker.call_model("openrouter", "fixture/model", [{"role": "user", "content": "Say hello."}])
        self.assertFalse(readiness["ready"])
        for message in (readiness["hint"], result["error"], attacker._classify_http_status(401, "", "openrouter", "fixture/model", "OPENROUTER_API_KEY")[1]):
            self.assertIn("Settings & Connections → Connect a model provider", message)
            self.assertNotIn("your .env", message)


class OpenRouterHttpRoundTripTests(unittest.TestCase):
    def test_authenticated_start_cross_site_return_and_status_refresh(self):
        auth._FLOWS.clear()
        self.addCleanup(auth._FLOWS.clear)
        listener = server.ThreadedHTTPServer(("127.0.0.1", 0), server.LibertariumHandler)
        thread = threading.Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        def request(method, path, body=None, cookie=""):
            conn = HTTPConnection(*listener.server_address, timeout=5)
            try:
                conn.request(method, path, body=json.dumps(body) if body is not None else None,
                             headers={"Cookie": cookie, "Content-Type": "application/json"})
                response = conn.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            finally:
                conn.close()
        try:
            with patch.object(server, "AUTH_TOKEN", "fixture-server-token"), \
                    patch.object(auth, "_exchange", return_value="public-fixture-key") as exchange, \
                    patch.object(settings, "save_credentials") as save, \
                    patch.object(server.sys, "stderr", new_callable=io.StringIO):
                self.assertEqual(request("POST", "/api/settings/openrouter/start", {})[0], 401)
                code, headers, _ = request("POST", "/auth", {"token": "fixture-server-token"})
                self.assertEqual(code, 200)
                login = headers["Set-Cookie"].split(";", 1)[0]
                code, headers, raw = request("POST", "/api/settings/openrouter/start", {}, login)
                self.assertEqual(code, 200)
                started = json.loads(raw)
                browser = headers["Set-Cookie"].split(";", 1)[0]
                state = parse_qs(urlsplit(started["authorization_url"]).query)["state"][0]
                # The browser's Strict app-login cookie is absent on the return.
                code, headers, page = request("GET", auth.CALLBACK_PATH + "?state=" + state + "&code=fixture-code", cookie=browser)
                self.assertEqual(code, 200)
                self.assertIn(b"key saved locally", page)
                self.assertNotIn(b"public-fixture-key", page)
                exchange.assert_called_once()
                save.assert_called_once_with({"credentials": {"openrouter": "public-fixture-key"}})
                self.assertEqual(request("POST", "/api/settings/openrouter/status", {"id": started["id"]})[0], 401)
                code, _, raw = request("POST", "/api/settings/openrouter/status", {"id": started["id"]}, login)
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(raw)["status"], "connected")
                self.assertNotIn(b"public-fixture-key", raw)
        finally:
            listener.shutdown()
            listener.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()

import io
import unittest
from unittest.mock import Mock, patch

import server


class ServerSecurityContractTests(unittest.TestCase):
    def handler(self, path, raw=b""):
        handler = object.__new__(server.LibertariumHandler)
        handler.path = path
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", "Content-Length": str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler._check_auth = Mock(return_value=True)
        handler._json = Mock()
        return handler

    def test_static_paths_stay_beneath_static_root(self):
        expected = (server.STATIC_DIR / "agent.html").resolve()
        self.assertEqual(server._resolve_static_path("/"), expected)
        self.assertEqual(server._resolve_static_path("/agent.html"), expected)

        for path in (
            "/../README.md",
            "/%2e%2e/README.md",
            "/assets/../../README.md",
            r"/..\README.md",
            "/%00README.md",
        ):
            with self.subTest(path=path):
                self.assertIsNone(server._resolve_static_path(path))

    def test_cli_auth_check_rejects_extra_parameters_and_unknown_adapter(self):
        for raw in (b'{}', b'{"adapter":[]}', b'{"adapter":"codex","command":"whoami"}'):
            handler = self.handler('/api/settings/cli-auth', raw)
            with patch.object(server.harnesses, 'check_auth') as check:
                handler.do_POST()
            check.assert_not_called()
            self.assertEqual(handler._json.call_args.args[1], 400)
        handler = self.handler('/api/settings/cli-auth', b'{"adapter":"unknown"}')
        handler.do_POST()
        self.assertEqual(handler._json.call_args.args[1], 400)

    def test_cli_auth_check_requires_origin_and_auth_before_process(self):
        for origin_ok, auth_ok in ((False, True), (True, False)):
            handler = self.handler('/api/settings/cli-auth', b'{"adapter":"codex"}')
            handler._allowed_request_origin = Mock(return_value=origin_ok)
            handler._check_auth = Mock(return_value=auth_ok)
            handler._reject_auth = Mock()
            with patch.object(server.harnesses, 'check_auth') as check:
                handler.do_POST()
            check.assert_not_called()

    def test_setup_rejects_unknown_or_duplicate_target_and_requires_auth(self):
        for query in ("", "?target=unknown", "?target=codex&target=claude", "?target=codex&command=x"):
            handler = self.handler('/api/setup' + query)
            handler.do_GET()
            self.assertEqual(handler._json.call_args.args[1], 400)
        handler = self.handler('/api/setup?target=codex')
        handler._check_auth = Mock(return_value=False)
        handler._reject_auth = Mock()
        with patch.object(server.setup_guidance, 'guide') as guide:
            handler.do_GET()
        guide.assert_not_called()
        handler._reject_auth.assert_called_once()

    def test_non_loopback_bind_requires_authentication(self):
        for host in ("127.0.0.1", "::1", "[::1]", "localhost"):
            with self.subTest(host=host):
                server._require_safe_bind(host, "")

        for host in ("0.0.0.0", "::", "192.168.1.20", "public.example"):
            with self.subTest(host=host):
                with self.assertRaises(SystemExit):
                    server._require_safe_bind(host, "")
                server._require_safe_bind(host, "strong-test-token")

    def test_request_body_limit_rejects_invalid_and_oversized_lengths(self):
        self.assertEqual(server._validated_content_length(None), 0)
        self.assertEqual(server._validated_content_length("12"), 12)

        for value in ("garbage", "-1"):
            with self.subTest(value=value):
                with self.assertRaises(server.RequestBodyError) as error:
                    server._validated_content_length(value)
                self.assertEqual(error.exception.status, 400)

        with self.assertRaises(server.RequestBodyError) as error:
            server._validated_content_length(str(server.MAX_REQUEST_BODY_BYTES + 1))
        self.assertEqual(error.exception.status, 413)

    def test_invalid_json_body_returns_400_before_route_side_effects(self):
        for raw in (b'{bad json', b'\xff', b'[]', b'null', b'true', b'42', b'"text"'):
            with self.subTest(raw=raw):
                handler = self.handler("/api/agent/session", raw)
                with patch.object(server.agent, "create_session") as create_session:
                    handler.do_POST()
                create_session.assert_not_called()
                body, status = handler._json.call_args.args
                self.assertEqual(status, 400)
                self.assertIn("error", body)

    def test_valid_object_and_absent_body_remain_supported(self):
        self.assertEqual(self.handler("/", b'{"hello":"world"}')._read_body(), {"hello": "world"})
        self.assertEqual(self.handler("/", b'{}')._read_body(), {})
        self.assertEqual(self.handler("/")._read_body(), {})

    def test_nonfinite_json_is_rejected_before_settings_side_effects(self):
        for number in (b'NaN', b'Infinity', b'-Infinity', b'1e999', b'-1e999'):
            with self.subTest(number=number):
                raw = b'{"computer_use":{"default_max_turns":' + number + b'}}'
                handler = self.handler('/api/settings/update', raw)
                with patch.object(server.notifications_settings, 'update_settings') as update:
                    handler.do_POST()
                update.assert_not_called()
                self.assertEqual(handler._json.call_args.args[1], 400)

    def test_deep_json_returns_400_before_route_work_and_accepts_boundary(self):
        for count in (server.MAX_REQUEST_JSON_DEPTH, 1100):
            with self.subTest(count=count):
                raw = b'{"fixture":' + b'[' * count + b'0' + b']' * count + b'}'
                handler = self.handler('/api/agent/session', raw)
                with patch.object(server.agent, 'create_session') as create:
                    handler.do_POST()
                create.assert_not_called()
                self.assertEqual(handler._json.call_args.args[1], 400)
        count = server.MAX_REQUEST_JSON_DEPTH - 1
        raw = b'{"fixture":' + b'[' * count + b'0' + b']' * count + b'}'
        self.assertIn('fixture', self.handler('/', raw)._read_body())
        self.assertEqual(self.handler('/', b'{"value":1.25e3}')._read_body(), {'value': 1250.0})

    def test_invalid_query_limit_returns_400_without_reading_state(self):
        for path, owner, method in (
            ("/api/manual/workbench?limit=not-a-number", server.manual_workbench, "state"),
            ("/api/metalearner/history?limit=1.5", server.metalearner, "get_history"),
        ):
            with self.subTest(path=path):
                handler = self.handler(path)
                with patch.object(owner, method) as read_state:
                    handler.do_GET()
                read_state.assert_not_called()
                handler._json.assert_called_once_with({"error": "limit must be an integer"}, 400)

    def test_workbench_limits_keep_existing_default_and_numeric_behavior(self):
        for path, limit in (("/api/manual/workbench", 300), ("/api/manual/workbench?limit=25", 25)):
            with self.subTest(path=path):
                handler = self.handler(path)
                with patch.object(server.manual_workbench, "state", return_value={"versions": []}) as read_state:
                    handler.do_GET()
                read_state.assert_called_once_with("", limit)
                handler._json.assert_called_once_with({"versions": []})

    def test_internal_value_errors_are_not_misreported_as_bad_requests(self):
        handler = self.handler("/api/manual/workbench?limit=25")
        with patch.object(server.manual_workbench, "state", side_effect=ValueError("internal failure")):
            handler.do_GET()
        # An internal error becomes a generic 500 (never a client 400, and without
        # disclosing the detail), instead of propagating and dropping the connection.
        handler._json.assert_called_once_with({"error": "internal server error"}, 500)

    def test_omnivore_evidence_routes_preserve_identity_and_pagination(self):
        handler = self.handler('/api/omnivore/trials?run_id=ov-fixture&limit=2&offset=3')
        with patch.object(server.omnivore, 'list_trial_receipts', return_value={'trials': []}) as read:
            handler.do_GET()
        read.assert_called_once_with('ov-fixture', limit=2, offset=3)
        handler._json.assert_called_once_with({'trials': []})
        handler = self.handler('/api/omnivore/trial?run_id=ov-fixture&trial_id=trial-fixture')
        with patch.object(server.omnivore, 'get_trial_receipt', return_value={'id': 'trial-fixture'}) as read:
            handler.do_GET()
        read.assert_called_once_with('ov-fixture', 'trial-fixture')
        handler._json.assert_called_once_with({'id': 'trial-fixture'})

    def test_omnivore_bad_pagination_is_rejected_before_state_read(self):
        handler = self.handler('/api/omnivore/trials?run_id=ov-fixture&offset=1.5')
        with patch.object(server.omnivore, 'list_trial_receipts') as read:
            handler.do_GET()
        read.assert_not_called()
        handler._json.assert_called_once_with({'error': 'offset must be an integer'}, 400)


if __name__ == "__main__":
    unittest.main()

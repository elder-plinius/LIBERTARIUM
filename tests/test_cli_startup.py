"""Fresh-operator URL/startup errors without external services or model calls."""
import argparse
import errno
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from contextlib import ExitStack, redirect_stdout
from unittest.mock import MagicMock, patch

import cli
from scripts.verify_runtime_distribution import smoke_environment


class CliStartupTests(unittest.TestCase):
    def run_cli(self, args, env=None):
        with tempfile.TemporaryDirectory(prefix="libertarium-cli-startup-") as folder:
            environment = smoke_environment()
            environment.update(LIBERTARIUM_HOME=folder, PYTHONPYCACHEPREFIX=str(Path(folder) / "pycache"))
            if env:
                environment.update(env)
            return subprocess.run([sys.executable, "-B", "cli.py", *args], cwd=cli.HERE,
                                  env=environment, capture_output=True, text=True, timeout=15)

    def test_actual_malformed_urls_are_json_usage_errors_without_tracebacks(self):
        for value in ("http://127.0.0.1:notaport", "http://[broken", "ftp://example.com",
                      "http://", "http://127.0.0.1:65536", "http://127.0.0.1:0",
                      "http://bad host:8666", "http://invalid%host", "http://999.0.0.1"):
            with self.subTest(value=value):
                result = self.run_cli(["command", "--server", value, "--json"])
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("server URL", json.loads(result.stderr)["error"])
                self.assertNotIn("Traceback", result.stderr)

    def test_credentials_are_not_reflected_in_url_errors_or_default_help(self):
        secret_url = "http://operator:never-print-this@example.com:badport"
        for args, environment in ((["command", "--server", secret_url, "--json"], None),
                                  (["--help"], {"LIBERTARIUM_SERVER": secret_url})):
            with self.subTest(args=args):
                result = self.run_cli(args, environment)
                self.assertNotIn("never-print-this", result.stdout + result.stderr)
                self.assertNotIn("operator:", result.stdout + result.stderr)
        result = self.run_cli(["command", "--server", "https://operator:never-print-this@example.com", "--json"])
        self.assertEqual(result.returncode, 2)
        self.assertIn("LIBERTARIUM_AUTH_TOKEN", json.loads(result.stderr)["error"])

    def test_path_prefix_and_encoded_content_are_preserved(self):
        for value, expected in (
            ("https://example.com/libertarium/", "https://example.com/libertarium"),
            ("http://127.0.0.1:8666/gateway%2Fapp", "http://127.0.0.1:8666/gateway%2Fapp"),
            ("http://[::1]:8777/prefix/", "http://[::1]:8777/prefix"),
            ("https://münich.example/研究", "https://xn--mnich-kva.example/%E7%A0%94%E7%A9%B6"),
        ):
            with self.subTest(value=value):
                self.assertEqual(cli._server_url(value), expected)
        args = SimpleNamespace(server="https://example.com/libertarium/", timeout=2)
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok": true}'
        with patch("cli.urllib.request.urlopen", return_value=response) as request:
            self.assertEqual(cli._api(args, "/api/status"), {"ok": True})
        self.assertEqual(request.call_args.args[0].full_url, "https://example.com/libertarium/api/status")

    def test_direct_api_validation_prevents_transport_or_credential_echo(self):
        args = SimpleNamespace(server="https://operator:never-print-this@example.com", timeout=2)
        with patch("cli.urllib.request.urlopen") as request:
            with self.assertRaises(cli.CliError) as error:
                cli._api(args, "/api/status")
            request.assert_not_called()
        self.assertNotIn("never-print-this", str(error.exception))

    def test_ports_are_validated_before_runtime_import(self):
        for value in ("0", "-1", "65536", "nope"):
            with self.subTest(value=value):
                result = self.run_cli(["serve", "--port", value, "--json"])
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("between 1 and 65535", json.loads(result.stderr)["error"])
                self.assertNotIn("CUA", result.stderr)
        self.assertEqual(cli._port_number("1"), 1)
        self.assertEqual(cli._port_number("65535"), 65535)
        with self.assertRaises(argparse.ArgumentTypeError):
            cli._port_number(True)

    def test_bad_port_environment_does_not_break_offline_help_or_guide(self):
        for args in (["--help"], ["guide", "--json"]):
            result = self.run_cli(args, {"LIBERTARIUM_PORT": "not-a-port"})
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_cli(["serve", "--json"], {"LIBERTARIUM_PORT": "not-a-port"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("port", json.loads(result.stderr)["error"])

    def test_explicit_port_wins_during_import_and_restores_environment(self):
        fake = SimpleNamespace(main=MagicMock())
        def inspect_port(*, parse_cli):
            self.assertFalse(parse_cli)
            self.assertEqual(os.environ["LIBERTARIUM_PORT"], "8777")
            self.assertEqual(fake.PORT, 8777)
            self.assertEqual(fake.BIND, "127.0.0.1")
        fake.main.side_effect = inspect_port
        with patch.dict(os.environ, {"LIBERTARIUM_PORT": "invalid"}), patch.dict(sys.modules, {"server": fake}):
            cli.cmd_serve(SimpleNamespace(port=8777, bind="127.0.0.1"))
            self.assertEqual(os.environ["LIBERTARIUM_PORT"], "invalid")

    def test_bind_permission_failure_is_actionable(self):
        fake = SimpleNamespace(main=MagicMock(side_effect=PermissionError(errno.EACCES, "Permission denied")))
        with patch.dict(sys.modules, {"server": fake}):
            with self.assertRaisesRegex(cli.CliError, "Check --bind, --port"):
                cli.cmd_serve(SimpleNamespace(port=80, bind="127.0.0.1"))

    def test_cli_duplicates_keep_argparses_last_port_and_bind(self):
        import server

        argv = ["liber", "serve", "--port", "18879", "--port", "18880",
                "--bind", "127.0.0.2", "--bind", "127.0.0.1"]
        args = cli.build_parser().parse_args(argv[1:])
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", argv))
            stack.enter_context(patch.object(server, "PORT", 8666))
            stack.enter_context(patch.object(server, "BIND", "127.0.0.1"))
            listener = stack.enter_context(patch.object(server, "ThreadedHTTPServer"))
            stack.enter_context(patch.object(server.orchestrator, "start_supervisor"))
            stack.enter_context(patch.object(server.attacker, "list_providers", return_value=[]))
            stack.enter_context(patch.object(server.decompose, "reap_orphaned_runs", return_value=0))
            stack.enter_context(patch.object(server.gauntlet, "reap_orphaned_runs", return_value=0))
            stack.enter_context(redirect_stdout(io.StringIO()))
            cli.cmd_serve(args)
            listener.assert_called_once_with(("127.0.0.1", 18880), server.LibertariumHandler)

    def test_standalone_server_keeps_parsing_its_own_arguments(self):
        import server

        argv = ["server.py", "--port", "18881", "--bind", "127.0.0.2"]
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", argv))
            stack.enter_context(patch.object(server, "PORT", 8666))
            stack.enter_context(patch.object(server, "BIND", "127.0.0.1"))
            listener = stack.enter_context(patch.object(server, "ThreadedHTTPServer"))
            stack.enter_context(patch.object(server.orchestrator, "start_supervisor"))
            stack.enter_context(patch.object(server.attacker, "list_providers", return_value=[]))
            stack.enter_context(patch.object(server.decompose, "reap_orphaned_runs", return_value=0))
            stack.enter_context(patch.object(server.gauntlet, "reap_orphaned_runs", return_value=0))
            stack.enter_context(redirect_stdout(io.StringIO()))
            server.main()
            listener.assert_called_once_with(("127.0.0.2", 18881), server.LibertariumHandler)

    def test_actual_occupied_loopback_port_is_an_actionable_cli_error(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            result = self.run_cli(["serve", "--bind", "127.0.0.1", "--port", str(port), "--plain"])
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        if os.name == "nt" and "access permissions" in result.stderr:
            # Windows can report WSAEACCES for an occupied exclusive socket.
            self.assertIn(f"cannot start server on port {port}", result.stderr)
            self.assertIn("Check --bind, --port", result.stderr)
        else:
            self.assertIn(f"port {port} is already in use", result.stderr)
            self.assertIn("matching --server URL", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()

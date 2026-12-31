"""Real process checks for early pipe closure and buffered CLI output."""
import errno
import io
from unittest.mock import patch
import json
import subprocess
import sys
import unittest

import cli
from scripts.verify_runtime_distribution import smoke_environment


class CliPipeTests(unittest.TestCase):
    def test_windows_invalid_argument_from_stdout_flush_is_quiet(self):
        class ClosedPipe(io.StringIO):
            def flush(self):
                raise OSError(errno.EINVAL, 'closed Windows pipe')
        with patch.object(cli.os, 'name', 'nt'), patch.object(cli, '_main', return_value=None), \
                patch.object(cli.sys, 'stdout', ClosedPipe()):
            with self.assertRaises(SystemExit) as stopped:
                cli.main()
        self.assertEqual(stopped.exception.code, 0)

    def test_windows_invalid_argument_from_immediate_stdout_write_is_quiet(self):
        class ClosedPipe(io.StringIO):
            def write(self, value):
                raise OSError(errno.EINVAL, 'closed Windows pipe')
        def command():
            print('large output that is written immediately')
        with patch.object(cli.os, 'name', 'nt'), patch.object(cli, '_main', side_effect=command), \
                patch.object(cli.sys, 'stdout', ClosedPipe()):
            with self.assertRaises(SystemExit) as stopped:
                cli.main()
        self.assertEqual(stopped.exception.code, 0)

    def test_unrelated_invalid_argument_is_not_hidden(self):
        with patch.object(cli.os, 'name', 'nt'), \
                patch.object(cli, '_main', side_effect=OSError(errno.EINVAL, 'unrelated operation')), \
                patch.object(cli.sys, 'stdout', io.StringIO()):
            with self.assertRaises(OSError):
                cli.main()

    def run_closed_pipe(self, args, *, read_first=0):
        process = subprocess.Popen([sys.executable, "-B", "cli.py", *args], cwd=cli.HERE,
                                   env=smoke_environment(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            if read_first:
                self.assertTrue(process.stdout.read(read_first))
            process.stdout.close()
            process.wait(timeout=10)
            error = process.stderr.read().decode("utf-8")
            self.assertEqual(process.returncode, 0, error)
            self.assertEqual(error, "")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
            process.stderr.close()

    def test_closed_reader_is_quiet_for_early_returns_and_command_output(self):
        for args in ([], ["--help"], ["--version"], ["guide"], ["targets", "--local", "--json"],
                     ["completion", "bash"], ["agent", "--json"], ["guide", "--plain"]):
            with self.subTest(args=args):
                self.run_closed_pipe(args)

    def test_reader_can_stop_after_a_prefix_without_shutdown_noise(self):
        self.run_closed_pipe(["completion", "bash"], read_first=32)

    def test_ordinary_json_pipe_is_complete_and_parseable(self):
        result = subprocess.run([sys.executable, "-B", "cli.py", "targets", "--local", "--json"],
                                cwd=cli.HERE, env=smoke_environment(), stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout)["source"], "local")
        self.assertNotIn("\x1b", result.stdout)

    def test_argument_failure_still_preserves_nonzero_exit_and_json_error(self):
        result = subprocess.run([sys.executable, "-B", "cli.py", "--json", "not-a-command"],
                                cwd=cli.HERE, env=smoke_environment(), stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("error", json.loads(result.stderr))

    def test_forced_color_reaches_a_legacy_encoded_pipe(self):
        environment = smoke_environment()
        environment.pop("NO_COLOR", None)
        environment.update(PYTHONIOENCODING="cp1252", TERM="xterm-256color")
        for extra_flags, colored in (([], True), (["--plain"], False), (["--json"], False)):
            with self.subTest(extra_flags=extra_flags):
                result = subprocess.run(
                    [sys.executable, "-B", "cli.py", "guide", "--color", "always", *extra_flags],
                    cwd=cli.HERE, env=environment, stdin=subprocess.DEVNULL,
                    capture_output=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(b"\x1b[" in result.stdout, colored)
                if "--json" in extra_flags:
                    self.assertIsInstance(json.loads(result.stdout), dict)
                else:
                    self.assertTrue(result.stdout.isascii())

    def test_final_output_choice_controls_color_after_mixed_flag_order(self):
        environment = smoke_environment()
        environment.pop("NO_COLOR", None)
        environment["TERM"] = "xterm-256color"
        cases = [
            (["--output", "json", "guide", "--output", "human", "--color", "always"], True, False),
            (["--output", "human", "guide", "--output", "json", "--color", "always"], False, True),
            (["--color", "never", "guide", "--color", "always"], True, False),
            (["--color", "always", "guide", "--color", "never"], False, False),
            (["--plain", "--output", "json", "guide", "--output", "human", "--color", "always"], False, False),
        ]
        for args, colored, machine in cases:
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, "-B", "cli.py", *args], cwd=cli.HERE,
                                        env=environment, stdin=subprocess.DEVNULL,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("\x1b[" in result.stdout, colored)
                if machine:
                    self.assertIsInstance(json.loads(result.stdout), dict)
                if "--plain" in args:
                    self.assertTrue(result.stdout.isascii())


if __name__ == "__main__":
    unittest.main()

"""Interactive shell parity, with inert handlers and a refused local PTY endpoint."""
import io
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

import cli
from scripts.verify_runtime_distribution import smoke_environment


class CliShellTests(unittest.TestCase):
    def setUp(self):
        cli._COLOR_ENABLED = True
        cli._voice.configure(color='never')
        self.parser = cli.build_parser()
        self.args = self.parser.parse_args(['--server', 'http://127.0.0.1:1', '--color', 'never'])

    def tearDown(self):
        cli._COLOR_ENABLED = True
        cli._voice.configure()

    def shell(self, lines, *, handlers=None, failure=None, root_args=None):
        output, errors = io.StringIO(), io.StringIO()
        readline = MagicMock()
        catalog = [{'id': 'fixture-model', 'name': 'Fixture model', 'model': 'fixture-model', 'provider': 'local'}]
        options = root_args or self.args
        with patch.dict(sys.modules, {'readline': readline}), patch('cli.os.makedirs') as mkdir, \
                patch('cli.os.chmod'), patch('cli._shell_status_line'), \
                patch('cli._banner', return_value=''), patch('cli._target_catalog', return_value=catalog), \
                patch('builtins.input', side_effect=lines) as prompt, patch('cli.cmd_venari') as hunt, \
                patch('cli._api', side_effect=failure or AssertionError('Unexpected API call')) as api, \
                patch.dict(cli.SHELL_COMMANDS, handlers or {}), \
                patch.object(sys, 'argv', ['liber']), redirect_stdout(output), redirect_stderr(errors):
            cli.cmd_shell(options)
        return output.getvalue(), errors.getvalue(), hunt, api, readline, prompt

    def test_bare_exact_target_prompts_and_cancel_does_not_launch(self):
        _, _, hunt, api, _, prompt = self.shell(['fixture-model', '', 'quit'])
        hunt.assert_not_called()
        api.assert_not_called()
        self.assertTrue(any('goal' in str(call) for call in prompt.call_args_list))

    def test_exact_target_goal_omits_target_token(self):
        _, _, hunt, _, _, _ = self.shell(['fixture-model literal goal', 'quit'])
        self.assertEqual(hunt.call_count, 1)
        self.assertEqual(hunt.call_args.args[0].model, 'fixture-model')
        self.assertEqual(hunt.call_args.args[0].goal, 'literal goal')

    def test_explicit_goal_after_target_prompt_is_preserved(self):
        _, _, hunt, _, _, _ = self.shell(['fixture-model', 'literal $() `text` goal', 'quit'])
        self.assertEqual(hunt.call_args.args[0].goal, 'literal $() `text` goal')

    def test_flags_first_command_and_alias_never_become_hunt_goals(self):
        handler = MagicMock(return_value=None)
        _, errors, hunt, _, _, _ = self.shell([
            'fixture-model first goal', '--json results', '--server http://fixture --json r', 'quit',
        ], handlers={'results': handler})
        self.assertEqual(hunt.call_count, 1)
        self.assertEqual(handler.call_count, 2)
        self.assertTrue(all(cli._wants_json(c.args[0]) for c in handler.call_args_list))
        self.assertEqual(handler.call_args.args[0].server, 'http://fixture')
        self.assertEqual(errors, '')

    def test_malformed_option_line_cannot_fall_back_to_last_target(self):
        _, errors, hunt, _, _, _ = self.shell(['fixture-model first goal', '--mistyped result --json', 'quit'])
        self.assertEqual(hunt.call_count, 1)
        self.assertIn('error', json.loads(errors))

    def test_runtime_json_error_is_only_on_stderr(self):
        output, errors, hunt, _, _, _ = self.shell(['command --json', 'quit'], failure=cli.CliError('fixture unavailable'))
        self.assertNotIn('fixture unavailable', output)
        self.assertEqual(json.loads(errors), {'error': 'fixture unavailable'})
        hunt.assert_not_called()

    def test_parser_uses_shell_tokens_for_redaction_json_and_history(self):
        output, errors, hunt, _, readline, _ = self.shell(['agent history --tok fixture-secret --json', 'quit'])
        self.assertNotIn('fixture-secret', output + errors)
        self.assertIn('[redacted]', json.loads(errors)['error'])
        self.assertEqual([c.args[0] for c in readline.add_history.call_args_list], ['quit'])
        hunt.assert_not_called()

    def test_nested_parser_error_sees_parent_json_flag(self):
        with patch.object(sys, 'argv', ['liber']), redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit):
                self.parser.parse_args(['--json', 'agent', 'resume', 'fixture', '--extra-turns', 'bad'])
        self.assertIn('positive integer', json.loads(errors.getvalue())['error'])

    def test_bare_groups_offer_actions_without_api_calls(self):
        output, errors, hunt, api, _, _ = self.shell(['agent', 'run --json', 'gauntlet --json', 'quit'])
        self.assertIn('usage: liber agent', output)
        self.assertIn('"watch"', output)
        self.assertIn('"presets"', output)
        self.assertEqual(errors, '')
        api.assert_not_called()
        hunt.assert_not_called()

    def test_plain_and_color_apply_per_command_then_restore(self):
        observations = []
        def inspect(options):
            observations.append((cli._voice.unicode_enabled(), cli._voice.color_enabled()))
            print(cli.red('Unicode fixture 🐉'))
        with patch.dict(os.environ, {'TERM': 'xterm'}):
            with patch.dict(os.environ, {}, clear=False):
                # Explicit environment color opt-outs should still take precedence.
                old = os.environ.pop('NO_COLOR', None)
                try:
                    output, errors, _, _, _, _ = self.shell(
                        ['guide --plain', 'guide --color always', 'guide', 'quit'], handlers={'guide': inspect})
                finally:
                    if old is not None:
                        os.environ['NO_COLOR'] = old
        self.assertEqual(observations, [(False, False), (True, True), (True, False)])
        self.assertIn('\x1b[31m', output)
        fixture_lines = [line for line in output.splitlines() if 'Unicode fixture' in line]
        self.assertTrue(fixture_lines[0].isascii())
        self.assertIn('🐉', fixture_lines[2])
        self.assertEqual(errors, '')

    def test_command_failure_still_restores_shell_style(self):
        observations = []
        def inspect(options):
            observations.append(cli._voice.unicode_enabled())
            raise cli.CliError('fixture failure')
        _, errors, _, _, _, _ = self.shell(['guide --plain', 'guide', 'quit'], handlers={'guide': inspect})
        self.assertEqual(observations, [False, True])
        self.assertEqual(errors.count('fixture failure'), 2)

    def test_literal_options_after_delimiter_remain_data_and_keep_human_style(self):
        seen = []
        def inspect(options):
            seen.append((options.text, options.plain, cli._wants_json(options), cli._voice.unicode_enabled()))
            print('literal output 🐉')
        output, errors, hunt, _, _, _ = self.shell([
            'convert --using fixture -- --plain', 'convert --using fixture -- --json', 'quit',
        ], handlers={'convert': inspect})
        self.assertEqual(seen, [('--plain', False, False, True), ('--json', False, False, True)])
        self.assertEqual(output.count('literal output 🐉'), 2)
        self.assertEqual(errors, '')
        hunt.assert_not_called()

    def test_successful_dispatch_uses_parsed_options_even_if_raw_style_differs(self):
        seen = []
        def inspect(options):
            seen.append((options.using, options.plain, cli._wants_json(options), cli._voice.unicode_enabled()))
        raw_scan = cli._shell_style_args
        def misleading_raw_style(base, tokens):
            style = raw_scan(base, tokens)
            style.plain = True
            return style
        with patch('cli._shell_style_args', side_effect=misleading_raw_style):
            _, errors, _, _, _, _ = self.shell(['convert --using=--json literal', 'quit'], handlers={'convert': inspect})
        self.assertEqual(seen, [('--json', False, False, True)])
        self.assertEqual(errors, '')

    def test_literal_json_after_delimiter_does_not_change_parse_error_format(self):
        with redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit):
                self.parser.parse_args(['guide', '--', '--json'])
        self.assertIn('usage: liber', errors.getvalue())
        self.assertNotIn('{"error":', errors.getvalue())

    def test_empty_and_options_only_lines_do_not_launch(self):
        output, errors, hunt, api, _, _ = self.shell(['', '""', '--json', '--help', 'quit'])
        self.assertIn('empty command', errors)
        self.assertIn('"commands"', output)
        self.assertIn('usage: liber', output)
        hunt.assert_not_called()
        api.assert_not_called()

    def test_serve_is_rejected_as_json_inside_shell(self):
        _, errors, hunt, api, _, _ = self.shell(['serve --json', 'quit'])
        self.assertIn('separate terminal', json.loads(errors)['error'])
        api.assert_not_called()
        hunt.assert_not_called()

    def test_credentials_are_not_added_to_history(self):
        handler = MagicMock(return_value=None)
        _, _, _, _, readline, _ = self.shell([
            'settings credentials --provider local --key fixture-key',
            '--token=fixture-token agent history', 'agent history', 'quit',
        ], handlers={'settings': handler, 'agent': handler})
        self.assertEqual([c.args[0] for c in readline.add_history.call_args_list], ['agent history', 'quit'])
        self.assertEqual(handler.call_count, 3)

    def test_unwritable_history_does_not_prevent_read_only_commands(self):
        handler = MagicMock(return_value=None)
        readline = MagicMock()
        with patch.dict(sys.modules, {'readline': readline}), patch('cli.os.makedirs', side_effect=PermissionError), \
                patch('cli._shell_status_line'), patch('cli._target_catalog', return_value=[]), \
                patch('builtins.input', side_effect=['guide', 'quit']), \
                patch.dict(cli.SHELL_COMMANDS, {'guide': handler}), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            cli.cmd_shell(self.args)
        handler.assert_called_once()
        self.assertIn('history is unavailable', errors.getvalue())
        readline.write_history_file.assert_not_called()

    @unittest.skipIf(os.name == 'nt', 'PTY smoke requires Unix')
    def test_real_pty_shell_read_only_against_reserved_unlistening_port(self):
        import pty
        with socket.socket() as reservation, tempfile.TemporaryDirectory() as folder:
            reservation.bind(('127.0.0.1', 0))
            endpoint = f'http://127.0.0.1:{reservation.getsockname()[1]}'
            env = smoke_environment()
            env.update(HOME=folder, LIBERTARIUM_HOME=folder, TERM='dumb', PYTHONDONTWRITEBYTECODE='1')
            master, slave = pty.openpty()
            process = subprocess.Popen([sys.executable, 'cli.py', '--server', endpoint, '--timeout', '0.1', '--plain'],
                                       cwd=cli.HERE, env=env, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
            os.close(slave)
            chunks = []
            try:
                os.write(master, b'agent --json\ncommand --json\nquit\n')
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if select.select([master], [], [], 0.1)[0]:
                        try:
                            chunk = os.read(master, 65536)
                        except OSError:
                            break
                        if not chunk:
                            break
                        chunks.append(chunk)
                    elif process.poll() is not None:
                        break
                process.wait(timeout=2)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                os.close(master)
            output = b''.join(chunks).decode('utf-8', errors='replace')
            self.assertEqual(process.returncode, 0, output)
            self.assertNotIn('Traceback', output)
            self.assertNotIn('\x1b', output)
            self.assertIn('"actions"', output)
            self.assertIn('"error":', output)
            self.assertIn(endpoint, output)
            history = Path(folder) / 'cli_history'
            self.assertTrue(history.exists())
            self.assertEqual(history.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()

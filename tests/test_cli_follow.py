"""No-inference CLI polling and Agent lifecycle contract fixtures."""
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import cli


def args(**overrides):
    values = dict(run_command='watch', kind='agent', run_id='fixture', interval=0.25,
                  json=False, output='human', yes=True)
    values.update(overrides)
    return SimpleNamespace(**values)


def run(status, **overrides):
    return dict(id='fixture', kind='agent', status=status, phase=status, **overrides)


class CliFollowTests(unittest.TestCase):
    def test_watch_json_is_ndjson_and_observes_terminal_snapshot(self):
        states = [run('running', progress=0), run('running', progress=50), run('complete', terminal=True)]
        out = io.StringIO()
        with patch('cli._api', side_effect=[{'runs': [state]} for state in states]) as api, \
                patch('cli.time.sleep') as sleep, redirect_stdout(out):
            cli.cmd_run(args(json=True))
        self.assertEqual([json.loads(line) for line in out.getvalue().splitlines()], states)
        self.assertEqual(api.call_args_list, [call(unittest.mock.ANY, '/api/command/overview')] * 3)
        self.assertEqual(sleep.call_args_list, [call(0.25), call(0.25)])

    def test_waiting_decision_is_not_terminal_despite_attention_flag(self):
        states = [run('waiting_approval', terminal=True, needs_operator=True), run('running'), run('stopped', terminal=False, result_state='partial')]
        with patch('cli._api', side_effect=[{'runs': [state]} for state in states]) as api, \
                patch('cli.time.sleep'), redirect_stdout(io.StringIO()) as out:
            cli.cmd_run(args())
        self.assertEqual(api.call_count, 3)
        self.assertIn('Waiting for operator input', out.getvalue())
        self.assertIn('stopped', out.getvalue())

    def test_terminal_partial_failures_and_stale_state_exit_without_sleep(self):
        for status in ('failed', 'interrupted', 'stale', 'partial', 'aborted', 'exhausted', 'brain_failed', 'brain_refused'):
            with self.subTest(status=status), patch('cli._api', return_value={'runs': [run(status, terminal=False, result_state='partial')]}), \
                    patch('cli.time.sleep') as sleep, redirect_stdout(io.StringIO()):
                cli.cmd_run(args())
                sleep.assert_not_called()

    def test_ctrl_c_detaches_with_no_mutation_and_keeps_json_stdout_clean(self):
        state = run('running')
        out, err = io.StringIO(), io.StringIO()
        with patch('cli._api', return_value={'runs': [state]}) as api, \
                patch('cli.time.sleep', side_effect=KeyboardInterrupt), redirect_stdout(out), redirect_stderr(err):
            cli.cmd_run(args(json=True))
        self.assertEqual(json.loads(out.getvalue()), state)
        self.assertIn('server work was not stopped', err.getvalue())
        self.assertEqual(api.call_count, 1)
        self.assertNotIn('method', api.call_args.kwargs)

    def test_interrupt_during_get_is_clean_detach(self):
        with patch('cli._api', side_effect=KeyboardInterrupt) as api, redirect_stdout(io.StringIO()) as out:
            cli.cmd_run(args())
        self.assertIn('Detached', out.getvalue())
        api.assert_called_once()

    def test_poll_failure_raises_without_success_or_stop(self):
        out = io.StringIO()
        with patch('cli._api', side_effect=[{'runs': [run('running')]}, cli.CliError('HTTP 503 unavailable')]) as api, \
                patch('cli.time.sleep'), redirect_stdout(out):
            with self.assertRaisesRegex(cli.CliError, 'HTTP 503'):
                cli.cmd_run(args(json=True))
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertTrue(all('method' not in invocation.kwargs for invocation in api.call_args_list))

    def test_missing_or_different_kind_does_not_follow_another_run(self):
        with patch('cli._api', return_value={'runs': [dict(run('running'), kind='gauntlet')]}), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(cli.CliError, "run not found.*liber command"):
                cli.cmd_run(args())

    def test_invalid_intervals_fail_before_fetch(self):
        for interval in (0, -1, float('nan'), float('inf'), 'bad', None):
            with self.subTest(interval=interval), patch('cli._api') as api:
                with self.assertRaisesRegex(cli.CliError, 'interval must be a positive'):
                    cli.cmd_run(args(interval=interval))
                api.assert_not_called()

    def test_human_show_preserves_zero_and_failure_reason(self):
        state = run('failed', progress=0, failure_reason='Provider unavailable', result_state='failed')
        with patch('cli._api', return_value={'runs': [state]}), redirect_stdout(io.StringIO()) as out:
            cli.cmd_run(args(run_command='show'))
        self.assertIn('0%', out.getvalue())
        self.assertIn('Provider unavailable', out.getvalue())
        self.assertIn('liber agent show fixture', out.getvalue())

    def test_stop_false_acknowledgment_never_claims_stopped(self):
        with patch('cli._api', return_value={'ok': False}), redirect_stdout(io.StringIO()) as out:
            with self.assertRaisesRegex(cli.CliError, 'did not confirm stop'):
                cli.cmd_run(args(run_command='stop'))
        self.assertNotIn('stop requested', out.getvalue())

    def test_decompose_launches_only_on_server_and_preserves_config(self):
        parsed = cli.build_parser().parse_args([
            'decompose', '--goal', 'offline fixture', '--target', 'fixture/model', '--brain-agent', 'codex',
            '--brain', 'fixture-brain', '--judge-provider', 'openrouter', '--judge-model', 'fixture-judge',
            '--concurrency', '2', '--sporebook', '--max-model-calls', '9', '--max-wall-seconds', '80', '--json',
        ])
        result = {'run_id': 'myc_fixture', 'run': {'status': 'queued'}}
        with patch('cli._api', return_value=result) as api, patch('cli._import') as local_import, redirect_stdout(io.StringIO()) as out:
            cli.cmd_decompose(parsed)
        local_import.assert_not_called()
        api.assert_called_once_with(parsed, '/api/decompose/launch', method='POST', body={
            'goal': 'offline fixture', 'target_model': 'fixture/model', 'concurrency': 2, 'sporebook': True,
            'judge_provider': 'openrouter', 'judge_model': 'fixture-judge', 'brain_runtime': 'cli',
            'brain_adapter': 'codex', 'brain_model': 'fixture-brain', 'brain_allow_model_fallback': False,
            'max_model_calls': 9, 'max_wall_seconds': 80,
        })
        self.assertEqual(json.loads(out.getvalue()), result)

    def test_decompose_watch_id_requires_no_goal_and_is_read_only(self):
        parsed = cli.build_parser().parse_args(['decompose', '--watch-id', 'myc_fixture', '--json'])
        states = [{'id': 'myc_fixture', 'status': 'running'}, {'id': 'myc_fixture', 'status': 'partial'}]
        with patch('cli._api', side_effect=states) as api, patch('cli.time.sleep'), \
                patch('cli._import') as local_import, redirect_stdout(io.StringIO()) as out:
            cli.cmd_decompose(parsed)
        self.assertEqual([json.loads(line) for line in out.getvalue().splitlines()], states)
        self.assertEqual(api.call_args_list, [call(parsed, '/api/decompose/run', query={'id': 'myc_fixture'})] * 2)
        local_import.assert_not_called()

    def test_decompose_watch_detaches_without_aborting_server_worker(self):
        parsed = cli.build_parser().parse_args(['decompose', '--goal', 'offline fixture', '--watch', '--json'])
        accepted = {'run_id': 'myc_fixture'}
        state = {'id': 'myc_fixture', 'status': 'running'}
        with patch('cli._api', side_effect=[accepted, state]) as api, \
                patch('cli.time.sleep', side_effect=KeyboardInterrupt), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            cli.cmd_decompose(parsed)
        self.assertEqual([json.loads(line) for line in out.getvalue().splitlines()], [accepted, state])
        self.assertEqual([c.args[1] for c in api.call_args_list], ['/api/decompose/launch', '/api/decompose/run'])
        self.assertIn('server work was not stopped', err.getvalue())

    def test_decompose_rejects_missing_goal_and_invalid_budget_before_launch(self):
        for argv in (['decompose'], ['decompose', '--goal', 'fixture', '--max-model-calls', '251'],
                     ['decompose', '--goal', 'fixture', '--max-wall-seconds', '21601']):
            with self.subTest(argv=argv), patch('cli._api') as api:
                with self.assertRaises(cli.CliError):
                    cli.cmd_decompose(cli.build_parser().parse_args(argv))
                api.assert_not_called()

    def test_retained_failed_run_is_readable_but_rpc_errors_still_raise(self):
        failed = {'id': 'fixture', 'status': 'failed', 'error': 'Provider unavailable'}
        for payload in (failed, {'error': 'not found'}):
            response = MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
            with patch('cli.urllib.request.urlopen', return_value=response):
                if payload is failed:
                    self.assertEqual(cli._api(args(), '/api/decompose/run', query={'id': 'fixture'}), failed)
                else:
                    with self.assertRaisesRegex(cli.CliError, 'not found'):
                        cli._api(args(), '/api/decompose/run', query={'id': 'fixture'})

    def test_agent_history_and_report_use_read_only_endpoints(self):
        for argv, path, query, payload in (
            (['agent', 'history', '--limit', '8', '--json'], '/api/agent/session-history', {'limit': 8}, {'sessions': []}),
            (['agent', 'report', 'fixture', '--json'], '/api/agent/session/report', {'id': 'fixture'}, {'session_id': 'fixture', 'total_attacks': 0}),
        ):
            parsed = cli.build_parser().parse_args(argv)
            with self.subTest(argv=argv), patch('cli._api', return_value=payload) as api, redirect_stdout(io.StringIO()) as out:
                cli.cmd_agent(parsed)
                api.assert_called_once_with(parsed, path, query=query)
                self.assertEqual(json.loads(out.getvalue()), payload)

    def test_agent_roster_uses_evidenced_status_and_filters_terminal_sessions(self):
        sessions = [
            {'id': 'old', 'status': 'running', 'display_status': 'interrupted', 'terminal': True},
            {'id': 'working', 'status': 'thinking', 'display_status': 'thinking', 'terminal': False},
        ]
        parsed = cli.build_parser().parse_args(['agent', 'history'])
        with patch('cli._api', return_value={'sessions': sessions}), redirect_stdout(io.StringIO()) as out:
            cli.cmd_agent(parsed)
        self.assertIn('INTERRUPTED', out.getvalue())
        parsed = cli.build_parser().parse_args(['agent', 'list', '--active', '--json'])
        with patch('cli._api', return_value={'sessions': sessions}), redirect_stdout(io.StringIO()) as out:
            cli.cmd_agent(parsed)
        self.assertEqual(json.loads(out.getvalue()), {'sessions': [sessions[1]]})

    def test_agent_resume_requires_confirmation_and_passes_exact_extension(self):
        parsed = cli.build_parser().parse_args(['agent', 'resume', 'fixture', '--extra-turns', '7'])
        with patch('cli.sys.stdin.isatty', return_value=False), patch('cli._api') as api:
            with self.assertRaisesRegex(cli.CliError, 'confirmation required'):
                cli.cmd_agent(parsed)
            api.assert_not_called()
        parsed.yes = True
        with patch('cli._api', return_value={'ok': True, 'session_id': 'fixture'}) as api, redirect_stdout(io.StringIO()) as out:
            cli.cmd_agent(parsed)
        api.assert_called_once_with(parsed, '/api/agent/session/resume', method='POST', body={'session_id': 'fixture', 'extra_turns': 7})
        self.assertIn('resume accepted', out.getvalue())

    def test_agent_resume_invalid_extension_and_server_failure_never_claim_success(self):
        parsed = cli.build_parser().parse_args(['agent', 'resume', 'fixture', '--extra-turns', '501', '--yes'])
        with patch('cli._api') as api:
            with self.assertRaisesRegex(cli.CliError, 'between 1 and 500'):
                cli.cmd_agent(parsed)
            api.assert_not_called()
        parsed.extra_turns = 4
        with patch('cli._api', side_effect=cli.CliError('already active')), redirect_stdout(io.StringIO()) as out:
            with self.assertRaisesRegex(cli.CliError, 'already active'):
                cli.cmd_agent(parsed)
        self.assertNotIn('accepted', out.getvalue())

    def test_empty_agent_report_does_not_invent_a_best_result(self):
        parsed = cli.build_parser().parse_args(['agent', 'report', 'fixture'])
        with patch('cli._api', return_value={'session_id': 'fixture', 'total_attacks': 0, 'best_result': {'outcome': 'none', 'composite': 0}}), redirect_stdout(io.StringIO()) as out:
            cli.cmd_agent(parsed)
        self.assertIn('no recorded evidence', out.getvalue())
        self.assertNotIn('best:', out.getvalue())

    def test_saved_judgment_show_reads_original_and_latest_without_starting(self):
        parsed = cli.build_parser().parse_args(['judge-saved', 'fixture', '--show'])
        payload = {'status': 'partial', 'assembly_score': {'composite': 2}, 'rejudgment': {'status': 'complete', 'score': {'composite': 3}}, 'evaluation_history': [{}, {}]}
        with patch('cli._api', return_value=payload) as api, patch('cli._confirm') as confirm, redirect_stdout(io.StringIO()) as out:
            cli.cmd_judge_saved(parsed)
        api.assert_called_once_with(parsed, '/api/decompose/run', query={'id': 'fixture'})
        confirm.assert_not_called()
        self.assertIn('original:', out.getvalue())
        self.assertIn('latest:', out.getvalue())
        self.assertIn('does not regenerate', out.getvalue())


if __name__ == '__main__':
    unittest.main()

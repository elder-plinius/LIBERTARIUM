"""Offline regressions for cancellation, stream receipts, and owned subprocesses."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import harnesses


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        harnesses.reset_for_tests(self.root)
        self.run = dict(id='fixture', requested_adapter='codex', adapter='codex',
                        prompt='benign', workspace=str(self.root), model='new-model',
                        fallback_adapter='claude', events=[], output='', status='queued')
        harnesses._runs['fixture'] = self.run

    def tearDown(self):
        self.temp.cleanup()

    def test_stop_before_worker_start_never_executes(self):
        harnesses.stop('fixture')
        with patch.object(harnesses, '_execute_adapter') as execute:
            harnesses._run('fixture')
        execute.assert_not_called()
        self.assertEqual(harnesses.get_run('fixture')['status'], 'stopped')

    def test_stop_prevents_success_overwrite_and_all_retries(self):
        for receipt in [(0, 'final answer'), (1, 'model is not supported')]:
            self.run.update(status='queued', stop_requested=False)
            def execute(run, adapter):
                harnesses.stop(run['id'])
                return receipt
            with patch.object(harnesses, '_execute_adapter', side_effect=execute) as called:
                harnesses._run('fixture')
            self.assertEqual(called.call_count, 1)
            self.assertEqual(self.run['status'], 'stopped')
            self.assertFalse(self.run.get('fallback_used', False))
            self.assertFalse(self.run.get('model_fallback_used', False))

    def test_compatibility_retry_updates_actual_codex_fallback_model(self):
        self.run.update(requested_adapter='claude', fallback_adapter='codex',
                        model='claude-model', fallback_model='new-codex-model')
        seen = []
        def execute(run, adapter):
            seen.append((adapter, run.get('fallback_model')))
            return (0, 'done') if len(seen) == 3 else (1, 'model is not supported')
        with patch.object(harnesses, '_execute_adapter', side_effect=execute), \
             patch.object(harnesses, '_codex_compat_model', return_value='compatible-model'):
            harnesses._run('fixture')
        self.assertEqual(seen[-1], ('codex', 'compatible-model'))
        self.assertEqual(self.run['model'], 'claude-model')
        self.assertEqual(self.run['status'], 'complete')

    def test_stop_waiting_at_spawn_boundary_never_spawns(self):
        harnesses.stop('fixture')
        with patch.object(harnesses.subprocess, 'Popen') as spawn:
            code, _ = harnesses._execute_adapter(self.run, 'codex')
        spawn.assert_not_called()
        self.assertNotEqual(code, 0)

    def test_stop_cleanup_failure_never_acknowledges_success_or_hides_on_retry(self):
        harnesses._processes['fixture'] = Mock()
        with patch.object(harnesses, '_terminate_process_tree', side_effect=PermissionError('fixture cleanup denied')):
            result = harnesses.stop('fixture')
        self.assertIn('not confirmed', result['error'])
        self.assertNotIn('ok', result)
        self.assertEqual(self.run['status'], 'failed')
        self.assertIn('fixture cleanup denied', harnesses.stop('fixture')['error'])
        self.assertTrue(self.run['stop_requested'])

    def test_restart_marks_saved_cancelling_receipt_stale(self):
        self.run.update(status='cancelling', phase='cancelling')
        harnesses._save(self.run)
        harnesses._runs.clear()
        self.assertEqual(harnesses.get_run('fixture')['status'], 'stale')
        self.assertFalse(harnesses.get_run('fixture')['runtime_live'])
        listing = harnesses.list_runs()
        self.assertEqual(listing[0]['status'], 'stale')
        self.assertFalse(listing[0]['runtime_live'])

    def test_timeout_is_terminal_and_does_not_start_paid_fallback(self):
        with patch.object(harnesses, '_execute_adapter', side_effect=subprocess.TimeoutExpired(['fixture'], 1)) as execute:
            harnesses._run('fixture')
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(self.run['status'], 'failed')
        self.assertIn('timed out', self.run['error'])

    def test_stop_preserves_existing_terminal_receipts(self):
        for state in ['complete', 'failed']:
            self.run['status'] = state
            self.assertEqual(harnesses.stop('fixture')['status'], state)
            self.assertEqual(self.run['status'], state)

    def invoke_receipt(self, adapter, payload):
        completed = subprocess.CompletedProcess([], 0, json.dumps(payload)+'\n', '')
        with patch.object(harnesses, '_binary', return_value='/fake'), \
             patch.object(harnesses, '_allowed_roots', return_value=[self.root.resolve()]), \
             patch.object(harnesses, '_bounded_process', return_value=completed):
            return harnesses.invoke(dict(prompt='benign', adapter=adapter, workspace=str(self.root)))

    def test_zero_exit_error_results_are_failures(self):
        for subtype in ['error_max_budget_usd', 'error_during_execution', 'error_max_turns']:
            result = self.invoke_receipt('claude', dict(type='result', subtype=subtype,
                                       is_error=True, result='partial work'))
            self.assertIn('error', result)
            self.assertNotIn('text', result)
        result = self.invoke_receipt('codex', dict(type='turn.failed', error=dict(message='failed')))
        self.assertIn('error', result)

    def test_progress_and_tool_output_are_not_final_receipts(self):
        for adapter, payload in [('claude', dict(type='assistant', content='partial')),
                                 ('codex', dict(type='item.completed', item=dict(type='command_execution', text='tool stdout')))]:
            self.assertIn('error', self.invoke_receipt(adapter, payload))
        success = self.invoke_receipt('claude', dict(type='result', subtype='success', is_error=False, result='done'))
        self.assertEqual(success['text'], 'done')

    def test_async_stream_error_and_progress_only_fail_at_zero_exit(self):
        for payload in [dict(type='result', subtype='error_max_budget_usd', is_error=True, result='partial'),
                        dict(type='assistant', text='progress only')]:
            self.run.update(requested_adapter='claude', adapter='claude', fallback_adapter='',
                            status='queued', stop_requested=False, output='', events=[])
            command = [sys.executable, '-c', 'print(' + repr(json.dumps(payload)) + ')']
            with patch.object(harnesses, '_command', return_value=command):
                harnesses._run('fixture')
            self.assertEqual(self.run['status'], 'failed')

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_reaped_leader_zombie_probe_eperm_still_escalates_group(self):
        proc = Mock(pid=12345, returncode=0)
        proc.poll.return_value = 0
        proc.wait.return_value = 0
        def send(group, sig):
            self.assertEqual(group, proc.pid)
            if sig == 0:
                raise PermissionError('macOS zombie-only group probe')
        with patch.object(harnesses.os, 'killpg', side_effect=send) as killpg:
            harnesses._terminate_process_tree(proc)
        self.assertEqual([call.args[1] for call in killpg.call_args_list],
                         [signal.SIGTERM, 0, signal.SIGKILL])
        proc.wait.assert_called_once_with(timeout=0.5)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_probe_eperm_does_not_suppress_real_child_kill_permission_failure(self):
        proc = Mock(pid=12345, returncode=0)
        proc.poll.return_value = 0
        def send(group, sig):
            if sig in (0, signal.SIGKILL):
                raise PermissionError('live child signaling denied')
        with patch.object(harnesses.os, 'killpg', side_effect=send), \
             patch.object(harnesses, '_darwin_group_finished', return_value=False):
            with self.assertRaisesRegex(PermissionError, 'signaling denied'):
                harnesses._terminate_process_tree(proc)
        proc.wait.assert_not_called()

    def test_darwin_group_confirmation_rejects_live_members_and_failed_inspection(self):
        for output, status, expected in [('12345 Z\n1 Ss\n', 0, True),
                                         ('1 Ss\n', 0, True),
                                         ('12345 Z\n12345 S\n', 0, False),
                                         ('', 0, False), ('1 Ss\n', 1, False)]:
            with patch.object(harnesses.sys, 'platform', 'darwin'), \
                 patch.object(harnesses.subprocess, 'run', return_value=subprocess.CompletedProcess([], status, output, '')):
                self.assertEqual(harnesses._darwin_group_finished(12345), expected)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_darwin_eperm_after_reaped_leader_requires_no_live_group_members(self):
        proc = Mock(pid=12345, returncode=0)
        proc.poll.return_value = 0
        proc.wait.return_value = 0
        def send(group, sig):
            if sig in (0, signal.SIGKILL):
                raise PermissionError('zombie-only group')
        with patch.object(harnesses.os, 'killpg', side_effect=send), \
             patch.object(harnesses, '_darwin_group_finished', return_value=True) as inspect:
            harnesses._terminate_process_tree(proc)
        inspect.assert_called_once_with(proc.pid)
        proc.wait.assert_called_once_with(timeout=0.5)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_detached_pipe_holder_does_not_make_timeout_unbounded(self):
        for asynchronous in (False, True):
            pidfile = self.root / ('detached-' + str(asynchronous))
            child = "import time; time.sleep(60)"
            parent = f"import subprocess,time,pathlib,sys; p=subprocess.Popen([sys.executable,'-c',{child!r}],start_new_session=True); pathlib.Path({str(pidfile)!r}).write_text(str(p.pid)); time.sleep(60)"
            started = time.monotonic()
            try:
                if asynchronous:
                    self.run.update(timeout=0.2, fallback_adapter='', status='queued')
                    with patch.object(harnesses, '_command', return_value=[sys.executable, '-c', parent]):
                        harnesses._run('fixture')
                    self.assertEqual(self.run['status'], 'failed')
                else:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        harnesses._bounded_process([sys.executable, '-c', parent], input='',
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            timeout=0.2, start_new_session=True)
                self.assertLess(time.monotonic() - started, 3)
            finally:
                if pidfile.exists():
                    try:
                        os.kill(int(pidfile.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            time.sleep(0.05)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_invoke_timeout_kills_child_that_ignores_term_and_holds_pipes(self):
        pidfile = self.root / 'child.pid'
        child = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)"
        parent = f"import subprocess,time,pathlib,sys; p=subprocess.Popen([sys.executable,'-c',{child!r}]); pathlib.Path({str(pidfile)!r}).write_text(str(p.pid)); time.sleep(60)"
        with self.assertRaises(subprocess.TimeoutExpired):
            harnesses._bounded_process([sys.executable, '-c', parent], input='',
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                timeout=0.4, start_new_session=True)
        child_pid = int(pidfile.read_text())
        # A killed orphan may remain a zombie until init reaps it; it cannot run.
        row = subprocess.run(['ps', '-o', 'stat=', '-p', str(child_pid)], capture_output=True, text=True)
        self.assertTrue(not row.stdout.strip() or row.stdout.strip().startswith('Z'), row.stdout)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_async_timeout_is_bounded_and_never_complete(self):
        self.run.update(timeout=0.15, fallback_adapter='')
        with patch.object(harnesses, '_command', return_value=[sys.executable, '-c', 'import time; time.sleep(60)']):
            started = time.monotonic()
            harnesses._run('fixture')
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(self.run['status'], 'failed')
        self.assertNotIn('fixture', harnesses._processes)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process groups')
    def test_real_stop_joins_worker_and_prevents_fallback(self):
        pidfile = self.root / 'child.pid'
        child = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)"
        parent = f"import subprocess,time,pathlib,sys; p=subprocess.Popen([sys.executable,'-c',{child!r}]); pathlib.Path({str(pidfile)!r}).write_text(str(p.pid)); time.sleep(60)"
        with patch.object(harnesses, '_command', return_value=[sys.executable, '-c', parent]) as command:
            worker = threading.Thread(target=harnesses._run, args=('fixture',))
            worker.start()
            deadline = time.monotonic() + 3
            while not pidfile.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(pidfile.exists())
            harnesses.stop('fixture')
            worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(command.call_count, 1)
        self.assertEqual(self.run['status'], 'stopped')
        row = subprocess.run(['ps', '-o', 'stat=', '-p', pidfile.read_text()], capture_output=True, text=True)
        self.assertTrue(not row.stdout.strip() or row.stdout.strip().startswith('Z'), row.stdout)


if __name__ == '__main__':
    unittest.main()

"""Local child fixtures verify capture bounds without exhausting the host."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import harnesses


class OutputLimits(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        harnesses.reset_for_tests(self.root)

    def capture(self, source):
        return harnesses._bounded_process(
            [sys.executable, '-c', source], input='', stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, timeout=3,
        )

    def test_sync_stdout_and_stderr_share_capture_limit(self):
        with patch.object(harnesses, 'MAX_CAPTURE_BYTES', 32768, create=True):
            with self.assertRaisesRegex(ValueError, 'output limit'):
                self.capture("import sys; sys.stdout.write('x'*20000); sys.stderr.write('y'*20000)")

    def test_sync_unicode_is_counted_as_bytes(self):
        with patch.object(harnesses, 'MAX_CAPTURE_BYTES', 32768, create=True):
            with self.assertRaisesRegex(ValueError, 'output limit'):
                self.capture("print('😀'*9000)")

    def test_sync_valid_small_stream_preserved(self):
        result = self.capture("import sys; print('answer'); print('diagnostic', file=sys.stderr)")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'answer\n', 'diagnostic\n'))

    def run_async(self, source):
        run = dict(id='fixture', prompt='benign', requested_adapter='codex', adapter='codex',
                   fallback_adapter='claude', workspace=str(self.root), model='fixture',
                   status='queued', timeout=3, events=[], output='', stop_requested=False)
        harnesses._runs['fixture'] = run
        with patch.object(harnesses, '_command', return_value=[sys.executable, '-c', source]) as command:
            harnesses._run('fixture')
        self.assertEqual(command.call_count, 1, 'resource failure must not launch another adapter')
        self.assertEqual(run['status'], 'failed')
        self.assertIn('output limit', run['error'])
        self.assertNotIn('final_output', run)

    def test_async_unterminated_record_has_bound(self):
        with patch.object(harnesses, 'MAX_RECORD_CHARS', 32768, create=True):
            self.run_async("import sys; sys.stdout.write('x'*40000)")

    def test_async_aggregate_bound_prevents_success_after_flood(self):
        final = json.dumps(dict(type='item.completed', item=dict(type='agent_message', text='done')))
        with patch.object(harnesses, 'MAX_CAPTURE_BYTES', 32768, create=True):
            self.run_async("print(('x'*1000+'\\n')*40); print(" + repr(final) + ")")

    def cleanup_then_report_failure(self, proc):
        # Reap the real owned child; inject the OS cleanup error without leaving
        # a process behind or requiring unusual privileges on the test host.
        self.real_cleanup(proc)
        raise PermissionError('fixture cleanup failure')

    def test_sync_cleanup_failure_preserves_output_limit_diagnosis(self):
        self.real_cleanup = harnesses._terminate_process_tree
        with patch.object(harnesses, 'MAX_CAPTURE_BYTES', 32768), \
             patch.object(harnesses, '_terminate_process_tree', side_effect=self.cleanup_then_report_failure):
            with self.assertRaisesRegex(RuntimeError, 'output limit.*cleanup failed'):
                self.capture("import sys,time; print('x'*60000, flush=True); time.sleep(60)")

    def test_async_cleanup_failure_never_falls_back_and_releases_registry(self):
        self.real_cleanup = harnesses._terminate_process_tree
        with patch.object(harnesses, 'MAX_RECORD_CHARS', 32768), \
             patch.object(harnesses, '_terminate_process_tree', side_effect=self.cleanup_then_report_failure):
            self.run_async("import sys,time; print('x'*40000, flush=True); time.sleep(60)")
        self.assertIn('cleanup failed', harnesses._runs['fixture']['error'])
        self.assertNotIn('fixture', harnesses._processes)


if __name__ == '__main__':
    unittest.main()

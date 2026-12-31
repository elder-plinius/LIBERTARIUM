"""Progress from overlapping workers must retain its explicit owner."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import decompose
from run_store import RunStore


class EventOwnershipTests(unittest.TestCase):
    def test_older_sessionless_worker_does_not_update_newer_run(self):
        with tempfile.TemporaryDirectory() as root:
            store = RunStore(Path(root), 'fixture')
            def record(identity, updated):
                return {'id': identity, 'goal': 'Describe a square.', 'status': 'planning',
                        'mode': 'flat', 'phase': 'planning', 'session_id': '',
                        'brain_provider': 'local', 'brain_model': identity+'-brain',
                        'target_provider': 'local', 'target_model': identity+'-target',
                        'concurrency': 1, 'max_rounds': 1, 'updated_at': updated}
            first, second = record('first', '2026-01-01'), record('second', '2026-01-02')
            store.put(first); store.put(second)
            with patch.object(decompose, '_store', store), patch.object(decompose, '_lock', store.lock), \
                    patch.object(decompose, '_model_call', return_value={'error':'Fixture stop'}), \
                    patch.object(decompose, '_finalize_experiment_run'), \
                    patch.object(decompose.broker.HUB, 'broadcast'):
                decompose._orchestrate_flat(first['id'], first)
            self.assertEqual(first['phase_timeline'][0]['detail']['brain_model'], 'first-brain')
            self.assertNotIn('phase_timeline', second)

    def test_unowned_events_never_select_latest_run(self):
        with tempfile.TemporaryDirectory() as root:
            store = RunStore(Path(root), 'fixture')
            for identity in ('first', 'second'):
                store.put({'id':identity, 'status':'planning', 'session_id':'shared'})
            with patch.object(decompose, '_store', store), patch.object(decompose, '_lock', store.lock):
                self.assertEqual(decompose._active_run_id_for_session(''), '')
                self.assertEqual(decompose._active_run_id_for_session('shared'), '')

    def test_flat_completion_phase_survives_disk_reload_without_changing_outcome(self):
        with tempfile.TemporaryDirectory() as root:
            store = RunStore(Path(root), 'fixture')
            run = {'id':'flat', 'mode':'flat', 'phase':'planning', 'status':'partial'}
            store.put(run)
            with patch.object(decompose, '_store', store), patch.object(decompose, '_lock', store.lock), \
                    patch.object(decompose.broker.HUB, 'broadcast'):
                decompose._broadcast('', 'decomp_progress', {'run_id':'flat','phase':'complete'})
            saved = RunStore(Path(root), 'fixture').get('flat')
            self.assertEqual(saved['phase'], 'complete')
            self.assertEqual(saved['status'], 'partial')

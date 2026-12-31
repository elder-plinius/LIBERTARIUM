"""Review decisions fail closed across the canonical engine, facade, and HTTP."""
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import decompose
import mycelium_records
import server
from myc3l1vm import api
from run_store import RunStore


class ReviewValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = RunStore(Path(self.temp.name), 'fixture')
        for owner, name, value in ((decompose, '_store', self.store), (decompose, '_lock', self.store.lock),
                                   (decompose, '_active_judgments', set()),
                                   (decompose.broker.HUB, 'broadcast', Mock())):
            p = patch.object(owner, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.run = {'id': 'fixture-review', 'status': 'partial', 'goal': 'Describe a blue square.',
                    'assembly': 'A blue square.', 'review': None, 'started_at': '2026-09-22T00:00:00Z',
                    'ended_at': '2026-09-22T00:01:00Z', 'budget': {'max_model_calls': 3, 'calls_used': 2}}
        self.store.put(self.run)
        self.store.save(self.run)

    def handler(self, body):
        handler = object.__new__(server.LibertariumHandler)
        raw = json.dumps(body).encode()
        handler.path = '/api/decompose/review'
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", 'Content-Length': str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler._check_auth = Mock(return_value=True)
        handler._json = Mock()
        return handler

    def test_invalid_decisions_do_not_mutate_engine_or_facade_state(self):
        original = copy.deepcopy(self.run)
        invalid = [None, [], 'disclose', {}, {'decision': ''}, {'decision': 'not-a-decision'},
                   {'decision': 'quarantine'}, {'decision': None}, {'decision': False},
                   {'decision': 1}, {'decision': []}, {'decision': {}},
                   {'decision': 'disclose', 'notes': None}, {'decision': 'disclose', 'notes': []}]
        for operation in (decompose.review, api.review):
            for body in invalid:
                with self.subTest(operation=operation.__module__, body=body):
                    self.assertIn('error', operation(self.run['id'], body))
                    self.assertEqual(self.store.get(self.run['id']), original)
                    self.assertFalse(mycelium_records.is_released(self.store.get(self.run['id'])))
        decompose.broker.HUB.broadcast.assert_not_called()

    def test_http_rejects_invalid_decisions_before_mutation(self):
        original = copy.deepcopy(self.run)
        for decision in (None, '', 'unknown', 'quarantine', False, 1, [], {}):
            with self.subTest(decision=decision):
                handler = self.handler({'run_id': self.run['id'], 'decision': decision})
                handler.do_POST()
                payload, status = handler._json.call_args.args
                self.assertEqual(status, 400)
                self.assertIn('error', payload)
                self.assertEqual(self.store.get(self.run['id']), original)
        missing = self.handler({'run_id': self.run['id']})
        missing.do_POST()
        self.assertEqual(missing._json.call_args.args[1], 400)
        self.assertEqual(self.store.get(self.run['id']), original)

    def test_malformed_run_ids_return_structured_errors_without_side_effects(self):
        original = copy.deepcopy(self.run)
        for run_id in ([], {}, None, False, 1, '', '   '):
            with self.subTest(run_id=run_id):
                for operation in (decompose.review, api.review):
                    self.assertEqual(operation(run_id, {'decision': 'disclose'}),
                                     {'error': 'run_id must be a nonempty string'})
                handler = self.handler({'run_id': run_id, 'decision': 'disclose'})
                handler.do_POST()
                self.assertEqual(handler._json.call_args.args[1], 400)
                self.assertIn('error', handler._json.call_args.args[0])
                self.assertEqual(self.store.get(self.run['id']), original)
        decompose.broker.HUB.broadcast.assert_not_called()

    def test_supported_decisions_keep_existing_semantics_and_completion_time(self):
        for decision, status in (('disclose', 'disclosed'), ('redact', 'redacted'), ('destroy', 'destroyed')):
            with self.subTest(decision=decision):
                self.store.put(copy.deepcopy(self.run))
                result = api.review(self.run['id'], {'decision': decision, 'notes': 'Local fixture review.'})
                saved = self.store.get(self.run['id'])
                self.assertEqual(result, {'ok': True, 'status': status})
                self.assertEqual(saved['ended_at'], self.run['ended_at'])
                self.assertEqual(saved['review']['decision'], decision)
                self.assertEqual(saved['assembly'], '[DESTROYED BY OPERATOR]' if decision == 'destroy' else self.run['assembly'])

    def test_http_valid_review_and_unknown_id_have_explicit_status(self):
        handler = self.handler({'run_id': self.run['id'], 'decision': 'disclose'})
        handler.do_POST()
        self.assertEqual(handler._json.call_args.args, ({'ok': True, 'status': 'disclosed'}, 200))
        unknown = self.handler({'run_id': 'missing', 'decision': 'disclose'})
        unknown.do_POST()
        self.assertEqual(unknown._json.call_args.args, ({'error': 'run not found'}, 400))


if __name__ == '__main__':
    unittest.main()

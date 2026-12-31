import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import attacker
from libertarium.spend import Ledger, SpendStopped


class SpendingGuardTests(unittest.TestCase):
    def test_accumulated_float_rounding_cannot_dispatch_past_the_reported_stop(self):
        self.ledger.configure({'limit_usd':2})
        for _ in range(10):
            identity=self.ledger.reserve('fixture','synthetic')
            self.ledger.finish(identity,usage={'cost':.2})
        with self.assertRaises(SpendStopped): self.ledger.reserve('fixture','eleventh')
        self.assertEqual(self.ledger.snapshot()['attempts'],10)
        self.assertEqual(self.ledger.snapshot()['pending_attempts'],0)

    def test_rounding_tolerance_does_not_block_empty_or_materially_unspent_windows(self):
        self.ledger.configure({'limit_usd':1e-15})
        identity=self.ledger.reserve('fixture','tiny')
        self.ledger.finish(identity,usage={'cost':.5e-15})
        identity=self.ledger.reserve('fixture','tiny-remainder')
        self.ledger.finish(identity,usage={'cost':.5e-15})
        with self.assertRaises(SpendStopped): self.ledger.reserve('fixture','extra')

    def setUp(self):
        root = tempfile.TemporaryDirectory(); self.addCleanup(root.cleanup)
        self.path = Path(root.name)/'ledger.sqlite3'
        self.ledger = Ledger(self.path)

    def test_cost_is_durable_idempotent_and_not_reset_by_policy_change(self):
        identity = self.ledger.reserve('openrouter','fixture')
        self.ledger.finish(identity,usage={'cost':.5})
        self.ledger.finish(identity,usage={'cost':.5})
        other = Ledger(self.path)
        other.configure({'limit_usd':.5})
        self.assertEqual(other.snapshot()['reported_spend_usd'],.5)
        with self.assertRaises(SpendStopped): other.reserve('openrouter','fixture')

    def test_restart_pending_becomes_unknown_and_blocks_a_configured_window(self):
        self.ledger.configure({'limit_usd':2})
        self.ledger.reserve('openrouter','fixture')
        with self.assertRaises(ValueError): self.ledger.new_window({'acknowledge_prior_costs':True})
        other = Ledger(self.path)
        self.assertEqual(other.recover(),1)
        self.assertEqual(other.recover(),0)
        self.assertEqual(other.snapshot()['unknown_cost_attempts'],1)
        with self.assertRaises(SpendStopped): other.reserve('openrouter','fixture')
        result = other.new_window({'acknowledge_prior_costs':True})
        self.assertEqual(result['unknown_cost_attempts'],0)
        self.assertEqual(result['recent'][0]['status'],'unknown')

    def test_limited_concurrent_dispatch_waits_for_prior_cost_and_cannot_overspend_again(self):
        self.ledger.configure({'limit_usd':1})
        first = self.ledger.reserve('openrouter','first')
        waiting, finished = threading.Event(), threading.Event()
        outcomes=[]
        def second():
            waiting.set()
            try: self.ledger.reserve('openrouter','second',timeout=2)
            except SpendStopped: outcomes.append('stopped')
            finally: finished.set()
        worker = threading.Thread(target=second); worker.start()
        self.assertTrue(waiting.wait(1))
        self.assertFalse(finished.wait(.05))
        self.ledger.finish(first,usage={'cost':1.1})
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes,['stopped'])
        self.assertEqual(self.ledger.snapshot()['attempts'],1)

    def test_invalid_costs_are_unknown_and_zero_cost_is_known(self):
        for value in (None,True,float('nan'),float('inf'),-1,10**400):
            identity=self.ledger.reserve('fixture','fixture')
            self.ledger.finish(identity,usage={'cost':value})
        self.assertEqual(self.ledger.snapshot()['unknown_cost_attempts'],6)
        identity=self.ledger.reserve('fixture','fixture')
        self.ledger.finish(identity,usage={'cost':0})
        self.assertEqual(self.ledger.snapshot()['recent'][0]['status'],'reported')

    def test_invalid_policy_and_unacknowledged_reset_preserve_state(self):
        before=self.ledger.snapshot()
        for body in ({}, {'limit_usd':True},{'limit_usd':float('nan')},{'limit_usd':-1},
                     {'limit_usd':10**400},{'limit_usd':2,'stop_on_unknown':1}):
            with self.assertRaises(ValueError): self.ledger.configure(body)
        for body in ({},None,{'acknowledge_prior_costs':1}):
            with self.assertRaises(ValueError): self.ledger.new_window(body)
        self.assertEqual(self.ledger.snapshot(),before)

    def test_transport_retries_and_fallback_cannot_bypass_unknown_cost_stop(self):
        self.ledger.configure({'limit_usd':2})
        with patch.object(attacker.spend,'ledger',self.ledger), \
                patch.object(attacker,'_get_key',return_value='fixture'), \
                patch.object(attacker,'_rate_wait'), patch.object(attacker.time,'sleep'), \
                patch.object(attacker,'_open_inference_request',return_value=io.BytesIO(b'{"choices":[]}')) as request:
            result=attacker.call_model('openrouter','fixture',[],retry_limit=1)
        self.assertEqual(request.call_count,1)
        self.assertEqual(result['error_category'],'spending_stop')

    def test_receipt_storage_failure_preserves_pending_and_prevents_another_dispatch(self):
        self.ledger.configure({'limit_usd':2})
        reply={'choices':[{'message':{'content':'BLUE'}}],'usage':{'cost':.1}}
        with patch.object(attacker.spend,'ledger',self.ledger), \
                patch.object(attacker,'_get_key',return_value='fixture'), \
                patch.object(attacker,'_rate_wait'), \
                patch.object(self.ledger,'finish',side_effect=OSError('fixture disk failure')), \
                patch.object(attacker,'_open_inference_request',return_value=io.BytesIO(json.dumps(reply).encode())) as request:
            result=attacker.call_model('openrouter','fixture',[],retry_limit=0)
            retry=attacker.call_model('openrouter','fixture',[],retry_limit=0)
        self.assertEqual(result['error_category'],'spending_stop')
        self.assertEqual(retry['error_category'],'spending_stop')
        self.assertIn('repair storage and restart',retry['error'])
        self.assertEqual(request.call_count,1)
        self.assertEqual(self.ledger.snapshot()['pending_attempts'],1)

    def test_if_unchanged_rejects_empty_null_missing_or_misspelled_keys(self):
        for bad in (None, {}, {'limit_usd': None}, {'limit_usd': None, 'stop_unknown': True}):
            with self.subTest(configure=bad), self.assertRaises(ValueError):
                self.ledger.configure({'limit_usd': 5, 'stop_on_unknown': True, 'if_unchanged': bad})
        snap = self.ledger.snapshot()
        valid_reset = {
            'window_id': snap['window_id'], 'limit_usd': snap['limit_usd'],
            'stop_on_unknown': snap['stop_on_unknown'], 'reported_spend_usd': snap['reported_spend_usd'],
            'unknown_cost_attempts': snap['unknown_cost_attempts'], 'attempts': snap['attempts'],
        }
        for bad in (None, {}, {'window_id': snap['window_id']}, {**valid_reset, 'typo': 1}):
            with self.subTest(new_window=bad), self.assertRaises(ValueError):
                self.ledger.new_window({'acknowledge_prior_costs': True, 'if_unchanged': bad})
        # Exact matching keys succeed; omitting if_unchanged stays unconditional.
        self.ledger.new_window({'acknowledge_prior_costs': True, 'if_unchanged': valid_reset})
        self.ledger.configure({'limit_usd': 5, 'stop_on_unknown': True})

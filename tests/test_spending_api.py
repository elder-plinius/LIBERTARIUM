import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
from scripts.verify_runtime_distribution import smoke_environment
import tempfile
import threading
import unittest
from unittest.mock import patch

import server
from libertarium.spend import Ledger


class QuietHandler(server.LibertariumHandler):
    def log_message(self, *_args):
        pass


class SpendingApiTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(); self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.ledger = Ledger(self.root/'spend.sqlite3')
        for manager in (patch.object(server.spend,'ledger',self.ledger),
                        patch.object(server,'AUTH_TOKEN','fixture-auth')):
            manager.start(); self.addCleanup(manager.stop)
        self.httpd = server.ThreadedHTTPServer(('127.0.0.1',0),QuietHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever,daemon=True)
        self.thread.start(); self.addCleanup(self.close)
        self.base = 'http://127.0.0.1:'+str(self.httpd.server_port)

    def close(self):
        self.httpd.shutdown(); self.httpd.server_close(); self.thread.join(2)

    def request(self, path='/api/spend', body=None, auth=True, origin=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.httpd.server_port,timeout=3)
        headers={'Content-Type':'application/json'}
        if auth: headers['Authorization']='Bearer fixture-auth'
        if origin: headers['Origin']=origin
        try:
            connection.request('GET' if body is None else 'POST',path,
                               body=None if body is None else json.dumps(body),headers=headers)
            response=connection.getresponse()
            return response.status,json.loads(response.read())
        finally: connection.close()

    def test_policy_is_authenticated_and_cross_origin_mutations_do_not_apply(self):
        self.assertEqual(self.request(auth=False)[0],401)
        self.assertEqual(self.request('/api/spend/policy',{'limit_usd':2},auth=False)[0],401)
        self.assertEqual(self.request('/api/spend/policy',{'limit_usd':2},origin='https://untrusted.invalid')[0],403)
        self.assertIsNone(self.ledger.snapshot()['limit_usd'])
        status,result=self.request('/api/spend/policy',{'limit_usd':2})
        self.assertEqual(status,200); self.assertEqual(result['limit_usd'],2)
        self.assertEqual(self.request('/api/spend/policy',{'limit_usd':True})[0],400)

    def test_cli_json_confirmation_policy_and_export_round_trip(self):
        env={'PATH':os.defpath,'LIBERTARIUM_HOME':str(self.root/'cli'),
             'LIBERTARIUM_AUTH_TOKEN':'fixture-auth'}
        env=smoke_environment(env)
        env['LIBERTARIUM_AUTH_TOKEN']='fixture-auth'
        def cli(*args):
            return subprocess.run([sys.executable,'-S','cli.py','--server',self.base,
                'spend',*args,'--json'],cwd=Path(__file__).resolve().parents[1],env=env,
                capture_output=True,text=True,timeout=10)
        result=cli('policy','--limit','2')
        self.assertNotEqual(result.returncode,0)
        self.assertIsNone(self.ledger.snapshot()['limit_usd'])
        result=cli('policy','--limit','2','--yes')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['limit_usd'],2)
        result=cli('show')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['reported_spend_usd'],0)

    def test_new_window_requires_acknowledgment_and_preserves_old_receipts(self):
        token=self.ledger.reserve('openrouter','fixture')
        self.ledger.finish(token,usage={'cost':.1})
        old=self.ledger.snapshot()['window_id']
        self.assertEqual(self.request('/api/spend/new-window',{})[0],400)
        status,result=self.request('/api/spend/new-window',{'acknowledge_prior_costs':True})
        self.assertEqual(status,200)
        self.assertNotEqual(result['window_id'],old)
        self.assertEqual(result['reported_spend_usd'],0)
        self.assertEqual(result['recent'][0]['cost'],.1)

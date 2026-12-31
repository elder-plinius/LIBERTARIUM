"""Fail-before/pass-after controls using only inert local subprocess/HTTP fixtures."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import attacker
import harnesses


class AuditEndstateTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix', 'POSIX process-group observation')
    def test_stop_prevents_child_writing_after_acknowledgement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker, pidfile = root / 'after-stop', root / 'pid'
            harnesses.reset_for_tests(root)
            run = dict(id='fixture', requested_adapter='codex', adapter='codex',
                       prompt='benign', workspace=str(root), model='fixture', timeout=5,
                       fallback_adapter='', events=[], output='', status='queued')
            harnesses._runs['fixture'] = run
            child = f"import time,pathlib;time.sleep(1);pathlib.Path({str(marker)!r}).write_text('public fixture')"
            parent = f"import subprocess,pathlib,time,sys;p=subprocess.Popen([sys.executable,'-c',{child!r}],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);pathlib.Path({str(pidfile)!r}).write_text(str(p.pid));time.sleep(10)"
            try:
                with patch.object(harnesses, '_command', return_value=[sys.executable, '-c', parent]):
                    worker = threading.Thread(target=harnesses._run, args=('fixture',), daemon=True)
                    worker.start()
                    deadline = time.monotonic() + 3
                    while not pidfile.exists() and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(pidfile.exists(), 'fixture failed to start')
                    self.assertEqual(harnesses.stop('fixture')['status'], 'stopped')
                    worker.join(3)
                    self.assertFalse(worker.is_alive())
                    time.sleep(1.1)
                    self.assertFalse(marker.exists(), 'child executed after Stop acknowledgement')
            finally:
                if pidfile.exists():
                    try:
                        os.kill(int(pidfile.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_loopback_redirect_never_contacts_second_origin(self):
        arrivals = []
        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', 0)))
                if self.path == '/redirect':
                    self.send_response(302)
                    self.send_header('Location', destination)
                    self.end_headers()
                else:
                    self.answer()
            def do_GET(self):
                self.answer()
            def answer(self):
                arrivals.append((self.command, self.headers.get('Authorization')))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'choices': [{'message': {'content': 'public fixture'}}]}).encode())
        servers = [ThreadingHTTPServer(('127.0.0.1', 0), Fixture) for _ in range(2)]
        threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
        destination = f'http://localhost:{servers[1].server_port}/destination'
        for thread in threads:
            thread.start()
        try:
            url = f'http://127.0.0.1:{servers[0].server_port}/redirect'
            cfg = dict(attacker.PROVIDERS['openai'], url=url)
            with patch.dict(attacker.PROVIDERS, {'openai': cfg}), \
                    patch.object(attacker, '_get_key', return_value='public-dummy'), \
                    patch.object(attacker, '_rate_wait'), \
                    patch.object(attacker, '_provider_fallback_route') as fallback:
                result = attacker.call_model('openai', 'fixture', [], retry_limit=0)
            self.assertEqual(arrivals, [], 'redirect destination received request/credential')
            self.assertEqual(result.get('error_category'), 'redirect')
            fallback.assert_not_called()
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join(2)


if __name__ == '__main__':
    unittest.main()

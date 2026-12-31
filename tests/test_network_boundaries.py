"""Real HTTP boundaries: untrusted authorities and provider redirects are inert."""
import http.client
import json
import os
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import attacker
import server


class QuietHandler(server.LibertariumHandler):
    def log_message(self, *_args):
        pass


class NetworkBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.httpd = server.ThreadedHTTPServer(('127.0.0.1', 0), QuietHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]
        self.addCleanup(self.close)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(2)

    def request(self, method, host, origin=None, path='/api/status'):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        self.addCleanup(conn.close)
        headers = {'Host': host}
        if origin is not None:
            headers['Origin'] = origin
        conn.request(method, path, body=b'{}' if method == 'POST' else None, headers=headers)
        response = conn.getresponse()
        return response.status, response.read(), dict(response.getheaders())

    def test_stress_query_cannot_insert_fabricated_live_runs(self):
        with patch.object(server,'AUTH_TOKEN',''):
            status,body,_=self.request('GET', f'127.0.0.1:{self.port}', path='/api/command/overview?stress=72')
        self.assertEqual(status,200)
        data=json.loads(body)
        self.assertFalse(any(str(r.get('id','')).startswith('stress-') for r in data['runs']))
        self.assertFalse(any(m.get('simulated') for m in data['missions']))
        self.assertFalse(any(b.get('simulated') for b in data['browsers']))

    def test_loopback_startup_does_not_depend_on_reverse_dns(self):
        with patch.object(socket, 'getfqdn', side_effect=AssertionError('reverse DNS must not run')):
            httpd = server.ThreadedHTTPServer(('127.0.0.1', 0), QuietHandler)
        try:
            self.assertEqual(httpd.server_name, '127.0.0.1')
            self.assertEqual(httpd.server_port, httpd.server_address[1])
        finally:
            httpd.server_close()

    def test_rebinding_authority_rejected_on_reads_mutations_and_preflight(self):
        with patch.object(server, 'AUTH_TOKEN', ''), patch.object(server.agent, 'stop_session') as stop:
            for method, path in [('GET', '/api/status'), ('GET', '/agent.html'),
                                 ('POST', '/api/agent/session/stop'), ('OPTIONS', '/api/status')]:
                with self.subTest(method=method, path=path):
                    status, _, headers = self.request(method, f'attacker.example:{self.port}',
                                                     f'http://attacker.example:{self.port}', path)
                    self.assertEqual(status, 403)
                    self.assertNotIn('Access-Control-Allow-Origin', headers)
            stop.assert_not_called()

    def test_cors_permission_cannot_grant_host_trust(self):
        with patch.object(server, 'ALLOWED_ORIGINS', '*'):
            self.assertEqual(self.request('POST', f'evil.example:{self.port}', 'https://evil.example')[0], 403)

    def test_rejected_post_with_delayed_small_body_preserves_error_response(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        self.addCleanup(conn.close)
        with patch.object(server.agent, 'stop_session') as stop:
            conn.putrequest('POST', '/api/agent/session/stop')
            conn.putheader('Origin', 'https://untrusted.invalid')
            conn.putheader('Content-Length', '2')
            conn.endheaders()
            time.sleep(.01)
            conn.send(b'{}')
            response = conn.getresponse()
            self.assertEqual(response.status, 403)
            self.assertIn('origin', json.loads(response.read())['error'])
            self.assertEqual(response.getheader('Connection'), 'close')
            stop.assert_not_called()

    def test_rejected_post_does_not_wait_for_a_withheld_body(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        self.addCleanup(conn.close)
        conn.putrequest('POST', '/api/agent/session/stop')
        conn.putheader('Origin', 'https://untrusted.invalid')
        conn.putheader('Content-Length', '2')
        started = time.monotonic()
        conn.endheaders()
        response = conn.getresponse()
        self.assertEqual(response.status, 403)
        response.read()
        self.assertLess(time.monotonic() - started, 1)

    def test_loopback_alias_and_actual_port_work_without_origin(self):
        for host in (f'127.0.0.1:{self.port}', f'localhost:{self.port}', f'[::1]:{self.port}'):
            with self.subTest(host=host):
                self.assertEqual(self.request('GET', host)[0], 200)
                self.assertEqual(self.request('OPTIONS', host, f'http://{host}')[0], 204)
        self.assertEqual(self.request('GET', 'localhost:1')[0], 403)

    def test_explicit_proxy_host_requires_separate_origin_permission(self):
        with patch.object(server, 'TRUSTED_HOSTS', 'proxy.example:443'), \
                patch.object(server, 'ALLOWED_ORIGINS', 'https://proxy.example'), \
                patch.object(server.agent, 'stop_session', return_value={'ok': True}):
            self.assertEqual(self.request('POST', 'proxy.example:443', 'https://proxy.example',
                                         '/api/agent/session/stop')[0], 200)
            self.assertEqual(self.request('POST', 'other.example:443', 'https://proxy.example')[0], 403)
            self.assertEqual(self.request('POST', 'proxy.example:443', 'https://other.example')[0], 403)

    def test_real_ipv6_listener_uses_its_bound_port(self):
        class IPv6Server(server.ThreadedHTTPServer):
            address_family = socket.AF_INET6
        try:
            httpd = IPv6Server(('::1', 0), QuietHandler)
        except OSError:
            self.skipTest('IPv6 loopback unavailable')
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection('::1', httpd.server_port, timeout=3)
            try:
                conn.request('GET', '/api/status')
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                response.read()
            finally:
                conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(2)

    def test_malformed_and_duplicate_authorities_fail_closed(self):
        for host in ('', 'localhost', f'user@localhost:{self.port}', f'localhost:{self.port}/',
                     f'localhost:{self.port}#x', f'localhost:{self.port},evil', 'http://localhost', '[::1]junk', 'localhost:', 'localhost:0'):
            with self.subTest(host=host):
                self.assertEqual(self.request('GET', host)[0], 403)
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        self.addCleanup(conn.close)
        conn.putrequest('GET', '/api/status', skip_host=True)
        conn.putheader('Host', f'localhost:{self.port}')
        conn.putheader('Host', f'localhost:{self.port}')
        conn.endheaders()
        response = conn.getresponse()
        self.assertEqual(response.status, 403)
        response.read()

    def test_credential_errors_return_sanitized_json(self):
        for error, expected in [(ValueError('credential must be a string'), 400),
                                (OSError('SECRET fixture filesystem detail'), 500)]:
            with patch.object(server.notifications_settings, 'save_credentials', side_effect=error):
                status, payload, _ = self.request('POST', f'localhost:{self.port}',
                                                 path='/api/settings/credentials')
                self.assertEqual(status, expected)
                self.assertIn('error', json.loads(payload))
                self.assertNotIn(b'SECRET', payload)


class RedirectBoundaryTests(unittest.TestCase):
    def test_inference_redirects_never_contact_destination_or_retry_or_failover(self):
        arrivals = []
        redirect_code = [302]
        destination = ['']
        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', 0)))
                if self.path == '/redirect':
                    self.send_response(redirect_code[0])
                    self.send_header('Location', destination[0])
                    self.end_headers()
                else:
                    self.answer()
            def do_GET(self):
                self.answer()
            def answer(self):
                arrivals.append((self.command, self.headers.get('Authorization')))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"fixture"}}]}')
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f'http://127.0.0.1:{httpd.server_port}'
            for provider in ('local', 'openai'):
                for code in (301, 302, 303, 307, 308):
                    for location in (base + '/destination', base.replace('127.0.0.1', 'localhost') + '/destination',
                                     'https://untrusted.invalid/destination'):
                        with self.subTest(provider=provider, code=code, location=location):
                            redirect_code[0] = code
                            destination[0] = location
                            cfg = dict(attacker.PROVIDERS['openai'], url=base + '/redirect')
                            with patch.dict(os.environ, {'LIBERTARIUM_LOCAL_MODEL_URL': base + '/redirect'}), \
                                    patch.dict(attacker.PROVIDERS, {'openai': cfg}), \
                                    patch.object(attacker, '_get_key', return_value='inert-fixture-token'), \
                                    patch.object(attacker, '_rate_wait') as rate, \
                                    patch.object(attacker, '_provider_fallback_route') as fallback:
                                result = attacker.call_model(provider, 'fixture', [], retry_limit=2)
                            self.assertEqual(result.get('error_category'), 'redirect')
                            self.assertEqual(result['attempts'], 1)
                            self.assertEqual(rate.call_count, 1)
                            fallback.assert_not_called()
                            self.assertEqual(arrivals, [])
            with patch.dict(os.environ, {'LIBERTARIUM_LOCAL_MODEL_URL': base + '/destination'}), \
                    patch.object(attacker, '_rate_wait'), \
                    patch.object(attacker.urllib.request, 'getproxies', return_value={'http': 'http://127.0.0.1:1'}), \
                    patch.object(attacker.urllib.request, 'proxy_bypass', return_value=False):
                self.assertEqual(attacker.call_model('local', 'fixture', [], retry_limit=0)['text'], 'fixture')
            self.assertEqual(arrivals, [('POST', None)])
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(2)

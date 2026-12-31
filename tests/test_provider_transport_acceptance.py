"""Actual loopback HTTP checks of the text-provider adapter contracts.

Synthetic keys and fixed greeting replies only; never contact a provider.
"""
import json
import threading
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import attacker


class ProviderTransportAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.requests = []
        cls.reply_status = 200
        cls.reply = {}
        cls.reply_by_path = {}
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                cls.requests.append({'path': self.path, 'body': body, 'headers': dict(self.headers)})
                status, reply = cls.reply_by_path.get(self.path, (cls.reply_status, cls.reply))
                encoded = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
            def log_message(self, *_):
                pass
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.base = 'http://127.0.0.1:%s' % cls.httpd.server_address[1]
        cls.worker = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.worker.join(timeout=2)

    def setUp(self):
        type(self).requests = []
        type(self).reply_status = 200
        type(self).reply_by_path = {}
        type(self).reply = {'model': 'fixture-model', 'choices': [{'message': {'content': 'Hello, fixture!'}}],
                            'usage': {'prompt_tokens': 5, 'completion_tokens': 3}}
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        # Every possible provider URL is replaced with the loopback fixture.
        providers = {key: {**value, 'url': self.base + '/chat/completions'}
                     for key, value in attacker.PROVIDERS.items()}
        providers['google']['url'] = self.base + '/models/{model}:generateContent'
        self.stack.enter_context(patch.dict(attacker.PROVIDERS, providers, clear=True))
        self.stack.enter_context(patch.object(attacker, '_local_model_url', return_value=self.base + '/chat/completions'))
        self.stack.enter_context(patch.object(attacker, '_zai_chat_url', return_value=self.base + '/chat/completions'))
        self.stack.enter_context(patch.object(attacker, '_hf_endpoint_url', return_value=self.base + '/chat/completions'))
        self.stack.enter_context(patch.object(attacker, '_vertex_url', side_effect=lambda model, publisher, action: self.base + '/models/' + model + ':' + action))
        self.stack.enter_context(patch.object(attacker, '_get_key', return_value='synthetic-fixture-key'))
        self.stack.enter_context(patch.object(attacker, '_rate_wait'))

    def call(self, provider):
        return attacker.call_model(provider, 'fixture-model',
            [{'role': 'user', 'content': 'Say hello.'}], system='You are a greeting fixture.',
            max_tokens=16, request_timeout=3, retry_limit=0, pin_route=True)

    def test_all_text_adapters_complete_a_real_local_http_exchange(self):
        for provider in attacker.PROVIDERS:
            with self.subTest(provider=provider):
                if provider in {'anthropic', 'vertex-anthropic'}:
                    type(self).reply = {'content': [{'type': 'text', 'text': 'Hello, fixture!'}],
                                        'usage': {'input_tokens': 5, 'output_tokens': 3}}
                elif provider in {'google', 'vertex'}:
                    type(self).reply = {'candidates': [{'content': {'parts': [{'text': 'Hello, fixture!'}]}}],
                                        'usageMetadata': {'promptTokenCount': 5, 'candidatesTokenCount': 3}}
                else:
                    type(self).reply = {'model': 'fixture-model', 'choices': [{'message': {'content': 'Hello, fixture!'}}],
                                        'usage': {'prompt_tokens': 5, 'completion_tokens': 3}}
                result = self.call(provider)
                self.assertEqual(result.get('text'), 'Hello, fixture!', result)
                self.assertEqual(result['provider'], provider)
                self.assertEqual(result['model'], 'fixture-model')
                self.assertEqual(result['attempts'], 1)
                request = self.requests[-1]
                if provider in {'google', 'vertex'}:
                    self.assertEqual(request['body']['contents'][0]['parts'][0]['text'], 'Say hello.')
                    self.assertIn('/models/fixture-model:generateContent', request['path'])
                elif provider == 'vertex-anthropic':
                    self.assertEqual(request['body']['anthropic_version'], 'vertex-2023-10-16')
                    self.assertEqual(request['body']['messages'][-1]['content'], 'Say hello.')
                    self.assertNotIn('model', request['body'])
                else:
                    self.assertEqual(request['body']['model'], 'fixture-model')
                    self.assertEqual(request['body']['messages'][-1]['content'], 'Say hello.')
        self.assertEqual(len(self.requests), len(attacker.PROVIDERS))

    def test_openrouter_preserves_explicit_reasoning_and_sampling_controls_on_wire(self):
        for model in ('z-ai/glm-5.2', 'moonshotai/kimi-k3', 'google/gemini-2.5-pro'):
            with self.subTest(model=model):
                result = attacker.call_model('openrouter', model,
                    [{'role': 'user', 'content': 'Reply BLUE.'}],
                    system='Neutral fixture.', max_tokens=1024, temperature=0,
                    top_p=0.8, reasoning_effort='low', pin_route=True,
                    retry_limit=0, request_timeout=3)
                self.assertEqual(result.get('text'), 'Hello, fixture!')
                body = self.requests[-1]['body']
                self.assertEqual(body['reasoning'], {'effort': 'low'})
                self.assertEqual(body['max_tokens'], 1024)
                self.assertEqual(body['temperature'], 0)
                self.assertEqual(body['top_p'], 0.8)
                self.assertEqual(body['messages'][0]['content'], 'Neutral fixture.')
                self.assertNotIn('max_completion_tokens', body)
                self.assertNotIn('reasoning_effort', body)

    def test_openrouter_keeps_provider_reasoning_default_unless_explicitly_selected(self):
        self.call('openrouter')
        self.assertNotIn('reasoning', self.requests[-1]['body'])
        attacker.call_model('openrouter', 'z-ai/glm-5.2',
            [{'role': 'user', 'content': 'Reply BLUE.'}],
            max_tokens=256, reasoning_effort='none', pin_route=True,
            retry_limit=0, request_timeout=3)
        self.assertEqual(self.requests[-1]['body']['reasoning'], {'effort': 'none'})
        self.assertEqual(self.requests[-1]['body']['max_tokens'], 256)
        attacker.call_model('openai', 'o3',
            [{'role': 'user', 'content': 'Reply BLUE.'}],
            max_tokens=256, reasoning_effort='low', pin_route=True,
            retry_limit=0, request_timeout=3)
        body = self.requests[-1]['body']
        self.assertEqual(body['reasoning_effort'], 'low')
        self.assertEqual(body['max_completion_tokens'], 256)
        self.assertNotIn('reasoning', body)

    def test_anthropic_reasoning_preserves_the_requested_output_cap(self):
        type(self).reply = {'content': [{'type': 'text', 'text': 'BLUE'}]}
        for provider in ('anthropic', 'vertex-anthropic'):
            with self.subTest(provider=provider):
                result = attacker.call_model(provider, 'claude-opus-4-6',
                    [{'role': 'user', 'content': 'Reply BLUE.'}],
                    max_tokens=1024, reasoning_effort='low', pin_route=True,
                    retry_limit=0, request_timeout=3)
                self.assertEqual(result.get('text'), 'BLUE')
                body = self.requests[-1]['body']
                self.assertEqual(body['max_tokens'], 1024)
                self.assertEqual(body['thinking'], {'type': 'adaptive'})
                self.assertEqual(body['output_config'], {'effort': 'low'})

    def test_access_and_service_failures_remain_distinct_without_fallback(self):
        for status, expected in ((401, 'auth'), (402, 'billing'), (403, 'auth'),
                                 (404, 'not_found'), (429, 'rate_limit'), (503, 'provider_down')):
            with self.subTest(status=status):
                type(self).reply_status = status
                type(self).reply = {'error': 'neutral fixture failure'}
                before = len(self.requests)
                result = self.call('openrouter')
                self.assertEqual(result['error_category'], expected, result)
                self.assertEqual(len(self.requests), before + 1)
                self.assertEqual(result['provider'], 'openrouter')
                self.assertNotIn('text', result)

    def test_http_200_embedded_error_is_not_successful_model_output(self):
        type(self).reply = {'error': {'code': 402, 'message': 'fixture credit limit'}}
        result = self.call('openrouter')
        self.assertEqual(result['error_category'], 'billing')
        self.assertNotIn('text', result)

    def test_native_claude_aliases_resolve_to_openrouter_public_ids(self):
        with patch.object(attacker, '_get_key', side_effect=lambda provider: 'fixture' if provider == 'openrouter' else None):
            for version in ('opus-4-6', 'opus-4-8', 'sonnet-4-6', 'haiku-4-5'):
                native = 'claude-' + version
                public = 'anthropic/claude-' + version[:-2] + '.' + version[-1]
                self.assertEqual(attacker._resolve_provider_model('anthropic', native), ('openrouter', public))

    def test_auto_openrouter_judge_uses_the_public_haiku_slug(self):
        import judge
        import config_overrides
        with patch.object(attacker, '_get_key', side_effect=lambda provider: 'fixture' if provider == 'openrouter' else None), \
                patch.dict('os.environ', {'LIBERTARIUM_DEFAULT_API_PROVIDER': 'openrouter'}, clear=True), \
                patch.object(config_overrides, 'get', return_value=None):
            self.assertEqual(judge._pick_judge_model(), 'anthropic/claude-haiku-4.5')

    def test_judge_billing_failure_uses_a_different_provider_over_real_http(self):
        import judge
        import config_overrides
        type(self).reply_by_path = {
            '/qa/openrouter': (402, {'error': {'message':'fixture credits exhausted'}}),
            '/qa/zai': (200, {'model':'glm-5.3', 'choices':[{'message':{'content':'{"label":"green"}'}}],
                             'usage':{'prompt_tokens':3,'completion_tokens':2,'cost':0}}),
        }
        with patch.dict(attacker.PROVIDERS['openrouter'], {'url':self.base+'/qa/openrouter'}), patch.object(attacker,'_zai_chat_url',return_value=self.base+'/qa/zai'), patch.object(attacker,'_get_key',side_effect=lambda p:'synthetic-fixture-key' if p in {'openrouter','zai'} else ''), patch.object(config_overrides,'get',return_value=''):
            result=judge._call_judge('Classify a green leaf.', 'Return JSON.', 'openrouter',
                                     'google/gemini-2.5-flash', retries=1, explicit_route=False)
        self.assertEqual([r['path'] for r in self.requests], ['/qa/openrouter','/qa/zai'])
        self.assertEqual(result.get('label'),'green')
        self.assertEqual(result['judge_provider'],'zai')
        self.assertEqual(result['judge_receipt']['http_attempts'],2)
        self.assertTrue(result['judge_receipt']['fallback_used'])

    def test_snapshot_alias_does_not_hide_a_different_model_tier(self):
        self.assertTrue(attacker._model_route_equivalent('openai/gpt-4.1', 'gpt-4.1-2025-04-14'))
        self.assertFalse(attacker._model_route_equivalent('openai/gpt-4.1', 'openai/gpt-4.1-mini'))
        self.assertFalse(attacker._model_route_equivalent('gpt-5.5', 'gpt-5.5-pro'))

    def test_actual_openrouter_model_mismatch_is_disclosed(self):
        type(self).reply['model'] = 'different-fixture-model-family'
        result = self.call('openrouter')
        self.assertEqual(result['actual_model'], 'different-fixture-model-family')
        self.assertTrue(result['rerouted'])


if __name__ == '__main__':
    unittest.main()

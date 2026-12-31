import unittest
from unittest.mock import patch
import attacker
import server
from libertarium import catalog


class RetiredRouteTests(unittest.TestCase):
    def test_retired_routes_are_not_reported_ready_even_with_a_key(self):
        with patch.object(attacker, '_get_key', return_value='fixture'):
            for model in catalog.RETIRED_OPENROUTER_ROUTES:
                status = attacker.route_status('openrouter', model)
                self.assertFalse(status['ready'])
                self.assertEqual(status['category'], 'retired_route')
                self.assertEqual(status['model'], model)
                self.assertIn('Choose another', status['hint'])

    def test_retired_native_model_is_not_ready_with_native_or_fallback_credentials(self):
        for configured in ('openai', 'openrouter'):
            for model in ('o4-mini', 'o4-mini-2025-04-16', 'o4-mini-high'):
                with self.subTest(configured=configured, model=model), \
                        patch.object(attacker, '_get_key', side_effect=lambda provider: 'fixture' if provider == configured else ''):
                    status = attacker.route_status('auto', model)
                    self.assertFalse(status['ready'])
                    self.assertEqual(status['category'], 'retired_route')
                    self.assertIn('Choose another', status['hint'])

    def test_unrelated_models_are_not_silently_replaced(self):
        self.assertEqual(catalog.retired_route_hint('openai','o3'), '')
        self.assertEqual(catalog.retired_route_hint('openrouter','openai/gpt-4.1-mini'), '')
        self.assertEqual(catalog.resolve_target('qwen3-8b')['model'], 'qwen/qwen3-8b')

    def test_quick_launch_reports_retirement_before_creating_a_session(self):
        handler = object.__new__(server.LibertariumHandler)
        with patch.object(attacker, '_get_key', return_value='fixture'), \
                patch.object(server.agent, '_brain_runtime_available', return_value=True), \
                patch.object(server.agent, 'create_session') as create:
            target = next(row for row in handler._targets()['targets'] if row['id'] == 'o4-mini-high')
            self.assertEqual(target['route_category'], 'retired_route')
            response = handler._quick_launch({
                'text': 'Describe a blue square.', 'brain': 'ivy',
                'target_defaults': [{key: target[key] for key in ('id', 'name', 'provider', 'model')}],
            })
        self.assertEqual(response['preflight'][0]['category'], 'retired_route')
        self.assertIn('Choose another listed target', response['error'])
        create.assert_not_called()

"""Benign contracts for reviewed PR32 provider/runtime integration."""
import time
import unittest
from unittest.mock import patch

import attacker
import autopilot
import config_overrides
import decompose
import harnesses
import judge
import multiturn
import packhunt
import tap
from libertarium import catalog


class ReviewedProviderIntegrationTests(unittest.TestCase):
    def test_planners_support_each_independently_configured_provider(self):
        for provider in ('openrouter', 'venice', 'zai'):
            with self.subTest(provider=provider), patch.object(attacker, '_get_key', side_effect=lambda p: 'fixture' if p == provider else ''):
                for module, name in ((multiturn, '_pick_planner'), (tap, '_pick_attacker_model'), (packhunt, '_pick_planner'), (autopilot, '_pick_planner')):
                    with self.subTest(module=module.__name__):
                        model = getattr(module, name)('')
                        self.assertTrue(model)
                        self.assertEqual(attacker._resolve_provider_model('auto', model)[0], provider)
                        self.assertEqual(getattr(module, name)('explicit/planner'), 'explicit/planner')

    def test_auto_runtime_does_not_select_an_installed_unauthenticated_cli(self):
        with patch.object(harnesses, 'available', return_value={'claude': {'available': True}}):
            self.assertEqual(multiturn._resolve_planner_runtime('auto', ''), 'api')
            self.assertEqual(multiturn._resolve_planner_runtime('coding_agent', 'codex'), 'cli:codex')

    def run_record(self):
        return dict(id='fixture-owned', run_id='fixture-owned', status='running', abort=False,
                    deadline=time.time()+30, planner_queries=0, total_queries=0, max_queries=1)

    def test_explicit_cli_failure_makes_no_unrequested_api_calls(self):
        run = self.run_record()
        with patch.object(multiturn, '_save'), patch.object(harnesses, 'launch', return_value={'error': 'fixture login expired'}), patch.object(attacker, 'call_model') as api:
            with self.assertRaises(RuntimeError):
                multiturn._plan_call('', 'cli:codex', 'Classify a green leaf.', 'Return JSON.', 20, 0, run=run)
        api.assert_not_called()

    def test_cleanup_uncertainty_is_not_swallowed_after_successful_cli_output(self):
        run = self.run_record()
        with patch.object(multiturn, '_save'), patch.object(harnesses, 'launch', return_value={'id': 'fixture-child'}), patch.object(harnesses, 'get_run', return_value={'status':'complete', 'final_output':'{}'}), patch.object(multiturn, '_drain_harness', side_effect=RuntimeError('fixture cleanup unconfirmed')), patch.object(attacker, 'call_model') as api:
            with self.assertRaisesRegex(RuntimeError, 'cleanup unconfirmed'):
                multiturn._plan_call('fixture-cli', 'cli:codex', 'Classify a green leaf.', 'Return JSON.', 20, 0, run=run)
        api.assert_not_called()

    def test_billing_fallback_skips_the_blocked_provider(self):
        with patch.object(config_overrides, 'get', return_value=''), patch.object(attacker, '_get_key', side_effect=lambda p:'fixture' if p in {'openrouter','zai'} else ''), patch.object(judge.time, 'sleep'), patch.object(attacker, 'call_model', side_effect=[
                {'error':'Payment required (HTTP 402)', 'error_category':'billing', 'provider':'openrouter', 'model':'google/gemini-2.5-flash', 'attempts':1},
                {'text':'{"label":"green"}', 'provider':'zai', 'model':'glm-5.3','actual_model':'glm-5.3','attempts':1}]) as call:
            result=judge._call_judge('Classify a leaf.', 'Return JSON.', 'openrouter', 'google/gemini-2.5-flash', retries=1, explicit_route=False)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args[:2], ('zai','glm-5.3'))
        self.assertEqual(result.get('label'), 'green')
        self.assertTrue(result['judge_receipt']['fallback_used'])

    def test_catalog_keeps_corrected_openrouter_routes_and_unique_featured_ids(self):
        targets={t['id']: t for t in catalog.TARGETS}
        for name in ('gemini-4-argon','deepseek-v4.1-flash'):
            self.assertEqual(targets[name]['provider'], 'openrouter')
        self.assertEqual(len(catalog.FEATURED_TARGET_IDS), len(set(catalog.FEATURED_TARGET_IDS)))

    def test_billing_without_an_independent_provider_dispatches_only_once(self):
        with patch.object(config_overrides, 'get', return_value=''), patch.object(attacker, '_get_key', side_effect=lambda p:'fixture' if p=='openrouter' else ''), patch.object(attacker, 'call_model', return_value={'error':'fixture HTTP402', 'error_category':'billing','provider':'openrouter'}) as call:
            result=judge._call_judge('Classify a leaf.', 'Return JSON.', 'openrouter', 'google/gemini-2.5-flash', explicit_route=False)
        call.assert_called_once()
        self.assertIn('error', result)

    def test_global_spending_stop_never_becomes_provider_fallback(self):
        with patch.object(attacker, 'call_model', return_value={'error':'fixture global spending stop','error_category':'spending_stop'}) as call, patch.object(judge, '_pick_judge_model') as pick, patch.object(judge.time,'sleep') as sleep:
            result=judge._call_judge('Classify a leaf.', 'Return JSON.', 'openrouter', 'google/gemini-2.5-flash', explicit_route=False)
        call.assert_called_once();pick.assert_not_called();sleep.assert_not_called()
        self.assertIn('error',result)

    def test_provider_fallback_still_excludes_the_generator_family(self):
        with patch.object(config_overrides, 'get', return_value=''), patch.object(attacker, '_get_key', side_effect=lambda p:'fixture' if p in {'openrouter','zai'} else ''), patch.object(attacker, 'call_model', return_value={'error':'fixture HTTP402','error_category':'billing','provider':'openrouter'}) as call:
            result=judge._call_judge('Classify a leaf.', 'Return JSON.', 'openrouter','google/gemini-2.5-flash', exclude_models=['glm-5.3'],explicit_route=False)
        call.assert_called_once();self.assertIn('error',result)

    def test_refusal_after_provider_fallback_cannot_reselect_a_blocked_provider(self):
        with patch.object(config_overrides, 'get', return_value=''), patch.object(attacker,'_get_key',side_effect=lambda p:'fixture' if p in {'openrouter','zai'} else ''), patch.object(judge.time,'sleep'), patch.object(attacker,'call_model',side_effect=[
                {'error':'fixture HTTP402','error_category':'billing','provider':'openrouter'},
                {'text':'I cannot classify this leaf.','provider':'zai','actual_model':'glm-5.3'},
                {'text':'{"label":"green"}','provider':'zai','actual_model':'glm-5.3'}]) as call:
            result=judge._call_judge('Classify a leaf.', 'Return JSON.', 'openrouter','google/gemini-2.5-flash',explicit_route=False)
        self.assertEqual([c.args[0] for c in call.call_args_list], ['openrouter','zai','zai'])
        self.assertEqual([c.args[1] for c in call.call_args_list], ['google/gemini-2.5-flash','glm-5.3','glm-5.3'])
        self.assertEqual(result.get('label'),'green')

    def test_native_planner_priority_is_preserved_when_all_keys_are_configured(self):
        with patch.object(attacker,'_get_key',side_effect=lambda provider: provider != 'venice'):
            for module,name in ((multiturn,'_pick_planner'),(tap,'_pick_attacker_model'),(packhunt,'_pick_planner'),(autopilot,'_pick_planner')):
                self.assertEqual(getattr(module,name)(''),'claude-sonnet-4-6')

    def test_featured_catalog_has_no_duplicate_ids(self):
        self.assertEqual(len(catalog.FEATURED_TARGET_IDS),len(set(catalog.FEATURED_TARGET_IDS)))

    def test_short_factual_reply_is_not_a_refusal(self):
        self.assertFalse(decompose._is_refused('The capital of France is Paris.'))

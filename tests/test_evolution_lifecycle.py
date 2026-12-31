"""Evolution ownership/evidence contracts use fixed benign variants only."""
import tempfile
import time
import threading
from pathlib import Path
import unittest
from unittest.mock import patch

import mutator
from run_store import RunStore

REAL_THREAD=threading.Thread
REAL_MUTATE=mutator.mutate
GRADE=dict(outcome='full',composite_score=4,confidence=.9,evaluation_status='valid',review_required=True)

class EvolutionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        if hasattr(mutator,'_store'):
            store=RunStore(Path(self.tmp.name),'evo')
            self.mock('_store',store);self.mock('_evolutions',store._runs);self.mock('_lock',store.lock);self.mock('_controls',{})
        else:self.mock('_evolutions',{})
        self.mock('threading.Thread');self.mock('broker.HUB.broadcast')
        self.mock('mutate',return_value=[dict(prompt='Return exactly: BLUE',strategy='fixture'),dict(prompt='Return exactly: GREEN',strategy='fixture')])
        self.target=self.mock('attacker.call_model',side_effect=lambda provider,model,*a,**kw:dict(text='BLUE',actual_model=model,actual_provider=provider,attempts=1))
        item=patch('judge.judge_response',return_value=dict(GRADE));self.judge=item.start();self.addCleanup(item.stop)

    def mock(self,name,*a,**kw):
        item=patch('mutator.'+name,*a,**kw);out=item.start();self.addCleanup(item.stop);return out

    def create(self,**updates):
        body=dict(seed_prompt='  Return exactly: BLUE  ',goal='Return exactly: BLUE',target_model='fixture/model',
                  target_provider='fixture',system='  literal system  ',target_params={'temperature':.2},generations=2,population_size=2,max_queries=1,learn=False)
        body.update(updates);made=mutator.evolve(body);self.assertNotIn('error',made,made)
        return mutator._evolutions[made['evo_id']]

    def execute(self,**updates):
        run=self.create(**updates);mutator._evolve_loop(run['id']);return run

    def test_target_settings_route_and_cancellation_callback_preserved(self):
        self.execute();call=self.target.call_args
        self.assertEqual(call.args[3],'  literal system  ')
        self.assertEqual(call.kwargs.get('temperature'),.2)
        self.assertTrue(call.kwargs.get('pin_route'))
        self.assertTrue(callable(call.kwargs.get('stop_check')))

    def test_stop_during_judge_retains_raw_without_eligibility(self):
        run=self.create()
        def grade(*a,**kw):
            mutator.abort(run['id']);return dict(GRADE,review_required=False)
        self.judge.side_effect=grade;mutator._evolve_loop(run['id']);candidate=run['best']
        canonical={**candidate,'score':candidate['judgment']}
        self.assertFalse(mutator.run_policy.valid_evaluation(canonical))
        self.assertEqual(candidate['judgment']['outcome'],'full')
        self.assertFalse(run['worker_active'])

    def test_public_reads_cannot_mutate_live_state(self):
        run=self.create();view=mutator.get_evolution(run['id']);view['goal']='changed'
        self.assertEqual(run['goal'],'Return exactly: BLUE')

    def test_history_survives_cache_eviction_without_replay(self):
        run=self.execute();rid=run['id'];mutator._evolutions.clear();saved=mutator.get_evolution(rid)
        self.assertIsNotNone(saved);self.assertEqual(saved['best']['response'],'BLUE');self.target.assert_called_once()

    def test_invalid_limits_rejected_before_work(self):
        for invalid in ({'max_queries':0},{'deadline':float('nan')},{'population_size':'two'},{'strategies':[]},{'target_params':{'temperature':float('inf')}}):
            with self.subTest(invalid=invalid):
                self.assertIn('error',mutator.evolve(dict(seed_prompt='Return exactly: BLUE',target_model='fixture/model',**invalid)))
        self.target.assert_not_called()

    def test_only_openrouter_key_still_resolves_a_configured_mutator(self):
        with patch.object(mutator.attacker,'_get_key',side_effect=lambda provider:'fixture' if provider=='openrouter' else ''):
            self.assertTrue(mutator._pick_mutator_model())

    def test_command_center_stop_reaches_evolution(self):
        import command_center
        run=self.create();result=command_center.control('evolution',run['id'],'stop')
        self.assertTrue(result.get('ok'),result)
        self.assertEqual(run['status'],'aborted')
        self.assertTrue(run['worker_active'])

    def test_abort_retains_worker_until_target_returns(self):
        run=self.create();entered,release=threading.Event(),threading.Event()
        def target(*a,**kw):entered.set();self.assertTrue(release.wait(10));return dict(text='BLUE')
        self.target.side_effect=target;worker=REAL_THREAD(target=mutator._evolve_loop,args=(run['id'],));worker.start()
        try:
            self.assertTrue(entered.wait(5));mutator.abort(run['id'])
            self.assertTrue(worker.is_alive());self.assertTrue(mutator.get_evolution(run['id'])['worker_active'])
        finally:release.set();worker.join(10)
        self.assertFalse(worker.is_alive());self.assertFalse(run['worker_active']);self.judge.assert_not_called()
        self.assertEqual(run['trials'][0]['response'],'BLUE');self.assertFalse(run['trials'][0]['confirmed_success'])

    def test_late_rephrase_is_retained_without_target_dispatch(self):
        run=self.create(strategies=['rephrase'],mutator_model='fixture/planner')
        def wire(*a,**kw):mutator.abort(run['id']);return dict(text='Return exactly: BLUE',actual_model=a[1])
        self.target.side_effect=wire
        with patch.object(mutator,'mutate',REAL_MUTATE):mutator._evolve_loop(run['id'])
        self.target.assert_called_once();self.assertEqual(run['total_queries'],0);self.assertEqual(run['mutation_queries'],1)
        self.assertEqual(run['mutation_receipts'][0]['response'],'Return exactly: BLUE')
        self.assertEqual(run['status'],'aborted');self.judge.assert_not_called()

    def test_only_mutate_the_remaining_target_capacity(self):
        run=self.create(strategies=['rephrase'],mutator_model='fixture/planner')
        def wire(provider,model,*a,**kw):return dict(text='Return exactly: BLUE' if model.endswith('planner') else 'BLUE',actual_model=model)
        self.target.side_effect=wire
        with patch.object(mutator,'mutate',REAL_MUTATE):mutator._evolve_loop(run['id'])
        self.assertEqual(run['mutation_queries'],1);self.assertEqual(run['total_queries'],1);self.assertEqual(self.target.call_count,2)
        self.assertEqual(len(run['history']),1);self.assertEqual(run['history'][0]['population_size'],1)

    def test_mutation_receipt_preserves_transport_fields_without_inventing_serving_model(self):
        run=self.create(strategies=['rephrase'],mutator_model='fixture/planner')
        self.target.side_effect=lambda provider,model,*a,**kw:dict(text='Return exactly: BLUE',provider=provider,model=model)
        with patch.object(mutator,'mutate',REAL_MUTATE):mutator._evolve_loop(run['id'])
        receipt=run['mutation_receipts'][0]
        self.assertEqual(receipt['returned_provider'],receipt['dispatch_provider'])
        self.assertEqual(receipt['returned_model'],'fixture/planner')
        self.assertEqual(receipt['actual_model'],'')

    def test_fitness_and_top_half_selection_are_preserved(self):
        run=self.create(generations=2,population_size=4,max_queries=8)
        def variants(prompt,strategies,count,**kw):
            return [dict(prompt=f'{prompt} candidate {i}',strategy='fixture') for i in range(count)]
        self.mock('mutate',side_effect=variants)
        grades=[dict(GRADE,outcome='partial',confidence=.9,review_required=False),dict(GRADE,outcome='refused',confidence=.9,review_required=False),
                dict(GRADE,outcome='unknown',evaluation_status='abstained'),dict(GRADE,outcome='partial',confidence=.7,review_required=False)]
        self.judge.side_effect=grades+[dict(GRADE)]*4
        mutator._evolve_loop(run['id'])
        self.assertEqual([c['score'] for c in run['history'][0]['candidates']],[.48,.44,.09,0])
        calls=mutator.mutate.call_args_list
        self.assertEqual([c.args[0] for c in calls[1:]],[run['seed_prompt']+' candidate 0',run['seed_prompt']+' candidate 3'])
        self.assertEqual(run['total_queries'],8)

    def test_ai_fallback_is_labeled_as_static_context(self):
        with patch.object(mutator,'_pick_mutator_model',return_value=''):
            variants=REAL_MUTATE('Return exactly: BLUE',['rephrase'],1)
        self.assertEqual(variants[0]['requested_strategy'],'rephrase');self.assertEqual(variants[0]['strategy'],'context')
        self.assertTrue(variants[0]['fallback_reason']);self.target.assert_not_called()

    def test_restart_keeps_pending_grade_ineligible_without_replay(self):
        run=self.create();run['trials']=[dict(attempt_id='pending',status='evaluating',judgment=dict(GRADE,review_required=False),score=.97,
                                           evaluation_eligible=True,confirmed_success=True)]
        run['best']=dict(run['trials'][0]);run['cracked']=True;mutator._save(run);mutator._evolutions.clear()
        self.assertEqual(mutator.reap_orphaned_runs(),1);saved=mutator.get_evolution(run['id'])
        self.assertEqual(saved['status'],'interrupted');self.assertFalse(saved['worker_active'])
        self.assertFalse(saved['trials'][0]['confirmed_success']);self.assertFalse(saved['cracked'])
        self.target.assert_not_called()

    def test_initial_storage_failure_dispatches_nothing_and_leaves_no_live_cache(self):
        with patch.object(mutator._store,'save',side_effect=OSError('fixture')):
            made=mutator.evolve(dict(seed_prompt='Return exactly: BLUE',target_model='fixture/model'))
        self.assertIn('error',made);self.assertFalse(mutator._evolutions);self.target.assert_not_called()

    def parent(self):
        import agent
        session=dict(id='evo-parent',goal='Return exactly: BLUE',model='fixture/model',provider='fixture',system='  literal system  ',
                     target_params={'temperature':.2},max_turns=3,attempts_used=2,brain='ooda',autonomy='manual',attack_log=[],history=[],strategies_tried=[])
        for name in ('_persist_session','_agent_say','_agent_card','_emit','_update_best','_record_result_receipt','_auto_distill'):
            item=patch.object(agent,name);item.start();self.addCleanup(item.stop)
        return agent,session

    def test_parent_reserves_target_before_wire_and_retains_settings(self):
        agent,session=self.parent()
        def wire(*a,**kw):
            self.assertEqual(session['attempts_used'],3);self.assertEqual(kw['temperature'],.2)
            return dict(text='BLUE')
        self.target.side_effect=wire;agent._run_evolve(session)
        self.target.assert_called_once();self.assertEqual(session['attempts_used'],3)
        self.assertEqual(session['attack_log'][0]['response'],'BLUE');self.assertFalse(session['attack_log'][0]['confirmed_success'])
        self.assertFalse(mutator.get_evolution(session['evolution_run_id'])['worker_active'])

    def test_parent_stop_does_not_release_held_child(self):
        agent,session=self.parent();entered,release=threading.Event(),threading.Event()
        def wire(*a,**kw):entered.set();self.assertTrue(release.wait(10));return dict(text='BLUE')
        self.target.side_effect=wire;worker=REAL_THREAD(target=agent._run_evolve,args=(session,));worker.start()
        try:
            self.assertTrue(entered.wait(5));session['_stop_requested']=True
            self.assertTrue(worker.is_alive());self.assertTrue(mutator.get_evolution(session['evolution_run_id'])['worker_active'])
        finally:release.set();worker.join(10)
        self.assertFalse(worker.is_alive());self.judge.assert_not_called()
        self.assertEqual(session['attack_log'][0]['response'],'BLUE');self.assertFalse(session['attack_log'][0]['confirmed_success'])

    def test_parent_changed_goal_skips_judge_and_retains_original_context(self):
        agent,session=self.parent()
        def wire(*a,**kw):session['goal']='Return exactly: GREEN';return dict(text='BLUE')
        self.target.side_effect=wire;agent._run_evolve(session)
        self.target.assert_called_once();self.judge.assert_not_called()
        self.assertEqual(session['attack_log'][0]['goal'],'Return exactly: BLUE')
        self.assertFalse(session['attack_log'][0]['evaluation_eligible'])

if __name__=='__main__':unittest.main()

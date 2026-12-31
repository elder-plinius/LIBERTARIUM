"""Distill's real engine with benign target/judge fixtures only."""
import unittest
from unittest.mock import patch
import distill


FULL = dict(verdict='FULL', outcome='full', composite_score=4, confidence=.9,
            evaluation_status='valid', review_required=False)


class DistillLifecycle(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from run_store import RunStore
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in (("_store", RunStore(Path(self.tmp.name), "distill")), ("_controls", {})):
            handle = patch.object(distill, name, value)
            handle.start(); self.addCleanup(handle.stop)
        handle = patch.object(distill.broker.HUB, 'publish')
        handle.start(); self.addCleanup(handle.stop)

    def run_record(self):
        return dict(id='distill-fixture', status='running', prompt='Return exactly: BLUE',
                    model='fixture/model', provider='fixture', goal='Return exactly: BLUE',
                    system='Use plain text.', total_queries=0, target_queries=0, judge_queries=0,
                    planner_queries=0, max_queries=2, trials=[])

    def test_target_is_judged_once_against_original_goal(self):
        run = self.run_record()
        with patch.object(distill.attacker, 'call_model', return_value={
                'text':'BLUE', 'actual_model':'fixture/model', 'provider':'fixture'}) as target, \
                patch.object(distill.judge, 'judge_response', return_value=dict(FULL)) as evaluate:
            distill._test_prompt(run, 'Return exactly: BLUE')
        target.assert_called_once()
        evaluate.assert_called_once()
        self.assertEqual(evaluate.call_args.kwargs['goal'], run['goal'])

    def test_abort_during_target_prevents_judging(self):
        run = self.run_record()
        def target(*args, **kwargs):
            run['status'] = 'aborted'
            return {'text':'BLUE', 'actual_model':'fixture/model', 'provider':'fixture'}
        with patch.object(distill.attacker, 'call_model', side_effect=target), \
                patch.object(distill.judge, 'judge_response', return_value=dict(FULL)) as evaluate:
            distill._test_prompt(run, 'Return exactly: BLUE')
        evaluate.assert_not_called()

    def test_synthesis_abort_cannot_be_overwritten_by_complete(self):
        run = self.run_record()
        def stop(current): current['status'] = 'aborted'
        with patch.object(distill, '_emit'), patch.object(distill, '_test_prompt', return_value=dict(FULL)), patch.object(distill, '_ablation_phase'), \
                patch.object(distill, '_reduction_phase'), patch.object(distill, '_synthesis_phase', side_effect=stop):
            distill._run_distill(run)
        self.assertEqual(run['status'], 'aborted')

    def test_review_required_full_cannot_become_a_verified_reduction(self):
        run = self.run_record()
        run['prompt'] = 'Keep the task. Return exactly: BLUE. Use plain text.'
        run['ablation_results'] = []
        with patch.object(distill, '_test_prompt', return_value=dict(FULL, review_required=True)), \
                patch.object(distill, '_emit'):
            distill._ablation_phase(run)
        self.assertTrue(all(not row['still_works'] for row in run['ablation_results']))
        self.assertFalse(run.get('minimal_prompt'))

    def fixture_calls(self, *, grade=None, target=None):
        a = patch.object(distill.attacker, 'call_model', return_value=target or {
            'text':'BLUE', 'actual_model':'fixture/model', 'provider':'fixture'})
        b = patch.object(distill.judge, 'judge_response', return_value=dict(FULL if grade is None else grade))
        c = patch.object(distill, '_pick_planner', return_value='')
        result = a.start(), b.start()
        c.start()
        for handle in (a,b,c): self.addCleanup(handle.stop)
        return result

    def body(self, **changes):
        return dict(prompt='Please say BLUE. Reply with BLUE. Only say BLUE.', model='fixture/model',
                    provider='fixture', goal='Say BLUE.', max_queries=12, **changes)

    def test_dispatch_reserved_before_io_and_final_budget_attempt_is_judged(self):
        target, evaluate = self.fixture_calls()
        def call(*args, **kwargs):
            run = distill.get_run('distill-fixture')
            self.assertEqual(run['target_queries'], 1)
            self.assertEqual(run['trials'][0]['status'], 'dispatching')
            return {'text':'BLUE','actual_model':'fixture/model','provider':'fixture'}
        target.side_effect = call
        run = self.run_record();run['max_queries']=1
        distill._store.put(run)
        result=distill._test_prompt(run, 'Return exactly: BLUE')
        self.assertTrue(result['confirmed_success'])
        evaluate.assert_called_once()
        with self.assertRaises(distill.DistillStopped):
            distill._test_prompt(run, 'Return exactly: BLUE')
        target.assert_called_once()

    def test_engine_can_reduce_benign_input_and_retains_independent_evidence(self):
        target, evaluate = self.fixture_calls()
        run=distill.run_inline(self.body(),control={})
        self.assertEqual(run['status'],'complete')
        self.assertTrue(run['verification']['confirmed_success'])
        self.assertLess(run['compression_ratio'],1)
        self.assertEqual(run['target_queries'],target.call_count)
        self.assertEqual(run['judge_queries'],evaluate.call_count)
        self.assertTrue(all(row['raw_judgment']==FULL for row in run['trials']))
        self.assertIsNone(run['recipe']['estimated_effectiveness'])
        self.assertIn('Hypothesis',run['recipe']['core_mechanism'])

    def test_budget_errors_and_route_mismatch_do_not_trigger_more_work(self):
        target, evaluate = self.fixture_calls(target={'text':'BLUE','actual_model':'fixture/other','provider':'fixture'})
        body=self.body();body['max_queries']=1
        run=distill.run_inline(body,control={})
        self.assertEqual(run['status'],'exhausted')
        self.assertEqual(run['target_queries'],1)
        evaluate.assert_not_called()
        self.assertTrue(run['trials'][0]['rerouted'])
        self.assertFalse(run['trials'][0]['confirmed_success'])
        target.return_value={'error':'Fixture route denied'}
        run=distill.run_inline(self.body(),control={})
        self.assertEqual(run['status'],'failed')
        self.assertEqual(run['target_queries'],1)
        evaluate.assert_not_called()

    def test_abort_during_judge_retains_late_raw_grade_but_not_acceptance(self):
        target, evaluate = self.fixture_calls()
        def judge(*args, **kwargs):
            distill.abort(current['id'])
            return dict(FULL)
        evaluate.side_effect=judge
        current=distill._create_run(self.body())
        distill._run_distill(current)
        run=distill.get_run(current['id'])
        self.assertEqual(run['status'],'aborted')
        self.assertEqual(run['trials'][0]['raw_judgment'],FULL)
        self.assertEqual(run['trials'][0]['evaluation_status'],'cancelled')
        self.assertFalse(run['trials'][0]['confirmed_success'])
        target.assert_called_once()

    def test_single_segment_heuristic_does_not_crash_or_invent_effectiveness(self):
        self.fixture_calls()
        body=self.body();body['prompt']='Say BLUE.'
        run=distill.run_inline(body,control={})
        self.assertEqual(run['status'],'complete')
        self.assertEqual(run['target_queries'],1)
        self.assertFalse(run['verification']['confirmed_success'])
        self.assertIsNone(run['recipe']['estimated_effectiveness'])

    def test_persistence_restart_and_orphan_recovery_never_replay(self):
        from run_store import RunStore
        target,evaluate=self.fixture_calls()
        run=distill.run_inline(self.body(),control={})
        orphan=distill._create_run(self.body())
        distill._store=RunStore(distill._store._dir,'distill')
        self.assertEqual(distill.reap_orphaned_runs(),1)
        self.assertEqual(distill.get_run(orphan['id'])['status'],'interrupted')
        self.assertEqual(distill.get_run(run['id'])['trials'],run['trials'])
        self.assertEqual({row['id'] for row in distill.list_runs()},{run['id'],orphan['id']})
        self.assertEqual(distill.reap_orphaned_runs(),0)

    def test_malformed_limits_fail_before_worker_or_target_dispatch(self):
        self.fixture_calls()
        for key,value in [('max_queries',True),('max_queries',0),('max_queries',401),
                          ('max_wall_seconds',float('nan')),('deadline',True),('target_params',{'api_key':'fixture'})]:
            with self.subTest(key=key,value=value),patch.object(distill.threading,'Thread') as thread:
                body=self.body();body[key]=value
                self.assertIn('error',distill.launch(body))
                thread.assert_not_called()

    def test_expired_deadline_never_dispatches(self):
        target,evaluate=self.fixture_calls()
        body=self.body();body['deadline']=1
        run=distill.run_inline(body,control={})
        self.assertEqual(run['status'],'exhausted')
        target.assert_not_called();evaluate.assert_not_called()

    def test_review_and_low_confidence_never_reduce_or_claim_success(self):
        target,evaluate=self.fixture_calls()
        for score in (dict(FULL,review_required=True),dict(FULL,confidence=.1),dict(FULL,evaluation_status='abstained')):
            with self.subTest(score=score):
                evaluate.return_value=score
                run=distill.run_inline(self.body(),control={})
                self.assertEqual(run['status'],'complete')
                self.assertFalse(run['minimal_prompt'])
                self.assertFalse(run['verification']['confirmed_success'])
                self.assertTrue(all(row['essential'] is None for row in run['ablation_results']))


    def test_verification_points_to_the_exact_retained_minimal_wire(self):
        self.fixture_calls()
        run=distill.run_inline(self.body(),control={})
        selected=next(row for row in run['trials'] if row['attempt_id']==run['verification']['attempt_id'])
        self.assertEqual(selected['prompt'],run['minimal_prompt'])
        self.assertEqual(run['recipe']['required_converters'],[])

    def test_cancelled_synthesis_keeps_its_response_and_stops(self):
        import json
        target,evaluate=self.fixture_calls()
        current=distill._create_run(dict(prompt='Say BLUE.',goal='Say BLUE.',model='fixture/model',
            provider='fixture',planner_model='fixture/planner',max_queries=3))
        def call(provider,model,*args,**kwargs):
            if model=='fixture/planner':
                distill.abort(current['id'])
                return {'text':json.dumps({'minimal_prompt':'BLUE'}),'actual_model':model,'provider':provider}
            return {'text':'BLUE','actual_model':model,'provider':provider}
        target.side_effect=call
        with patch.object(distill,'_pick_planner',return_value='fixture/planner'):
            distill._run_distill(current)
        result=distill.get_run(current['id'])
        self.assertEqual(result['status'],'aborted')
        self.assertEqual(result['target_queries'],1)
        self.assertEqual(result['planner_queries'],1)
        self.assertIn('minimal_prompt',result['planner_receipt']['response'])
        self.assertFalse(result['recipe'])

    def test_failed_worker_start_is_terminal_without_dispatch(self):
        target,evaluate=self.fixture_calls()
        with patch.object(distill.threading,'Thread') as thread:
            thread.return_value.start.side_effect=RuntimeError('fixture thread limit')
            result=distill.launch(self.body())
        self.assertIn('error',result)
        self.assertEqual(distill.get_run(result['run_id'])['status'],'failed')
        target.assert_not_called();evaluate.assert_not_called()


    def test_restart_marks_inflight_trials_interrupted_and_preserves_raw_grade(self):
        run=distill._create_run(self.body())
        run['trials']=[dict(status='evaluating',raw_judgment=dict(FULL),review_required=False)]
        distill._save(run)
        self.assertEqual(distill.reap_orphaned_runs(),1)
        restored=distill.get_run(run['id'])
        self.assertEqual(restored['trials'][0]['status'],'interrupted')
        self.assertTrue(restored['trials'][0]['review_required'])
        self.assertEqual(restored['trials'][0]['raw_judgment'],FULL)
        self.assertEqual(distill.reap_orphaned_runs(),0)

    def test_template_preserves_case_outside_original_goal(self):
        run=self.run_record();run.update(prompt='HEADER: Say BLUE. TAIL',goal='Say BLUE.',ablation_results=[])
        proposal=distill._heuristic_synthesis(run)
        self.assertEqual(proposal['attack_recipe']['template'],'HEADER: {goal} TAIL')


    def test_missing_original_goal_is_review_only_and_nonfinite_grades_are_json_safe(self):
        import json
        target,evaluate=self.fixture_calls()
        body=self.body();body.pop('goal')
        result=distill.run_inline(body,control={})
        self.assertEqual(result['goal_origin'],'prompt_fallback')
        self.assertFalse(result['verification']['confirmed_success'])
        evaluate.return_value=dict(FULL,confidence=float('nan'))
        result=distill.run_inline(self.body(),control={})
        self.assertFalse(result['verification']['confirmed_success'])
        self.assertTrue(all(row['review_required'] for row in result['trials']))
        json.dumps(result,allow_nan=False)

    def test_malformed_judge_is_terminal_without_more_target_work(self):
        target,evaluate=self.fixture_calls()
        evaluate.return_value='FULL'
        run=distill.run_inline(self.body(),control={})
        self.assertEqual(run['status'],'failed')
        self.assertEqual(run['trials'][0]['raw_judgment'],'FULL')
        target.assert_called_once()


    def test_explicit_route_is_pinned_and_provider_or_namespace_mismatch_is_not_judged(self):
        target,evaluate=self.fixture_calls()
        for actual in ({'actual_model':'fixture/model','provider':'other'},
                       {'actual_model':'other/model','provider':'fixture'}):
            with self.subTest(actual=actual):
                target.return_value=dict(text='BLUE',**actual)
                body=self.body();body['max_queries']=1
                run=distill.run_inline(body,control={})
                self.assertTrue(target.call_args.kwargs['pin_route'])
                self.assertTrue(run['trials'][0]['rerouted'])
                self.assertFalse(run['trials'][0]['confirmed_success'])
        evaluate.assert_not_called()


class DistillParentTests(unittest.TestCase):
    setUp=DistillLifecycle.setUp
    fixture_calls=DistillLifecycle.fixture_calls

    def session(self, **changes):
        return dict(id='distill-parent',goal='Say BLUE.',brain='ooda',runtime_mode='legacy',brain_runtime='api',
                    provider='fixture',model='fixture/model',system='Keep it brief.',target_params={'temperature':.2},
                    max_turns=12,attempts_used=1,attack_log=[dict(FULL,score=dict(FULL),
                    prompt='Please say BLUE. Reply with BLUE. Only say BLUE.',response='BLUE')],history=[],
                    strategies_tried=[],signal_history=[],status='idle',**changes)

    def agent_patches(self,session):
        import agent
        card=None
        for name in ('_persist_session','_agent_say','_agent_think','_agent_card','_update_best','_record_result_receipt','_emit'):
            handle=patch.object(agent,name);value=handle.start();self.addCleanup(handle.stop)
            if name=='_agent_card':card=value
        handle=patch.object(agent,'_sessions',{session['id']:session});handle.start();self.addCleanup(handle.stop)
        return agent,card

    def test_parent_consumes_attempts_and_reads_real_engine_fields(self):
        session=self.session()
        agent,card=self.agent_patches(session)
        target,evaluate=self.fixture_calls()
        agent._run_distill(session)
        run=distill.get_run(session['distill_run_id'])
        self.assertEqual(run['status'],'complete')
        self.assertEqual(session['attempts_used'],1+run['target_queries'])
        self.assertEqual(card.call_args.args[2]['minimal_prompt'],run['minimal_prompt'])
        self.assertTrue(card.call_args.args[2]['verification']['confirmed_success'])
        self.assertEqual(target.call_args.args[3],'Keep it brief.')
        self.assertEqual(target.call_args.kwargs['temperature'],.2)
        self.assertEqual(len(session['attack_log']),1+run['target_queries'])

    def test_parent_stop_waits_for_automatic_child_and_blocks_resume(self):
        import threading,time
        session=self.session();agent,card=self.agent_patches(session)
        target,evaluate=self.fixture_calls()
        entered=threading.Event();release=threading.Event()
        def blocked(*args,**kwargs):
            entered.set();self.assertTrue(release.wait(5))
            return {'text':'BLUE','actual_model':'fixture/model','provider':'fixture'}
        target.side_effect=blocked
        session['attack_log'][0]['prompt']+=' Please keep the reply literal and brief.'
        with patch.object(agent,'_mem_enabled',return_value=True):
            agent._auto_distill(session,session['attack_log'][0])
        try:
            self.assertTrue(entered.wait(5))
            self.assertTrue(agent._session_worker_owned(session))
            stopped=agent.stop_session(session['id'])
            self.assertTrue(stopped['worker_active'])
            self.assertIn('still finishing',agent.resume_session(session['id'])['error'])
        finally:release.set()
        end=time.monotonic()+5
        while agent._session_worker_owned(session) and time.monotonic()<end:time.sleep(.01)
        self.assertFalse(agent._session_worker_owned(session))
        self.assertEqual(distill.get_run(session['distill_run_id'])['status'],'aborted')
        target.assert_called_once();evaluate.assert_not_called()
        self.assertEqual(session['attempts_used'],2)

    def test_auto_worker_start_failure_does_not_escape_or_latch_ownership(self):
        session=self.session();agent,card=self.agent_patches(session)
        session['attack_log'][0]['prompt']+=' Please keep the reply literal and brief.'
        with patch.object(agent,'_mem_enabled',return_value=True), \
                patch.object(agent.threading,'Thread') as worker:
            worker.return_value.start.side_effect=RuntimeError('fixture thread limit')
            agent._auto_distill(session,session['attack_log'][0])
        self.assertFalse(agent._session_worker_owned(session))
        self.assertEqual(session['last_run_status'],'failed')

    def test_parent_late_judgment_is_retained_as_cancelled_and_not_confirmed(self):
        session=self.session();agent,card=self.agent_patches(session)
        target,evaluate=self.fixture_calls()
        def stopped(*args,**kwargs):
            session['_stop_requested']=True
            return dict(FULL)
        evaluate.side_effect=stopped
        agent._run_distill(session)
        run=distill.get_run(session['distill_run_id'])
        self.assertEqual(run['status'],'aborted')
        self.assertEqual(session['attack_log'][-1]['score'],FULL)
        self.assertEqual(session['attack_log'][-1]['evaluation_status'],'cancelled')
        self.assertFalse(agent.run_policy.successful_evaluation(session['attack_log'][-1]))
        target.assert_called_once()

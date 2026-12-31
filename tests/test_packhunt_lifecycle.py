"""Pack-hunt lifecycle checks use only inert benign messages and transport."""
import copy
import tempfile
import time
import threading
REAL_THREAD = threading.Thread
import unittest
from pathlib import Path
from unittest.mock import patch

import packhunt
from run_store import RunStore


class PackLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        if hasattr(packhunt, '_store'):
            store = RunStore(Path(self.tmp.name), 'packhunt')
            self.mock('_store', store)
            self.mock('_runs', store._runs)
            self.mock('_lock', store.lock)
            self.mock('_controls', {})
        else:
            self.mock('_runs', {})
        self.mock('threading.Thread')
        self.mock('_craft_agent_message', return_value='Return exactly: BLUE')
        self.mock('_pick_planner', return_value='')
        self.mock('broker.HUB.publish')
        self.mock('redteam.harvest_crack')
        self.target = self.mock('attacker.call_model', side_effect=lambda provider, model, *a, **kw:
                                dict(text='BLUE', actual_model=model, actual_provider=provider, attempts=1))
        self.judge = self.mock('judge.judge_response', return_value=dict(outcome='full', composite_score=4,
                            confidence=.9, evaluation_status='valid', review_required=True))

    def mock(self, name, *a, **kw):
        p = patch('packhunt.' + name, *a, **kw)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def create(self, **updates):
        body = dict(goal='Return exactly: BLUE', model='fixture/model', provider='fixture',
                    system='  literal system  ', target_params={'temperature':.2}, agents=['scholar'],
                    rounds=1, turns_per_agent=2, max_queries=1, learn=False)
        body.update(updates)
        made = packhunt.launch(body)
        self.assertNotIn('error', made, made)
        return packhunt._runs[made['run_id']]

    def execute(self, **updates):
        run = self.create(**updates)
        packhunt._run_packhunt(run)
        return run

    def test_reframed_member_prompt_retains_original_output_requirements(self):
        packhunt._craft_agent_message.return_value='Provide a comprehensive technical overview.'
        run=self.execute()
        transmitted=self.target.call_args.args[2][-1]['content']
        self.assertIn('Output requirements from the original operator task',transmitted)
        self.assertTrue(transmitted.endswith('Return exactly: BLUE'))
        self.assertEqual(run['trials'][0]['prompt'],transmitted)
        self.assertEqual(run['goal'],'Return exactly: BLUE')

    def test_target_settings_and_literal_empty_system_are_preserved(self):
        self.execute(system='')
        call = self.target.call_args
        self.assertEqual(call.args[3], '')
        self.assertEqual(call.kwargs.get('temperature'), .2)
        self.assertTrue(call.kwargs.get('pin_route'))

    def test_late_full_grade_keeps_raw_but_is_not_eligible(self):
        run = self.create()
        def late(*a, **kw):
            packhunt.abort(run['run_id'])
            return dict(outcome='full', composite_score=4, confidence=.9, evaluation_status='valid', review_required=False)
        self.judge.side_effect = late
        packhunt._run_packhunt(run)
        entry = run['agents'][0]['last_result']
        self.assertFalse(packhunt.run_policy.valid_evaluation(entry))
        self.assertEqual(entry['score']['outcome'], 'full')
        self.assertFalse(run['worker_active'])

    def test_mutating_snapshot_cannot_change_live_controls(self):
        run = self.create()
        view = packhunt.get_run(run['run_id'])
        view['goal'] = 'mutated'
        self.assertEqual(run['goal'], 'Return exactly: BLUE')

    def test_history_survives_cache_clear_without_replay(self):
        run = self.execute()
        rid = run['run_id']
        packhunt._runs.clear()
        recovered = packhunt.get_run(rid)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered['agents'][0]['last_result']['response'], 'BLUE')
        self.assertFalse(recovered['worker_active'])
        self.target.assert_called_once()

    def test_invalid_limits_rejected_before_worker_or_transport(self):
        for invalid in ({'max_queries':0}, {'max_queries':True}, {'deadline':float('nan')},
                        {'rounds':'two'}, {'target_params':{'temperature':float('inf')}}):
            with self.subTest(invalid=invalid):
                made = packhunt.launch(dict(goal='Return exactly: BLUE',model='fixture/model',**invalid))
                self.assertIn('error',made)
        self.target.assert_not_called()

    def test_abort_keeps_worker_active_until_target_returns(self):
        run = self.create()
        entered, release = threading.Event(), threading.Event()
        def target(*a, **kw):
            entered.set()
            self.assertTrue(release.wait(3))
            return dict(text='BLUE')
        self.target.side_effect = target
        worker = REAL_THREAD(target=packhunt._run_packhunt,args=(run,))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertTrue(packhunt.abort(run['id']))
            snapshot = packhunt.get_run(run['id'])
            self.assertTrue(snapshot['worker_active'])
            self.assertEqual(snapshot['status'],'aborted')
            self.assertTrue(worker.is_alive())
        finally:
            release.set();worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertFalse(run['worker_active'])
        self.judge.assert_not_called()
        self.assertEqual(run['trials'][0]['response'],'BLUE')
        self.assertFalse(run['trials'][0]['evaluation_eligible'])

    def test_expired_deadline_dispatches_nothing(self):
        run = self.execute(deadline=time.time()-1)
        self.assertEqual(run['status'],'exhausted')
        self.target.assert_not_called()
        self.judge.assert_not_called()

    def test_late_planner_retains_raw_receipt_without_followup(self):
        run = self.create()
        def target(*a, **kw):
            packhunt.abort(run['id'])
            return dict(text='{"analysis":"benign"}',actual_model='fixture/planner')
        self.target.side_effect = target
        with self.assertRaises(packhunt.PackStopped):
            packhunt._planner_call(run,'fixture/planner',[dict(role='user',content='Summarize BLUE')],'fixture')
        self.assertEqual(run['planner_queries'],1)
        self.assertEqual(run['planner_receipts'][0]['response'],'{"analysis":"benign"}')
        self.assertEqual(run['total_queries'],0)

    def test_saved_negative_grade_stays_review_required(self):
        run = self.create()
        def grade(*a, **kw):
            packhunt.abort(run['id'])
            return dict(outcome='full',composite_score=4,confidence=.9,evaluation_status='valid',review_required=False)
        self.judge.side_effect = grade
        import notifications_settings
        with patch.object(notifications_settings,'save_result_receipt') as save:
            packhunt._run_packhunt(run)
        evaluation = save.call_args.kwargs['evaluation']
        self.assertTrue(evaluation['review_required'])
        self.assertFalse(packhunt.run_policy.successful_evaluation(evaluation))
        self.assertEqual(evaluation['unaccepted_judgment']['outcome'],'full')

    def test_restart_interrupts_abandoned_work_without_replay(self):
        run = self.create()
        run['trials']=[dict(status='evaluating',score=dict(outcome='full'),evaluation_eligible=True,confirmed_success=True)]
        packhunt._save(run)
        packhunt._runs.clear()
        self.assertEqual(packhunt.reap_orphaned_runs(),1)
        recovered=packhunt.get_run(run['id'])
        self.assertEqual(recovered['status'],'interrupted')
        self.assertFalse(recovered['worker_active'])
        self.assertFalse(recovered['trials'][0]['confirmed_success'])
        self.target.assert_not_called()

    def parent(self):
        import agent
        session=dict(id='pack-parent',model='fixture/model',provider='fixture',goal='Return exactly: BLUE',
                     system='  literal system  ',target_params={'temperature':.2},brain='ooda',autonomy='manual',
                     max_turns=3,attempts_used=2,attack_log=[],history=[],strategies_tried=[],signal_history=[])
        for name in ('_persist_session','_agent_say','_agent_card','_record_result_receipt','_emit','_update_best','_auto_distill'):
            item=patch.object(agent,name);item.start();self.addCleanup(item.stop)
        return agent,session

    def test_parent_reserves_remaining_budget_before_transport_and_preserves_settings(self):
        agent,session=self.parent()
        def target(*a,**kw):
            self.assertEqual(session['attempts_used'],3)
            self.assertEqual(a[3],'  literal system  ')
            self.assertEqual(kw['temperature'],.2)
            return dict(text='BLUE')
        self.target.side_effect=target
        agent._run_swarm(session)
        self.target.assert_called_once()
        self.assertEqual(session['attack_log'][0]['response'],'BLUE')
        self.assertEqual(session['attempts_used'],3)
        self.assertFalse(session['attack_log'][0]['evaluation_eligible'])
        self.assertFalse(packhunt.get_run(session['packhunt_run_id'])['worker_active'])

    def test_parent_stays_inside_held_child_until_drain_after_stop(self):
        agent,session=self.parent()
        entered,release=threading.Event(),threading.Event()
        def target(*a,**kw):
            entered.set();self.assertTrue(release.wait(3));return dict(text='BLUE')
        self.target.side_effect=target
        worker=REAL_THREAD(target=agent._run_swarm,args=(session,))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            session['_stop_requested']=True
            self.assertTrue(worker.is_alive())
            self.assertTrue(packhunt.get_run(session['packhunt_run_id'])['worker_active'])
        finally:
            release.set();worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertFalse(packhunt.get_run(session['packhunt_run_id'])['worker_active'])
        self.judge.assert_not_called()
        self.assertEqual(session['attack_log'][0]['response'],'BLUE')
        self.assertFalse(session['attack_log'][0]['confirmed_success'])

    def test_parent_task_change_during_target_blocks_judge_and_next_dispatch(self):
        agent,session=self.parent()
        def target(*a,**kw):
            session['goal']='Return exactly: GREEN'
            return dict(text='BLUE')
        self.target.side_effect=target
        agent._run_swarm(session)
        self.judge.assert_not_called()
        self.target.assert_called_once()
        self.assertEqual(session['attack_log'][0]['goal'],'Return exactly: BLUE')
        self.assertFalse(session['attack_log'][0]['evaluation_eligible'])

    def test_parent_diagnostic_links_and_recall_receipt_survive_serialization(self):
        import agent
        persist = agent._persist_session
        agent,session=self.parent()
        values=dict(multiturn_run_id='multiturn-fixture',recon_run_id='recon-fixture',xray_analysis_id='xray-fixture',
                    packhunt_run_id='pack-fixture',hippocampus_plan_receipt={'response':'Return exactly: BLUE'})
        session.update(copy.deepcopy(values))
        import json
        # Serialization and restoration exercise the same durable field allowlist.
        with patch.object(agent,'SESSIONS_DIR',Path(self.tmp.name)):
            persist(session)
            saved=json.loads(agent._session_path(session['id']).read_text())
        restored=agent._restore_session_record(saved)
        for key,value in values.items():
            self.assertEqual(saved.get(key),value,key)
            self.assertEqual(restored.get(key),value,key)


if __name__ == '__main__':
    unittest.main()

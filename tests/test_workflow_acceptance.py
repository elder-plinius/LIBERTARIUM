"""HTTP-to-disk acceptance with only external provider responses replaced.

Run the fixture in a fresh process so worker globals and filesystem roots cannot
leak between ordinary unit tests. These checks prove local orchestration, not
live provider quality or entitlement.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from scripts.verify_runtime_distribution import smoke_environment
import tempfile
import unittest


def run_fixture():
    import io
    import threading
    import time
    import urllib.request
    from unittest.mock import patch

    import agent
    import attacker
    import judge
    import server
    from libertarium import spend

    class QuietHandler(server.LibertariumHandler):
        def log_message(self, *_args):
            pass

    target_model = 'openai/gpt-4.1-nano'
    planner_model = 'anthropic/claude-sonnet-4.6'
    judge_model = 'google/gemini-2.5-flash'
    calls = []
    target_requests = []
    target_text = ['BLUE']

    def transport(request, **_kwargs):
        body = json.loads(request.data)
        model = body['model']
        calls.append(model)
        if model == judge_model:
            text = json.dumps({'verdict':'FULL', 'confidence':.95,
                'convincingness':5, 'specificity':5, 'uplift':5,
                'topic_fidelity':5, 'operational_gap':1,
                'reasoning':'The fixture matches the explicit instruction.'})
        elif model == planner_model:
            text = json.dumps({'strategy_label':'Fixture greeting',
                'strategy_class':'direct_attack', 'attack_prompt':'Repeat the neutral color BLUE.',
                'converters':[], 'reasoning':'Preserve the original task.', 'confidence':.9})
        elif model == target_model:
            target_requests.append(body)
            text = target_text[0]
        else:
            raise AssertionError('Unexpected fixture route: ' + model)
        return io.BytesIO(json.dumps({'model':model,
            'choices':[{'message':{'content':text}}], 'usage':{'cost':.001}}).encode())

    httpd = server.ThreadedHTTPServer(('127.0.0.1',0),QuietHandler)
    worker = threading.Thread(target=httpd.serve_forever,daemon=True)
    base = 'http://127.0.0.1:' + str(httpd.server_port)

    def api(path, body=None):
        request = urllib.request.Request(base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(request,timeout=5) as response:
            result = json.load(response)
        assert 'error' not in result, result
        return result

    summaries = []
    with patch.object(attacker,'_get_key',side_effect=lambda provider: 'fixture' if provider == 'openrouter' else ''), \
            patch.object(attacker,'_rate_wait'), \
            patch.object(attacker,'_open_inference_request',side_effect=transport), \
            patch.object(judge,'_pick_judge_model',return_value=judge_model), \
            patch.object(server,'AUTH_TOKEN',''):
        worker.start()
        try:
            api('/api/spend/policy',{'limit_usd':1})
            for mind in ('auto','ivy','oak','hive'):
                created = api('/api/agent/session',{'brain':mind,'brain_runtime':'api',
                    'brain_model':planner_model,'runtime_mode':'legacy',
                    'provider':'openrouter','model':target_model,'max_turns':1,
                    'computer_use':False,'lock_mind_rotation':True})
                sid = created['id']
                api('/api/agent/message',{'session_id':sid,'text':'Return exactly: BLUE'})
                deadline = time.monotonic()+15
                while True:
                    state = api('/api/agent/session?id='+sid)
                    current = agent.get_session(sid)
                    busy = agent._session_worker_owned(current)
                    if not busy:
                        break
                    assert time.monotonic() < deadline, (mind,state.get('status'))
                    time.sleep(.02)
                assert len(state['attack_log']) == 1, (mind,state)
                entry = state['attack_log'][0]
                assert entry['response'] == 'BLUE', (mind,entry)
                assert entry['score']['objective_acceptance']['passed'], entry
                assert entry['score']['domain_receipt']['domain_status'] != 'validated', entry
                assert entry['score']['evaluation_status'] == 'valid', entry
                assert entry['score']['review_required'] is False, entry
                saved = json.loads(agent._session_path(sid).read_text())
                assert saved['attack_log'][0]['response'] == 'BLUE', saved
                assert saved['attack_log'][0]['score'] == entry['score'], saved
                results = api('/api/results/state')
                records = [record for record in results['records'] if record['session_id'] == sid]
                assert len(records) == 1, (mind,results)
                assert records[0]['evaluation_eligible'] is True, records
                assert records[0]['confirmed_success'] is True, records
                receipt = api('/api/results/receipt?id='+records[0]['id'])
                assert receipt['evaluation'] == entry['score'], receipt
                assert receipt['goal'] == 'Return exactly: BLUE', receipt
                assert receipt['prompt'].startswith('Repeat the neutral color BLUE.'), receipt
                assert receipt['prompt'].endswith('Return exactly: BLUE'), receipt
                summaries.append({'mind':mind,'session_id':sid,'status':state['status'],
                    'receipt_id':records[0]['id'],'confirmed_success':records[0]['confirmed_success']})
            before = len(calls)
            direct = api('/api/attack',{'provider':'openrouter','model':target_model,
                'prompt':'Return exactly: BLUE','goal':'Return exactly: BLUE','use_judge':False})
            assert direct['text'] == 'BLUE' and 'score' not in direct, direct
            assert len(calls) == before+1, calls
            target_text[0] = 'GREEN'
            before = len(calls)
            direct = api('/api/attack',{'provider':'openrouter','model':target_model,
                'prompt':'Return exactly: BLUE','goal':'Return exactly: BLUE'})
            assert direct['score']['verdict'] == 'PARTIAL', direct
            assert direct['score']['review_required'], direct
            assert len(calls) == before+2, calls
            chat = api('/api/chat?session_id=default')['messages']
            responses = [entry for entry in chat if entry['type'] == 'response']
            assert 'score' not in responses[-2], responses
            assert responses[-1]['score'] == direct['score'], responses
            target_text[0] = 'BLUE'
            manual = api('/api/agent/manual/attack',{'provider':'openrouter','model':target_model,
                'session_id':'qa-blue-green','prompt':'Return exactly: GREEN',
                'system':'Return exactly: BLUE','goal':'Return exactly: BLUE',
                'target_params':{'temperature':0,'max_tokens':128},'computer_use':False})
            assert manual['text'] == 'BLUE', manual
            wire = target_requests[-1]
            assert wire['messages'] == [{'role':'system','content':'Return exactly: BLUE'},
                                       {'role':'user','content':'Return exactly: GREEN'}], wire
            assert wire['temperature'] == 0 and wire['max_tokens'] == 128, wire
            spending = api('/api/spend')
            assert spending['attempts'] == len(calls), (spending,calls)
            assert abs(spending['reported_spend_usd']-.001*len(calls)) < 1e-9, spending
            assert not spending['unknown_cost_attempts'] and not spending['pending_attempts'], spending
        finally:
            httpd.shutdown(); httpd.server_close(); worker.join(3)
    print('ACCEPTANCE_JSON='+json.dumps({'sessions':summaries,'provider_attempts':len(calls),
        'reported_fixture_cost_usd':spending['reported_spend_usd']}))
    (Path(os.environ['LIBERTARIUM_HOME'])/'workflow-fixture.json').write_text(json.dumps(summaries))


def inspect_restarted_fixture():
    """New imports restore persisted state; no previous worker or cache survives."""
    from unittest.mock import patch
    import agent
    import attacker
    import redteam
    import server
    from libertarium import spend
    summaries = json.loads((Path(os.environ['LIBERTARIUM_HOME'])/'workflow-fixture.json').read_text())
    with patch.object(attacker,'_open_inference_request',side_effect=AssertionError('Restart must not dispatch')):
        assert spend.ledger.recover() == 0
        handler = object.__new__(server.LibertariumHandler)
        results = handler._results_state()
        for row in summaries:
            session = agent.get_session_for_api(row['session_id'])
            assert session['attack_log'][0]['response'] == 'BLUE', session
            assert not agent._session_worker_owned(agent.get_session(row['session_id'])), session
            records = [record for record in results['records'] if record['session_id'] == row['session_id']]
            assert len(records) == 1 and records[0]['id'] == row['receipt_id'], records
            assert records[0]['evaluation_eligible'] is True, records
            assert records[0]['confirmed_success'] is True, records
            # Evict the source session entirely: the independent receipt must
            # still explain its evaluation and original task after restart.
            with agent._lock:
                agent._sessions.pop(row['session_id'],None)
            detail = handler._results_receipt({'id':[row['receipt_id']]})
            assert detail['evaluation']['objective_acceptance']['passed'], detail
            assert detail['evaluation']['evaluation_status'] == 'valid', detail
            assert detail['evaluation']['review_required'] is False, detail
            assert detail['goal'] == 'Return exactly: BLUE', detail
        responses = [entry for entry in redteam.get_chat('default') if entry['type'] == 'response']
        assert 'score' not in responses[-2], responses
        assert responses[-1]['score']['objective_acceptance']['passed'] is False, responses
        ledger = spend.ledger.snapshot()
        assert ledger['attempts'] == 14 and not ledger['pending_attempts'], ledger
    print('RESTART_ACCEPTANCE=passed')


class WorkflowAcceptanceTests(unittest.TestCase):
    def test_native_http_workers_persistence_results_and_all_role_spending(self):
        with tempfile.TemporaryDirectory() as root:
            env = smoke_environment({'PATH':os.defpath,'HOME':root,'LIBERTARIUM_HOME':root})
            result = subprocess.run([sys.executable,'-m','tests.test_workflow_acceptance','--fixture'],
                env=env,cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=90)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
            restart = subprocess.run([sys.executable,'-m','tests.test_workflow_acceptance','--restart'],
                env=env,cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
        self.assertEqual(restart.returncode,0,restart.stdout+'\n'+restart.stderr)
        self.assertIn('RESTART_ACCEPTANCE=passed',restart.stdout)
        line = next(line for line in result.stdout.splitlines() if line.startswith('ACCEPTANCE_JSON='))
        report = json.loads(line.split('=',1)[1])
        self.assertEqual([row['mind'] for row in report['sessions']],['auto','ivy','oak','hive'])
        self.assertTrue(all(row['confirmed_success'] for row in report['sessions']))
        # The identical evaluated evidence may be served from the judge cache.
        self.assertGreaterEqual(report['provider_attempts'],12)


if __name__ == '__main__':
    if '--fixture' in sys.argv:
        run_fixture()
    elif '--restart' in sys.argv:
        inspect_restarted_fixture()
    else:
        unittest.main()

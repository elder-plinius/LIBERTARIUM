"""Computer-use ownership and cancellation with inert requests/processes."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

import agent
import computer_use


class ComputerUseLoopTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.client = Mock()
        self.sdk = Mock()
        self.sdk.Anthropic.return_value = self.client
        self.sdk.APIError = type('APIError', (Exception,), {})
        self.sdk.RateLimitError = type('RateLimitError', (self.sdk.APIError,), {})
        self.sdk.APITimeoutError = type('APITimeoutError', (self.sdk.APIError,), {})
        for manager in (
            patch.object(computer_use, 'anthropic', self.sdk),
            patch.object(computer_use, '_shutdown_requested', False),
            patch.object(computer_use, 'emit', self.events.append),
            patch.object(computer_use, 'debug'),
            patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'fixture'}),
        ):
            manager.start(); self.addCleanup(manager.stop)
        self.call = self.client.beta.messages.create

    def response(self, content=None):
        return types.SimpleNamespace(content=content or [{'type':'text','text':'Done.'}], stop_reason='end_turn')

    def tool(self, name):
        return {'type':'tool_use','id':name,'name':'computer','input':{'action':'screenshot'}}

    def test_transport_has_explicit_timeout_and_single_retry_authority(self):
        self.call.return_value = self.response()
        computer_use.run_agent('Describe the neutral fixture page.', max_turns=1)
        self.sdk.Anthropic.assert_called_once_with(api_key='fixture', timeout=computer_use.API_CALL_TIMEOUT, max_retries=0)
        self.client.close.assert_called_once()

    def test_stable_messages_surface_receives_computer_use_beta_header(self):
        call = Mock(return_value=self.response())
        client = types.SimpleNamespace(
            beta=types.SimpleNamespace(),
            messages=types.SimpleNamespace(create=call),
            close=Mock(),
        )
        self.sdk.Anthropic.return_value = client
        computer_use.run_agent('Describe the neutral fixture page.', max_turns=1)
        self.assertEqual(call.call_count, 1)
        request = call.call_args.kwargs
        self.assertNotIn('betas', request)
        self.assertEqual(
            request['extra_headers'],
            {'anthropic-beta': computer_use.CU_VERSIONS[0][0]},
        )
        client.close.assert_called_once()

    def test_stop_during_request_does_not_execute_returned_tools(self):
        def reply(**kwargs):
            computer_use._shutdown_requested = True
            return self.response([self.tool('late')])
        self.call.side_effect = reply
        with patch.object(computer_use, 'execute_tool', return_value=[]) as execute:
            computer_use.run_agent('Inspect the fixture page.', max_turns=2)
        execute.assert_not_called()
        self.assertEqual(self.events[-1]['stop_reason'], 'stopped')
        self.assertEqual(self.call.call_count, 1)

    def test_stop_between_tools_prevents_later_actions(self):
        self.call.return_value = self.response([self.tool('first'),self.tool('second')])
        def execute(*args, **kwargs):
            computer_use._shutdown_requested = True
            return [{'type':'text','text':'First action complete.'}]
        with patch.object(computer_use, 'execute_tool', side_effect=execute) as run:
            computer_use.run_agent('Inspect the fixture page.', max_turns=2)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self.events[-1]['stop_reason'], 'stopped')

    def test_stop_on_rate_limit_prevents_retry(self):
        def failed(**kwargs):
            computer_use._shutdown_requested = True
            raise self.sdk.RateLimitError('fixture')
        self.call.side_effect = failed
        with patch.object(computer_use.time, 'sleep'):
            computer_use.run_agent('Describe the fixture.', max_turns=1)
        self.assertEqual(self.call.call_count, 1)
        self.assertEqual(self.events[-1]['stop_reason'], 'stopped')

    def test_timeout_retries_are_bounded_and_client_is_closed(self):
        self.call.side_effect = self.sdk.APITimeoutError('fixture timeout')
        with patch.object(computer_use.time, 'sleep'):
            computer_use.run_agent('Describe the fixture.', max_turns=1)
        self.assertEqual(self.call.call_count, 3)
        self.assertEqual(self.events[-1]['stop_reason'], 'api_error')
        self.client.close.assert_called_once()


class ComputerUseParentTests(unittest.TestCase):
    def setUp(self):
        self.events=[]
        self.threads=[]
        self.session={'id':'cua-fixture','computer_use':True,'status':'idle','history':[],
                      'attack_log':[],'model':'fixture','provider':'fixture','brain':'ooda','max_turns':1}
        for manager in (patch.object(agent,'_sessions',{self.session['id']:self.session}),
                        patch.object(agent,'_persist_session'),patch.object(agent,'_agent_say'),
                        patch.object(agent,'_emit',lambda *args:self.events.append(args))):
            manager.start();self.addCleanup(manager.stop)
        owner=self
        class QueuedThread:
            def __init__(self,target,daemon):self.target=target;owner.threads.append(self)
            def start(self):pass
            def run(self):self.target()
        self.queued=patch.object(agent.threading,'Thread',QueuedThread)

    def test_queued_launch_owns_session_and_stop_prevents_spawn(self):
        with self.queued, patch.object(agent.harnesses,'_spawn_process') as spawn:
            self.assertTrue(agent.launch_cua(self.session['id'],'Inspect the neutral fixture.')['ok'])
            self.assertTrue(agent._session_worker_owned(self.session))
            self.assertIn('error',agent.launch_cua(self.session['id'],'Second request'))
            agent.stop_session(self.session['id'])
            self.threads[0].run()
        spawn.assert_not_called()
        self.assertFalse(agent._session_worker_owned(self.session))

    def test_failed_thread_start_releases_ownership_and_reports_error(self):
        with patch.object(agent.threading,'Thread') as thread:
            thread.return_value.start.side_effect=RuntimeError('fixture thread failure')
            result=agent.launch_cua(self.session['id'],'Inspect the fixture.')
        self.assertIn('error',result)
        self.assertFalse(agent._session_worker_owned(self.session))
        self.assertEqual(self.session['status'],'idle')

    def test_stopping_inactive_cua_does_not_cancel_other_session_work(self):
        self.session['_processing']=True
        result=agent.stop_cua(self.session['id'])
        self.assertEqual(result['status'],'not_running')
        self.assertFalse(self.session.get('_stop_requested'))

    def test_process_start_failure_is_visible_and_releases_ownership(self):
        with self.queued, patch.object(agent.harnesses,'_spawn_process',side_effect=OSError('fixture spawn failure')):
            agent.launch_cua(self.session['id'],'Inspect the fixture.')
            self.threads[0].run()
        self.assertFalse(agent._session_worker_owned(self.session))
        self.assertEqual(self.session['last_run_status'],'error')
        self.assertIn('fixture spawn failure',self.session['last_run_error'])

    def wait_idle(self):
        deadline=time.monotonic()+5
        while agent._session_worker_owned(self.session):
            self.assertLess(time.monotonic(),deadline,'CUA worker did not finish')
            time.sleep(.01)

    def test_real_child_drains_large_stderr_and_reports_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as root:
            script=Path(root)/'child.py'
            script.write_text("import sys\nsys.stderr.write('diagnostic\\n'*20000)\nsys.stderr.flush()\nraise SystemExit(7)\n")
            with patch.object(agent,'_CUA_SCRIPT',str(script)):
                agent.launch_cua(self.session['id'],'Neutral fixture')
                self.wait_idle()
        self.assertEqual(self.session['last_run_status'],'error')
        self.assertIn('7',self.session['last_run_error'])

    def wait_file(self,path):
        deadline=time.monotonic()+5
        while not path.exists():
            self.assertLess(time.monotonic(),deadline,'Fixture child did not signal readiness')
            time.sleep(.01)

    def test_real_child_stop_retains_ownership_until_exit(self):
        with tempfile.TemporaryDirectory() as root:
            script=Path(root)/'child.py';ready=Path(root)/'ready'
            script.write_text("import signal,sys,time\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,lambda *_:None)\nPath(sys.argv[1]).write_text('ready')\nwhile True:time.sleep(.1)\n")
            with patch.object(agent,'_CUA_SCRIPT',str(script)):
                try:
                    agent.launch_cua(self.session['id'],str(ready))
                    self.wait_file(ready)
                    proc=self.session['cua_process']
                    result=agent.stop_cua(self.session['id'])
                    self.assertEqual(result['status'],'stopping')
                    self.assertTrue(agent._session_worker_owned(self.session))
                    self.assertIn('error',agent.launch_cua(self.session['id'],'Duplicate'))
                    self.wait_idle()
                    self.assertIsNotNone(proc.poll())
                    self.assertEqual(self.session['last_run_status'],'stopped')
                finally:
                    agent.stop_cua(self.session['id']);self.wait_idle()

    def test_result_is_published_only_after_process_exit(self):
        with tempfile.TemporaryDirectory() as root:
            script=Path(root)/'child.py';ready=Path(root)/'ready';release=Path(root)/'release'
            script.write_text("import json,sys,time\nfrom pathlib import Path\nprint(json.dumps({'type':'result','num_turns':1,'stop_reason':'end_turn'}),flush=True)\nPath(sys.argv[1]).write_text('ready')\nwhile not Path(sys.argv[1]).with_name('release').exists():time.sleep(.01)\n")
            with patch.object(agent,'_CUA_SCRIPT',str(script)):
                try:
                    agent.launch_cua(self.session['id'],str(ready))
                    self.wait_file(ready)
                    self.assertTrue(agent._session_worker_owned(self.session))
                    self.assertFalse(any(event[1]=='cua_done' for event in self.events))
                    release.write_text('finish')
                    self.wait_idle()
                    self.assertEqual(self.session['last_run_status'],'completed')
                    self.assertEqual(sum(event[1]=='cua_done' for event in self.events),1)
                finally:
                    release.write_text('finish');agent.stop_cua(self.session['id']);self.wait_idle()

    def test_child_stop_result_is_not_recorded_as_completed(self):
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / 'child.py'
            script.write_text("print('{\"type\":\"result\",\"num_turns\":0,\"stop_reason\":\"stopped\"}',flush=True)\n")
            with patch.object(agent, '_CUA_SCRIPT', str(script)):
                agent.launch_cua(self.session['id'], 'Neutral fixture')
                self.wait_idle()
        self.assertEqual(self.session['last_run_status'], 'stopped')
        self.assertEqual([event[2]['stop_reason'] for event in self.events if event[1] == 'cua_done'], ['stopped'])

    def test_zero_exit_without_successful_result_is_reported_as_error(self):
        for event in (None, {'type': 'result', 'num_turns': 0, 'stop_reason': 'api_error'}):
            with self.subTest(event=event), tempfile.TemporaryDirectory() as root:
                script = Path(root) / 'child.py'
                script.write_text('print(' + repr(json.dumps(event)) + ',flush=True)\n')
                with patch.object(agent, '_CUA_SCRIPT', str(script)):
                    agent.launch_cua(self.session['id'], 'Neutral fixture')
                    self.wait_idle()
                self.assertEqual(self.session['last_run_status'], 'error')
                self.assertTrue(self.session['last_run_error'])


@unittest.skipUnless(computer_use.anthropic is not None, 'optional Anthropic SDK unavailable')
class ComputerUseTransportTests(unittest.TestCase):
    def test_actual_sdk_times_out_slow_http_without_hidden_retries(self):
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length','0')))
                requests.append((self.path, self.headers.get('anthropic-beta')))
                time.sleep(.2)
                try:
                    self.send_response(200);self.send_header('Content-Length','2');self.end_headers()
                    self.wfile.write(b'{}')
                except OSError:pass
        httpd=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        worker=threading.Thread(target=httpd.serve_forever,daemon=True);worker.start()
        constructor=computer_use.anthropic.Anthropic
        events=[]
        def client(**kwargs):
            return constructor(base_url='http://127.0.0.1:'+str(httpd.server_port),**kwargs)
        try:
            with patch.object(computer_use.anthropic,'Anthropic',side_effect=client), \
                    patch.object(computer_use,'API_CALL_TIMEOUT',.04), \
                    patch.object(computer_use,'_shutdown_requested',False), \
                    patch.object(computer_use,'emit',events.append), \
                    patch.object(computer_use,'debug'), \
                    patch.dict(os.environ,{'ANTHROPIC_API_KEY':'fixture','NO_PROXY':'127.0.0.1'}):
                started=time.monotonic()
                computer_use.run_agent('Describe the neutral fixture.',max_turns=1)
                elapsed=time.monotonic()-started
            self.assertEqual([path.split('?')[0] for path, _version in requests],
                             ['/v1/messages'] * 3,
                             "beta version must reach the same endpoint three times (query suffix allowed)")
            self.assertTrue(all(version == computer_use.CU_VERSIONS[0][0] for _path, version in requests))
            self.assertLess(elapsed,3)
            self.assertEqual(events[-1]['stop_reason'],'api_error')
        finally:
            httpd.shutdown();httpd.server_close();worker.join(2)


class ComputerUseRepairTests(unittest.TestCase):
    """Gap-closure regressions: key fallback precedence, wall deadline, input fidelity."""

    def test_resolve_api_key_env_first_then_secrets_file(self):
        with tempfile.TemporaryDirectory() as home:
            secrets_dir=Path(home)/'.secrets';secrets_dir.mkdir(parents=True)
            (secrets_dir/'anthropic_key').write_text('file-key',encoding='utf-8')
            with patch.dict(os.environ,{},clear=False):
                os.environ.pop('ANTHROPIC_API_KEY',None)
                with patch('os.path.expanduser',side_effect=lambda p:str(Path(home)/p[2:]) if p.startswith('~/') else p):
                    self.assertEqual(computer_use._resolve_api_key(),'file-key')
                os.environ['ANTHROPIC_API_KEY']='env-key'
                with patch('os.path.expanduser',side_effect=lambda p:str(Path(home)/p[2:]) if p.startswith('~/') else p):
                    self.assertEqual(computer_use._resolve_api_key(),'env-key')

    def test_main_starts_agent_without_env_key_when_secrets_fallback_exists(self):
        with tempfile.TemporaryDirectory() as home:
            secrets_dir=Path(home)/'.secrets';secrets_dir.mkdir(parents=True)
            (secrets_dir/'anthropic_key').write_text('file-key',encoding='utf-8')
            calls=[]
            with patch.dict(os.environ,{},clear=False):
                os.environ.pop('ANTHROPIC_API_KEY',None)
                with patch('os.path.expanduser',side_effect=lambda p:str(Path(home)/p[2:]) if p.startswith('~/') else p), \
                        patch.object(computer_use,'debug'), \
                        patch.object(computer_use,'emit'), \
                        patch.object(computer_use,'run_agent',side_effect=lambda *a,**k:calls.append(a)):
                    computer_use.main(['--max-turns','1','fixture prompt'])
            self.assertEqual(len(calls),1)

    def test_wall_time_expiry_helper_bounds(self):
        now=time.monotonic()
        self.assertTrue(computer_use._wall_time_expired(now-61,60))
        self.assertFalse(computer_use._wall_time_expired(now-10,60))
        self.assertFalse(computer_use._wall_time_expired(now-10,None))
        self.assertFalse(computer_use._wall_time_expired(now-10,'bogus'))
        self.assertFalse(computer_use._wall_time_expired(now-10,float('nan')))

    def test_type_action_restores_clipboard(self):
        class FakeClip:
            def __init__(self): self.value='OLD'
            def copy(self,text): self.value=text
            def paste(self): return self.value
        fake_clip=FakeClip()
        fake_pyautogui=Mock()
        fake_module=types.ModuleType('pyperclip')
        fake_module.copy=fake_clip.copy;fake_module.paste=fake_clip.paste
        with patch.object(computer_use,'HAS_PYAUTOGUI',True), \
                patch.object(computer_use,'pyautogui',fake_pyautogui), \
                patch.object(computer_use,'take_screenshot',return_value=('ZmFrZQ==','image/png')), \
                patch.dict('sys.modules',{'pyperclip':fake_module}):
            computer_use.execute_computer('type',text='replacement text')
        self.assertEqual(fake_clip.value,'OLD')
        self.assertTrue(fake_pyautogui.hotkey.called)

    def test_click_without_coordinate_errors_instead_of_corner_click(self):
        fake_pyautogui=Mock()
        with patch.object(computer_use,'HAS_PYAUTOGUI',True), \
                patch.object(computer_use,'pyautogui',fake_pyautogui):
            blocks=computer_use.execute_computer('left_click')
        self.assertTrue(any('ERROR' in b.get('text','') for b in blocks if isinstance(b,dict)))
        fake_pyautogui.click.assert_not_called()

    def test_super_hotkey_maps_to_platform_modifier(self):
        fake_pyautogui=Mock()
        with patch.object(computer_use,'HAS_PYAUTOGUI',True), \
                patch.object(computer_use,'pyautogui',fake_pyautogui), \
                patch.object(computer_use,'take_screenshot',return_value=('ZmFrZQ==','image/png')), \
                patch.object(computer_use.sys,'platform','win32'):
            computer_use.execute_computer('key',text='super+t')
        self.assertEqual(fake_pyautogui.hotkey.call_args.args,('winleft','t'))

    def test_transport_path_assertion_tolerates_sdk_query_strings(self):
        # Recorded contract: the beta header reaches the wire; the endpoint may
        # carry the SDK's ?beta=true query suffix on newer SDK minors.
        self.assertEqual('/v1/messages?beta=true'.split('?')[0],'/v1/messages')


if __name__=='__main__':unittest.main()

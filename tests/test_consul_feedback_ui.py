"""Run the shared reply-state controller against delayed operation fixtures."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / 'static/consul-feedback.js').read_text()
DOCK = (Path(__file__).resolve().parents[1] / 'static/consul-dock.js').read_text()


@unittest.skipUnless(shutil.which('node'), 'Node is required for UI fixtures')
class ConsulFeedbackUITests(unittest.TestCase):
    def test_dock_rejects_failed_json_reads_instead_of_accepting_empty_state(self):
        api = DOCK[DOCK.index('  async function api('):DOCK.index('  function persistSession(')]
        program = "const assert=require('node:assert/strict');let response;async function fetch(){return response;}\n" + api + r'''
(async()=>{
  for(const error of [new SyntaxError('Incomplete JSON'),new DOMException('Navigation interrupted the read','AbortError')]){
    response={ok:true,json:async()=>{throw error}};
    await assert.rejects(api('/api/command/orchestrator/state'),e=>e===error);
  }
  response={ok:true,json:async()=>({session_id:'retained'})};
  assert.deepEqual(await api('/api/command/orchestrator/state'),{session_id:'retained'});
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def fixture(self, scenario):
        program = r'''
const assert=require('node:assert/strict'),events={},notices=[],changes=[];
function element(){return {children:[],attributes:{},hidden:false,textContent:'',dataset:{},setAttribute(k,v){this.attributes[k]=v;},appendChild(child){this.children.push(child);},remove(){this.removed=true;}};}
const document={hidden:false,createElement:element,body:{appendChild(node){notices.push(node)}},addEventListener(name,fn){events[name]=fn;}};
const window={setTimeout(){return 1},clearTimeout(){}};
const host=element();
const snapshot=(session='one',id='reply')=>({session_id:session,messages:[{id:'welcome',role:'assistant'},{id:'user',role:'user'},{id,role:'assistant',text:'Four equal sides.'}]});
'''
        program += SOURCE
        program += "\nconst feedback=window.LibertariumConsulFeedback.create(host,busy=>changes.push(busy)),badge=host.children[0];\n"
        program += scenario
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_collapsed_reply_announces_once_using_saved_message_ids(self):
        self.fixture(r'''
feedback.observe({session_id:'one',messages:[]});
const request=feedback.begin();assert.equal(badge.textContent,'Working…');assert.equal(feedback.begin(),null);
assert(feedback.finish(request,snapshot()));assert.equal(badge.textContent,'New reply');assert.equal(notices.length,1);
assert.equal(notices[0].textContent,'CONSUL replied');assert.equal(notices[0].attributes['aria-hidden'],'true');
assert.equal(feedback.finish(request,snapshot()),false);feedback.observe(snapshot());
assert.equal(notices.length,1);assert.equal(badge.textContent,'New reply');
const again=feedback.begin();feedback.finish(again,snapshot());assert.equal(notices.length,1);
feedback.setOpen(true);assert(badge.hidden);assert(notices[0].removed);
assert.equal(badge.attributes['role'],'status');assert.equal(badge.attributes['aria-live'],'polite');
''')

    def test_open_reply_is_read_but_hidden_page_reply_waits_for_visibility(self):
        self.fixture(r'''
feedback.setOpen(true);feedback.finish(feedback.begin(),snapshot());
assert(badge.hidden);assert.equal(notices.length,0);
document.hidden=true;feedback.finish(feedback.begin(),snapshot('one','reply-two'));
assert.equal(badge.textContent,'New reply');document.hidden=false;events.visibilitychange();assert(badge.hidden);
''')

    def test_clear_rejects_late_success_and_failure_without_replacing_new_pending_work(self):
        self.fixture(r'''
const old=feedback.begin();feedback.reset();const next=feedback.begin();
assert.equal(feedback.finish(old,snapshot()),false);assert.equal(feedback.fail(old),false);feedback.cancel(old);
assert.equal(feedback.busy,true);assert.equal(badge.textContent,'Working…');assert.equal(notices.length,0);
feedback.finish(next,snapshot('new'));assert.equal(badge.textContent,'New reply');assert.equal(notices.length,1);
''')

    def test_failure_remains_visible_on_reopen_and_clears_on_retry(self):
        self.fixture(r'''
feedback.fail(feedback.begin());assert.equal(badge.textContent,'Request failed');assert.equal(feedback.busy,false);
feedback.setOpen(true);assert.equal(badge.textContent,'Request failed');assert.equal(notices.length,0);
const retry=feedback.begin();assert.equal(badge.textContent,'Working…');feedback.finish(retry,snapshot());assert(badge.hidden);
''')

    def test_read_history_and_welcome_are_not_new_reply_notifications(self):
        self.fixture(r'''
feedback.observe(snapshot());assert(badge.hidden);assert.equal(notices.length,0);
feedback.finish(feedback.begin(),snapshot());assert(badge.hidden);assert.equal(notices.length,0);
feedback.reset();feedback.finish(feedback.begin(),snapshot('two'));assert.equal(badge.textContent,'New reply');
assert.equal(notices.length,1);
''')

    def test_repeated_render_does_not_change_request_generation_or_clear_unread(self):
        self.fixture(r'''
const first=feedback.begin();assert(first.revision>0);feedback.finish(first,snapshot());const revision=feedback.revision;
for(let i=0;i<5;i++)feedback.observe(snapshot());assert.equal(feedback.revision,revision);assert.equal(badge.textContent,'New reply');
const next=feedback.begin('launch');assert.equal(badge.textContent,'Submitting…');assert(next.revision>revision);
feedback.cancel(next);assert.equal(badge.textContent,'New reply');
feedback.reset();assert(feedback.revision>next.revision);assert(badge.hidden);
''')


if __name__ == '__main__':
    unittest.main()

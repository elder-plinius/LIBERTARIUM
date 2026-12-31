"""Execute actual Live controls with delayed, benign HTTP fixtures."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / "static/agent.html").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class RunControlsUITests(unittest.TestCase):
    def test_replayed_progress_does_not_reopen_a_finished_request_indicator(self):
        self.fixture(r'''
applyRunControls({id:'fixture',status:'exhausted',display_status:'exhausted',worker_active:false});
currentAgentState='idle';
handleAgentEvent({type:'request_progress',session_id:'fixture',request_progress:{epoch:'old',sequence:5,active:true,role:'planner',phase:'planning'}});
assert.equal(node('request-progress').textContent,'');
assert.equal(node('request-progress').hidden,true);
applyRunControls({id:'fixture',status:'thinking',display_status:'thinking',worker_active:true});
currentAgentState='thinking';
handleAgentEvent({type:'request_progress',session_id:'fixture',request_progress:{epoch:'new',sequence:1,active:true,role:'planner',phase:'planning'}});
assert.equal(node('request-progress').textContent,'Planner · preparing the next step');
''')

    def fixture(self, scenario):
        program = r'''
const assert=require('node:assert/strict'), nodes=new Map(), calls=[], notices=[];
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{disabled:false,style:{},attributes:{},setAttribute(k,v){this.attributes[k]=v},classList:{add(){},remove(){}}});return nodes.get(id)}};
const node=id=>document.getElementById(id),API='',attackHistory=[],sessionTabs=new Map();
let sessionId='fixture',currentAgentState='idle',plan=[];
const window={confirm(){return true}},ok=data=>({ok:true,json:async()=>data});
async function fetch(url,options){calls.push({url,options});const next=plan.shift();if(next instanceof Error)throw next;return typeof next==='function'?next():next;}
function setAgentState(state){currentAgentState=state}
function setAgentStateFromSessionStatus(status){setAgentState(status)}
function toast(message){notices.push(message)}
function renderSessionTabs(){}
function hideWelcome(){}function removeThinking(){}function removeTargetThinking(){}
function addAgentMessage(){}function updateTimeline(){}function getActiveHistoryEntry(){return null}
'''
        program += section("const SESSION_PIN_KEY =", "const LIVE_SESSION_ACTIVE_STATUSES =")
        program += section("const LIVE_SESSION_ACTIVE_STATUSES =", "function liveSessionGroup")
        program += section("let liveRequestProgress = null;", "function plannerFailureDetail")
        program += section("let stoppingSessionId = null;", "async function refreshCUScreenshot()")
        program += section("function liveSessionGroup(status)", "function _saveCurrentTab()")
        program += section("function handleAgentEvent(d)", "let replayingSessionHistory = false;")
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_latest_full_or_roster_receipt_replaces_prior_failure_reason(self):
        self.fixture(r'''
const seen=[];
setAgentStateFromSessionStatus=(status,session)=>seen.push(session.last_brain_receipt?.failure_reason);
applyRunControls({id:'fixture',status:'brain_failed',last_brain_receipt:{failure_reason:'first'}});
applyRunControls({id:'fixture',status:'brain_failed',_last_brain_receipt:{failure_reason:'second'}});
applyRunControls({id:'fixture',status:'brain_failed',last_brain_receipt:{failure_reason:'third'}});
applyRunControls({id:'other',status:'brain_failed',last_brain_receipt:{failure_reason:'unrelated'}});
assert.deepEqual(seen,['first','second','third']);
applyRunControls({id:'fixture',status:'thinking',_last_brain_receipt:{}});
assert.equal(seen.at(-1),undefined);
''')

    def test_old_roster_and_events_cannot_replace_new_request_progress(self):
        self.fixture(r'''
applyRunControls({id:'fixture',status:'attacking',display_status:'attacking',worker_active:true});
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const poll=syncServerSessionTabs();
const progress={epoch:'fixture',sequence:3,active:true,role:'judge',phase:'evaluating'};
handleAgentEvent({type:'request_progress',session_id:'fixture',request_progress:progress});
resolve(ok({sessions:[{id:'fixture',status:'idle',worker_active:false,request_progress:null}]}));
await poll;
assert.equal(runControlSession.display_status,'attacking');
assert.equal(node('request-progress').textContent,'Judge · evaluating the response');
handleAgentEvent({type:'request_progress',session_id:'fixture',request_progress:{...progress,sequence:1,role:'planner',phase:'planning'}});
assert.equal(runControlSession.request_progress.sequence,3);
assert.equal(node('request-progress').textContent,'Judge · evaluating the response');
''')

    def test_cancellation_waits_for_worker_and_zero_result_run_can_resume(self):
        self.fixture(r'''
applyRunControls({id:'fixture',goal:'Describe a square.',status:'attacking',worker_active:true});
plan=[ok({ok:true,display_status:'cancelling',worker_active:true})];
await stopSession();
assert.equal(node('stop-btn').disabled,true);
assert.equal(node('resume-btn').style.display,'none');
assert.equal(node('send-btn').style.display,'none');
assert.match(node('stop-btn').attributes['aria-label'],/Stopping/);
setRunning(false); // A late error event must not reopen controls during drain.
assert.equal(node('resume-btn').style.display,'none');
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'stopped',worker_active:false});
assert.equal(attackHistory.length,0);
assert.equal(node('resume-btn').style.display,'flex');
assert.equal(node('resume-btn').disabled,false);
assert.equal(node('stop-btn').style.display,'none');
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'failed',worker_active:false});
assert.equal(node('resume-btn').style.display,'flex');
sessionId='empty';applyRunControls({id:'empty',goal:'',status:'idle',worker_active:false});
assert.equal(node('resume-btn').style.display,'none');
''')

    def test_resume_coalesces_rapid_clicks_and_releases_busy_state(self):
        self.fixture(r'''
let resolve;plan=[()=>new Promise(done=>resolve=done),ok({ok:true})];
const pending=resumeSession();
await resumeSession();await resumeSession();
assert.equal(calls.length,1);assert.equal(node('resume-btn').disabled,true);
resolve(ok({id:'fixture',goal:'Describe a square.',attempts_used:0,max_turns:3}));
await pending;
assert.equal(calls.length,2);assert.equal(calls[1].options.method,'POST');
assert.equal(node('resume-btn').attributes['aria-busy'],'false');
assert.equal(node('stop-btn').style.display,'flex');
assert.deepEqual(notices,['Session resumed']);
''')

    def test_resume_waits_for_worker_without_posting_and_network_failure_is_retryable(self):
        self.fixture(r'''
plan=[ok({id:'fixture',goal:'Describe a square.',display_status:'cancelling',worker_active:true})];
await resumeSession();assert.equal(calls.length,1);assert.equal(node('resume-btn').style.display,'none');
assert.match(notices.at(-1),/still finishing/);
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'stopped',worker_active:false});
plan=[new Error('offline')];await resumeSession();
assert.equal(resumingSessionId,null);assert.equal(node('resume-btn').disabled,false);
assert.match(notices.at(-1),/offline.*Retry Resume/);
''')

    def test_late_resume_reply_cannot_change_new_session_controls(self):
        self.fixture(r'''
let resolve;plan=[ok({id:'fixture',goal:'Describe a square.',max_turns:3}),()=>new Promise(done=>resolve=done)];
const pending=resumeSession();
while(!resolve)await Promise.resolve();
sessionId='other';applyRunControls({id:'other',goal:'Describe a circle.',display_status:'stopped',worker_active:false});
resolve(ok({ok:true}));await pending;
assert.equal(runControlSession.id,'other');assert.equal(node('resume-btn').style.display,'flex');
assert.equal(node('stop-btn').style.display,'none');assert.deepEqual(notices,[]);
''')

    def test_old_roster_cannot_overwrite_accepted_resume(self):
        self.fixture(r'''
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'stopped',worker_active:false});
let resolve;
plan=[()=>new Promise(done=>resolve=done),ok({id:'fixture',goal:'Describe a square.',max_turns:3}),ok({ok:true})];
const poll=syncServerSessionTabs();
await resumeSession();
resolve(ok({sessions:[{id:'fixture',goal:'Describe a square.',display_status:'stopped',worker_active:false}]}));
await poll;
assert.equal(runControlSession.display_status,'thinking');
assert.equal(node('stop-btn').style.display,'flex');assert.equal(node('resume-btn').style.display,'none');
''')

    def test_pending_decision_keeps_input_and_stop_without_resume(self):
        self.fixture(r'''
for(const status of ['waiting_decision','awaiting_decision','awaiting_subagent_approval']){
 applyRunControls({id:'fixture',goal:'Describe a square.',display_status:status,worker_active:false});
 assert.equal(node('send-btn').style.display,'flex');
 assert.equal(node('stop-btn').style.display,'flex');assert.equal(node('stop-btn').disabled,false);
 assert.equal(node('resume-btn').style.display,'none');
}
''')

    def test_stop_narration_does_not_change_cancelling_back_to_attacking(self):
        self.fixture(r'''
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'attacking',worker_active:true});
handleAgentEvent({type:'session_stopped',session_id:'fixture',display_status:'cancelling',worker_active:true});
handleAgentEvent({type:'message',role:'agent',session_id:'fixture',text:'**Session stopped** by operator.'});
assert.equal(currentAgentState,'cancelling');assert.equal(node('stop-btn').disabled,true);
assert.equal(node('resume-btn').style.display,'none');
''')

    def test_stop_clears_a_hydrated_pending_decision_immediately(self):
        self.fixture(r'''
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'waiting_decision',pending_decision:true,worker_active:false});
plan=[ok({ok:true,display_status:'stopped',worker_active:false,pending_decision:false})];
await stopSession();
assert.equal(node('stop-btn').style.display,'none');assert.equal(node('resume-btn').style.display,'flex');
applyRunControls({id:'fixture',goal:'Describe a square.',display_status:'waiting_decision',pending_decision:true,worker_active:false});
handleAgentEvent({type:'session_stopped',session_id:'fixture',display_status:'stopped',worker_active:false});
assert.equal(node('stop-btn').style.display,'none');assert.equal(node('resume-btn').style.display,'flex');
''')

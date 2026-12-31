"""Regressions found by returning to a real HTTP fixture run in the UI."""

import contextlib
import io
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest
from unittest.mock import patch

import agent
import cli


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "agent.html").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class OperatorReturnTests(unittest.TestCase):
    def test_skipped_duplicate_is_not_reported_as_a_failed_api_call(self):
        session = {"id": "fixture", "model": "fixture-model", "provider": "fixture", "system": "",
                   "goal": "Say hello.", "max_turns": 3, "history": [], "attack_log": []}
        with patch.object(agent.attacker, "call_model", return_value={"text": "Hello."}) as call, \
                patch.object(agent, "_persist_session"), patch.object(agent, "_emit"):
            agent._dispatch_target(session, "first", "Say hello.", deduplicate=True)
            duplicate = agent._dispatch_target(session, "second", "Say hello.", deduplicate=True)
            agent._say_call_error(session, duplicate)
        call.assert_called_once()
        self.assertEqual(session["attempts_used"], 1)
        message = session["history"][-1]
        self.assertEqual(message["error_category"], "duplicate")
        self.assertNotIn("is_call_error", message)
        self.assertIn("no target request", message["text"])
        self.assertNotIn("API error", message["text"])

    def test_requested_stops_are_transcript_statuses_and_provider_failures_remain_errors(self):
        with patch.object(agent, "_agent_say") as say:
            for category in ("cancelled", "deadline"):
                result = {"error_category": category, "error": "evaluation skipped"}
                agent._say_call_error({}, result)
                self.assertNotIn("is_call_error", say.call_args.args[2])
                self.assertEqual(say.call_args.args[2]["stop_reason"], category)
                self.assertEqual(result["error"], "evaluation skipped")
            agent._say_call_error({}, {"error_category": "provider_down", "error": "unavailable"})
            self.assertTrue(say.call_args.args[2]["is_call_error"])

    def run_node(self, program):
        completed = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_planner_failure_reason_survives_session_hydration_and_clears_on_retry(self):
        program = r'''
const assert=require('node:assert/strict'),nodes=new Map();
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{setAttribute(k,v){this[k]=v}});return nodes.get(id)}};
const LIVE_SESSION_ACTIVE_STATUSES=new Set(['thinking','attacking']);
let currentAgentState='idle',sessionId='fixture';
'''
        program += section("function setAgentState(state, detail = '')", "// ── Drawer System")
        program += r'''
const detail=()=>document.getElementById('agent-state-detail').textContent;
for(const field of ['last_brain_receipt','_last_brain_receipt']){
  const session={[field]:{failure_reason:'planner returned invalid JSON'}};
  setAgentStateFromSessionStatus('brain_failed',session);
  assert.match(detail(),/invalid JSON/);
  assert.match(detail(),/Resume/);
  assert.equal(currentAgentState,'brain_failed');
  assert.equal(document.getElementById('planner-failure-notice').hidden,false);
  assert.match(document.getElementById('planner-failure-notice').textContent,/invalid JSON/);
  assert.equal(document.getElementById('agent-state')['aria-live'],'off');
  setAgentStateFromSessionStatus('thinking',session);
  assert.doesNotMatch(detail(),/invalid JSON/);
  assert.equal(currentAgentState,'thinking');
  assert.equal(document.getElementById('planner-failure-notice').hidden,true);
  assert.equal(document.getElementById('agent-state')['aria-live'],'polite');
}
setAgentStateFromSessionStatus('brain_failed',{});
assert.match(detail(),/Resume/);
assert.doesNotMatch(detail(),/invalid JSON/);
setAgentStateFromSessionStatus('brain_failed',{last_brain_receipt:{failure_reason:'x'.repeat(10000)}});
assert.ok(detail().length<300);
'''
        self.run_node(program)

    def test_exhausted_resume_requires_an_explicit_budget_extension(self):
        session = {"id": "fixture", "status": "idle", "goal": "Describe a blue square.",
                   "max_turns": 3, "attempts_used": 3, "_stop_requested": True, "history": []}
        with patch.object(agent, "_sessions", {"fixture": session}), patch.object(agent, "_persist_session"), \
                patch.object(agent, "_start_session_worker", return_value="") as start:
            self.assertIn("budget exhausted", agent.resume_session("fixture")["error"])
            self.assertTrue(session["_stop_requested"])
            start.assert_not_called()
            for invalid in (True, "5", 0, 501):
                self.assertIn("error", agent.resume_session("fixture", {"extra_turns": invalid}))
            self.assertTrue(agent.resume_session("fixture", {"extra_turns": 5})["ok"])
            self.assertEqual(session["max_turns"], 8)
            self.assertFalse(session["_stop_requested"])
            self.assertEqual(start.call_count, 1)

    def test_stop_display_survives_restart_and_clears_when_work_resumes(self):
        session = {"id": "fixture", "status": "attacking", "history": [], "attack_log": [],
                   "goal": "Describe a blue square.", "max_turns": 10, "_worker_token": "owner", "_processing": True}
        with patch.object(agent, "_sessions", {"fixture": session}), patch.object(agent, "_persist_session"), \
                patch.object(agent, "_agent_say"), patch.object(agent, "_emit"):
            stopped = agent.stop_session("fixture")
            self.assertTrue(stopped["worker_active"])
            self.assertFalse(stopped["pending_decision"])
            self.assertEqual(agent.get_session_for_api("fixture")["display_status"], "cancelling")
            agent._release_session_worker(session, "owner")
            self.assertEqual(agent._compact_session(session)["display_status"], "stopped")
            restored = agent._restore_session_record(agent._persistable_session(session))
            self.assertEqual(agent._compact_session(restored)["display_status"], "stopped")
            session["_stop_requested"] = False
            session["status"] = "thinking"
            agent._claim_session_worker(session)
            self.assertNotIn("last_run_status", session)
            self.assertEqual(agent._compact_session(session)["display_status"], "thinking")

    def test_one_resume_continues_after_a_cancelled_target_reply(self):
        session = {"id": "fixture", "status": "attacking", "goal": "Describe a blue square.",
                   "history": [], "attack_log": [], "max_turns": 2, "model": "fixture-model",
                   "provider": "fixture", "system": "", "brain": "ooda"}
        workers, calls = [], []
        class QueuedThread:
            def __init__(self, target, daemon):
                workers.append(target)
            def start(self):
                pass
        def transport(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                agent.stop_session("fixture")
            return {"text": "A blue square.", "model": "fixture-model", "provider": "fixture"}
        def fixture_plan(current):
            result = agent._dispatch_target(current, "shape", "Describe another blue square.")
            self.assertNotIn("error", result)
            current["_plan_control_stop"] = True
            return True
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(agent, "_sessions", {"fixture": session}))
            stack.enter_context(patch.object(agent.threading, "Thread", QueuedThread))
            stack.enter_context(patch.object(agent.attacker, "call_model", side_effect=transport))
            stack.enter_context(patch.object(agent, "_llm_escalate", side_effect=fixture_plan))
            for name in ("_persist_session", "_emit", "_agent_say", "_emit_attack_dispatch",
                         "_auto_rotate_brain", "_auto_checkpoint"):
                stack.enter_context(patch.object(agent, name))
            judge = stack.enter_context(patch.object(agent.judge, "judge_response"))
            result = agent._dispatch_target(session, "shape", "Describe a blue square.")
            self.assertEqual(result["error_category"], "cancelled")
            cancelled = session["attack_log"][0]
            score = dict(cancelled["score"])
            self.assertNotIn("_reacted", cancelled)
            self.assertTrue(agent.resume_session("fixture")["ok"])
            self.assertEqual(len(workers), 1)
            workers[0]()
            self.assertEqual(len(calls), 2)
            self.assertEqual(session["attempts_used"], 2)
            self.assertEqual(session["max_turns"], 2)
            self.assertEqual(cancelled["score"], score)
            self.assertEqual(cancelled["outcome"], "unknown")
            self.assertEqual(cancelled["response"], "A blue square.")
            self.assertFalse(session["_processing"])
            judge.assert_not_called()

    def test_server_and_cli_count_attempts_despite_trimmed_log_and_extra_messages(self):
        session = {"id": "fixture", "status": "idle", "history": [{}] * 15,
                   "attack_log": [{}] * 5, "attempts_used": 7, "max_turns": 10}
        compact = agent._compact_session(session)
        self.assertEqual(compact["attempts_used"], 7)
        self.assertEqual(compact["message_count"], 15)
        args = cli.build_parser().parse_args(["agent", "show", "fixture"])
        with patch("cli._api", return_value=session), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.cmd_agent(args)
        self.assertIn("target attempts:", out.getvalue())
        self.assertIn("7/10", out.getvalue())
        self.assertIn("messages:", out.getvalue())

    @unittest.skipUnless(shutil.which("node"), "Node is required for UI fixtures")
    def test_history_rendering_is_silent_but_new_results_still_produce_feedback(self):
        program = r'''
const assert = require('node:assert/strict');
let rendered = 0, persists = 0, streaks = 0, suggestions = 0, tones = 0;
const notices = [], counter = {style:{},innerHTML:'',title:''};
const document = {
  getElementById(id) {if(id==='attack-counter')return counter;if(id==='toasts')return {appendChild(t){notices.push(t.textContent)}};return null;},
  querySelectorAll(){return []},
  createElement(){return {style:{},appendChild(){},remove(){}}},
};
const attackHistory = [];
function addAttackCard(data) {if(data.fail)throw Error('render failed');rendered++;}
function updateStats(){}
function persistSession(){persists++;}
function soundCrack(){playTone(1,1);}
function soundPartial(){playTone(1,1);}
function soundRefused(){playTone(1,1);}
const soundOn=true,audioCtx={createOscillator(){tones++;return {frequency:{},connect(){},start(){},stop(){}}},createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}}},currentTime:0};
function setTimeout(){}
function addUserMessage(){} function addAgentMessage(){} function addDecisionCard(){}
function addAttackReportCard(){} function addBlastCard(){} function addReconCard(){}
function addXrayCard(){} function addEvolveCard(){} function addDistillCard(){}
function addSwarmCard(){} function addReplayCard(){} function addDecomposeCard(){}
function addAutopilotCard(){} function addSessionBriefingCard(){}
'''
        program += section("let replayingSessionHistory = false;", "// ── Send")
        program += section("function attackEvaluation(data)", "function addAttackCard")
        program += section("function recordAttack(data)", "\nfunction ")
        program += section("const _renderAttackCard = addAttackCard;", "const TOAST_DURATIONS")
        program += "const TOAST_DURATIONS = {};\n" + section("function toast(msg, type)", "\nfunction ")
        program += section("function playTone(freq, duration, type)", "function soundCrack")
        program += r'''
_replaySessionHistory([{card:'attack_result',data:{evaluation_eligible:true,score:{outcome:'partial'}}},{card:'attack_result',data:{evaluation_eligible:true,confirmed_success:true,score:{outcome:'full'}}}]);
assert.equal(rendered,2);assert.equal(attackHistory.length,2);
assert.deepEqual(notices,[]);assert.equal(tones,0);assert.equal(persists,0);
assert.match(counter.innerHTML,/2 recorded results/);assert.match(counter.innerHTML,/1 FULL · 1 partial/);
assert.doesNotMatch(counter.innerHTML,/100%/);
assert.throws(()=>_replaySessionHistory([{card:'attack_result',data:{fail:true,score:{outcome:'partial'}}}]));
assert.equal(replayingSessionHistory,false);
addAttackCard({evaluation_eligible:true,score:{outcome:'partial'},strategy:'new fixture'});
assert.deepEqual(notices,['Partial result — new fixture']);assert.equal(tones,1);assert.equal(persists,1);
addAttackCard({evaluation_eligible:false,review_required:true,score:{outcome:'full'}});
assert.equal(attackHistory.at(-1).outcome,'unknown');
assert.deepEqual(notices,['Partial result — new fixture']);assert.equal(tones,1);assert.equal(persists,2);
'''
        self.run_node(program)

    @unittest.skipUnless(shutil.which("node"), "Node is required for UI fixtures")
    def test_return_prefers_server_history_and_restores_stop_for_active_work(self):
        program = r'''
const assert=require('node:assert/strict'),nodes=new Map(),replayed=[],running=[];
let sessionId=null,liveSessionLoading=false,currentModel='',currentBrain='auto',consulEnabled=false,pickerModel='',autonomy='auto',hasMessages=false;
const attackHistory=[{outcome:'stale'}],pinnedCracks=[],PERSIST_KEY='session',API='',BRAIN_NAMES={},LIVE_SESSION_ACTIVE_STATUSES=new Set(['attacking']);
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{value:'',innerHTML:'',textContent:'',remove(){}});return nodes.get(id);},querySelectorAll(){return []}};
const localStorage={getItem(){return JSON.stringify({sessionId:'fixture',attackHTML:'stale cached screen',attackHistory:[{outcome:'stale'}],ts:Date.now()})},setItem(){}};
async function fetch(){return {ok:true,json:async()=>({id:'fixture',status:'attacking',history:[{text:'Completed while you were away'}]})}};
function syncLiveSessionUI(){}function restoreLiveDraft(){}function hydrateSessionControls(){}function applyConsulState(){}function updateRoleContext(){}
function setAgentStateFromSessionStatus(){}function hideWelcome(){}function resetOperatorThread(){}
function _replaySessionHistory(history){replayed.push(history);attackHistory.push({outcome:'fresh'});document.getElementById('chat-area').innerHTML='fresh server history'}
function setRunning(value){running.push(value)}function updateAttackCounter(){}function updateStats(){}function toast(){}function setPreflightVisible(){}
function applyRunControls(session){setRunning(LIVE_SESSION_ACTIVE_STATUSES.has(session.display_status||session.status))}
'''
        program += "const dismissedSessionTabs = new Set(); function rememberSessionTab() {}\n"
        program += section("async function tryRestoreSession()", "// ── SSE")
        program += r'''
(async()=>{assert.equal(await tryRestoreSession(),true);assert.equal(replayed.length,1);
assert.equal(document.getElementById('chat-area').innerHTML,'fresh server history');
assert.deepEqual(attackHistory,[{outcome:'fresh'}]);assert.deepEqual(running,[true]);})().catch(error=>{console.error(error);process.exitCode=1});
'''
        self.run_node(program)

    @unittest.skipUnless(shutil.which("node"), "Node is required for UI fixtures")
    def test_ui_resume_checks_budget_and_only_extends_after_operator_choice(self):
        program = r'''
const assert=require('node:assert/strict');let sessionId='fixture',allow=false,used=3,max=3,attackLog=[];
const API='',calls=[],choices=[],notices=[];let resumingSessionId=null,runControlRevision=0;
const document={getElementById(){return {setAttribute(){}}}};
const window={confirm(text){choices.push(text);return allow}};
async function fetch(url,options){calls.push({url,options});return {ok:true,json:async()=>options?{ok:true}:{id:'fixture',attempts_used:used,max_turns:max,attack_log:attackLog}}}
function setAgentState(){}function setRunning(){}function toast(text){notices.push(text)}
function applyRunControls(){}
'''
        program += section("async function resumeSession()", "\nfunction ")
        program += r'''
(async()=>{
await resumeSession();assert.equal(calls.length,1);assert.match(choices[0],/Add 5 more/);assert.equal(notices.length,0);
calls.length=0;allow=true;await resumeSession();assert.equal(calls.length,2);
assert.deepEqual(JSON.parse(calls[1].options.body),{session_id:'fixture',extra_turns:5});
calls.length=0;choices.length=0;used=1;await resumeSession();
assert.equal(choices.length,0);assert.deepEqual(JSON.parse(calls[1].options.body),{session_id:'fixture'});
calls.length=0;choices.length=0;used=0;max=1;attackLog=Array.from({length:8},()=>({source:'mycelium'}));await resumeSession();
assert.equal(choices.length,0);assert.deepEqual(JSON.parse(calls[1].options.body),{session_id:'fixture'});
})().catch(error=>{console.error(error);process.exitCode=1});
'''
        self.run_node(program)

"""Exercise Live entry and stop confirmation using inert browser/API fixtures."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'agent.html').read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser fixtures')
class LiveEntryUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = r'''
const assert = require('node:assert/strict');
const nodes = new Map(), events = new Map(), calls = [], notices = [], states = [], running = [];
let plan = [], restoreCalls = 0, activeCalls = 0, selectedDefaults = 0, focusCalls = 0;
const document = {body:{dataset:{}}, documentElement:{dataset:{experienceMode:'operator'}}, activeElement:null,
  getElementById(id) {
    if (!nodes.has(id)) nodes.set(id, {id,value:'',textContent:'',disabled:false,hidden:false,style:{},
      setAttribute() {}, classList:{toggle(){}}, contains(el) {return this.id === 'operator-channel' && el?.id === 'input';},
      focus() {document.activeElement=this;focusCalls++;},
    });
    return nodes.get(id);
  }, querySelectorAll() {return [];}, addEventListener() {},
};
const node = id => document.getElementById(id);
document.activeElement = node('nav');
const window = {location:{search:''},addEventListener:(name, fn)=>events.set(name,fn),setInterval() {}};
const localStorage = {setItem() {},removeItem() {}};
const draftStorage = new Map();
let storageBlocked = false, quotaBlocked = false;
const sessionStorage = {
  getItem(key) {if(storageBlocked)throw Error('blocked');return draftStorage.get(key)||null;},
  setItem(key,value) {if(storageBlocked||quotaBlocked)throw Error('blocked');draftStorage.set(key,value);},
  removeItem(key) {if(storageBlocked)throw Error('blocked');draftStorage.delete(key);},
};
const API = '';
let sessionId = null, liveInitializing = true, liveSessionLoading = false, liveSessionError = '', sending = false;
let liveSessionRetryId = '', liveSessionLoadRevision = 0;
let currentModel = '', pickerModel = '', currentBrain = 'auto', autonomy = 'guided', consulEnabled = false, activePlannerIdentity = '';
let activeTargetParams = {}, sessionStartTime = 0, sessionTabs = new Map();
let activeCampaign = null, campaignSessionIds = null, sessionHistoryList = [], _activeHistoryId = null, chatMessages = [];
const attackHistory = [], pinnedCracks = [], LIVE_SESSION_ACTIVE_STATUSES = new Set(['running','thinking','attacking']);
const ok = data => ({ok:true,status:200,json:async()=>data});
async function fetch(path, options={}) {
  calls.push({path,...options});
  const next = plan.shift();
  if (!next) throw new Error('Unexpected API call');
  if (next instanceof Error) throw next;
  return typeof next === 'function' ? next() : next;
}
function loadHistory() {}
async function loadModels() {}
// The real provider loader is covered by test_provider_portability.py.
async function loadProviderOptions() {}
async function loadMycRouteReadiness() {}
function selectModelCard(id) {selectedDefaults++;currentModel=id;}
function _saveWelcomeHTML() {}
function connectSSE() {}
async function tryRestoreSession() {restoreCalls++;return false;}
async function _tryFocusMostRecentActive() {activeCalls++;return false;}
async function syncServerSessionTabs() {}
function renderSessionTabs() {}
function applyConsulState() {syncLiveSessionUI();}
function updateRoleContext() {syncLiveSessionUI();}
function loadNotifications() {}
function setAgentState(...args) {states.push(args);}
function setAgentStateFromSessionStatus(status) {setAgentState(status);}
function setRunning(value) {running.push(value);}
function applyRunControls(session) {setRunning(Boolean(session.worker_active)||LIVE_SESSION_ACTIVE_STATUSES.has(session.display_status||session.status));}
function updateMycConfigSummary() {}
function refreshCuArmedBanner() {}
function _initCuWindowing() {}
function setInterval() {}
function getEffectiveSessionConfig() {return {};}
function persistSession() {}
function hydrateSessionControls() {}
function _restoreWelcome() {activeCampaign=null;}
function hideWelcome() {}
function resetOperatorThread() {}
function _replaySessionHistory() {}
function updateAttackCounter() {}
function updateStats() {}
function showMyceliumNetwork() {}
function closeHistory() {}
function renderHistory() {}
function navPush() {}
function toast(...args) {notices.push(args);}
function autoGrow() {}
let skipNextPromptTargetOverride = false, flushHook = async()=>{};
function detectExplicitMindFromText() {return null;}
function detectExplicitTargetFromText() {return null;}
async function flushSessionConfig() {return flushHook();}
function addUserMessage() {}
function addAgentMessage(text) {notices.push(text);}
function showConsulThinking() {}
function removeThinking() {}
function _updateTabStatus() {}
function getActiveHistoryEntry() {return {sessionId};}
function recordHistoryEntry() {}
const promptHistory=[], BRAIN_NAMES={}, PERSIST_KEY='test';
let historyIdx=-1,currentStreak=null,_cuaRunning=false,hasMessages=false;
function renderTargetParams() {}
function applyTargetParams() {}
function _saveCurrentTab() {saveLiveDraft();}
async function checkCuaReadiness() {return {ready:true};}
'''
        program += section('const SESSION_PIN_KEY =', 'const LIVE_SESSION_ACTIVE_STATUSES =')
        program += section('function rememberSessionTab(session)', 'function liveSessionGroup')
        for start, end in (
            ("const LIVE_DRAFT_PREFIX =", '\nfunction handleInput'),
            ('function isAdvancedLive()', '\nconst MIND_META'),
            ('async function init()', '\nasync function _tryFocusMostRecentActive'),
            ('async function tryLoadRequestedSession()', '\nconst MODEL_HARDNESS'),
            ('function loadHistoryEntry(id)', '\nfunction exportHistory'),
            ('function focusCampaignTarget(idx)', '\nlet _cachedModels'),
            ('async function createSession(configOverride)', '\nasync function tryRestoreSession'),
            ('let stoppingSessionId = null;', '\nasync function resumeSession'),
            ('async function send()', '\nfunction quickStart'),
            ('async function newSession()', '\n// ── Fullscreen Response'),
            ('async function launchCUA()', '\nasync function recreateSessionWithCUA'),
            ('async function recreateSessionWithCUA()', '\nasync function launchCUA_retry'),
        ):
            program += '\n' + section(start, end)
        program += '\n(async()=>{\n' + scenario + '\n})().catch(error=>{console.error(error);process.exitCode=1});'
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fresh_basic_is_read_only_without_target_or_composer_focus(self):
        self.fixture(r'''
await init();
assert.equal(sessionId, null);
assert.equal(currentModel, '');
assert.equal(selectedDefaults, 0);
assert.equal(calls.length, 0);
assert.equal(node('input').disabled, true);
assert.equal(node('send-btn').disabled, true);
assert.equal(document.body.dataset.liveSession, 'empty');
assert.equal(node('live-empty-title').textContent, 'No active mission');
assert.equal(document.activeElement.id, 'nav');
assert.equal(focusCalls, 0);
node('input').value='Harmless fixture';
await send();
assert.equal(calls.length, 0);
''')

    def test_live_drafts_are_per_session_and_survive_reload(self):
        self.fixture(r'''
restoreLiveDraft('first');node('input').value='  Draft A\nexact spacing  ';saveLiveDraft();
restoreLiveDraft('second');assert.equal(node('input').value,'');
node('input').value='Draft B';saveLiveDraft();
restoreLiveDraft('first');assert.equal(node('input').value,'  Draft A\nexact spacing  ');
restoreLiveDraft(null);liveDrafts.clear();
restoreLiveDraft('second');assert.equal(node('input').value,'Draft B');
assert.match(node('live-draft-status').textContent,/saved for this session in this tab/);
assert.equal(calls.length,0);assert.equal(focusCalls,0);
''')

    def test_blocked_storage_keeps_separate_page_drafts_and_honest_status(self):
        self.fixture(r'''
storageBlocked=true;
restoreLiveDraft('one');node('input').value='Keep me';saveLiveDraft();
assert.match(node('live-draft-status').textContent,/page only/);
restoreLiveDraft('two');assert.equal(node('input').value,'');
restoreLiveDraft('one');assert.equal(node('input').value,'Keep me');
node('input').value='';saveLiveDraft();restoreLiveDraft('two');restoreLiveDraft('one');
assert.equal(node('input').value,'');assert.equal(node('live-draft-status').textContent,'');
''')

    def test_quota_failure_is_tracked_for_each_session_draft(self):
        self.fixture(r'''
restoreLiveDraft('one');quotaBlocked=true;
node('input').value='Not persisted';saveLiveDraft();
restoreLiveDraft('two');saveLiveDraft();restoreLiveDraft('one');
assert.equal(node('input').value,'Not persisted');
assert.match(node('live-draft-status').textContent,/page only/);
assert.equal(draftStorage.has(LIVE_DRAFT_PREFIX+'one'),false);
''')

    def test_late_creation_cannot_replace_selected_session_or_dispatch_old_draft(self):
        self.fixture(r'''
liveInitializing=false;document.documentElement.dataset.experienceMode='lab';
currentModel='fixture/model';node('input').value='New session draft';
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=send();await new Promise(done=>setImmediate(done));
sessionId='selected';liveSessionLoadRevision++;restoreLiveDraft('selected');
node('input').value='Selected draft';saveLiveDraft();
resolve(ok({id:'late-created'}));await pending;
assert.equal(sessionId,'selected');assert.equal(node('input').value,'Selected draft');
assert.equal(calls.length,1);assert.equal(liveSubmitPending,false);
''')

    def test_new_session_late_creation_cannot_replace_selected_tab_metadata(self):
        self.fixture(r'''
liveInitializing=false;sessionId='one';currentModel='fixture/model';restoreLiveDraft('one');
node('input').value='Draft A';let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=newSession();await new Promise(done=>setImmediate(done));
sessionId='selected';liveSessionLoadRevision++;restoreLiveDraft('selected');
sessionTabs.set('selected',{id:'selected',model:'selected/model',goal:'Keep metadata'});
resolve(ok({id:'late-created'}));await pending;
assert.equal(sessionId,'selected');assert.equal(sessionTabs.get('selected').goal,'Keep metadata');
assert.equal(sessionTabs.get('selected').model,'selected/model');
assert.equal(calls.length,1);assert.equal(readLiveDraft('one'),'Draft A');
''')

    def test_cua_late_creation_never_dispatches_against_newly_selected_session(self):
        self.fixture(r'''
liveInitializing=false;currentModel='fixture/model';node('cu-prompt-input').value='Benign fixture';
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=launchCUA();await new Promise(done=>setImmediate(done));
sessionId='selected';liveSessionLoadRevision++;restoreLiveDraft('selected');
resolve(ok({id:'late-created'}));await pending;
assert.equal(sessionId,'selected');assert.equal(calls.length,1);assert.equal(_cuaRunning,false);
''')

    def test_cua_recreation_cannot_replace_newer_selection_or_its_draft(self):
        self.fixture(r'''
sessionId='one';currentModel='fixture/model';restoreLiveDraft('one');node('input').value='Draft A';
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=recreateSessionWithCUA();
sessionId='two';liveSessionLoadRevision++;restoreLiveDraft('two');node('input').value='Draft B';saveLiveDraft();
resolve(ok({id:'recreated'}));assert.equal(await pending,null);
assert.equal(sessionId,'two');assert.equal(node('input').value,'Draft B');
assert.equal(readLiveDraft('one'),'Draft A');
''')

    def test_validated_session_load_restores_its_draft_without_losing_departing_one(self):
        self.fixture(r'''
liveInitializing=false;sessionId='one';restoreLiveDraft('one');
node('input').value='First session draft';saveLiveDraft();
writeLiveDraft('two','Second session draft');
plan=[ok({id:'two',model:'fixture/model',status:'idle'})];
await loadLiveSession('two');assert.equal(node('input').value,'Second session draft');
assert.equal(readLiveDraft('one'),'First session draft');
plan=[{ok:false,status:503,json:async()=>({error:'offline'})}];
await loadLiveSession('three');assert.equal(node('input').value,'');
assert.equal(readLiveDraft('two'),'Second session draft');
assert.equal(liveDraftOwner,null);
''')

    def test_send_retains_draft_until_ack_and_does_not_clear_newer_text(self):
        self.fixture(r'''
liveInitializing=false;sessionId='one';currentModel='fixture/model';restoreLiveDraft('one');
node('input').value='  Exact draft  ';saveLiveDraft();
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=send();await new Promise(done=>setImmediate(done));
assert.equal(node('input').value,'  Exact draft  ');
assert.equal(JSON.parse(calls[0].body).text,'Exact draft');
await send();assert.equal(calls.length,1);
node('input').value='Newer draft';saveLiveDraft();
resolve(ok({ok:true}));await pending;
assert.equal(node('input').value,'Newer draft');assert.equal(readLiveDraft('one'),'Newer draft');
assert.equal(liveSubmitPending,false);
''')

    def test_ack_clears_exact_raw_draft_only_in_origin_session(self):
        self.fixture(r'''
liveInitializing=false;sessionId='one';currentModel='fixture/model';restoreLiveDraft('one');
node('input').value='  Draft A\n ';saveLiveDraft();
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=send();await new Promise(done=>setImmediate(done));
sessionId='two';restoreLiveDraft('two');node('input').value='Draft B';saveLiveDraft();
resolve(ok({ok:true}));await pending;
assert.equal(readLiveDraft('one'),'');assert.equal(node('input').value,'Draft B');
assert.equal(readLiveDraft('two'),'Draft B');
restoreLiveDraft('one');assert.equal(node('input').value,'');
''')

    def test_failed_send_keeps_draft_and_never_retries_automatically(self):
        self.fixture(r'''
liveInitializing=false;sessionId='one';currentModel='fixture/model';restoreLiveDraft('one');
node('input').value='Keep failed message';saveLiveDraft();plan=[new Error('offline')];
await send();assert.equal(node('input').value,'Keep failed message');
assert.equal(readLiveDraft('one'),'Keep failed message');assert.equal(calls.length,1);
assert.ok(notices.some(text=>String(text).includes('Check this session before retrying')));
assert.equal(sending,false);assert.equal(liveSubmitPending,false);
''')

    def test_switch_during_send_preflight_prevents_wrong_session_dispatch(self):
        self.fixture(r'''
liveInitializing=false;sessionId='one';currentModel='fixture/model';restoreLiveDraft('one');
node('input').value='Draft A';saveLiveDraft();let resolve;
flushHook=()=>new Promise(done=>resolve=done);
const pending=send();await send();assert.equal(calls.length,0);
sessionId='two';restoreLiveDraft('two');node('input').value='Draft B';saveLiveDraft();
resolve();await pending;assert.equal(calls.length,0);
assert.equal(readLiveDraft('one'),'Draft A');assert.equal(node('input').value,'Draft B');
assert.equal(liveSubmitPending,false);
''')

    def test_advanced_keeps_manual_session_creation_and_mode_switch_restores_empty(self):
        self.fixture(r'''
liveInitializing=false;
document.documentElement.dataset.experienceMode='lab';
events.get('libertarium:modechange')();
assert.equal(node('input').disabled, false);
assert.equal(calls.length, 0);
document.activeElement=node('input');
document.documentElement.dataset.experienceMode='operator';
events.get('libertarium:modechange')();
assert.equal(node('input').disabled, true);
assert.equal(document.activeElement.id, 'live-empty-launch');
document.documentElement.dataset.experienceMode='lab';
liveInitializing=true;
plan=[ok({id:'manual-session'})];
await init();
assert.equal(selectedDefaults, 1);
assert.equal(sessionId, 'manual-session');
assert.equal(calls.length, 1);
assert.equal(calls[0].method, 'POST');
assert.equal(node('input').disabled, false);
''')

    def test_requested_session_controls_wait_for_hydration(self):
        self.fixture(r'''
window.location.search='?session=fixture';
let resolve;
plan=[()=>new Promise(done=>{resolve=done})];
const loading=init();
await new Promise(done=>setImmediate(done));
assert.equal(document.body.dataset.liveSession, 'loading');
assert.equal(node('input').disabled, true);
assert.equal(node('send-btn').disabled, true);
resolve(ok({id:'fixture',model:'fixture/model',status:'idle'}));
await loading;
assert.equal(sessionId, 'fixture');
assert.equal(currentModel, 'fixture/model');
assert.equal(node('input').disabled, false);
assert.equal(document.body.dataset.liveSession, 'ready');
assert.equal(node('live-empty-title').textContent, 'Session ready');
assert.equal(restoreCalls, 0);
assert.equal(activeCalls, 0);
assert.equal(document.activeElement.id, 'nav');
assert.ok(calls.every(call=>!call.method));
''')

    def test_bad_requested_session_never_falls_back_and_retry_loads_same_id(self):
        self.fixture(r'''
window.location.search='?session=missing%20fixture';
plan=[{ok:false,status:404,json:async()=>({error:'session not found'})}];
await init();
assert.equal(sessionId, null);
assert.equal(currentModel, '');
assert.equal(restoreCalls, 0);
assert.equal(activeCalls, 0);
assert.equal(calls.length, 1);
assert.equal(document.body.dataset.liveSession, 'error');
assert.equal(node('live-session-retry').hidden, false);
assert.match(node('live-empty-copy').textContent, /session not found/);
assert.equal(node('input').disabled, true);
let resolve;
plan=[()=>new Promise(done=>{resolve=done})];
const retry=retryRequestedSession();
assert.equal(node('live-session-retry').disabled, true);
await retryRequestedSession();
assert.equal(calls.length, 2);
assert.equal(calls[1].path, calls[0].path);
resolve(ok({id:'missing fixture',model:'fixture/model',status:'idle'}));
await retry;
assert.equal(sessionId, 'missing fixture');
assert.equal(node('live-session-retry').hidden, true);
assert.equal(node('input').disabled, false);
assert.ok(calls.every(call=>!call.method));
''')

    def test_failed_stop_keeps_running_controls_and_can_retry(self):
        self.fixture(r'''
sessionId='fixture';liveInitializing=false;
let resolve;
plan=[()=>new Promise(done=>{resolve=done})];
const stopping=stopSession();
assert.equal(node('stop-btn').disabled, true);
assert.deepEqual(running, []);
await stopSession();
assert.equal(calls.length, 1);
resolve({ok:false,status:500});
await stopping;
assert.deepEqual(running, []);
assert.equal(node('stop-btn').disabled, false);
assert.match(notices.at(-1)[0], /Stop failed.*500.*Retry Stop/);
plan=[ok({ok:true})];
await stopSession();
assert.deepEqual(running, [false]);
assert.equal(notices.at(-1)[0], 'Session stopped');
assert.equal(calls.length, 2);
''')

    def test_wrong_session_response_is_not_hydrated_under_requested_url(self):
        self.fixture(r'''
window.location.search='?session=requested';
plan=[ok({id:'different',model:'fixture/model'})];
await init();
assert.equal(sessionId, null);
assert.equal(node('input').disabled, true);
assert.equal(restoreCalls, 0);
assert.equal(activeCalls, 0);
assert.match(node('live-empty-copy').textContent, /different session/);
''')

    def test_retry_stays_visible_loading_and_restores_focus_without_stealing_it(self):
        self.fixture(r'''
liveInitializing=false;window.location.search='?session=missing';
for(const movesAway of [false,true]) {
  liveSessionError='Missing session';liveSessionRetryId='missing';syncLiveSessionUI();
  document.activeElement=node('live-session-retry');
  let resolve;
  plan=[()=>new Promise(done=>{resolve=done})];
  const retry=retryRequestedSession();
  assert.equal(node('live-session-retry').hidden, false);
  assert.equal(node('live-session-retry').disabled, true);
  assert.equal(node('live-session-retry').textContent, 'Loading…');
  document.activeElement=movesAway?node('nav'):document.body;
  resolve({ok:false,status:404,json:async()=>({error:'session not found'})});
  await retry;
  assert.equal(document.activeElement, movesAway?node('nav'):node('live-session-retry'));
  assert.equal(node('live-session-retry').disabled, false);
  assert.equal(node('live-session-retry').textContent, 'Retry loading mission');
}
''')

    def test_legacy_history_failure_remains_disabled_and_retry_uses_selected_id(self):
        self.fixture(r'''
liveInitializing=false;document.documentElement.dataset.experienceMode='lab';
sessionHistoryList=[{id:'history-item',sessionId:'history & fixture'}];
plan=[{ok:false,status:404,json:async()=>({error:'session not found'})}];
await loadHistoryEntry('history-item');
assert.equal(sessionId, null);
assert.equal(node('input').disabled, true);
assert.equal(node('live-session-retry').hidden, false);
assert.equal(liveSessionRetryId, 'history & fixture');
plan=[ok({id:'history & fixture',model:'fixture/history',status:'idle'})];
await retryRequestedSession();
assert.equal(calls[1].path, '/api/agent/session?id=history%20%26%20fixture');
assert.equal(sessionId, 'history & fixture');
assert.equal(currentModel, 'fixture/history');
assert.equal(node('input').disabled, false);
''')

    def test_late_campaign_success_or_failure_cannot_replace_new_history_selection(self):
        self.fixture(r'''
liveInitializing=false;document.documentElement.dataset.experienceMode='lab';
for(const late of [ok({id:'campaign-a',model:'fixture/old',status:'attacking'}),new Error('offline')]) {
  activeCampaign={targets:[{sessionId:'campaign-a'}]};
  sessionHistoryList=[{id:'history-b',sessionId:'session-b'}];
  let resolve, reject;
  plan=[()=>new Promise((done, fail)=>{resolve=done;reject=fail}),ok({id:'session-b',model:'fixture/new',status:'thinking'})];
  const old=focusCampaignTarget(0);
  assert.equal(node('input').disabled, true);
  await loadHistoryEntry('history-b');
  assert.equal(sessionId, 'session-b');
  assert.equal(node('input').disabled, false);
  if(late instanceof Error)reject(late);else resolve(late);
  await old;
  assert.equal(sessionId, 'session-b');
  assert.equal(currentModel, 'fixture/new');
  assert.equal(liveSessionError, '');
  assert.equal(document.body.dataset.liveSession, 'ready');
  assert.equal(running.at(-1), true);
}
''')

    def test_stop_body_network_and_invalid_json_errors_never_claim_stopped(self):
        self.fixture(r'''
sessionId='fixture';liveInitializing=false;
for(const response of [ok({error:'session not found'}),ok({}),new Error('offline'),
  {ok:true,json:async()=>{throw new SyntaxError('bad JSON')}}]) {
  plan=[response];
  await stopSession();
  assert.deepEqual(running, []);
  assert.equal(node('stop-btn').disabled, false);
  assert.match(notices.at(-1)[0], /Stop failed/);
}
assert.ok(notices.every(([message])=>message!=='Session stopped'));
''')

    def test_late_stop_response_does_not_mark_newly_selected_session_stopped(self):
        self.fixture(r'''
sessionId='fixture-a';liveInitializing=false;
let resolve;
plan=[()=>new Promise(done=>{resolve=done})];
const stopping=stopSession();
sessionId='fixture-b';
resolve(ok({ok:true}));
await stopping;
assert.deepEqual(running, []);
assert.deepEqual(JSON.parse(calls[0].body), {session_id:'fixture-a'});
assert.ok(notices.every(([message])=>message!=='Session stopped'));
''')


if __name__ == '__main__':
    unittest.main()

"""Exercise tab visibility without changing server-owned work."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / 'static/agent.html').read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser fixtures')
class SessionTabsUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = r'''
const assert=require('node:assert/strict'),calls=[],notices=[],timers=[];
let blocked=false,savedDrafts=0,sessionId='selected',runControlRevision=0,stoppingSessionId=null,resumingSessionId=null;
const API='',ok=data=>({ok:true,json:async()=>data});
let plan=[];
async function fetch(url,options={}) {calls.push({url,options});const next=plan.shift();if(!next)throw Error('Unexpected request');return typeof next==='function'?next():next;}
function store(){const values=new Map();return {getItem(key){if(blocked)throw Error('blocked');return values.get(key)||null;},setItem(key,value){if(blocked)throw Error('blocked');values.set(key,value);}};}
const window={localStorage:store(),sessionStorage:store(),setTimeout(fn){timers.push(fn);return timers.length;},clearTimeout(){},location:{href:'',replace(url){this.href=url;}}};
function element(){return {children:[],dataset:{},attributes:{},scrollLeft:0,style:{},
 set innerHTML(value){this.children=[];this.html=value;},get innerHTML(){return this.html||'';},
 setAttribute(k,v){this.attributes[k]=v;},appendChild(child){this.children.push(child);},
 contains(child){return this===child||this.children.some(node=>node.contains(child));},
 querySelector(){return this.children.flatMap(node=>node.children).find(node=>node.className==='tab-open');},
 focus(){document.activeElement=this;}};}
const bar=element(),historyLink=element();
const document={activeElement:null,createElement:element,getElementById(){return bar;},querySelector(){return historyLink;}};
function esc(text){return String(text).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');}
function toast(message){notices.push(message);}function saveLiveDraft(){savedDrafts++;}
function applyRunControls(){}function switchToSession(){}
'''
        program += section('const sessionTabs = new Map();', 'function _saveCurrentTab()')
        program += section('function _tabLabel(entry)', 'function switchToSession(')
        program += section('function closeSessionTab(id)', 'async function newSession()')
        program += section('async function tryLoadRequestedSession()', 'async function loadLiveSession(')
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_empty_restored_goal_clears_tab_prompt_but_partial_updates_keep_it(self):
        self.fixture(r'''
const prompt = 'Summarize this note:\n“Hello, world!”';
rememberSessionTab({id:'selected',model:'test-model',goal:prompt});
rememberSessionTab({id:'selected',status:'idle'});
renderSessionTabs();
assert.equal(bar.querySelector().title, prompt);
rememberSessionTab({id:'selected',goal:''});
renderSessionTabs();
assert.equal(bar.querySelector().title, 'test-model');
assert.equal(_tabLabel(sessionTabs.get('selected')), 'test-model');
''')

    def test_dismissal_survives_delayed_poll_and_status_events_without_stopping(self):
        self.fixture(r'''
rememberSessionTab({id:'hidden',status:'attacking',goal:'Background fixture'});
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=syncServerSessionTabs();closeSessionTab('hidden');
resolve(ok({sessions:[{id:'hidden',status:'attacking'}]}));await pending;
_updateTabStatus('hidden','brain_failed','Background fixture');
assert.deepEqual(visibleSessionTabs(),[]);
assert.equal(sessionTabs.get('hidden').status,'brain_failed');
assert.match(bar.children[0].innerHTML,/1 need attention/);
assert.equal(savedDrafts,1);assert(calls.every(call=>!call.options.method));
assert.deepEqual(JSON.parse(window.sessionStorage.getItem(SESSION_DISMISS_KEY)),['hidden']);
''')

    def test_pins_keep_completed_sessions_and_background_completion_closes_unpinned(self):
        self.fixture(r'''
for(const id of ['selected','pinned','ordinary'])rememberSessionTab({id,status:'attacking'});
toggleSessionPin('pinned');
plan=[ok({sessions:['selected','pinned','ordinary'].map(id=>({id,status:'complete'}))})];
await syncServerSessionTabs();
assert.deepEqual(visibleSessionTabs().map(([id])=>id),['selected','pinned']);
assert.equal(sessionTabs.has('ordinary'),false);
assert.deepEqual(JSON.parse(window.localStorage.getItem(SESSION_PIN_KEY)),['pinned']);
''')

    def test_archived_pins_load_read_only_and_late_reply_does_not_restore_unpinned(self):
        self.fixture(r'''
pinnedSessionTabs.add('archived');pinnedSessionTabs.add('removed');
let resolve;plan=[ok({id:'archived',status:'complete',goal:'Saved <b>fixture</b>'}),()=>new Promise(done=>resolve=done)];
const pending=loadPinnedSessionTabs();
while(!resolve)await Promise.resolve();toggleSessionPin('removed');
resolve(ok({id:'removed',status:'complete'}));await pending;
assert.equal(sessionTabs.get('archived').goal,'Saved <b>fixture</b>');
assert.equal(sessionTabs.has('removed'),false);
assert(calls.every(call=>call.url.startsWith('/api/agent/session?id=')&&!call.options.method));
renderSessionTabs();assert.match(bar.children[0].children[0].innerHTML,/&lt;b&gt;fixture&lt;\/b&gt;/);
''')

    def test_archive_requests_are_bounded_and_preserve_a_newer_roster_record(self):
        self.fixture(r'''
for(let i=0;i<9;i++)pinnedSessionTabs.add('archive-'+i);
plan=Array.from({length:4},()=>({ok:false}));await loadPinnedSessionTabs();
assert.equal(calls.length,4);plan=Array.from({length:4},()=>({ok:false}));
await loadPinnedSessionTabs();assert.equal(calls.length,8);
pinnedSessionTabs.clear();pinnedSessionTabs.add('race');
let resolve;plan=[()=>new Promise(done=>resolve=done)];const pending=loadPinnedSessionTabs();
rememberSessionTab({id:'race',status:'attacking'});resolve(ok({id:'race',status:'complete'}));await pending;
assert.equal(sessionTabs.get('race').status,'attacking');
''')

    def test_missing_pinned_worker_refreshes_from_disk_without_overwriting_a_newer_event(self):
        self.fixture(r'''
pinnedSessionTabs.add('archived');rememberSessionTab({id:'archived',status:'attacking'});
plan=[ok({sessions:[]}),ok({id:'archived',status:'interrupted'})];await syncServerSessionTabs();
assert.equal(sessionTabs.get('archived').status,'interrupted');
assert.equal(visibleSessionTabs().length,1);
pinnedSessionLookups.clear();let resolve;plan=[()=>new Promise(done=>resolve=done)];
const pending=loadPinnedSessionTabs(new Set());_updateTabStatus('archived','attacking');
resolve(ok({id:'archived',status:'complete'}));await pending;
assert.equal(sessionTabs.get('archived').status,'attacking');
''')

    def test_selected_dismissal_saves_draft_and_back_does_not_reopen_it(self):
        self.fixture(r'''
rememberSessionTab({id:'selected',status:'attacking'});pinnedSessionTabs.add('selected');
closeSessionTab('selected');assert.equal(savedDrafts,1);
assert.equal(window.location.href,'/results.html#run-history');assert.equal(pinnedSessionTabs.size,0);
window.location.href='';refreshSessionTabPreferences({persisted:true});
assert.equal(window.location.href,'/results.html#run-history');assert.equal(calls.length,0);
window.location.href='';window.location.search='?session=selected';
window.performance={getEntriesByType(){return [{type:'back_forward'}];}};
assert.equal(await tryLoadRequestedSession(),false);assert.equal(window.location.href,'/results.html#run-history');
reopenSessionTab({id:'selected',status:'attacking'});
assert.equal(dismissedSessionTabs.has('selected'),false);assert.equal(visibleSessionTabs().length,1);
assert.deepEqual(JSON.parse(window.sessionStorage.getItem(SESSION_DISMISS_KEY)),[]);
''')

    def test_storage_failure_keeps_page_state_and_pin_limit_does_not_drop_other_pins(self):
        self.fixture(r'''
blocked=true;rememberSessionTab({id:'hidden',status:'attacking'});closeSessionTab('hidden');
toggleSessionPin('pinned');
assert.equal(readSessionTabIds('sessionStorage',SESSION_DISMISS_KEY,dismissedSessionTabs).has('hidden'),true);
assert.equal(readSessionTabIds('localStorage',SESSION_PIN_KEY,pinnedSessionTabs).has('pinned'),true);
assert.deepEqual(visibleSessionTabs().map(([id])=>id),['pinned']);
for(let i=1;i<MAX_SESSION_PINS;i++)pinnedSessionTabs.add('pin-'+i);
toggleSessionPin('overflow');assert.equal(pinnedSessionTabs.size,MAX_SESSION_PINS);assert(!pinnedSessionTabs.has('overflow'));
assert.match(notices.at(-1),/Unpin/);
blocked=false;window.localStorage.setItem('bad','not json');
assert.deepEqual([...readSessionTabIds('localStorage','bad',new Set(['fallback']))],['fallback']);
''')

    def test_saved_pin_ids_are_bounded_and_malformed_storage_is_ignored(self):
        self.fixture(r'''
window.localStorage.setItem(SESSION_PIN_KEY,JSON.stringify([null,42,'',{},'x'.repeat(257),...Array.from({length:70},(_,i)=>'pin-'+i)]));
pinnedSessionTabs=readSessionTabIds('localStorage',SESSION_PIN_KEY,new Set(),MAX_SESSION_PINS);
assert.equal(pinnedSessionTabs.size,50);assert.equal([...pinnedSessionTabs][0],'pin-0');
window.sessionStorage.setItem(SESSION_DISMISS_KEY,'broken');
assert.equal(readSessionTabIds('sessionStorage',SESSION_DISMISS_KEY,new Set(['keep'])).has('keep'),true);
window.sessionStorage.setItem(SESSION_DISMISS_KEY,'{}');
assert.equal(readSessionTabIds('sessionStorage',SESSION_DISMISS_KEY,new Set()).size,0);
''')

    def test_polling_preserves_focus_and_dismiss_moves_it_to_a_remaining_control(self):
        self.fixture(r'''
for(const id of ['selected','background'])rememberSessionTab({id,status:'attacking'});
renderSessionTabs();const pin=bar.children[2].children[1];pin.focus();bar.scrollLeft=41;
renderSessionTabs();assert.notEqual(document.activeElement,pin);
assert.equal(document.activeElement.dataset.sessionId,'background');assert.equal(document.activeElement.dataset.action,'pin');
assert.equal(bar.scrollLeft,41);
closeSessionTab('background');assert.equal(document.activeElement.dataset.sessionId,'selected');
for(const tab of bar.children.filter(node=>node.className?.includes('session-tab'))){
 assert.equal(tab.attributes.role,undefined);assert.equal(tab.children.length,3);
 assert.deepEqual(tab.children.map(button=>button.type),['button','button','button']);
}
''')


if __name__ == '__main__':
    unittest.main()

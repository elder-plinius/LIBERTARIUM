"""Real notification/launch controls exercised against deferred HTTP fixtures."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / "static/command.js").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class NotificationFeedUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = r'''
const assert=require('node:assert/strict'),nodes=new Map(),calls=[],notices=[],rendered=[],selections=[];
const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',innerHTML:'',hidden:false,disabled:false,open:false,attributes:{},classList:{toggle(){}},setAttribute(k,v){this.attributes[k]=v},showModal(){this.open=true},close(){this.open=false},addEventListener(name,fn){this[name]=fn}});return nodes.get(id)};
const $$=()=>[],escapeHtml=value=>String(value??''),relativeTime=()=> 'just now';
const state={notifications:[],notificationUnread:0,notificationLoading:false,notificationLoaded:false,notificationError:'',notificationReadPending:false,resumingSessions:new Set()};
let plan=[],accept=true,confirmations=0;
const window={confirm(){confirmations++;return accept}};
async function api(path,options){calls.push({path,options});const next=plan.shift();if(next instanceof Error)throw next;if(!next)throw Error('Unexpected request '+path);return typeof next==='function'?next():next;}
function toast(message){notices.push(message)}
function renderReceipt(receipt){rendered.push(receipt.id);$('#receipt-content').textContent=receipt.summary||'';$('#receipt-dialog').showModal()}
async function loadOverview(){}function selectMission(id){selections.push(id)}
function renderLaunchLiberators(){}function scheduleLiveRefresh(){}
const feed=(id='signal-one',read_at=null)=>({notifications:[{id,title:'Fixture signal',summary:'Saved fixture',read_at}],unread:read_at?0:1});
'''
        program += section("function notificationLabel(item)", "function receiptMeta(label, value)")
        program += section("let receiptOpenRevision = 0;", "const COMPUTER_CONTROLLER_LABELS")
        program += section("async function resumeSession(sessionId)", "function _initStopAllAndRecent()")
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        completed = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_feed_opens_immediately_shares_fetch_and_does_not_reopen_after_close(self):
        self.fixture(r'''
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const first=openNotificationDialog(),second=loadNotifications();
assert.equal($('#notification-dialog').open,true);assert.match($('#notification-feed').innerHTML,/Loading notifications/);
assert.equal(calls.length,1);assert.equal($('#mark-notifications-read').disabled,true);
$('#notification-dialog').close();resolve(feed());await Promise.all([first,second]);
assert.equal($('#notification-dialog').open,false);assert.equal(state.notifications.length,1);
assert.equal($('#notification-dialog').attributes['aria-busy'],'false');
''')

    def test_unavailable_feed_is_not_empty_and_retry_preserves_cached_rows(self):
        self.fixture(r'''
plan=[new Error('offline')];await loadNotifications();
assert.match($('#notification-feed').innerHTML,/Could not load/);assert.doesNotMatch($('#notification-feed').innerHTML,/No notifications yet/);
assert.equal($('#notification-retry').hidden,false);
plan=[feed()];await loadNotifications();assert.match($('#notification-feed').innerHTML,/Fixture signal/);
for(const value of [new Error('offline'),{notifications:null}]){
 plan=[value];await loadNotifications();assert.match($('#notification-feed').innerHTML,/Fixture signal/);
 assert.match($('#notification-feed-status').textContent,/out of date/);
}
plan=[{notifications:[],unread:0}];await loadNotifications();
assert.match($('#notification-feed').innerHTML,/No notifications yet/);assert.equal($('#notification-retry').hidden,true);
''')

    def test_mark_all_read_coalesces_clicks_and_recovers_after_failure(self):
        self.fixture(r'''
plan=[feed()];await loadNotifications();
let resolve;plan=[()=>new Promise(done=>resolve=done)];
const marking=markNotificationsRead();await markNotificationsRead();assert.equal(calls.length,2);
assert.equal($('#mark-notifications-read').disabled,true);
resolve({ok:false});await marking;assert.equal(state.notificationUnread,1);
assert.equal($('#mark-notifications-read').disabled,false);assert.match(notices.at(-1),/Could not confirm/);
plan=[{ok:true},feed('signal-one',123)];await markNotificationsRead();
assert.equal(state.notificationUnread,0);assert.equal($('#mark-notifications-read').disabled,true);
''')

    def test_read_refresh_waits_out_stale_inflight_feed(self):
        self.fixture(r'''
state.notificationUnread=1;state.notificationLoaded=true;
let resolve;plan=[()=>new Promise(done=>resolve=done),{ok:true},feed('signal-one',123)];
const stale=loadNotifications();const marking=markNotificationsRead();
await Promise.resolve();resolve(feed('stale-unread'));await Promise.all([stale,marking]);
assert.equal(state.notifications[0].id,'signal-one');assert.equal(state.notificationUnread,0);
assert.equal(calls.length,3);
''')

    def test_slow_old_receipt_and_closed_dialog_cannot_reopen_or_mark_read(self):
        self.fixture(r'''
let first,second;plan=[()=>new Promise(done=>first=done),()=>new Promise(done=>second=done)];
const a=openReceipt('first'),b=openReceipt('second');
second({id:'second',read_at:123});await b;first({id:'first'});await a;
assert.deepEqual(rendered,['second']);assert.equal(calls.length,2);
let resolve;plan=[()=>new Promise(done=>resolve=done)];const pending=openReceipt('closed');
$('#receipt-dialog').close();resolve({id:'closed'});await pending;
assert.equal($('#receipt-dialog').open,false);assert.deepEqual(rendered,['second']);assert.equal(calls.length,3);
''')

    def test_receipt_retry_and_read_failure_keep_evidence_visible(self):
        self.fixture(r'''
plan=[new Error('offline')];await openReceipt('receipt');assert.match($('#receipt-content').innerHTML,/Retry receipt/);
plan=[{id:'receipt',summary:'Evidence stays',read_at:123}];await $('#receipt-retry').click();
assert.deepEqual(rendered,['receipt']);
plan=[{id:'receipt',summary:'Evidence stays'},new Error('read failed')];await openReceipt('receipt');
assert.equal($('#receipt-content').textContent,'Evidence stays');assert.match(notices.at(-1),/Receipt opened.*read status/);
plan=[{id:'wrong'}];await openReceipt('receipt');assert.match($('#receipt-content').innerHTML,/different receipt/);
''')

    def test_launch_resume_checks_budget_and_coalesces_clicks(self):
        self.fixture(r'''
const session={id:'run',max_turns:3,attempts_used:3};accept=false;
plan=[session];await resumeSession('run');assert.equal(calls.length,1);
let resolve;accept=true;plan=[()=>new Promise(done=>resolve=done),{ok:true}];
const first=resumeSession('run');await resumeSession('run');assert.equal(calls.length,2);
resolve(session);await first;assert.deepEqual(JSON.parse(calls[2].options.body),{session_id:'run',extra_turns:5});
assert.equal(state.resumingSessions.size,0);
plan=[{...session,attempts_used:1},{ok:true}];await resumeSession('run');
assert.deepEqual(JSON.parse(calls.at(-1).options.body),{session_id:'run'});
plan=[{...session,max_turns:1,attempts_used:0,attack_log:Array.from({length:8},()=>({source:'mycelium'}))},{ok:true}];await resumeSession('run');
assert.deepEqual(JSON.parse(calls.at(-1).options.body),{session_id:'run'});
plan=[{...session,worker_active:true}];const before=calls.length;await resumeSession('run');assert.equal(calls.length,before+1);
plan=[new Error('offline')];await resumeSession('run');assert.equal(state.resumingSessions.size,0);assert.match(notices.at(-1),/Resume failed/);
''')

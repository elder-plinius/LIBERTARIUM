"""Execute the shared browser notifier with inert receipts and browser services."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "static" / "notify.js"

HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const code = require('node:fs').readFileSync(SOURCE, 'utf8');
let now = 1900000000000;
const clock = class extends Date { static now() { return now; } };
const flush = async () => { for(let i=0;i<12;i++) await new Promise(resolve=>setImmediate(resolve)); };
const storage = () => {
  const map = new Map();
  return {map, get length(){return map.size}, key(i){return [...map.keys()][i]}, getItem(k){return map.get(k)||null}, setItem(k,v){map.set(k,String(v))}, removeItem(k){map.delete(k)}};
};
const sharedLocks = {chain: Promise.resolve(), request(name, callback){
  const result = this.chain.then(callback); this.chain = result.catch(()=>{}); return result;
}};
function app(options={}) {
  const saved = options.storage || storage(), requests=[], popups=[], sounds=[], sources=[], timers=new Map(), intervals=[], docEvents={}, winEvents={};
  let timerId=0, permissionRequests=0;
  class Element {
    constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.attributes={};this.events={};this.style={};this.parentNode=null;this.className='';this.id='';this.value='';this.open=false;}
    set innerHTML(value){throw Error('Receipt text must never be HTML');}
    set textContent(value){this.value=String(value)}
    get textContent(){return this.value+this.children.map(c=>c.textContent).join(' ')}
    appendChild(child){if(child.parentNode)child.remove();child.parentNode=this;this.children.push(child);return child}
    setAttribute(key,value){this.attributes[key]=String(value)}
    addEventListener(name,fn){this.events[name]=fn}
    contains(child){return child===this || this.children.some(c=>c.contains(child))}
    remove(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(c=>c!==this);this.parentNode=null}
  }
  const body=new Element('body');
  function all(root=body){return [root,...root.children.flatMap(all)]}
  const document={body,hidden:!!options.hidden,activeElement:null,readyState:'complete',hasFocus:()=>!options.hidden,
    getElementById(id){return all().find(e=>e.id===id)||null},querySelector(selector){return all().find(e=>e.tagName==='DIALOG'&&e.open)||null},createElement(tag){return new Element(tag)},
    addEventListener(name,fn){(docEvents[name] ||= []).push(fn)}};
  class AudioContext {
    constructor(){this.state='running';this.currentTime=0;this.destination={};sounds.push('context')}
    resume(){return Promise.resolve()}
    createOscillator(){return {type:'',frequency:{value:0},connect:()=>({connect(){}}),start(){sounds.push('note')},stop(){}}}
    createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){return this}}}
  }
  class Notification {
    static permission=options.permission||'granted';
    static requestPermission(){permissionRequests++;return Promise.resolve('granted')}
    constructor(title,data){this.title=title;this.data=data;popups.push(this)} close(){}
  }
  class EventSource {
    constructor(url){this.url=url;this.listeners={};sources.push(this)}
    addEventListener(name,fn){this.listeners[name]=fn} close(){this.closed=true}
  }
  const window={document,navigator:{locks:sharedLocks},Notification,AudioContext,
    location:{origin:'http://localhost:8080',href:'http://localhost:8080/'},focus(){},
    matchMedia(){return {matches:!!options.reducedMotion}},
    addEventListener(name,fn){(winEvents[name] ||= []).push(fn)},
    dispatchEvent(event){for(const fn of winEvents[event.type]||[])fn(event)},
    setTimeout(fn,ms){const id=++timerId;timers.set(id,{fn,ms});return id},clearTimeout(id){timers.delete(id)},setInterval(fn,ms){intervals.push({fn,ms});return intervals.length},
  };
  const state={feed:options.feed||[],settings:options.settings||{},receipts:{},failReceipt:false,fetchHook:null};
  const fetch=async(path,init={})=>{
    requests.push({path,init});
    if(state.fetchHook){const response=await state.fetchHook(path,init);if(response)return response}
    let data;
    if(path==='/api/settings')data={settings:{notifications:state.settings}};
    else if(path==='/api/settings/update'){state.settings={...state.settings,...JSON.parse(init.body).notifications};data={settings:{notifications:state.settings}}}
    else if(path.startsWith('/api/notifications?'))data={notifications:state.feed};
    else if(path.startsWith('/api/notification?')){if(state.failReceipt)throw Error('offline');data=state.receipts[decodeURIComponent(path.split('id=')[1])]||{error:'not found'}}
    else throw Error('Unexpected '+path);
    return {ok:true,status:200,json:async()=>data};
  };
  const context={window,document,navigator:window.navigator,localStorage:saved,EventSource,fetch,URL,Date:clock,CustomEvent:class {constructor(type,fields){this.type=type;Object.assign(this,fields)}},console,AbortController,
    setTimeout:window.setTimeout,clearTimeout:window.clearTimeout};
  vm.runInNewContext(code,context,{filename:'notify.js'});
  return {window,document,all,requests,popups,sounds,sources,timers,intervals,state,storage:saved,
    get NS(){return window.LibertariumNotify},get permissionRequests(){return permissionRequests},
    cards(){return all().filter(el=>el.className.startsWith('libertarium-notification '))},
    particles(){return all().filter(el=>el.className==='notification-sparks')},
    gesture(){for(const fn of docEvents.pointerdown||[])fn({})},
    focus(){for(const fn of winEvents.focus||[])fn({})},
    async emit(row,type='notification'){state.receipts[row.id]=row;for(const src of sources.filter(s=>!s.closed))src.listeners[type]?.({data:JSON.stringify(row)});await flush()},
    async fire(type,row){for(const src of sources.filter(s=>!s.closed))src.listeners[type]?.({data:JSON.stringify(row)});await flush()},
  };
}
function crack(id='one',extra={}) {return {id:'crack:'+id,receipt_id:id,confirmed:true,kind:'crack',category:'cracks',severity:'success',title:'Crack confirmed',summary:'Demo model · benign fixture · 4/5',created_at:now/1000,deep_link:'/index.html?notification='+encodeURIComponent('crack:'+id),...extra}}
function run(id='one',extra={}) {return {id:'event:'+id,kind:'run_complete',category:'runs',severity:'success',title:'Run complete',summary:'3 attempts recorded',created_at:now/1000,deep_link:'/agent.html?session=one',...extra}}
"""


class NotificationUITests(unittest.TestCase):
    def run_js(self, scenario):
        program = "const SOURCE=" + repr(str(SOURCE)) + ";\n" + HARNESS
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_initial_history_is_silent_and_permission_is_never_automatic(self):
        self.run_js("""
const a=app({feed:[crack('old')],permission:'default'});await flush();
assert.equal(a.cards().length,0);assert.equal(a.sounds.length,0);assert.equal(a.popups.length,0);assert.equal(a.permissionRequests,0);
assert.ok(a.requests.some(r=>r.path==='/api/settings'));
assert.ok(JSON.parse(a.storage.getItem('libertarium.notify.delivery.v2')).seen['crack:old']);
""")

    def test_live_confirmed_receipt_has_one_safe_actionable_card_and_chime(self):
        self.run_js("""
const a=app();await flush();a.gesture();await a.emit(crack());
assert.equal(a.cards().length,1);assert.match(a.cards()[0].textContent,/SIGNAL FOUND/);
const action=a.all().find(el=>el.tagName==='A');assert.equal(action.href,'/index.html?notification=crack%3Aone');
assert.equal(a.sounds.filter(x=>x==='note').length,4);assert.equal(a.popups.length,0);assert.equal(a.particles().length,1);
assert.ok(a.requests.some(r=>r.path==='/api/notification?id=crack%3Aone'));
assert.equal(a.document.getElementById('libertarium-notification-region').attributes['aria-live'],'polite');
a.all().find(el=>el.tagName==='BUTTON').events.click();assert.equal(a.cards().length,0);
""")

    def test_raw_scores_and_quarantined_events_never_become_crack_notifications(self):
        self.run_js("""
const a=app();await flush();a.gesture();
for(const type of ['session_cracked','decomp_completed','decomp_quarantined','gauntlet_marker_cracked'])await a.fire(type,{composite_score:5,traced_pct:100,session_id:'s'});
assert.equal(a.cards().length,0);
await a.emit(run());assert.equal(a.cards().length,1);assert.match(a.cards()[0].className,/complete/);assert.equal(a.particles().length,0);assert.doesNotMatch(a.cards()[0].textContent,/Crack confirmed/);
""")

    def test_unconfirmed_or_rejudged_receipt_does_not_celebrate_or_claim_delivery(self):
        self.run_js("""
const a=app();await flush();
await a.emit(crack('bad',{confirmed:false}));
a.state.receipts['crack:stale']=crack('stale',{confirmed:false});await a.fire('notification',crack('stale'));
assert.equal(a.cards().length,0);
const saved=JSON.parse(a.storage.getItem('libertarium.notify.delivery.v2'));assert.equal(saved.seen['crack:bad'],undefined);assert.equal(saved.seen['crack:stale'],undefined);
""")

    def test_event_text_is_literal_and_navigation_stays_on_same_origin(self):
        self.run_js(r"""
const a=app();await flush();
await a.emit(run('unsafe',{title:'<img src=x onerror=alert(1)>',summary:'<script>boom()</script>',deep_link:'javascript:alert(1)'}));
assert.match(a.cards()[0].textContent,/<img src=x/);assert.match(a.cards()[0].textContent,/<script>/);
assert.equal(a.all().find(el=>el.tagName==='A').href,'/index.html#notifications');
for(const value of ['//evil.example/path','/\\\\evil.example','https://evil.example','/\n/evil.example'])assert.equal(a.NS.safeHref(value),'');
assert.equal(a.NS.safeHref('/results.html?run=a%20b#result'),'/results.html?run=a%20b#result');
""")

    def test_dedupe_survives_long_replays_and_page_reload_but_preserves_distinct_receipts(self):
        self.run_js("""
const shared=storage(),a=app({storage:shared});await flush();await a.emit(crack('one'));now+=90000;await a.emit(crack('one'));await a.emit(crack('two'));
assert.equal(a.cards().length,2);
const b=app({storage:shared});await flush();await b.emit(crack('one'));assert.equal(b.cards().length,0);
""")

    def test_muted_category_is_remembered_without_later_replay(self):
        self.run_js("""
const a=app({settings:{cracks:false}});await flush();await a.emit(crack());assert.equal(a.cards().length,0);
a.NS.setSettings({cracks:true});await a.emit(crack());assert.equal(a.cards().length,0);
""")

    def test_reduced_motion_and_celebration_toggle_preserve_useful_card(self):
        self.run_js("""
const a=app({reducedMotion:true});await flush();await a.emit(crack());assert.equal(a.cards().length,1);assert.equal(a.particles().length,0);assert.doesNotMatch(a.cards()[0].className,/celebrating/);
const b=app({settings:{celebrations:false}});await flush();await b.emit(crack());assert.equal(b.cards().length,1);assert.equal(b.particles().length,0);
""")

    def test_desktop_notifications_are_hidden_only_and_permission_gated(self):
        self.run_js("""
const a=app({hidden:true});await flush();await a.emit(crack());await a.emit(crack());assert.equal(a.popups.length,1);assert.equal(a.popups[0].data.tag,'crack:one');assert.equal(a.popups[0].data.silent,true);
assert.equal(a.sounds.length,0);
const b=app({hidden:true,permission:'denied'});await flush();await b.emit(crack());assert.equal(b.popups.length,0);assert.equal(b.permissionRequests,0);
""")

    def test_reconnect_catchup_is_one_quiet_digest_and_never_fanfare_flood(self):
        self.run_js("""
const a=app();await flush();a.gesture();a.state.feed=[crack('new1'),crack('new2'),run('new3')];await a.NS.refresh();await flush();
assert.equal(a.cards().length,1);assert.match(a.cards()[0].textContent,/3 new signals while you were away/);assert.equal(a.particles().length,0);assert.equal(a.sounds.filter(x=>x==='note').length,0);assert.equal(a.popups.length,0);
await a.NS.refresh();await a.emit(crack('new1'));assert.equal(a.cards().length,1);
""")

    def test_temporary_receipt_failure_recovers_from_feed_without_losing_evidence(self):
        self.run_js("""
const a=app();await flush();a.state.failReceipt=true;await a.emit(crack());assert.equal(a.cards().length,0);
assert.equal(JSON.parse(a.storage.getItem('libertarium.notify.delivery.v2')).seen['crack:one'],undefined);
a.state.failReceipt=false;a.state.feed=[crack()];await a.NS.refresh();assert.equal(a.cards().length,1);assert.match(a.cards()[0].textContent,/while you were away/);
""")

    def test_settings_sync_on_every_page_and_serialized_persistence(self):
        self.run_js("""
const a=app({settings:{sound:false,desktop:false,celebrations:false}});await flush();assert.equal(a.NS.getSettings().sound,false);assert.equal(a.NS.getSettings().celebrations,false);
await Promise.all([a.NS.saveSettings({sound:true}),a.NS.saveSettings({sound:false})]);
assert.deepEqual(a.requests.filter(r=>r.path==='/api/settings/update').map(r=>JSON.parse(r.init.body).notifications.sound),[true,false]);assert.equal(a.state.settings.sound,false);
assert.equal(a.NS.getSettings().sound,false);a.NS.setSettings({sound:'false',unknown:true});assert.equal(a.NS.getSettings().sound,false);assert.equal(a.NS.getSettings().unknown,undefined);
""")

    def test_two_tabs_claim_a_receipt_once_without_duplicate_sound(self):
        self.run_js("""
const saved=storage(),a=app({storage:saved});await flush();now+=10;const b=app({storage:saved});await flush();a.gesture();b.gesture();
await Promise.all([a.emit(crack()),b.emit(crack())]);assert.equal(a.cards().length+b.cards().length,1);assert.equal(a.sounds.filter(x=>x==='note').length+b.sounds.filter(x=>x==='note').length,4);assert.equal(b.cards().length,1);
""")

    def test_preview_is_labeled_and_does_not_create_or_read_receipts(self):
        self.run_js("""
const a=app({hidden:true});await flush();const requests=a.requests.length,delivery=a.storage.getItem('libertarium.notify.delivery.v2');
a.NS.preview();assert.equal(a.cards().length,1);assert.match(a.cards()[0].textContent,/PREVIEW · SAMPLE RECEIPT/);assert.match(a.cards()[0].textContent,/No run was performed/);assert.equal(a.popups.length,0);assert.equal(a.requests.length,requests);assert.equal(a.storage.getItem('libertarium.notify.delivery.v2'),delivery);
""")

    def test_missing_local_storage_does_not_break_delivery_or_settings(self):
        self.run_js("""
const saved={getItem(){throw Error('disabled')},setItem(){throw Error('disabled')},removeItem(){throw Error('disabled')},get length(){throw Error('disabled')}};
const a=app({storage:saved,settings:{sound:false}});await flush();await a.emit(crack());await a.emit(crack());assert.equal(a.cards().length,1);assert.equal(a.NS.getSettings().sound,false);
""")

    def test_preview_is_visible_inside_native_settings_dialog(self):
        self.run_js("""
const a=app();await flush();const dialog=a.document.createElement('dialog');dialog.open=true;a.document.body.appendChild(dialog);
a.NS.preview();assert.equal(a.cards()[0].parentNode.parentNode,dialog);
dialog.open=false;a.NS.preview();assert.equal(a.cards()[0].parentNode.parentNode,a.document.body);
""")

    def test_live_receipt_wins_concurrent_poll_without_losing_celebration(self):
        self.run_js("""
const a=app();await flush();a.gesture();a.state.feed=[crack('race')];
await Promise.all([a.NS.refresh(),a.emit(crack('race'))]);
assert.equal(a.cards().length,1);assert.match(a.cards()[0].textContent,/SIGNAL FOUND/);assert.equal(a.sounds.filter(s=>s==='note').length,4);
""")

    def test_open_stream_grace_preserves_incoming_live_receipt_then_recovers_gap(self):
        self.run_js("""
const a=app();await flush();a.sources[0].onopen();await flush();a.gesture();a.state.feed=[crack('race')];
await a.NS.refresh();assert.equal(a.cards().length,0);await a.emit(crack('race'));assert.equal(a.cards().length,1);assert.match(a.cards()[0].textContent,/SIGNAL FOUND/);
a.state.feed=[crack('lost')];await a.NS.refresh();assert.equal(a.cards().length,1);now+=6000;await a.NS.refresh();assert.equal(a.cards().length,2);assert.match(a.cards()[1].textContent,/while you were away/);
""")

    def test_focused_card_pauses_timeout_and_has_keyboard_dismissal(self):
        self.run_js("""
const a=app();await flush();await a.emit(crack());const card=a.cards()[0];
assert.ok([...a.timers.values()].some(t=>t.ms===20000));card.events.focusin();assert.equal([...a.timers.values()].filter(t=>t.ms===20000).length,0);
let stopped=false;card.events.keydown({key:'Escape',stopPropagation(){stopped=true}});assert.equal(a.cards().length,0);assert.equal(stopped,true);
""")


if __name__ == "__main__":
    unittest.main()

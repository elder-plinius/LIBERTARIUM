"""Offline behavior checks for launch cancellation and asynchronous receipt dialogs."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path


STATIC = Path(__file__).resolve().parents[1] / "static"
COMMAND = (STATIC / "command.js").read_text()
RESULTS = (STATIC / "results.html").read_text()


class LaunchUIBehaviorTests(unittest.TestCase):
    def run_js(self, functions, scenario):
        program = r"""
const assert=require('node:assert/strict');
const nodes=new Map();
function element(){
  const classes=new Set(),listeners=new Map();
  return {
    textContent:'',innerHTML:'',style:{},dataset:{},attrs:{},disabled:false,open:false,isConnected:true,children:[],hidden:false,rect:{width:100,height:40},
    classList:{add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name),toggle(name,on){if(on)classes.add(name);else classes.delete(name);}},
    setAttribute(name,value){this.attrs[name]=value;},getAttribute(name){return this.attrs[name]??null;},
    addEventListener(name,callback){if(!listeners.has(name))listeners.set(name,[]);listeners.get(name).push(callback);},
    async dispatch(name,event={}){for(const listener of listeners.get(name)||[])await listener({target:this,currentTarget:this,...event});},
    click(){return this.dispatch('click');},
    showModal(){this.open=true;},close(){this.open=false;},focus(options){document.activeElement=this;this.focusOptions=options;},
    getClientRects(){return this.isConnected&&!this.hidden&&!classes.has('hidden')?[this.rect]:[];},getBoundingClientRect(){return this.rect;},
    querySelector(){return node('receipt-close');},prepend(child){this.children.unshift(child);},
  };
}
const document={activeElement:null,contains:element=>element.isConnected,getElementById(id){if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);},createElement:element};
const node=id=>document.getElementById(id);
document.body=node('document-body');
const receiptEvents=[];
class CustomEvent{constructor(type,options={}){this.type=type;this.detail=options.detail}}
const window={dispatchEvent:event=>receiptEvents.push(event),getComputedStyle:target=>({visibility:target.style.visibility||'visible'})};
let querySelector=selector=>node(selector.replace(/^#/,''));
const $=selector=>querySelector(selector);
let refreshes=0;
const scheduleLiveRefresh=()=>refreshes++;
const renderLaunchLiberators=()=>{};
const state={data:{runs:[{kind:'agent',status_group:'active'},{kind:'agent',status_group:'complete'},{kind:'mycelium',status_group:'active'}]}};
const pending=[];
function fetch(url,options){return new Promise((resolve,reject)=>pending.push({url,options,resolve,reject}));}
const response=(data,status=200)=>({ok:status>=200&&status<300,status,json:async()=>data});
const allRecords=[{id:'receipt-one',strategy:'First fixture',response:'Recorded one'},{id:'receipt-two',strategy:'Second fixture',response:'Recorded two'}];
let receiptReturnFocus=null;
const rendered=[];
function renderReceiptDetail(record){rendered.push(record);node('drawer-body').innerHTML=record.response;}
"""
        program += functions
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @staticmethod
    def stop_all_source():
        start = "function _initStopAllAndRecent()"
        return start + COMMAND.split(start, 1)[1].split("function computerUseState()", 1)[0]

    @staticmethod
    def receipt_source():
        start = "let receiptRequestVersion=0;"
        return start + RESULTS.split(start, 1)[1].split("function renderTelemetry()", 1)[0]

    @staticmethod
    def settings_source():
        setup = r"""
state.settings={};
const tabs=['general','advanced','connections'].map(stab=>Object.assign(element(),{dataset:{stab}}));
const sections=['settings-appearance-title','settings-advanced-title','settings-connections-title'].map(title=>{const section=element();section.setAttribute('aria-labelledby',title);return section;});
querySelector=selector=>selector.includes('data-stab=')?tabs.find(tab=>selector.includes('"'+tab.dataset.stab+'"')):node(selector.replace(/^#/,''));
const $$=selector=>selector==='#settings-tabs .settings-tab'?tabs:sections;
const settingsRequests=[];
function loadGlobalSettings(){return new Promise((resolve,reject)=>settingsRequests.push({resolve,reject}));}
function loadConfigOverrides(){}function syncNotifyControls(){}function setSettingsSaveState(){}function hasSettingsDrafts(){return false;}
"""
        switch_start = "const SETTINGS_TAB_OF = "
        open_start = "let _settingsTabsBound = false;"
        return setup + switch_start + COMMAND.split(switch_start, 1)[1].split("async function saveConfigOverride", 1)[0] + open_start + COMMAND.split(open_start, 1)[1].split("let settingsAutosaveTimer", 1)[0]

    def test_stop_all_http_and_body_errors_stay_open_with_retry_enabled(self):
        self.run_js(self.stop_all_source(), r"""
_initStopAllAndRecent();
await node('launch-stop-all').click();
assert.equal(node('stop-all-modal').open,true);
assert.equal(node('stop-all-modal-count').textContent,'1 active session will be stopped.');
for(const result of [response({error:'Fixture server failure'},503),response({error:'Fixture request rejected'}),response({},500)]){
  const attempt=node('stop-all-confirm').click();
  assert.equal(node('stop-all-confirm').disabled,true);
  const request=pending.shift();
  assert.equal(request.url,'/api/agent/sessions/stop-all');
  assert.equal(request.options.method,'POST');
  request.resolve(result);await attempt;
  assert.equal(node('stop-all-modal').open,true);
  assert.match(node('stop-all-error').textContent,/Stop all failed:/);
  assert.equal(node('stop-all-confirm').disabled,false);
  assert.equal(node('stop-all-confirm').textContent,'Stop All Sessions');
  assert.equal(refreshes,0);
}
const retry=node('stop-all-confirm').click();pending.shift().resolve(response({stopped:1}));await retry;
assert.equal(node('stop-all-modal').open,false);
assert.equal(refreshes,1);
await node('launch-stop-all').click();
assert.equal(node('stop-all-error').textContent,'');
""")

    def test_stop_all_network_and_malformed_response_errors_are_recoverable(self):
        self.run_js(self.stop_all_source(), r"""
_initStopAllAndRecent();await node('launch-stop-all').click();
let attempt=node('stop-all-confirm').click();pending.shift().reject(new Error('Fixture offline'));await attempt;
assert.equal(node('stop-all-modal').open,true);
assert.match(node('stop-all-error').textContent,/Fixture offline/);
attempt=node('stop-all-confirm').click();
pending.shift().resolve({ok:false,status:502,json:async()=>{throw new SyntaxError('Fixture invalid JSON');}});await attempt;
assert.equal(node('stop-all-modal').open,true);
assert.match(node('stop-all-error').textContent,/Fixture invalid JSON/);
assert.equal(node('stop-all-confirm').disabled,false);
await node('stop-all-cancel').click();assert.equal(node('stop-all-modal').open,false);
assert.equal(refreshes,0);
""")

    def test_late_receipt_response_cannot_replace_the_newer_selection(self):
        self.run_js(self.receipt_source(), r"""
const trigger=element();trigger.focus();
const first=openReceipt('receipt-one');const firstRequest=pending.shift();
assert.equal(node('receipt-drawer').open,true);
assert.equal(document.activeElement,node('receipt-close'));
const second=openReceipt('receipt-two');const secondRequest=pending.shift();
secondRequest.resolve(response({response:'Fresh second detail'}));await second;
assert.equal(node('drawer-id').textContent,'R-two');
assert.equal(node('drawer-body').innerHTML,'Fresh second detail');
firstRequest.resolve(response({response:'Stale first detail'}));await first;
assert.equal(node('drawer-body').innerHTML,'Fresh second detail');
assert.equal(rendered.length,1);
closeReceipt();assert.equal(document.activeElement,trigger);
""")

    def test_late_receipt_success_or_failure_cannot_reopen_closed_dialog(self):
        self.run_js(self.receipt_source(), r"""
const trigger=element();trigger.focus();
let attempt=openReceipt('receipt-one');let request=pending.shift();
closeReceipt();
assert.equal(node('receipt-drawer').open,false);
assert.equal(node('receipt-drawer').attrs['aria-hidden'],'true');
assert.equal(document.activeElement,trigger);
request.resolve(response({response:'Late detail'}));await attempt;
assert.equal(rendered.length,0);
attempt=openReceipt('receipt-two');request=pending.shift();
await node('receipt-drawer').dispatch('cancel',{preventDefault(){}});
request.reject(new Error('Late failure'));await attempt;
assert.equal(rendered.length,0);
assert.equal(node('drawer-body').children.length,0);
assert.equal(node('receipt-drawer').open,false);
assert.equal(document.activeElement,trigger);
""")

    def test_receipt_current_failure_retains_summary_with_visible_error(self):
        self.run_js(self.receipt_source(), r"""
const attempt=openReceipt('receipt-one');pending.shift().resolve(response({},503));await attempt;
assert.equal(node('receipt-drawer').open,true);
assert.equal(node('drawer-body').innerHTML,'Recorded one');
assert.match(node('receipt-detail-message').textContent,/Full details could not load: HTTP 503\. Showing the saved summary/);
assert.equal(node('receipt-detail-retry').classList.contains('hidden'),false);
assert.equal(node('drawer-body').attrs['aria-busy'],'false');
await openReceipt('missing');assert.equal(pending.length,0);
""")

    def test_receipt_fetch_failure_does_not_claim_missing_artifacts_but_loaded_empty_capture_does(self):
        renderers = """
function esc(value){return String(value??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');}
function pretty(value){return String(value||'unknown');}
function pct(value){return `${value*100}%`;}
function formatTime(value){return String(value||'unknown');}
""" + "function captureLabel(status)" + RESULTS.split("function captureLabel(status)", 1)[1].split("let receiptRequestVersion=0;", 1)[0]
        renderers += "function receiptOutcomeLabel(record)" + RESULTS.split("function receiptOutcomeLabel(record)", 1)[1].split("function renderRecentReceipts", 1)[0]
        self.run_js(renderers + self.receipt_source(), r"""
const opening=openReceipt('receipt-one');pending.shift().reject(new Error('Fixture unavailable'));await opening;
assert.match(node('drawer-body').innerHTML,/First fixture/);
assert.match(node('drawer-body').innerHTML,/drawer-grid/);
assert.doesNotMatch(node('drawer-body').innerHTML,/not retained|does not have recoverable text|receipt-artifact|Historical receipts/);
assert.match(node('receipt-detail-message').textContent,/Showing the saved summary/);
let retry=node('receipt-detail-retry').click();
pending.shift().resolve(response({id:'receipt-one',prompt:'',response:'',capture:{prompt:'not_available',response:'not_available'}}));await retry;
assert.match(node('drawer-body').innerHTML,/not retained/);
assert.match(node('drawer-body').innerHTML,/does not have recoverable text/);
assert.equal(node('receipt-detail-status').dataset.state,'loaded');
const full=openReceipt('receipt-one');
pending.shift().resolve(response({id:'receipt-one',prompt:'Neutral saved prompt',response:'Neutral saved response',capture:{prompt:'complete',response:'complete'},conversation:[{role:'user',content:'Neutral turn'}]}));await full;
assert.match(node('drawer-body').innerHTML,/Neutral saved prompt/);
assert.match(node('drawer-body').innerHTML,/Neutral saved response/);
assert.match(node('drawer-body').innerHTML,/Conversation transcript/);
assert.match(node('drawer-body').innerHTML,/Exact retained artifacts are complete/);
""")
        self.assertIn('.drawer-body>*{flex-shrink:0}', RESULTS)

    def test_receipt_retry_recovers_in_place_and_moves_keyboard_focus_to_details(self):
        self.run_js(self.receipt_source(), r"""
const trigger=element();trigger.focus();
const opening=openReceipt('receipt-one');
assert.equal(node('drawer-body').attrs['aria-busy'],'true');
assert.match(node('receipt-detail-message').textContent,/Loading/);
pending.shift().reject(new Error('Fixture connection lost'));await opening;
const retry=node('receipt-detail-retry');retry.focus();
const attempt=retry.click();assert.equal(retry.disabled,true);
assert.equal(node('drawer-body').attrs['aria-busy'],'true');
assert.equal(pending[0].url,'/api/results/receipt?id=receipt-one');
await retry.click();assert.equal(pending.length,1,'an active retry cannot start a duplicate read');
pending.shift().resolve(response({id:'receipt-one',response:'Recovered full response'}));await attempt;
assert.equal(node('drawer-body').innerHTML,'Recovered full response');
assert.equal(node('receipt-detail-status').dataset.state,'loaded');
assert.equal(node('drawer-body').attrs['aria-busy'],'false');
assert.equal(retry.classList.contains('hidden'),true);
assert.equal(document.activeElement,node('drawer-body'));
assert.deepEqual(node('drawer-body').focusOptions,{preventScroll:true});
closeReceipt();assert.equal(document.activeElement,trigger);
""")

    def test_receipt_retry_failure_keeps_retry_focus_and_never_steals_later_focus(self):
        self.run_js(self.receipt_source(), r"""
const opening=openReceipt('receipt-one');pending.shift().resolve(response({},503));await opening;
const retry=node('receipt-detail-retry');retry.focus();
let attempt=retry.click();pending.shift().reject(new Error('Fixture still offline'));await attempt;
assert.equal(document.activeElement,retry);assert.equal(retry.disabled,false);
assert.equal(node('drawer-body').innerHTML,'Recorded one');
attempt=retry.click();const other=element();other.focus();
pending.shift().resolve(response({response:'Recovered after another focus choice'}));await attempt;
assert.equal(document.activeElement,other);
""")

    def test_receipt_bad_or_wrong_identity_responses_offer_recovery_without_replacing_summary(self):
        self.run_js(self.receipt_source(), r"""
for(const data of [null,[],{error:'Fixture missing receipt'},{id:'receipt-two',response:'Wrong record'}]){
  const opening=openReceipt('receipt-one');pending.shift().resolve(response(data));await opening;
  assert.equal(node('drawer-body').innerHTML,'Recorded one');
  assert.equal(node('receipt-detail-status').dataset.state,'error');
  assert.equal(node('receipt-detail-retry').classList.contains('hidden'),false);
  assert.equal(node('drawer-body').attrs['aria-busy'],'false');
  assert.equal(node('drawer-id').textContent,'R-one');
}
""")

    def test_receipt_close_restores_visible_fallback_if_original_row_is_removed_or_hidden(self):
        self.run_js(self.receipt_source(), r"""
for(const change of [target=>target.isConnected=false,target=>target.hidden=true,target=>target.style.visibility='hidden',target=>target.rect.width=0,target=>target.disabled=true]){
  const trigger=element();trigger.focus();const opening=openReceipt('receipt-one');
  const request=pending.shift();change(trigger);closeReceipt();
  assert.equal(document.activeElement,node('results-refresh'));
  assert.deepEqual(node('results-refresh').focusOptions,{preventScroll:true});
  request.resolve(response({response:'Late detail'}));await opening;
  assert.equal(node('receipt-drawer').open,false);
  assert.equal(document.activeElement,node('results-refresh'));
}
""")

    def test_receipt_close_uses_main_content_while_refresh_fallback_is_disabled(self):
        self.run_js(self.receipt_source(), r"""
const trigger=element();trigger.focus();const opening=openReceipt('receipt-one');
const request=pending.shift();trigger.isConnected=false;node('results-refresh').disabled=true;
closeReceipt();assert.equal(document.activeElement,node('main-content'));
assert.deepEqual(node('main-content').focusOptions,{preventScroll:true});
request.resolve(response({response:'Late detail'}));await opening;
assert.equal(document.activeElement,node('main-content'));
""")

    def test_closed_receipt_retry_cannot_update_status_or_reclaim_focus(self):
        self.run_js(self.receipt_source(), r"""
const trigger=element();trigger.focus();
const opening=openReceipt('receipt-one');pending.shift().resolve(response({},503));await opening;
node('receipt-detail-retry').focus();const retry=node('receipt-detail-retry').click();
const pendingRetry=pending.shift();closeReceipt();
const before=node('receipt-detail-message').textContent;
pendingRetry.resolve(response({response:'Too late'}));await retry;
assert.equal(node('receipt-drawer').open,false);
assert.equal(node('receipt-detail-message').textContent,before);
assert.equal(document.activeElement,trigger);
assert.equal(node('drawer-body').attrs['aria-busy'],'false');
""")

    def test_settings_keyboard_selection_survives_delayed_connection_probe(self):
        self.run_js(self.settings_source(), r"""
const trigger=element();trigger.focus();
const opening=openGlobalSettings('general');
assert.equal(node('settings-dialog').open,true);
assert.equal(document.activeElement,tabs[0]);
let prevented=0;
await tabs[0].dispatch('keydown',{key:'End',preventDefault(){prevented++;}});
assert.equal(document.activeElement,tabs[2]);
assert.equal(tabs[2].attrs['aria-selected'],'true');
assert.equal(tabs[2].tabIndex,0);
assert.equal(tabs[0].tabIndex,-1);
assert.deepEqual(sections.map(section=>section.style.display),['none','none','']);
settingsRequests.shift().resolve({});await opening;
assert.equal(document.activeElement,tabs[2]);
await tabs[2].dispatch('keydown',{key:'ArrowRight',preventDefault(){prevented++;}});
assert.equal(document.activeElement,tabs[0]);
await tabs[0].dispatch('keydown',{key:'ArrowLeft',preventDefault(){prevented++;}});
assert.equal(document.activeElement,tabs[2]);
await tabs[2].dispatch('keydown',{key:'Home',preventDefault(){prevented++;}});
assert.equal(document.activeElement,tabs[0]);
assert.equal(prevented,4);
closeGlobalSettings();assert.equal(document.activeElement,trigger);
""")

    def test_settings_closed_before_probe_completion_does_not_reclaim_focus(self):
        self.run_js(self.settings_source(), r"""
const trigger=element();trigger.focus();
const opening=openGlobalSettings('connections');
assert.equal(document.activeElement,tabs[2]);
closeGlobalSettings();
assert.equal(document.activeElement,trigger);
settingsRequests.shift().resolve({});await opening;
assert.equal(node('settings-dialog').open,false);
assert.equal(document.activeElement,trigger);
""")


if __name__ == "__main__":
    unittest.main()

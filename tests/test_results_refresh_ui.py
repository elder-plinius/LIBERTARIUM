"""Exercise Results refresh and real filter controls with offline Node fixtures."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "results.html").read_text()
CONTROLS = "function addOptions(" + SOURCE.split("function addOptions(", 1)[1].split("function readCohort", 1)[0]
REFRESH = "let resultsLoading=false" + SOURCE.split("let resultsLoading=false", 1)[1].split(
    "document.addEventListener('visibilitychange'", 1)[0]


@unittest.skipUnless(shutil.which("node"), "Node is required for browser fixtures")
class ResultsRefreshUITests(unittest.TestCase):
    def test_receipt_link_waits_for_successful_index_and_opens_once(self):
        self.run_js(r'''
const opened=[];globalThis.openReceipt=async id=>opened.push(id);
location.search='?receipt=exact%26id&family=grok';
plan=[{ok:false,status:503}];await loadResults();assert.deepEqual(opened,[]);
plan=[ok(fixture('exact&id'))];await loadResults();
assert.deepEqual(opened,['exact&id']);assert.equal(node('cohort-family').value,'grok');
plan=[ok(fixture('exact&id'))];await refreshResults();
assert.deepEqual(opened,['exact&id']);assertIndependentSections();
''')

    def test_unknown_receipt_link_reports_absence_without_fetching_arbitrary_ids(self):
        self.run_js(r'''
globalThis.openReceipt=async()=>{throw new Error('Missing receipt must not open a fabricated summary');};
location.search='?receipt=..%2F%3Cb%3Eunknown%3C%2Fb%3E';
plan=[ok(fixture())];await loadResults();
assert.match(node('linked-receipt-status').textContent,/not in the loaded index/);
assert.doesNotMatch(node('linked-receipt-status').textContent,/<b>/);
assert.equal(node('linked-receipt-status').classList.contains('hidden'),false);
assert.deepEqual(calls,['/api/results/state']);assertIndependentSections();
''')

    def run_js(self, scenario):
        setup = r"""
const assert=require('node:assert/strict');
const nodes=new Map();
function element(id='') {
  const classes=new Set(), listeners=new Map();
  let html='',value='',disabled=false;
  return {id,textContent:'',options:[],focusCalls:0,
    classList:{add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name),
      toggle(name,on){if(on)classes.add(name);else classes.delete(name);}},
    addEventListener(name,handler){listeners.set(name,handler);},
    click(){if(!this.disabled)return listeners.get('click')?.();},
    focus(){this.focusCalls++;document.activeElement=this;},
    get disabled(){return disabled;},
    set disabled(next){disabled=next;if(next&&document.activeElement===this)document.activeElement=document.body;},
    appendChild(option){this.options.push(option);return option;},
    add(option){this.options.push(option);},
    remove(index){this.options.splice(index,1);},
    replaceChildren(...options){this.options=options;value='';},
    get value(){return value;},
    set value(next){value=String(next);},
    get innerHTML(){return html;},
    set innerHTML(next){html=next;
      this.options=[...next.matchAll(/<option[^>]*value=["']([^"']*)["'][^>]*>(.*?)<\/option>/g)]
        .map(match=>new Option(match[2],match[1]));
      value=this.options[0]?.value||'';
    },
  };
}
function node(id){if(!nodes.has(id))nodes.set(id,element(id));return nodes.get(id);}
function Option(label,value){this.textContent=label;this.value=value;}
const document={getElementById:node,createElement(tag){assert.equal(tag,'option');return new Option('','');},
  querySelector(selector){assert.equal(selector,'.container');return node('container');}};
document.body=node('body');document.activeElement=document.body;
const API='', location={search:''}, pretty=value=>value;
const filterIds=['cohort-family','cohort-class','cohort-brain','cohort-architecture','cohort-range','compare-a','compare-b'];
for(const id of filterIds)node(id).add(new Option('All',''));
node('cohort-range').options=[new Option('All time','all'),new Option('Last week','7')];
node('cohort-range').value='all';
const protectedIds=['container','run-history','run-history-grid','saved-evaluation'];
for(const id of protectedIds)node(id).innerHTML=`<div>Preserved ${id}</div>`;
function assertIndependentSections(){for(const id of protectedIds)assert.equal(node(id).innerHTML,`<div>Preserved ${id}</div>`);}
let resultsState={families:[],classes:[],brains:[],architectures:[],records:[]}, allRecords=[];
let telemetryRenders=0,cohortRenders=0,historyLoads=0,clock=1000;
Date.now=()=>clock;
function renderTelemetry(){telemetryRenders++;}
function applyCohort(sync){assert.equal(sync,false);cohortRenders++;
  node('receipt-list').innerHTML=JSON.stringify(allRecords);
  node('cohort-count').textContent=`${allRecords.length} fixture receipts`;
}
async function loadRunHistory(){historyLoads++;}
const events=[];
function CustomEvent(type){this.type=type;}
const window={dispatchEvent(event){events.push(event.type);}};
let calls=[],plan=[];
async function fetch(url){
  calls.push(url);assert.equal(url,'/api/results/state');
  const next=plan.shift();
  if(next instanceof Error)throw next;
  if(typeof next==='function')return next();
  assert.ok(next,'Every request must use an explicit inert fixture');return next;
}
const ok=data=>({ok:true,status:200,json:async()=>data});
const fixture=(id='first',extra={})=>({records:[{id,model_id:'fixture/model',composite:0}],families:['claude','grok'],
  classes:['fixture-class'],brains:['fixture-brain'],architectures:['fixture-architecture'],...extra});
const failures=()=>[
  new Error('Fixture offline'),
  {ok:false,status:503,json:async()=>{throw new Error('HTTP failures must not parse JSON');}},
  {ok:true,status:200,json:async()=>{throw new SyntaxError('Fixture invalid JSON');}},
  ok({error:'Fixture receipt source unavailable',records:[]}),
  ok({records:null}),ok({records:{}}),ok(null),
];
"""
        program = (setup + CONTROLS + REFRESH + "\n(async()=>{\n" + scenario
                   + "\n})().catch(error=>{console.error(error);process.exitCode=1});")
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_initial_http_json_and_body_failures_keep_history_and_saved_outputs_available(self):
        self.run_js(r"""
for(const failure of failures()){
  plan=[failure];await loadResults();
  assert.equal(resultsLoaded,false);
  assert.equal(resultsLoading,false);
  assert.equal(node('results-load-error').classList.contains('hidden'),false);
  assert.match(node('results-load-error').textContent,/Receipts could not refresh/);
  assert.match(node('results-load-error').textContent,/Run history and saved outputs remain available/);
  assert.equal(node('cohort-count').textContent,'Receipts unavailable');
  assert.equal(node('results-refresh').disabled,false);
  assert.equal(node('results-refresh').textContent,'REFRESH RESULTS');
  assert.equal(telemetryRenders,0);
  assert.equal(cohortRenders,0);
  assertIndependentSections();
}
""")

    def test_refresh_button_retries_receipts_and_signals_independent_history_and_saved_outputs(self):
        self.run_js(r"""
plan=[{ok:false,status:503}];await loadResults();
const data=fixture('recovered');plan=[ok(data)];clock=2000;
await node('results-refresh').click();
assert.equal(historyLoads,1);
assert.deepEqual(events,['libertarium:resultsrefresh']);
assert.deepEqual(calls,['/api/results/state','/api/results/state']);
assert.equal(resultsLoaded,true);
assert.equal(resultsLastLoaded,2000);
assert.equal(resultsState,data);
assert.equal(allRecords,data.records);
assert.match(node('receipt-list').innerHTML,/recovered/);
assert.equal(node('results-load-error').classList.contains('hidden'),true);
assert.equal(node('results-load-error').textContent,'');
assert.equal(telemetryRenders,1);
assert.equal(cohortRenders,1);
assertIndependentSections();
""")

    def test_failed_refresh_retains_previous_receipts_state_and_last_success_time(self):
        self.run_js(r"""
const data=fixture('retained');plan=[ok(data)];await loadResults();
const receiptHtml=node('receipt-list').innerHTML;
clock=3000;
for(const failure of failures()){
  plan=[failure];await loadResults();
  assert.equal(resultsState,data);
  assert.equal(allRecords,data.records);
  assert.equal(node('receipt-list').innerHTML,receiptHtml);
  assert.equal(node('cohort-count').textContent,'1 fixture receipts');
  assert.equal(resultsLastLoaded,1000);
  assert.equal(resultsLoaded,true);
  assert.equal(cohortRenders,1);
  assert.match(node('results-load-error').textContent,/Showing the last loaded receipts/);
  assert.equal(node('results-refresh').disabled,false);
  assertIndependentSections();
}
""")

    def test_incomplete_metadata_body_cannot_discard_previous_receipts(self):
        self.run_js(r"""
const data=fixture('retained');plan=[ok(data)];await loadResults();
for(const malformed of [
  {records:[]}, fixture('invalid',{families:null}), fixture('invalid',{classes:'not-an-array'}),
  fixture('invalid',{brains:[42]}), fixture('invalid',{families:[{}]}),
  fixture('invalid',{architectures:null}), fixture('invalid',{architectures:[false]}),
  fixture('invalid',{records:[null]}), fixture('invalid',{records:['not-a-record']}),
]){
  plan=[ok(malformed)];await loadResults();
  assert.equal(resultsState,data);
  assert.equal(allRecords,data.records);
  assert.match(node('receipt-list').innerHTML,/retained/);
  assert.equal(cohortRenders,1);
  assert.match(node('results-load-error').textContent,/Receipts could not refresh/);
  assertIndependentSections();
}
""")

    def test_first_load_hydrates_query_but_refresh_preserves_all_user_filters(self):
        self.run_js(r"""
location.search='?family=claude&class=fixture-class&brain=fixture-brain&architecture=fixture-architecture&range=7&compareA=grok&compareB=claude';
plan=[ok(fixture())];await loadResults();
assert.deepEqual(filterIds.map(id=>node(id).value),['claude','fixture-class','fixture-brain','fixture-architecture','7','grok','claude']);
const selected=['grok','fixture-class','fixture-brain','fixture-architecture','all','claude','grok'];
filterIds.forEach((id,index)=>{node(id).value=selected[index];});
plan=[ok(fixture('refreshed',{families:['new-family'],classes:['new-class'],brains:['new-brain'],architectures:['new-architecture']}))];
await loadResults();
assert.deepEqual(filterIds.map(id=>node(id).value),selected);
for(const id of filterIds)assert.ok(node(id).options.some(option=>option.value===node(id).value),id);
assert.match(node('receipt-list').innerHTML,/refreshed/);
assertIndependentSections();
""")

    def test_repeated_refresh_does_not_duplicate_filter_options(self):
        self.run_js(r"""
for(let index=0;index<3;index++){
  plan=[ok(fixture('fixture',{families:['claude','grok','claude'],classes:['fixture-class','fixture-class']}))];
  await loadResults();
}
for(const id of filterIds){
  const values=node(id).options.map(option=>option.value);
  assert.equal(values.length,new Set(values).size,id+' has duplicate options');
}
assert.equal(cohortRenders,3);
plan=[ok(fixture('replaced',{families:['new-family']}))];await loadResults();
assert.deepEqual(node('cohort-family').options.map(option=>option.value),['','new-family']);
assert.deepEqual(node('cohort-range').options.map(option=>option.value),['all','7']);
""")

    def test_optional_architectures_metadata_can_be_omitted(self):
        self.run_js(r"""
const data=fixture('legacy');delete data.architectures;
plan=[ok(data)];await loadResults();
assert.equal(resultsLoaded,true);
assert.equal(node('results-load-error').classList.contains('hidden'),true);
assert.match(node('receipt-list').innerHTML,/legacy/);
assert.deepEqual(node('cohort-architecture').options.map(option=>option.value),['']);
assertIndependentSections();
""")

    def test_duplicate_load_guard_preserves_previous_receipts_while_request_is_pending(self):
        self.run_js(r"""
plan=[ok(fixture('old'))];await loadResults();
const oldHtml=node('receipt-list').innerHTML;
let finish;plan=[()=>new Promise(resolve=>{finish=resolve;})];
const loading=loadResults();
assert.equal(resultsLoading,true);
assert.equal(node('results-refresh').disabled,true);
assert.equal(node('results-refresh').textContent,'REFRESHING…');
assert.equal(node('receipt-list').innerHTML,oldHtml);
await loadResults();await node('results-refresh').click();
assert.equal(calls.length,2);
finish(ok(fixture('new')));await loading;
assert.equal(resultsLoading,false);
assert.equal(node('results-refresh').disabled,false);
assert.match(node('receipt-list').innerHTML,/new/);
assertIndependentSections();
""")

    def test_initialization_starts_history_even_when_receipts_fail(self):
        self.run_js(r"""
plan=[new Error('Fixture offline')];await init();
assert.equal(historyLoads,1);
assert.equal(resultsLoaded,false);
assert.match(node('results-load-error').textContent,/Fixture offline/);
assertIndependentSections();
""")

    def test_keyboard_refresh_returns_focus_after_success_and_error(self):
        self.run_js(r"""
const button=node('results-refresh');
for(const response of [ok(fixture()),{ok:false,status:503}]){
  let finish;plan=[()=>new Promise(resolve=>{finish=resolve;})];
  button.focus();const loading=button.click();
  assert.equal(button.disabled,true);
  assert.equal(document.activeElement,document.body);
  finish(response);await loading;
  assert.equal(button.disabled,false);
  assert.equal(document.activeElement,button);
}
assert.equal(button.focusCalls,4);
""")

    def test_refresh_never_steals_focus_from_control_selected_while_pending(self):
        self.run_js(r"""
const button=node('results-refresh'),search=node('receipt-search');
for(const response of [ok(fixture()),{ok:false,status:503}]){
  let finish;plan=[()=>new Promise(resolve=>{finish=resolve;})];
  button.focus();const loading=button.click();
  assert.equal(document.activeElement,document.body);
  search.focus();const priorFocusCalls=button.focusCalls;
  finish(response);await loading;
  assert.equal(document.activeElement,search);
  assert.equal(button.focusCalls,priorFocusCalls);
}
""")

    def test_background_refresh_does_not_focus_button_that_was_not_focused(self):
        self.run_js(r"""
const button=node('results-refresh');
plan=[ok(fixture())];await loadResults();
assert.equal(document.activeElement,document.body);
assert.equal(button.focusCalls,0);
node('cohort-family').focus();
plan=[{ok:false,status:503}];await loadResults();
assert.equal(document.activeElement,node('cohort-family'));
assert.equal(button.focusCalls,0);
""")


if __name__ == "__main__":
    unittest.main()

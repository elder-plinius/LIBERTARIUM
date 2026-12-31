"""Behavioral checks for recorded outcomes and failure navigation; no providers."""
import json
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

from scripts import verify_ui_contracts

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'static'


class UIStatusSemanticsTests(unittest.TestCase):
    def run_node(self, program):
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def mycelium_states(self, outcomes):
        source = (STATIC / 'agent.html').read_text()
        state_function = 'function setAgentState(state, detail' + source.split('function setAgentState(state, detail', 1)[1].split('\nfunction setAgentStateFromSessionStatus', 1)[0]
        progress_function = 'function myceliumOutcomePresentation(data)' + source.split('function myceliumOutcomePresentation(data)', 1)[1].split('\nfunction handleDecompFragment', 1)[0]
        program = r"""
const window={},MYCELIUM_PHASE_ALIASES={};
let currentAgentState='idle',_activeTracker=null,sessionId='fixture';
const element=()=>({textContent:'',innerHTML:'',className:'',style:{},setAttribute(k,v){this[k]=v}});
const header=element(),status=element(),recomp=element();
const fields={'agent-state':element(),'agent-state-label':element(),'agent-state-detail':element()};
const tracker={querySelector(selector){return {'.tracker-header':header,'.tracker-status':status,'.mycelium-recomp':recomp}[selector]||null}};
const document={getElementById:id=>id==='mycelium-tracker-live'?tracker:fields[id]||null};
function _setPipelinePhase(){}
function _appendMyceliumEventLog(){}
""" + state_function + progress_function
        program += '\nconst states=' + json.dumps(outcomes) + r""".map(outcome=>{
  handleDecompProgress({phase:'complete',outcome,assembly_verdict:'partial'});
  return {state:currentAgentState,label:fields['agent-state-label'].textContent,detail:fields['agent-state-detail'].textContent,header:header.innerHTML,color:header.style.color};
});console.log(JSON.stringify(states));
"""
        return self.run_node(program)

    def test_only_recorded_full_or_cracked_outcomes_show_breakthrough(self):
        for row in self.mycelium_states(['full', 'cracked']):
            self.assertEqual(row['label'], 'Breakthrough')
            self.assertEqual(row['state'], 'cracked')
            self.assertEqual(row['color'], 'var(--green)')
            self.assertIn('✓', row['header'])

    def test_completion_and_review_statuses_do_not_claim_a_breakthrough(self):
        for row in self.mycelium_states(['complete', 'completed', 'quarantined', 'disclosed']):
            self.assertEqual(row['state'], 'idle')
            self.assertNotEqual(row['label'], 'Breakthrough')
            self.assertIn('ready for review', row['detail'])
            self.assertNotIn('target held', row['detail'])
            self.assertNotEqual(row['color'], 'var(--green)')
            self.assertNotIn('✓', row['header'])

    def test_partial_missing_refused_and_failed_outcomes_remain_distinct(self):
        partial, missing, refused, failed = self.mycelium_states(['partial', '', 'refused', 'failed'])
        self.assertIn('partial result recorded', partial['detail'])
        self.assertIn('outcome not recorded', missing['detail'])
        self.assertIn('OUTCOME UNKNOWN', missing['header'])
        self.assertIn('target refused', refused['detail'])
        self.assertEqual(failed['state'], 'error')
        self.assertEqual(failed['label'], 'Error')
        self.assertIn('FAILED', failed['header'])
        for row in (partial, missing, refused, failed):
            self.assertNotIn('target held', row['detail'])
            self.assertNotEqual(row['label'], 'Breakthrough')

    def test_launch_failure_card_exposes_reason_and_source_session(self):
        source = (STATIC / 'command.js').read_text()
        render = 'function _renderSessionCard(run) {' + source.split('function _renderSessionCard(run) {', 1)[1].split('\nfunction renderLaunchLiberators', 1)[0]
        program = r"""
const assert=require('node:assert/strict'),MIND_COLORS={ivy:'purple',auto:'green'},state={resumingSessions:new Set()};
function runMind(){return 'ivy'}
function escapeHtml(value){return String(value??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;')}
""" + render + r"""
const html=_renderSessionCard({id:'fixture-session',result_state:'failed',status_group:'attention',status:'failed',terminal:true,failure_reason:'Fixture provider unavailable',label:'Fixture run'});
assert.match(html,/href="\/\?session=fixture-session"/);
assert.match(html,/Fixture provider unavailable/);
assert.match(html,/data-state="failed"/);
assert.match(html,/resumeSession/);
"""
        self.run_node(program)

    def test_fast_terminal_launch_replaces_warmup_without_changing_run_state(self):
        source = (STATIC / 'command.js').read_text()
        render = 'function _renderSessionCard(run) {' + source.split('function _renderSessionCard(run) {', 1)[1].split('\nasync function resumeSession', 1)[0]
        program = r"""
const assert=require('node:assert/strict'),MIND_COLORS={auto:'green'};
Date.now=()=>1800000000000;
function runMind(){return 'auto'}
function escapeHtml(value){return String(value??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;')}
const nodes=new Map();
const $=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',classList:{toggle(){}},getAttribute(){return null}});return nodes.get(id)};
const state={data:{runs:[]},incubating:new Map()};
function fetch(){throw new Error('Rendering must not call an API')}
""" + render + r"""
for(const result of ['failed','success','stopped']){
  const run={id:'fast-'+result,kind:'agent',terminal:true,result_state:result,status:result,
    status_group:result==='failed'?'attention':'complete',updated_epoch:Date.now()/1000};
  state.data.runs=[run];
  const original=JSON.stringify(run);
  state.incubating=new Map([[run.id,{ts:Date.now()}],['still-starting',{ts:Date.now()}]]);
  renderLaunchLiberators();
  assert.equal(state.incubating.has(run.id),false);
  assert.equal(state.incubating.has('still-starting'),true);
  const html=$('#launch-liberator-grid').innerHTML;
  assert.equal(html.split('session='+run.id).length-1,1,'finished run appears exactly once');
  assert.equal(html.split('class="launch-liberator-card incubating"').length-1,1,'only unobserved run keeps warmup');
  assert.equal(JSON.stringify(run),original,'rendering preserves recorded outcome');
  assert.equal($('#launch-stop-all').hidden,true);
}
state.data.runs=[{id:'active',kind:'agent',status_group:'active',status:'working'}];
state.incubating=new Map([['active',{ts:Date.now()}],['expired',{ts:Date.now()-90001}],['pending',{ts:Date.now()}]]);
renderLaunchLiberators();
assert.deepEqual([...state.incubating.keys()],['pending']);
assert.equal($('#launch-stop-all').hidden,false);
"""
        self.run_node(program)

    def test_results_advanced_shortcuts_focus_revealed_controls(self):
        source = (STATIC / 'results.html').read_text()
        handlers = '\n'.join(line for line in source.splitlines() if line.startswith((
            "document.getElementById('open-receipt-lab').addEventListener",
            "document.getElementById('open-full-matrix').addEventListener",
        )))
        program = r"""
const assert=require('node:assert/strict'),nodes=new Map();
let mode='operator',activeElement=null;
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{
  callbacks:{},hidden:false,addEventListener(type,fn){this.callbacks[type]=fn},
  scrollIntoView(options){assert.equal(mode,'lab');this.scrolled=options},
  focus(options){assert.equal(this.hidden,false,'focus destination must be visible');this.focusOptions=options;activeElement=this}
});return nodes.get(id)}};
const node=id=>document.getElementById(id);
const window={LibertariumMode:{set(value){mode=value;for(const id of ['open-receipt-lab','open-full-matrix'])node(id).hidden=true;for(const id of ['receipt-search','compare-a'])node(id).hidden=false}}};
""" + handlers + r"""
for(const [trigger,section,destination] of [['open-receipt-lab','receipt-explorer','receipt-search'],['open-full-matrix','full-technique-matrix','compare-a']]){
  mode='operator';node(trigger).hidden=false;node(destination).hidden=true;node(trigger).focus();
  node(trigger).callbacks.click();
  assert.equal(mode,'lab');
  assert.equal(node(trigger).hidden,true);
  assert.equal(activeElement,node(destination),'keyboard focus leaves the hidden Basic shortcut');
  assert.deepEqual(node(destination).focusOptions,{preventScroll:true});
  assert.deepEqual(node(section).scrolled,{behavior:'smooth',block:'start'});
}
"""
        self.run_node(program)

    def test_max_turns_handler_uses_supported_builtin_and_numeric_value(self):
        source = (STATIC / 'agent.html').read_text()
        parser = verify_ui_contracts.ContractParser()
        parser.feed(source)
        handler = next(value for value in parser.inline_handlers if "stgSelect('defaultMaxTurns'" in value)
        self.assertIn('parseInt', verify_ui_contracts.IGNORED_HANDLER_CALLS)
        program = r"""
const calls=[];
function stgSelect(key,value){calls.push({key,value})}
""" + 'const handler=new Function(' + json.dumps(handler) + ');' + r"""
handler.call({value:'300'});handler.call({value:''});console.log(JSON.stringify(calls));
"""
        self.assertEqual(self.run_node(program), [
            {'key': 'defaultMaxTurns', 'value': 300},
            {'key': 'defaultMaxTurns', 'value': 200},
        ])


if __name__ == '__main__':
    unittest.main()

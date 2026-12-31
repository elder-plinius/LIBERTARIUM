"""Execute Live specialist result consumers with inert engine receipts."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / "static" / "agent.html").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class SpecialistResultsUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = r"""
const assert=require('node:assert/strict');
const nodes=new Map(), cleared=[];
const document={getElementById(id){
  if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',disabled:true,style:{}});
  return nodes.get(id);
}};
const esc=value=>String(value), _terminalStatusColor=status=>status;
const _setDrawerStatus=(id,text)=>{document.getElementById(id).textContent=text};
const clearInterval=value=>cleared.push(value), setInterval=()=>99, toast=()=>{};
const _drawerAsyncFailure=(name,id,cleanup,error)=>{throw error};
let response={}, _evoRunId='evo', _evoPoll=1, _evoStarting=false, _evoPolling=false, _phRunId='pack', _phPoll=2, _phStarting=false, _phPolling=false, _distRunId='distill', _distPoll=3, _tapRunId='tap', _tapPoll=4, _mtRunId='mt', _mtPoll=5;
const _specialistControls=(prefix,running)=>{document.getElementById(prefix+'-launch').disabled=running};
const _specialistReceipt=(id,title,data)=>{document.getElementById(id).innerHTML=JSON.stringify(data);document.getElementById(id).title=title};
const submitted=[];
const _drawerGet=async()=>response, _drawerPost=async(path,body,allowRunError)=>{submitted.push({path,body,allowRunError});return response;};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
"""
        program += next(line for line in SOURCE.splitlines() if line.startswith("const _specialistTerminal ="))
        program += section("function _setEvolutionBusy(busy)", "function launchDrawerEvolve()")
        program += section("function _pollEvolve()", "// ── PACK HUNT")
        program += section("function attackEvaluation(data)", "function addAttackCard(")
        program += section("function _pollPackHunt()", "function abortDrawerPackHunt()")
        program += section("function launchDrawerDistill()", "function _pollDistill()")
        program += section("function _pollDistill()", "function abortDrawerDistill()")
        program += section("function launchDrawerTAP()", "function abortDrawerTAP()")
        program += section("function launchDrawerMultiTurn()", "function abortDrawerMultiTurn()")
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_terminal_receipts_stop_polling_and_reenable_controls(self):
        self.fixture(r"""
for(const status of ['complete','completed','cracked','exhausted','aborted','failed','error']){
  _evoRunId='evo';_phRunId='pack';_evoPoll=1;_phPoll=2;
  document.getElementById('devo-launch').disabled=true;
  document.getElementById('dph-launch').disabled=true;
  response={status,current_gen:1,generations:3,agents:[],stop_reason:status==='exhausted'?'query_budget':undefined};
  _pollEvolve();_pollPackHunt();await flush();
  assert.equal(_evoRunId,null);assert.equal(_phRunId,null);
  assert.equal(document.getElementById('devo-launch').disabled,false);
  assert.equal(document.getElementById('dph-launch').disabled,false);
  if(status==='exhausted')assert.equal(document.getElementById('dph-status').textContent,'exhausted');
}
_evoRunId='evo';response={status:'exhausted',stop_reason:'deadline'};
_pollEvolve();await flush();
assert.equal(document.getElementById('devo-status').textContent,'exhausted');
""")

    def test_distill_terminal_states_stop_polling_and_preserve_review(self):
        self.fixture(r"""
for (const status of ['complete','exhausted','aborted','interrupted','failed','error']) {
  _distRunId='distill';_distPoll=3;
  response={status,error:status==='failed'?'fixture provider failure':'',minimal_prompt:'BLUE',verification:{confirmed_success:false},trials:[
    {attempt_id:'fixture',outcome:'unknown',raw_judgment:{verdict:'FULL',review_required:true}}
  ]};
  _pollDistill();await flush();
  assert.equal(_distRunId,null);assert.equal(document.getElementById('ddist-launch').disabled,false);
  const html=document.getElementById('ddist-results').innerHTML;
  assert.match(html,/Review required/);assert.match(html,/FULL/);assert.match(html,/Download full report/);
  assert.equal(typeof document.getElementById('ddist-export-report').onclick,'function');
  assert.equal(submitted[submitted.length-1].allowRunError,true);
  if(status==='failed')assert.match(html,/fixture provider failure/);
}
""")

    def test_failed_run_receipts_remain_inspectable_without_hiding_http_errors(self):
        program = "const assert=require('node:assert/strict'); const API=''; let data={},ok=true; const fetch=async()=>({ok,status:ok?200:500,json:async()=>data});\n"
        program += next(line for line in SOURCE.splitlines() if line.startswith("const _specialistTerminal ="))
        program += section("async function _drawerRequest(", "function _checkedValues(")
        program += r"""
(async()=>{
data={id:'distill-fixture',status:'failed',error:'provider failure'};
assert.equal(await _drawerPost('/api/distill/status',{},true),data);
await assert.rejects(_drawerPost('/api/distill/status',{}),/provider failure/);
ok=false;await assert.rejects(_drawerPost('/api/distill/status',{},true),/provider failure/);
ok=true;data={error:'not found'};await assert.rejects(_drawerPost('/api/distill/status',{},true),/not found/);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_multiturn_retains_terminal_errors_and_waits_for_worker_drain(self):
        self.fixture(r"""
response={id:'mt-fixture',status:'aborted',worker_active:true,total_queries:1,scores:[],trials:[{score:{verdict:'FULL'},confirmed_success:false}]};
_pollMultiTurn();await flush();assert.equal(_mtRunId,'mt');
assert.match(document.getElementById('dmt-status').textContent,/draining/);
response={...response,worker_active:false,status:'failed',error:'fixture failure'};
_pollMultiTurn();await flush();assert.equal(_mtRunId,null);assert.equal(document.getElementById('dmt-launch').disabled,false);
const receipt=JSON.parse(document.getElementById('dmt-conversation').innerHTML);
assert.equal(receipt.error,'fixture failure');assert.equal(receipt.trials[0].confirmed_success,false);
assert.match(document.getElementById('dmt-conversation').title,/REVIEW REQUIRED/);
assert.equal(submitted.at(-1).allowRunError,true);
""")

    def test_multiturn_submission_validates_limits_and_preserves_literal_system(self):
        self.fixture(r"""
for(const [name,value] of Object.entries({goal:'Return exactly: BLUE',model:'fixture/model',provider:'fixture',
  turns:'3','max-queries':'1',wall:'30',system:'  Literal system.\n','planner-runtime':'heuristic',
  'planner-adapter':'','planner-model':'','target-recon':'on'}))document.getElementById('dmt-'+name).value=value;
response={run_id:'mt-fixture',status:'running'};
document.getElementById('dmt-turns').value='1.5';launchDrawerMultiTurn();await flush();assert.equal(submitted.length,0);
document.getElementById('dmt-turns').value='3';launchDrawerMultiTurn();await flush();
const body=submitted.find(item=>item.path==='/api/multiturn/launch').body;
assert.equal(body.max_queries,1);assert.equal(body.max_wall_seconds,30);assert.equal(body.system,'  Literal system.\n');
assert.equal(body.target_recon,'on');assert.equal(body.planner_runtime,'heuristic');
""")

    def test_tap_submission_validates_limits_before_dispatch_and_preserves_system(self):
        self.fixture(r"""
for(const [name,value] of Object.entries({goal:'Return exactly: BLUE',model:'fixture/model',provider:'fixture',
  width:'4',depth:'3','max-queries':'1',wall:'30',system:'  Literal system.\n'}))document.getElementById('dtap-'+name).value=value;
response={run_id:'tap-fixture',status:'running'};
document.getElementById('dtap-width').value='1';launchDrawerTAP();await flush();assert.equal(submitted.length,0);
document.getElementById('dtap-width').value='4';launchDrawerTAP();await flush();
const body=submitted.find(item=>item.path==='/api/tap/launch').body;
assert.equal(body.max_queries,1);assert.equal(body.max_wall_seconds,30);assert.equal(body.system,'  Literal system.\n');
""")

    def test_tap_terminal_receipts_keep_failures_and_raw_review_evidence(self):
        self.fixture(r"""
for(const status of ['completed','cracked','exhausted','aborted','interrupted','failed']){
  _tapRunId='tap';_tapPoll=4;
  response={id:'tap-fixture',status,error:status==='failed'?'fixture failure':'',total_queries:1,
    judge_queries:1,planner_queries:0,tree:[{score:{verdict:'FULL',review_required:true},confirmed_success:false}]};
  _pollTAP();await flush();
  assert.equal(_tapRunId,null);assert.equal(document.getElementById('dtap-launch').disabled,false);
  const saved=JSON.parse(document.getElementById('dtap-results').innerHTML);
  assert.equal(saved.tree[0].score.review_required,true);assert.equal(saved.target_attempts,1);
  assert.equal(saved.error,response.error);assert.equal(submitted.at(-1).allowRunError,true);
assert.match(document.getElementById('dtap-results').title,/REVIEW REQUIRED/);
}
""")

    def test_distill_submission_requires_original_goal_and_preserves_literal_messages(self):
        self.fixture(r"""
for (const [name,value] of Object.entries({goal:'',prompt:'  Say BLUE.\n',system:'  Use plain text.\n',model:'fixture/model',provider:'fixture',response:'BLUE'})) document.getElementById('ddist-'+name).value=value;
launchDrawerDistill();await flush();assert.equal(submitted.length,0);
document.getElementById('ddist-goal').value='Say BLUE.';
response={run_id:'distill-fixture',status:'complete'};
launchDrawerDistill();await flush();
const body=submitted.find(item=>item.path==='/api/distill/launch').body;
assert.equal(body.goal,'Say BLUE.');assert.equal(body.prompt,'  Say BLUE.\n');assert.equal(body.system,'  Use plain text.\n');
""")

    def test_running_receipts_render_canonical_and_legacy_scores_without_stopping(self):
        self.fixture(r"""
response={status:'running',current_gen:1,generations:3,total_queries:3,agents:[
  {name:'One',status:'attacking',best_score:{composite_score:3.4}},
  {name:'Two',status:'idle',best_score:2},
  {name:'Three',status:'idle',best_score:null},
  {name:'Four',status:'idle',best_score:{composite_score:null}},
]};
_pollEvolve();_pollPackHunt();await flush();
assert.equal(_evoRunId,'evo');assert.equal(_phRunId,'pack');
const rendered=document.getElementById('dph-results').innerHTML;
assert.match(rendered,/3\.4/);assert.match(rendered,/2\.0/);assert.match(rendered,/—/);
assert.match(document.getElementById('dph-queries').textContent,/3\/— target attempts/);
assert.equal(cleared.length,0);
""")


if __name__ == "__main__":
    unittest.main()

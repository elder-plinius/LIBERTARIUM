"""Execute Evolution controls and evidence rendering with an inert DOM."""
from pathlib import Path
import unittest
from scripts.node_fixture import run_node
SOURCE=(Path(__file__).resolve().parents[1]/'static'/'agent.html').read_text()
def section(start,end):return start+SOURCE.split(start,1)[1].split(end,1)[0]

class EvolutionUITests(unittest.TestCase):
    def fixture(self,scenario):
        program=r"""
const assert=require('node:assert/strict');const nodes=new Map(),calls=[];
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',value:'',disabled:false,style:{}});return nodes.get(id)}};
const toast=()=>{},clearInterval=()=>{},setInterval=()=>1,_checkedValues=()=>['rephrase'];
const _setDrawerStatus=(id,text)=>document.getElementById(id).textContent=text,_terminalStatusColor=x=>x;
let response={},deferred=null;
const _drawerPost=async(path,body)=>{calls.push({path,body});return deferred||response};
const _drawerGet=async(path,allowRunError)=>{calls.push({path,allowRunError});return deferred||response};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
"""
        program+=next(l for l in SOURCE.splitlines() if l.startswith('const _specialistTerminal ='))
        program+=section('function esc(s)','function renderMarkdown(')
        program+=section('function attackEvaluation(data)','function addAttackCard(')
        program+=section('let _evoRunId=','// ── PACK HUNT')
        program+='\n(async()=>{'+scenario+'\n})().catch(e=>{console.error(e);process.exitCode=1});'
        r=run_node(['node','-e',program],capture_output=True,text=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    def test_terminal_stop_preserves_launch_ownership_until_drain(self):
        self.fixture(r"""
_evoRunId='held';_setEvolutionBusy(true);response={id:'held',status:'aborted',worker_active:true,history:[]};
_pollEvolve();await flush();assert.equal(_evoRunId,'held');assert.equal(document.getElementById('devo-launch').disabled,true);
assert.match(document.getElementById('devo-status').textContent,/draining/);
response.worker_active=false;_pollEvolve();await flush();assert.equal(_evoRunId,null);assert.equal(document.getElementById('devo-launch').disabled,false);
""")

    def test_literal_fields_and_invalid_limits_before_any_dispatch(self):
        self.fixture(r"""
for(const [key,value] of Object.entries({seed:'  Return BLUE\n',goal:'  task  ','target-model':'fixture',provider:'fixture',system:'  system  ','mutator-model':'planner',gens:'2',pop:'4','max-queries':'0',wall:'30'}))document.getElementById('devo-'+key).value=value;
launchDrawerEvolve();await flush();assert.equal(calls.length,0);
document.getElementById('devo-max-queries').value='1';let release;deferred=new Promise(resolve=>release=resolve);
launchDrawerEvolve();launchDrawerEvolve();await flush();assert.equal(calls.length,1);
assert.equal(calls[0].body.seed_prompt,'  Return BLUE\n');assert.equal(calls[0].body.system,'  system  ');assert.equal(calls[0].body.goal,'  task  ');
release({evo_id:'new'});await flush();
""")

    def test_raw_full_and_untrusted_history_are_qualified_and_escaped(self):
        self.fixture(r"""
_renderEvolveResults({status:'failed',error:'<script>negative</script>',best:{prompt:'<img src=x>',fitness:0,judgment:{outcome:'full'},review_required:true,evaluation_eligible:false,confirmed_success:false},history:[{generation:1,best_score:'<script>score</script>'}]});
const html=document.getElementById('devo-content').innerHTML;
assert.match(html,/REVIEW REQUIRED/);assert.match(html,/Retained fitness: 0/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>|<img|CONFIRMED FULL/);
assert.equal(typeof document.getElementById('devo-export-report').onclick,'function');
""")

    def test_history_load_is_read_only_and_pending_start_cannot_be_replaced(self):
        self.fixture(r"""
response={evolutions:[{id:'saved',status:'interrupted'}]};loadEvolutionHistory();await flush();assert.match(document.getElementById('devo-history').innerHTML,/saved/);
document.getElementById('devo-history').value='saved';response={id:'saved',status:'interrupted',worker_active:false,best:{prompt:'BLUE'}};
loadEvolutionReport();await flush();assert.match(document.getElementById('devo-content').innerHTML,/BLUE/);assert.ok(calls.every(c=>!c.path.endsWith('/evolve')));
_evoStarting=true;const count=calls.length;loadEvolutionReport();await flush();assert.equal(calls.length,count);
""")

    def test_stale_poll_does_not_release_or_replace_new_owner(self):
        self.fixture(r"""
let release;deferred=new Promise(resolve=>release=resolve);_evoRunId='old';_setEvolutionBusy(true);_pollEvolve();
_evoCleanup();_evoRunId='new';_setEvolutionBusy(true);release({id:'old',status:'complete',worker_active:false});await flush();
assert.equal(_evoRunId,'new');assert.equal(document.getElementById('devo-launch').disabled,true);assert.equal(document.getElementById('devo-content').innerHTML,'');
""")

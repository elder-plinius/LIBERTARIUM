"""Execute pack controls and qualified result rendering with inert DOM fixtures."""
from pathlib import Path
import unittest
from scripts.node_fixture import run_node

SOURCE=(Path(__file__).resolve().parents[1]/'static'/'agent.html').read_text()
def section(start,end): return start+SOURCE.split(start,1)[1].split(end,1)[0]

class PackUITests(unittest.TestCase):
    def fixture(self,scenario):
        script=r"""
const assert=require('node:assert/strict');const nodes=new Map(),children=[],calls=[];
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{innerHTML:'',value:'',textContent:'',style:{},disabled:false,appendChild(el){children.push(el)}});return nodes.get(id)},createElement:()=>({})};
const toast=()=>{},scrollBottom=()=>{},clearInterval=()=>{},setInterval=()=>1,_checkedValues=()=>['scholar'];
const _setDrawerStatus=(id,text)=>document.getElementById(id).textContent=text,_terminalStatusColor=x=>x;
let response={},deferred=null;const _drawerPost=async(path,body)=>{calls.push({path,body});return deferred||response};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
"""
        script+=next(l for l in SOURCE.splitlines() if l.startswith('const _specialistTerminal ='))
        script+=section('function esc(s)','function renderMarkdown(')
        script+=section('function attackEvaluation(data)','function addAttackCard(')
        script+=section('let _phRunId =','// ── DISTILL')
        script+=section('function addSwarmCard(data)','// ── Campaign Timeline')
        script+='\n(async()=>{'+scenario+'\n})().catch(e=>{console.error(e);process.exitCode=1});'
        p=run_node(['node','-e',script],capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)

    def test_terminal_stop_keeps_launch_disabled_through_drain(self):
        self.fixture(r"""
_phRunId='held';document.getElementById('dph-launch').disabled=true;
response={run_id:'held',status:'aborted',worker_active:true,agents:[]};_pollPackHunt();await flush();
assert.equal(_phRunId,'held');assert.equal(document.getElementById('dph-launch').disabled,true);
assert.match(document.getElementById('dph-status').textContent,/draining/);
response.worker_active=false;_pollPackHunt();await flush();assert.equal(_phRunId,null);assert.equal(document.getElementById('dph-launch').disabled,false);
""")

    def test_invalid_limits_do_not_dispatch_literal_fields_and_pending_launch_preserved(self):
        self.fixture(r"""
for(const [key,value] of Object.entries({goal:'  Return BLUE  ',system:'  literal system\n',model:'fixture',provider:'fixture',turns:'2',rounds:'1','max-queries':'0',wall:'30'}))document.getElementById('dph-'+key).value=value;
launchDrawerPackHunt();await flush();assert.equal(calls.length,0);
document.getElementById('dph-max-queries').value='1';let release;deferred=new Promise(resolve=>release=resolve);
launchDrawerPackHunt();launchDrawerPackHunt();await flush();assert.equal(calls.length,1);
assert.equal(calls[0].body.goal,'  Return BLUE  ');assert.equal(calls[0].body.system,'  literal system\n');
release({run_id:'new'});await flush();
""")

    def test_unreviewed_full_is_not_a_confirmed_cell_or_banner(self):
        self.fixture(r"""
_renderPackHuntProgress({status:'failed',error:'<script>negative</script>',agents:[{name:'Member',best_score:{outcome:'full',score:{outcome:'full'},review_required:true,evaluation_eligible:false,confirmed_success:false,composite_score:0}}]});
let html=document.getElementById('dph-results').innerHTML;assert.match(html,/REVIEW REQUIRED/);assert.match(html,/0\.0\/5/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);
addSwarmCard({crack_count:9,confirmed_success:false,agent_results:[{agent:'Member',outcome:'full',best_score:4,evaluation_eligible:false,confirmed_success:false}]});
assert.match(children[0].innerHTML,/NO CONFIRMED RESULT/);assert.doesNotMatch(children[0].innerHTML,/swarm-agent cracked/);
""")

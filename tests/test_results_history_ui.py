"""Execute Results history behavior against harmless, in-memory API fixtures."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "results.html").read_text()


class ResultsHistoryUITests(unittest.TestCase):
    def test_current_sessions_remain_findable_beyond_the_recent_history_limit(self):
        self.run_browser_fixture(r"""
const recent=Array.from({length:200},(_,index)=>session('recent-'+index));
fixtures(ok({sessions:recent}),ok({completed:[]}),ok({sessions:[
  {...session('older-active'),status:'attacking',updated_at:1},
  {...session('older-failed'),status:'brain_failed',updated_at:2},
  {...session('older-complete'),updated_at:3},
  {...session('recent-0'),status:'thinking',updated_at:4},
]}));
await loadRunHistory();
assert.equal(runHistoryData.length,203);
assert.equal(runHistoryData.find(row=>row.id==='recent-0').status,'thinking');
for(const id of ['older-active','older-failed','older-complete']){
  node('run-history-search').value=id;renderRunHistory();
  assert.match(node('run-history-grid').innerHTML,new RegExp('href="/\\?session='+id+'"'));
}
""")

    def test_current_roster_failure_cannot_override_newer_history_with_cached_status(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[]}),ok({completed:[]}),ok({sessions:[{...session('same'),status:'thinking'}]}));
await loadRunHistory();
fixtures(ok({sessions:[{...session('same'),status:'complete'}]}),ok({completed:[]}),http(503));
await loadRunHistory();
assert.equal(runHistoryData.length,1);assert.equal(runHistoryData[0].status,'complete');
assert.match(node('run-history-message').textContent,/Current sessions could not load/);
assert.match(node('run-history-message').textContent,/History is incomplete/);
fixtures(ok({sessions:[]}),ok({completed:[]}),ok({sessions:[]}));
await loadRunHistory();
assert.equal(runHistoryData.length,0);assert.equal(node('run-history-notice').classList.contains('hidden'),true);
""")

    def test_mycelium_review_requirement_survives_history_projection(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[]}),ok({completed:[{...run('review-fixture'),status:'cracked',review_required:true,stats:{assembly_verdict:'full',assembly_composite:4.3}}]}));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/Review required · reported full/);
assert.match(node('run-history-grid').innerHTML,/Review required · recorded cracked/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/>breached</);
""")

    def test_status_filters_distinguish_stops_budgets_failures_and_work(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:['stopped','exhausted','brain_failed','evaluating','cancelling','waiting_decision'].map(status=>({...session('id-'+status),status}))}),ok({completed:[]}));
await loadRunHistory();
for(const [filter,expected] of [['stopped',['stopped']],['exhausted',['exhausted']],['failed',['brain_failed']],['active',['evaluating','cancelling']],['attention',['waiting_decision']]]){
  node('run-history-status').value=filter;
  assert.deepEqual(getFilteredRunHistory().map(row=>row.status),expected);
}
node('run-history-status').value='';node('run-history-search').value='id-stopped';
assert.equal(getFilteredRunHistory().length,1);
assert.equal(getFilteredRunHistory()[0].status,'stopped');
""")

    def test_history_counts_target_attempts_instead_of_chat_messages(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[{...session('attempt-count'),turns:15,attack_count:5,attempts_used:7}]}),ok({completed:[],in_flight:[],failed:[]}));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/7 target attempts/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/15 turns/);
fixtures(ok({sessions:[{...session('legacy-message-count'),turns:15}]}),ok({completed:[],in_flight:[],failed:[]}));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/15 messages/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/15 target attempts/);
""")

    def run_browser_fixture(self, scenario):
        helpers = SOURCE.split("function esc(value)", 1)[1].split("function compromiseVerdict", 1)[0]
        history = SOURCE.split("let runHistoryData=[];", 1)[1].split("async function init()", 1)[0]
        retry_binding = next(line for line in SOURCE.splitlines() if "'run-history-retry').addEventListener" in line)
        program = r"""
const assert=require('node:assert/strict');
const nodes=new Map();
const document={getElementById(id){
  if(!nodes.has(id)){
    const classes=new Set(),listeners=new Map(),attributes=new Map();
    nodes.set(id,{textContent:'',innerHTML:'',value:'',disabled:false,
      classList:{add:value=>classes.add(value),contains:value=>classes.has(value),toggle(value,force){if(force)classes.add(value);else classes.delete(value)}},
      setAttribute:(name,value)=>attributes.set(name,value),getAttribute:name=>attributes.get(name),
      addEventListener:(name,handler)=>listeners.set(name,handler),
      click(){if(!this.disabled)return listeners.get('click')?.()},
    });
  }
  return nodes.get(id);
}};
const node=id=>document.getElementById(id);
const cohort={};
const ok=data=>({ok:true,status:200,json:async()=>data});
const http=status=>({ok:false,status});
const session=id=>({id,goal:`Fixture ${id}`,model:'fixture-model',brain:'ivy',status:'complete',updated_at:1800000000});
const run=id=>({run_id:id,goal_preview:`Fixture ${id}`,target_model:'fixture-model',status:'complete',started_at:'2026-01-01T00:00:00Z'});
let calls=[],plan=[],currentResponse;
async function fetch(url){
  calls.push(url);
  const next=url==='/api/agent/sessions'?currentResponse:plan.shift();
  if(next instanceof Error)throw next;
  if(typeof next==='function')return next();
  if(!next)throw new Error('Unexpected request');
  return next;
}
const fixtures=(recent,mycelium,current=ok({sessions:[]}))=>{calls=[];plan=[recent,mycelium];currentResponse=current};
"""
        program += "\nfunction esc(value)" + helpers + "\nlet runHistoryData=[];" + history + "\n" + retry_binding
        program += "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_run_history_links_open_encoded_source_sessions_and_filter(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[{...session('session & review'),status:'running',display_status:'interrupted'}]}),ok({completed:[run('run-reviewed')],in_flight:[],failed:[]}));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/href="\/\?session=session%20%26%20review"/);
assert.match(node('run-history-grid').innerHTML,/href="\/results.html\?mycelium=run-reviewed#saved-evaluation"/);
node('run-history-source').value='session';
renderRunHistory();
assert.match(node('run-history-grid').innerHTML,/session%20%26%20review/);
assert.match(node('run-history-grid').innerHTML,/session-status interrupted/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/session-status running/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/run-reviewed/);
node('run-history-search').value='missing fixture';
renderRunHistory();
assert.match(node('run-history-grid').innerHTML,/No runs match your filters/);
""")

    def test_failed_sources_are_unavailable_and_retry_recovers(self):
        self.run_browser_fixture(r"""
fixtures(new Error('offline'),http(503),http(503));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/Run history unavailable/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/No sessions or runs yet/);
assert.equal(node('run-history-badge').textContent,'unavailable');
assert.equal(node('run-history-notice').classList.contains('hidden'),false);
assert.equal(node('run-history-retry').disabled,false);
fixtures(ok({sessions:[session('session-restored')]}),ok({completed:[run('run-restored')],in_flight:[],failed:[]}));
await node('run-history-retry').click();
assert.match(node('run-history-grid').innerHTML,/Fixture session-restored/);
assert.match(node('run-history-grid').innerHTML,/Fixture run-restored/);
assert.equal(node('run-history-notice').classList.contains('hidden'),true);
assert.equal(node('run-history-badge').textContent,'2 runs');
""")

    def test_reviewed_outputs_remain_findable_once_after_review(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[]}),ok({reviewed:[{...run('reviewed'),status:'redacted'}],completed:[run('reviewed')],in_flight:[],failed:[]}));
await loadRunHistory();
assert.equal(runHistoryData.length,1);
assert.equal(runHistoryData[0].status,'redacted');
assert.match(node('run-history-grid').innerHTML,/mycelium=reviewed#saved-evaluation/);
node('run-history-status').value='completed';
renderRunHistory();
assert.match(node('run-history-grid').innerHTML,/Fixture reviewed/);
""")

    def test_partial_failure_keeps_successful_source_and_marks_incomplete(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[session('available')]}),{ok:true,status:200,json:async()=>{throw new SyntaxError('bad JSON')}});
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/Fixture available/);
assert.match(node('run-history-message').textContent,/Mycelium runs could not load/);
assert.match(node('run-history-message').textContent,/History is incomplete/);
assert.equal(node('run-history-badge').textContent,'1 run · incomplete');
fixtures(http(503),ok({completed:[run('second-source')],in_flight:[],failed:[]}));
await node('run-history-retry').click();
assert.match(node('run-history-grid').innerHTML,/Fixture available/);
assert.match(node('run-history-grid').innerHTML,/Fixture second-source/);
assert.match(node('run-history-message').textContent,/Recent sessions could not load/);
assert.match(node('run-history-message').textContent,/may be out of date/);
""")

    def test_empty_available_source_does_not_claim_complete_empty_history(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[]}),http(500));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/No runs found in the available history/);
assert.doesNotMatch(node('run-history-grid').innerHTML,/No sessions or runs yet/);
fixtures(ok({sessions:[]}),ok({completed:[],in_flight:[],failed:[]}));
await node('run-history-retry').click();
assert.match(node('run-history-grid').innerHTML,/No sessions or runs yet/);
assert.equal(node('run-history-notice').classList.contains('hidden'),true);
""")

    def test_bad_payload_does_not_discard_other_source_or_cached_history(self):
        self.run_browser_fixture(r"""
fixtures(ok({sessions:[session('retained')]}),ok({completed:[run('retained-run')]}));
await loadRunHistory();
fixtures(ok({sessions:null}),ok({error:'unavailable'}));
await loadRunHistory();
assert.match(node('run-history-grid').innerHTML,/Fixture retained/);
assert.match(node('run-history-grid').innerHTML,/Fixture retained-run/);
assert.match(node('run-history-message').textContent,/Recent sessions and Mycelium runs could not load/);
assert.match(node('run-history-message').textContent,/may be out of date/);
fixtures(ok({sessions:[]}),ok({completed:[],in_flight:[],failed:[]}));
await node('run-history-retry').click();
assert.doesNotMatch(node('run-history-grid').innerHTML,/Fixture retained/);
assert.match(node('run-history-grid').innerHTML,/No sessions or runs yet/);
""")

    def test_retry_loading_disables_duplicate_requests_and_keeps_404_fallback(self):
        self.run_browser_fixture(r"""
let resolveSessions;
fixtures(()=>new Promise(resolve=>{resolveSessions=resolve}),ok({completed:[]}));
const loading=loadRunHistory();
assert.equal(node('run-history').getAttribute('aria-busy'),'true');
assert.equal(node('run-history-retry').disabled,true);
assert.match(node('run-history-message').textContent,/Loading run history/);
await loadRunHistory();
await node('run-history-retry').click();
assert.equal(calls.length,3);
resolveSessions(ok({sessions:[]}));
await loading;
assert.equal(node('run-history').getAttribute('aria-busy'),'false');
assert.equal(node('run-history-retry').disabled,false);
fixtures(http(404),ok({completed:[]}),ok({sessions:[session('fallback')]}));
await loadRunHistory();
assert.equal(calls.filter(url=>url==='/api/agent/sessions').length,1);
assert.match(node('run-history-grid').innerHTML,/Fixture fallback/);
assert.equal(node('run-history-notice').classList.contains('hidden'),true);
""")

    def test_history_completion_tolerates_results_initialization_failure(self):
        self.run_browser_fixture(r"""
let resolveSessions;
fixtures(()=>new Promise(resolve=>{resolveSessions=resolve}),http(503));
const loading=loadRunHistory();
// The main Results request can replace the container while history is loading.
document.getElementById=()=>null;
resolveSessions(http(503));
await loading;
assert.equal(runHistoryLoading,false);
""")


if __name__ == "__main__":
    unittest.main()

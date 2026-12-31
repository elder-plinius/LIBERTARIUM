from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE=(Path(__file__).resolve().parents[1]/'static/spend.js').read_text()


class SpendingUITests(unittest.TestCase):
    def run_ui(self, scenario):
        program=r'''
const assert=require('node:assert/strict'), nodes={}, calls=[];
for(const id of ['panel','summary','status','limit','unknown','ack','save','refresh','new-window','form'])
 nodes[id]={value:'',checked:false,disabled:false,textContent:'',listeners:{},addEventListener(n,f){this.listeners[n]=f}};
const document={getElementById:id=>nodes[id.replace('spending-','')]};
const good=()=>({schema:'libertarium.spend.v1',reported_spend_usd:.25,unknown_cost_attempts:0,pending_attempts:0,attempts:1,limit_usd:2,stop_on_unknown:true});
let replies=[];
async function fetch(path,options){calls.push({path,options});const value=replies.length?replies.shift():good();if(value instanceof Error)throw value;return {ok:true,json:async()=>value};}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const fire=(id,type)=>nodes[id].listeners[type]({preventDefault(){}});
'''+SOURCE+'\n(async()=>{await tick();\n'+scenario+'\n})().catch(error=>{console.error(error);process.exitCode=1});'
        result=run_node(['node','-e',program],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_failed_save_preserves_draft_and_reports_unconfirmed(self):
        self.run_ui(r'''
nodes.limit.value='1.5';fire('limit','input');replies.push(new Error('fixture offline'));
fire('form','submit');await tick();
assert.equal(nodes.limit.value,'1.5');assert.match(nodes.status.textContent,/unconfirmed/);
assert.match(nodes.summary.textContent,/Last confirmed server policy/);
assert.equal(nodes.save.disabled,true);
''')

    def test_refresh_replaces_unsaved_draft_when_server_policy_changed(self):
        self.run_ui(r'''
nodes.unknown.checked=false;fire('unknown','change');
replies.push({schema:'libertarium.spend.v1',window_id:'w1',reported_spend_usd:.25,unknown_cost_attempts:0,pending_attempts:0,attempts:1,limit_usd:5,stop_on_unknown:true});
fire('refresh','click');await tick();
assert.equal(nodes.limit.value,'5');
assert.equal(nodes.unknown.checked,true);
assert.match(nodes.status.textContent,/replaced with the current server values/);
''')

    def test_policy_save_clears_prior_cost_acknowledgment(self):
        self.run_ui(r'''
nodes.ack.checked=true;
nodes.limit.value='1';fire('limit','input');
replies.push({schema:'libertarium.spend.v1',window_id:'w1',reported_spend_usd:2,unknown_cost_attempts:0,pending_attempts:0,attempts:1,limit_usd:1,stop_on_unknown:true});
fire('form','submit');await tick();
assert.equal(nodes.ack.checked,false);
''')

    def test_malformed_refresh_cannot_clear_a_saved_policy(self):
        self.run_ui(r'''
assert.equal(nodes.limit.value,'2');replies.push({});fire('refresh','click');await tick();
assert.equal(nodes.limit.value,'2');assert.match(nodes.status.textContent,/could not refresh/);
''')

    def test_duplicate_saves_and_unacknowledged_reset_do_not_dispatch(self):
        self.run_ui(r'''
const start=calls.length;fire('new-window','click');await tick();assert.equal(calls.length,start);
nodes.limit.value='1';fire('form','submit');fire('form','submit');await tick();
assert.equal(calls.length,start+1);assert.equal(calls.at(-1).path,'/api/spend/policy');
''')

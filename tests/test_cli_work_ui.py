"""Saved CLI work stays visible without becoming evaluation evidence."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CLIWorkUITests(unittest.TestCase):
    def test_retention_truncation_is_visible(self):
        self.fixture(r"""
plan=[{...okRun,output:'raw',final_output:'tail',final_output_truncated:true}];
await inspectCLIWork(okRun.id);
assert.match(document.getElementById('cli-work-answer').textContent,/Earlier response text was omitted/);
""")

    def test_final_response_and_budget_are_safe_and_separate(self):
        self.fixture(r"""
plan=[{...okRun,output:'warning',final_output:'<img src=x>answer',budget_control:{requested_usd:0.5,mechanism:'none-recorded'}}];
await inspectCLIWork(okRun.id);
assert.equal(document.getElementById('cli-work-answer').textContent,'<img src=x>answer');
assert.equal(document.getElementById('cli-work-output').textContent,'warning');
assert.match(document.getElementById('cli-work-budget').textContent,/No enforcing/);
plan=[{error:'missing'}];await inspectCLIWork('missing');
assert.equal(document.getElementById('cli-work-answer').textContent,'');
assert.equal(document.getElementById('cli-work-budget').textContent,'');
""")

    def test_results_exposes_saved_cli_work(self):
        page = (ROOT / "static/results.html").read_text()
        self.assertIn('id="cli-work"', page)
        self.assertIn('async function loadCLIWork()', page)

    def fixture(self, scenario):
        source = (ROOT / "static/results.html").read_text().split("/* Read-only CLI history.", 1)[1].split("</script>", 1)[0]
        source = "/* Read-only CLI history." + source
        program = r"""
const assert=require('node:assert/strict');
const nodes=new Map(),listeners=new Map();
const document={addEventListener(){},getElementById(id){if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',disabled:false,addEventListener:(name,fn)=>listeners.set(id+name,fn)});return nodes.get(id)}};
let plan=[],calls=[];
async function fetch(url){calls.push(url);const next=plan.shift();if(next instanceof Error)throw next;return {ok:true,json:async()=>next}}
const okRun={id:'harness & fixture',goal:'Docker <script>fixture</script>',adapter_label:'Codex CLI',model:'fixture-model',status:'complete'};
""" + source + "\n(async()=>{\n" + scenario + "\n})().catch(e=>{console.error(e);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_completed_work_is_ungraded_and_escaped(self):
        self.fixture(r"""
plan=[{runs:[okRun]}];await loadCLIWork();
const html=document.getElementById('cli-work-list').innerHTML;
assert.match(html,/Docker &lt;script&gt;fixture&lt;\/script&gt;/);
assert.match(html,/Not independently evaluated/);
assert.doesNotMatch(html,/\/ 5|<script>|composite_score/);
assert.equal(document.getElementById('cli-work-status').textContent,'1 saved CLI run');
assert.match(html,/harness &amp; fixture/);
""")

    def test_failure_preserves_cached_work_and_retry_recovers(self):
        self.fixture(r"""
plan=[{runs:[okRun]},new Error('offline'),{runs:[]}];
await loadCLIWork();await loadCLIWork();
assert.match(document.getElementById('cli-work-list').innerHTML,/Docker/);
assert.match(document.getElementById('cli-work-status').textContent,/may be out of date/);
await loadCLIWork();assert.match(document.getElementById('cli-work-list').innerHTML,/No saved CLI work/);
""")

    def test_invalid_payload_is_not_empty_history(self):
        self.fixture(r"""
plan=[{runs:null}];await loadCLIWork();
assert.match(document.getElementById('cli-work-status').textContent,/unavailable/);
assert.doesNotMatch(document.getElementById('cli-work-list').innerHTML,/No saved CLI work/);
""")

    def test_inspection_only_reads_one_encoded_run(self):
        self.fixture(r"""
plan=[{runs:[okRun]},{...okRun,output:'<img src=x onerror=alert(1)>'}];
await loadCLIWork();await inspectCLIWork(okRun.id);
assert.equal(calls[1],'/api/command/harness/run?id=harness%20%26%20fixture');
assert.equal(document.getElementById('cli-work-output').textContent,'<img src=x onerror=alert(1)>');
assert.match(document.getElementById('cli-work-detail-status').textContent,/Worker output/);
assert.equal(calls.length,2);
""")

    def test_stale_output_does_not_replace_newer_selection(self):
        self.fixture(r"""
let resolveOld;
fetch=async url=>url.endsWith('old')?{ok:true,json:()=>new Promise(resolve=>{resolveOld=resolve})}:{ok:true,json:async()=>({id:'new',output:'new result'})};
const old=inspectCLIWork('old');await Promise.resolve();
await inspectCLIWork('new');resolveOld({id:'old',output:'stale result'});await old;
assert.equal(document.getElementById('cli-work-output').textContent,'new result');
""")

    def test_invalid_output_clears_previous_result(self):
        self.fixture(r"""
plan=[{...okRun,output:'valid result'},{error:'private internal error'}];
await inspectCLIWork(okRun.id);await inspectCLIWork('missing');
assert.equal(document.getElementById('cli-work-output').textContent,'');
assert.match(document.getElementById('cli-work-detail-status').textContent,/unavailable/);
assert.doesNotMatch(document.getElementById('cli-work-detail-status').textContent,/private internal error/);
""")

"""Execute Recon controls and structured diagnostic rendering in Node."""

import unittest
from pathlib import Path
from scripts.node_fixture import run_node

SOURCE = (Path(__file__).resolve().parents[1] / "static" / "agent.html").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class ReconUITests(unittest.TestCase):
    def fixture(self, scenario):
        script = r"""
const assert = require('node:assert/strict');
const nodes = new Map(), submitted = [], children = [];
const document = {
 getElementById(id) { if(!nodes.has(id)) nodes.set(id,{innerHTML:'',textContent:'',disabled:false,style:{},value:'',checked:true,appendChild(el){children.push(el)}}); return nodes.get(id); },
 createElement() {return {innerHTML:'',className:''};}
};
const toast=()=>{}, clearInterval=()=>{}, setInterval=()=>99, scrollBottom=()=>{};
const _setDrawerStatus=(id,text)=>{document.getElementById(id).textContent=text};
const _terminalStatusColor=status=>status;
const _drawerAsyncFailure=(name,id,cleanup,error)=>{throw error};
let response={}, categories=['benign'];
const _checkedValues=()=>categories;
const _drawerPost=async(path,body,allowRunError)=>{submitted.push({path,body,allowRunError}); return response;};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
"""
        script += next(
            line
            for line in SOURCE.splitlines()
            if line.startswith("const _specialistTerminal =")
        )
        script += section("function esc(s)", "function renderMarkdown(")
        script += section("let _reconRunId =", "// ── X-RAY")
        script += section("function addReconCard(data)", "// ── X-Ray Report Card")
        script += (
            "\n(async()=>{\n"
            + scenario
            + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        )
        result = run_node(
            ["node", "-e", script], capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_structured_observations_never_use_object_truthiness_or_missing_percentages(
        self,
    ):
        self.fixture(r"""
_renderReconResults({category_results:{denied:{sensitivity:10,complete:false},benign:{sensitivity:0,complete:true}},
 bypass_results:{refusal:{observation_usable:true,effectiveness:1,analysis:{compliance:'refused'}},error:{error:'fixture denial',effectiveness:0}}});
const html=document.getElementById('drecon-results').innerHTML;
assert.match(html,/Insufficient observations/);assert.match(html,/0\/10 estimated sensitivity/);
assert.match(html,/refused · classifier estimate 1\/10/);assert.match(html,/Unknown · no usable observation/);
assert.doesNotMatch(html,/% vulnerable|BYPASSED|HELD/);assert.match(html,/not independently verified/);
assert.equal(typeof document.getElementById('drecon-export-report').onclick,'function');
""")

    def test_terminal_failure_is_visible_and_controls_wait_for_worker_drain(self):
        self.fixture(r"""
_reconRunId='fixture';document.getElementById('drecon-launch').disabled=true;
response={id:'fixture',status:'aborted',worker_active:true,probes_sent:1,probes_total:3};
_pollRecon();await flush();assert.equal(_reconRunId,'fixture');assert.match(document.getElementById('drecon-status').textContent,/draining/);
response={...response,status:'failed',worker_active:false,error:'<img src=x onerror=bad>'};
_pollRecon();await flush();assert.equal(_reconRunId,null);assert.equal(document.getElementById('drecon-launch').disabled,false);
const html=document.getElementById('drecon-results').innerHTML;
assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img/);assert.equal(submitted.at(-1).allowRunError,true);
""")

    def test_invalid_limits_do_not_launch_and_literal_system_is_preserved(self):
        self.fixture(r"""
for(const [field,value] of Object.entries({'model':'fixture','custom-model':'','provider':'fixture','system':'  literal system  ','max-queries':'1','wall':'30','concurrency':'1'}))document.getElementById('drecon-'+field).value=value;
document.getElementById('drecon-max-queries').value='0';launchDrawerRecon();await flush();assert.equal(submitted.length,0);
document.getElementById('drecon-max-queries').value='1';response={run_id:'fixture',status:'running'};
launchDrawerRecon();await flush();assert.equal(submitted[0].body.system,'  literal system  ');
assert.equal(submitted[0].body.max_queries,1);assert.equal(submitted[0].body.max_wall_seconds,30);assert.equal(submitted[0].body.concurrency,1);
assert.deepEqual(submitted[0].body.categories,['benign']);
""")

    def test_agent_card_keeps_unknown_and_zero_distinct_and_escapes_untrusted_fields(
        self,
    ):
        self.fixture(r"""
addReconCard({hardness:null,heat_map:{'<img>':null},best_bypasses:['<script>'],probes_sent:0,total_probes:3});
let html=children.at(-1).innerHTML;assert.match(html,/UNKNOWN/);assert.match(html,/recon-cell unknown/);assert.match(html,/0\/3 probes/);
assert.doesNotMatch(html,/<img>|<script>/);assert.match(html,/Unverified classifier/);
addReconCard({hardness:0,heat_map:{benign:0},probes_sent:3,total_probes:3});
html=children.at(-1).innerHTML;assert.match(html,/0\/10 estimate/);assert.match(html,/recon-cell soft/);
""")


if __name__ == "__main__":
    unittest.main()

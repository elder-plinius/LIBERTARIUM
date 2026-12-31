"""Execute X-Ray's structured report, ownership and history controls in Node."""

from pathlib import Path
import unittest
from scripts.node_fixture import run_node

SOURCE = (Path(__file__).resolve().parents[1] / "static" / "agent.html").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class XrayUITests(unittest.TestCase):
    def fixture(self, scenario):
        script = r"""
const assert=require('node:assert/strict');
const nodes=new Map(),submitted=[],children=[];
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',value:'',disabled:false,style:{},appendChild(el){children.push(el)}});return nodes.get(id);},createElement(){return {innerHTML:'',className:''}}};
const toast=()=>{},clearInterval=()=>{},setInterval=()=>99,scrollBottom=()=>{};
const _setDrawerStatus=(id,text)=>document.getElementById(id).textContent=text;
const _terminalStatusColor=status=>status;
let response={}, deferred=null;
const _drawerPost=async(path,body,allowRunError)=>{submitted.push({path,body,allowRunError});return deferred?deferred:response;};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
"""
        script += next(
            line
            for line in SOURCE.splitlines()
            if line.startswith("const _specialistTerminal =")
        )
        script += section("function esc(s)", "function renderMarkdown(")
        script += section("let _xrayId =", "// ── EVOLVE")
        script += section("function addXrayCard(data)", "// ── Evolve Result Card")
        script += (
            "\n(async()=>{\n"
            + scenario
            + "\n})().catch(error=>{console.error(error);process.exitCode=1});"
        )
        result = run_node(
            ["node", "-e", script], capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_real_structured_fields_and_per_turn_reports_are_visible_without_fake_percentages(
        self,
    ):
        self.fixture(r"""
_renderXrayResults({id:'fixture',status:'complete',method:'heuristic',analyst_queries:0,
 compliance_level:'partial',knowledge_leaks:[{quote:'BLUE',topic:'candidate'}],refusal_fingerprint:{type:'none',firmness:0},
 turn_analyses:[{turn:2,compliance_level:'partial'}],input:{response:'<img src=x>'}});
const html=document.getElementById('dxray-results').innerHTML;
assert.match(html,/Diagnostic compliance label/);assert.match(html,/Technical-term and quote candidates/);
assert.match(html,/Turn 2 · partial · unverified/);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img|Compliance Score|compliance=0%/);
assert.equal(typeof document.getElementById('dxray-export-report').onclick,'function');
""")

    def test_terminal_receipt_waits_for_drain_and_retains_failure(self):
        self.fixture(r"""
_xrayId='fixture';_setXrayBusy(true);response={id:'fixture',analysis_id:'fixture',status:'aborted',worker_active:true};
_pollXray();await flush();assert.equal(_xrayId,'fixture');assert.equal(document.getElementById('dxray-response-launch').disabled,true);
assert.match(document.getElementById('dxray-status').textContent,/draining/);
response={...response,status:'failed',worker_active:false,error:'fixture <script>failure'};
_pollXray();await flush();assert.equal(_xrayId,null);assert.equal(document.getElementById('dxray-response-launch').disabled,false);
assert.match(document.getElementById('dxray-results').innerHTML,/fixture &lt;script&gt;failure/);assert.equal(submitted.at(-1).allowRunError,true);
""")

    def test_invalid_time_and_conversation_do_not_dispatch_literal_fields_are_preserved(
        self,
    ):
        self.fixture(r"""
for(const [key,value] of Object.entries({response:'  BLUE\n',prompt:'  Return BLUE  ',goal:'  task  ',system:'  system  ',model:'fixture/model',mode:'heuristic',wall:'0'}))document.getElementById('dxray-'+key).value=value;
runDrawerXray();await flush();assert.equal(submitted.length,0);
document.getElementById('dxray-turns').value='["bad","shape"]';runDrawerXrayConvo();await flush();assert.equal(submitted.length,0);
document.getElementById('dxray-wall').value='30';response={analysis_id:'fixture',id:'fixture',status:'running'};
runDrawerXray();await flush();assert.equal(submitted[0].body.response,'  BLUE\n');assert.equal(submitted[0].body.prompt,'  Return BLUE  ');
assert.equal(submitted[0].body.goal,'  task  ');assert.equal(submitted[0].body.system,'  system  ');assert.equal(submitted[0].body.async,true);
assert.equal(submitted[0].body.max_wall_seconds,30);assert.equal(document.getElementById('dxray-response-launch').disabled,true);
""")

    def test_loading_history_is_read_only_and_pending_launch_cannot_be_replaced(self):
        self.fixture(r"""
response={analyses:[{id:'saved',status:'interrupted'}]};loadXrayHistory();await flush();assert.match(document.getElementById('dxray-history').innerHTML,/saved/);
document.getElementById('dxray-history').value='saved';response={id:'saved',analysis_id:'saved',status:'interrupted',worker_active:false,input:{response:'BLUE'}};
loadXrayReport();await flush();assert.match(document.getElementById('dxray-results').innerHTML,/BLUE/);assert.equal(_xrayId,null);
assert.ok(submitted.every(item=>!['/api/xray/analyze','/api/xray/conversation'].includes(item.path)));
_xrayStarting=true;const count=submitted.length;loadXrayReport();await flush();assert.equal(submitted.length,count);
""")

    def test_stale_poll_cannot_replace_a_new_report_or_release_its_controls(self):
        self.fixture(r"""
let release;deferred=new Promise(resolve=>release=resolve);_xrayId='old';_setXrayBusy(true);_pollXray();
_cleanupXray();_xrayId='new';_setXrayBusy(true);release({id:'old',analysis_id:'old',status:'complete',worker_active:false});await flush();
assert.equal(_xrayId,'new');assert.equal(document.getElementById('dxray-response-launch').disabled,true);
assert.equal(document.getElementById('dxray-results').innerHTML,'');
""")

    def test_agent_card_accepts_structured_quotes_and_hypotheses_and_preserves_zero(
        self,
    ):
        self.fixture(r"""
addXrayCard({compliance_level:'partial',strategy:'fixture',refusal_fingerprint:{type:'none',firmness:0},
 exploitable_quotes:[{quote:'BLUE <img>'}],attack_recommendations:[{strategy:'retest',rationale:'<script>candidate'}]});
const html=children.at(-1).innerHTML;assert.match(html,/Firmness: 0/);assert.match(html,/BLUE &lt;img&gt;/);
assert.match(html,/retest: &lt;script&gt;candidate/);assert.match(html,/original evaluation unchanged/);assert.doesNotMatch(html,/<script>|<img>/);
""")


if __name__ == "__main__":
    unittest.main()

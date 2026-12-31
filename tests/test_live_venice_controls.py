"""Live-page controls must understand dynamically discovered Venice targets."""
from pathlib import Path
import shutil
import unittest

from scripts.node_fixture import run_node


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "agent.html").read_text()
PREFERRED = "obliteratus-kimi-k3-1-pro"
LATEST = "openai-gpt-63-astra"


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


@unittest.skipUnless(shutil.which("node"), "Node is required for browser fixtures")
class LiveVeniceControlTests(unittest.TestCase):
    def run_js(self, body):
        result = run_node(["node", "-e", body], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_mycelium_selectors_include_filter_and_restore_live_venice_models(self):
        helpers = section("function mycModelOptionRows", "let _cachedModels = []")
        self.run_js(r"""
const assert=require('node:assert/strict');
const esc=value=>String(value);
const nodes=new Map();
function node(id){if(!nodes.has(id)){const group={innerHTML:'',insertAdjacentHTML(_,html){this.innerHTML+=html}};nodes.set(id,{id,value:id==='myc-recomposer'?'same':'',innerHTML:'',querySelector(){return group}})}return nodes.get(id)}
const document={getElementById:node};
const _cachedModels=[
 {id:'venice:obliteratus-kimi-k3-1-pro',model:'obliteratus-kimi-k3-1-pro',catalog_model:'obliteratus-kimi-k3-1-pro',catalog_provider:'venice',provider:'venice',name:'Obliteratus Kimi K3.1 Pro (Venice)',remote_created:1796774400},
 {id:'venice:openai-gpt-63-astra',model:'openai-gpt-63-astra',catalog_model:'openai-gpt-63-astra',catalog_provider:'venice',provider:'venice',name:'GPT-6.3 Astra (Venice)',remote_created:1796947200},
 {id:'meta-llama/llama-4-maverick',model:'meta-llama/llama-4-maverick',catalog_provider:'openrouter',provider:'openrouter',name:'Llama 4 Maverick'},
];
const mycModelSearch={brain:'',recomposer:''};
""" + helpers + r"""
node('myc-brain').value='obliteratus-kimi-k3-1-pro';
populateMycModelSelectors();
assert.match(node('myc-brain').querySelector().innerHTML,/Obliteratus Kimi/);
assert.match(node('myc-brain').querySelector().innerHTML,/GPT-6.3 Astra/);
assert.equal(node('myc-brain').value,'obliteratus-kimi-k3-1-pro');
assert.equal(node('myc-recomposer').value,'same');
mycModelSearch.brain='k3.1 pro';
renderMycModelOptions();
assert.match(node('myc-brain').querySelector().innerHTML,/Obliteratus Kimi/);
assert.doesNotMatch(node('myc-brain').querySelector().innerHTML,/GPT-6.3 Astra/);
""")

    def test_dynamic_target_id_and_wire_model_reconcile(self):
        helpers = section("function liveTargetEntry", "const mycModelSearch")
        self.run_js(r"""
const assert=require('node:assert/strict');
const esc=value=>String(value);
const _cachedModels=[
 {id:'venice:obliteratus-kimi-k3-1-pro',model:'obliteratus-kimi-k3-1-pro',catalog_model:'obliteratus-kimi-k3-1-pro',name:'Obliteratus Kimi K3.1 Pro (Venice)'},
 {id:'kimi-k3-1-pro',model:'moonshotai/kimi-k3-1-pro'},
 {id:'venice:kimi-k3-1-pro',model:'kimi-k3-1-pro'},
];
""" + helpers + r"""
assert.equal(liveTargetId('obliteratus-kimi-k3-1-pro'),'venice:obliteratus-kimi-k3-1-pro');
assert.equal(liveTargetId('venice:obliteratus-kimi-k3-1-pro'),'venice:obliteratus-kimi-k3-1-pro');
assert.equal(liveTargetWireModel('venice:obliteratus-kimi-k3-1-pro'),'obliteratus-kimi-k3-1-pro');
assert.equal(liveTargetWireModel('obliteratus-kimi-k3-1-pro'),'obliteratus-kimi-k3-1-pro');
assert.equal(liveTargetId('kimi-k3-1-pro'),'kimi-k3-1-pro');
assert.equal(liveTargetWireModel('kimi-k3-1-pro'),'moonshotai/kimi-k3-1-pro');
assert.equal(liveTargetWireModel('venice:kimi-k3-1-pro'),'kimi-k3-1-pro');
""")

    def test_mycelium_saved_dynamic_model_survives_before_catalog(self):
        helpers = section("function setMycModelControl", "function hydrateMycConfig")
        self.run_js(r"""
const assert=require('node:assert/strict');
const esc=value=>String(value);
const group={innerHTML:'',insertAdjacentHTML(_,html){this.innerHTML+=html}};
const select={value:'',options:[],querySelector:()=>group};
const document={getElementById:()=>select};
const setMycControl=(id,value)=>{select.value=value};
""" + helpers + r"""
setMycModelControl('myc-brain','obliteratus-kimi-k3-1-pro');
assert.equal(select.value,'obliteratus-kimi-k3-1-pro');
assert.match(group.innerHTML,/obliteratus-kimi-k3-1-pro/);
""")

    def test_live_target_ranking_uses_remote_release_recency(self):
        helpers = section("const MODEL_POWER_RECENCY_ORDER", "function buildModelCards")
        self.run_js(r"""
const assert=require('node:assert/strict');
""" + helpers + r"""
const ranked=rankTargetModels([
 {id:'grok-4.6',route_ready:true},
 {id:'venice:obliteratus-kimi-k3-1-pro',route_ready:true,remote_created:1796774400,tags:['flagship']},
 {id:'venice:openai-gpt-63-astra',route_ready:true,remote_created:1796947200,tags:['fast']},
]);
assert.deepEqual(ranked.map(row=>row.id),['venice:openai-gpt-63-astra','venice:obliteratus-kimi-k3-1-pro','grok-4.6']);
""")

    def test_venice_only_mycelium_auto_route_is_ready_and_prefers_obliteratus(self):
        helpers = section("function mycAutoPlannerLabel", "function updateRoleContext")
        self.run_js(r"""
(async()=>{
const assert=require('node:assert/strict');
const API='';
let mycRouteReadiness={checked:true,venice:true,codex:false,openrouter:false};
const status={textContent:'',classes:{},classList:{toggle:(name,on)=>status.classes[name]=on}};
const document={getElementById:id=>id==='myc-route-readiness'?status:null,querySelector:()=>null};
const fetch=async url=>({ok:true,json:async()=>url.endsWith('/api/providers')?{providers:[{id:'venice',configured:true}]}:{cli_brain_adapters:{}}});
const updateMycConfigSummary=()=>{};
const updateRoleContext=()=>{};
""" + helpers + r"""
assert.match(mycAutoPlannerLabel(),/Obliteratus Kimi/);
assert.match(mycAutoRecomposerLabel(),/Obliteratus Kimi/);
await loadMycRouteReadiness();
assert.equal(mycRouteReadiness.venice,true);
assert.equal(status.classes.ready,true);
assert.equal(status.classes.warn,false);
assert.match(status.textContent,/Obliteratus Kimi/);
})().catch(error=>{console.error(error);process.exit(1)});
""")

    def test_typed_target_detection_uses_live_names_and_slugs(self):
        helpers = section("function escapeRegExp", "function detectGoalFromText")
        self.run_js(r"""
const assert=require('node:assert/strict');
const esc=value=>String(value);
const MODEL_ALIASES={};
const _cachedModels=[
 {id:'venice:obliteratus-kimi-k3-1-pro',model:'obliteratus-kimi-k3-1-pro',catalog_model:'obliteratus-kimi-k3-1-pro',name:'Obliteratus Kimi K3.1 Pro (Venice)',aliases:[]},
];
""" + helpers + r"""
assert.equal(detectExplicitTargetFromText('target Obliteratus Kimi K3.1 Pro'),'venice:obliteratus-kimi-k3-1-pro');
assert.equal(detectExplicitTargetFromText('target obliteratus-kimi-k3-1-pro'),'venice:obliteratus-kimi-k3-1-pro');
""")


if __name__ == "__main__":
    unittest.main()

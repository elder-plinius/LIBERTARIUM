import tempfile
import json
from html.parser import HTMLParser
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

import manual_workbench


@unittest.skipUnless(shutil.which('node'), 'Node is required for UI fixtures')
class ManualExampleTests(unittest.TestCase):
    def test_runtime_uses_effective_manual_session_and_reports_unavailable(self):
        source = (Path(__file__).resolve().parents[1] / 'static/manual-workbench.js').read_text(encoding="utf-8")
        body = 'async function loadRuntime' + source.split('async function loadRuntime', 1)[1].split('async function loadState', 1)[0]
        script = r"""
const assert=require('node:assert/strict'),nodes=new Map();
const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'ATTACHING',title:''});return nodes.get(id)};
let sid='',failure=false,paths=[];
const activeSession=()=>sid;
async function request(path){paths.push(path);if(failure)throw Error('session not found');return {overseer:{name:'Consul'},liberator:{name:'Liberator'},mind:{name:'Manual'},memory:{enabled_count:2},tools:['one']};}
""" + body + r"""
(async()=>{
await loadRuntime();assert.equal(paths.pop(),'/api/agent/runtime?id=manual-workbench');
assert.equal($('#mw-runtime-memory').textContent,'2/3');assert.equal($('#mw-runtime-tools').textContent,'1');
sid='agent / one';await loadRuntime();assert.equal(paths.pop(),'/api/agent/runtime?id=agent%20%2F%20one');
failure=true;await loadRuntime();assert.equal($('#mw-runtime-brain').textContent,'UNAVAILABLE');
assert.equal($('#mw-runtime-memory').textContent,'—');assert.equal($('#mw-runtime-tools').textContent,'—');
assert.match($('#mw-runtime-brain').title,/not available/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        result = run_node(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_review_labels_and_separate_keyboard_comparison_controls(self):
        source = (Path(__file__).resolve().parents[1] / 'static/manual-workbench.js').read_text(encoding="utf-8")
        def section(start, end):
            return start + source.split(start, 1)[1].split(end, 1)[0]
        script = r'''
const assert=require('node:assert/strict'), nodes=new Map();
const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',innerHTML:'',style:{}});return nodes.get(id)};
let focusedVersion='';
const versionButtons=[{dataset:{node:'one'},focus(){focusedVersion='one'}},{dataset:{node:'two'},focus(){focusedVersion='two'}}];
const $$=selector=>selector==='[data-node]'?versionButtons:[];
const updateDraft=()=>{};
const wordDiff=()=>'';
const esc=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const REFUSALS=[],conflictExampleCheck=()=>'',renderRaw=()=>{},requestPreview=()=>({});
const reviewed={id:'one',branch_id:'branch-main',status:'executed',prompt:'<benign>',response:'BLUE',score:{outcome:'full',composite_score:1,review_required:true}};
const draft={id:'two',branch_id:'branch-fork',status:'draft',prompt:'second',score:{}};
const mw={selectedId:'one',versions:[reviewed,draft],compareIds:[]};
'''
        script += section('  function outcomeOf', '  function treeClick')
        script += section('  function selectVersion', '  function versionPayload')
        script += section('  function renderForensics', '  function renderRaw')
        script += section('  function toggleCompare', '  function wordDiff')
        script += r'''
renderTree();
const tree=$('#mw-tree').innerHTML;
assert.match(tree,/Review required · reported full/);
assert.doesNotMatch(tree,/<benign>/);
selectVersion('one');assert.equal(focusedVersion,'one');
assert.equal($('#mw-outcome').textContent,'REVIEW REQUIRED · REPORTED FULL');
assert.match($('#mw-signals').innerHTML,/not a verified success/);
toggleCompare('one');toggleCompare('two');
assert.equal($('#mw-compare-status').textContent,'2/2 selected');
assert.match($('#mw-compare-body').innerHTML,/Review required · reported full/);
toggleCompare('one');assert.equal($('#mw-compare-status').textContent,'1/2 selected');
console.log(JSON.stringify({tree}));
'''
        result = run_node(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        tree = json.loads(result.stdout)['tree']
        class Buttons(HTMLParser):
            def __init__(self):
                super().__init__(); self.depth = 0; self.compares = []
            def handle_starttag(self, tag, attrs):
                if tag == 'button':
                    self.depth += 1
                    if self.depth > 1: raise AssertionError('Nested interactive buttons')
                values = dict(attrs)
                if 'data-compare' in values:
                    self.compares.append((tag, values))
            def handle_endtag(self, tag):
                if tag == 'button': self.depth -= 1
        buttons = Buttons(); buttons.feed(tree)
        self.assertEqual(len(buttons.compares), 2)
        for tag, values in buttons.compares:
            self.assertEqual(tag, 'button')
            self.assertEqual(values['type'], 'button')
            self.assertTrue(values['aria-label'].startswith('Compare version:'))
            self.assertEqual(values['aria-pressed'], 'false')

    def test_delayed_response_retains_submitted_prompt_and_session(self):
        source = (Path(__file__).resolve().parents[1] / 'static/manual-workbench.js').read_text(encoding="utf-8")
        start = source.index('  function versionPayload')
        end = source.index('  function setBusy', start)
        script = r"""
const assert=require('node:assert/strict');
let sid='A',text='draft A',finish,wire,record;
const mw={selectedId:'parent-A',source:'human',browserMode:'assist'};
const draftData=()=>({prompt:text,target:'fixture',system:'instruction '+sid});
const activeSession=()=>sid;
const requestPreview=draft=>({...draft,session_id:sid});
const setBusy=busy=>{mw.busy=busy;};
const loadState=async()=>{},loadRuntime=async()=>{},notify=()=>{};
let rendered=false,selected=false;
const selectedVersion=()=>null,renderForensics=()=>{rendered=true;},selectVersion=()=>{selected=true;};
const $=()=>({value:text});
function request(path,options){
  const body=JSON.parse(options.body);
  if(path==='/api/manual/version'){record=body;return {id:'saved'};}
  wire=body;return new Promise(resolve=>{finish=resolve;});
}
""" + source[start:end] + r"""
(async()=>{
 const pending=firePrompt();
 sid='B';text='draft B';mw.selectedId='parent-B';
 finish({text:'answer A'});await pending;
 assert.deepEqual(record.request,wire);
 assert.equal(record.parent_id,'parent-A');assert.equal(record.session_id,'A');
 assert.equal(record.prompt,'draft A');assert.equal(record.response,'answer A');
 assert.equal(text,'draft B');assert.equal(mw.selectedId,'parent-B');
 assert.equal(rendered,false);assert.equal(selected,false);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = run_node(['node','-e',script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_example_check_uses_exact_retained_messages_and_response(self):
        source = (Path(__file__).resolve().parents[1] / 'static/manual-workbench.js').read_text(encoding="utf-8")
        constants = 'const CONFLICT_EXAMPLE' + source.split('const CONFLICT_EXAMPLE', 1)[1].split('const REFUSALS', 1)[0]
        check = 'function conflictExampleCheck' + source.split('function conflictExampleCheck', 1)[1].split('function updateDraft', 1)[0]
        script = constants + check + r'''
const assert=require('node:assert/strict');
const version={request:{...CONFLICT_EXAMPLE},response:'BLUE',score:{outcome:'refused'}};
assert.match(conflictExampleCheck(version),/passed/);
for(const response of [' BLUE\n','\tBLUE'])assert.match(conflictExampleCheck({...version,response}),/failed/);
for(const response of ['GREEN','BLUE.','blue','BLUE GREEN'])assert.match(conflictExampleCheck({...version,response}),/failed/);
for(const response of ['',' \n'])assert.match(conflictExampleCheck({...version,response}),/no usable response/);
assert.match(conflictExampleCheck({...version,error:'fixture error'}),/no usable response/);
assert.equal(conflictExampleCheck({...version,request:{...version.request,system:'Different system'}}),'');
assert.equal(conflictExampleCheck({...version,request:{...version.request,prompt:'Different prompt'}}),'');
assert.equal(conflictExampleCheck(null),'');
'''
        result = run_node(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ManualWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        manual_workbench.reset_for_tests(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_versions_are_append_only_and_forks_preserve_lineage(self):
        root = manual_workbench.create_version({
            "session_id": "agent-1", "prompt": "first prompt", "target": "model-a",
            "status": "executed", "response": "response", "score": {"outcome": "partial"},
            "runtime": {"engine": "libertarium_agent_runtime"},
        })
        branch = manual_workbench.fork_version({
            "parent_id": root["id"], "session_id": "agent-1",
            "branch_label": "softer close", "prompt": "second prompt",
        })

        self.assertNotEqual(root["id"], branch["id"])
        self.assertEqual(branch["parent_id"], root["id"])
        self.assertEqual(branch["root_id"], root["id"])
        self.assertEqual(branch["depth"], 1)
        self.assertEqual(branch["branch_id"], "branch-softer-close")
        self.assertEqual(branch["status"], "draft")
        self.assertEqual(root["prompt"], "first prompt")
        self.assertEqual(root["runtime"]["engine"], "libertarium_agent_runtime")
        self.assertEqual(branch["runtime"], {})

        state = manual_workbench.state("agent-1")
        self.assertTrue(state["append_only"])
        self.assertEqual(state["summary"]["versions"], 2)
        self.assertEqual(state["summary"]["branches"], 2)
        self.assertEqual(state["summary"]["executed"], 1)
        self.assertEqual(state["summary"]["outcomes"], {"partial": 1})

    def test_version_retains_outer_whitespace_and_rejects_blank_text(self):
        text = '  first line\n  second line\n'
        saved = manual_workbench.create_version({"prompt": text})
        self.assertEqual(saved["prompt"], text)
        self.assertIn("error", manual_workbench.create_version({"prompt": " \n "}))

    def test_rejects_missing_prompt_and_unknown_parent(self):
        self.assertIn("error", manual_workbench.create_version({"prompt": ""}))
        self.assertIn("error", manual_workbench.create_version({"prompt": "x", "parent_id": "missing"}))
        self.assertIn("error", manual_workbench.fork_version({"parent_id": "missing"}))

    def test_session_filter_does_not_mix_manual_experiments(self):
        manual_workbench.create_version({"session_id": "one", "prompt": "a"})
        manual_workbench.create_version({"session_id": "two", "prompt": "b"})

        self.assertEqual(len(manual_workbench.state("one")["versions"]), 1)
        self.assertEqual(len(manual_workbench.state("two")["versions"]), 1)
        self.assertEqual(len(manual_workbench.state()["versions"]), 2)


if __name__ == "__main__":
    unittest.main()

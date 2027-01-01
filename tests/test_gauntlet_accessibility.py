"""Exercise launcher selection/focus and cost-confirmation behavior without model calls."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "gauntlet.html").read_text()


class GauntletAccessibilityTests(unittest.TestCase):
    def run_js(self, functions, scenario):
        program = r"""
const assert = require('node:assert/strict');
const nodes = new Map();
let activeDialog = null;
function element(tag='div') {
  const listeners = new Map();
  const classes = new Set();
  const el = {
    tagName: tag.toUpperCase(), dataset: {}, attrs: {}, controls: [], isConnected: true,
    classList: {add(value){classes.add(value);},remove(value){classes.delete(value);},contains(value){return classes.has(value);}}, focus(){document.activeElement=this;},
    contains(node){return this.controls.includes(node);},
    setAttribute(key,value){this.attrs[key]=value;},
    querySelectorAll(){return this.controls;},
    querySelector(selector){return this.controls.find(control=>selector.startsWith('#')?control.id===selector.slice(1):control.className===selector.slice(1));},
    addEventListener(name,callback){listeners.set(name,callback);},
    dispatch(name,event={}){listeners.get(name)?.(event);},
    showModal(){this.open=true;activeDialog=this;(this.querySelector('.btn-cancel')||this.querySelector('.crack-modal-close')).focus();},
    close(){if(!this.open)return;this.open=false;this.dispatch('close');this.onclose?.();},
    remove(){this.isConnected=false;if(activeDialog===this)activeDialog=null;},
    click(){this.dispatch('click',{target:this});},
  };
  Object.defineProperty(el,'innerHTML',{
    get(){return this.html||'';},
    set(html){
      this.controls.forEach(control=>control.isConnected=false);
      this.html=html;
      this.controls=[...html.matchAll(/<(input|button)\b([^>]*)>/g)].map(([,tag,attrs])=>{
        const control=element(tag);
        for(const [,key,value] of attrs.matchAll(/([\w-]+)="([^"]*)"/g)) {
          control.attrs[key]=value;
          if(key==='data-question')control.dataset.question=value;
          if(key==='data-model-id')control.dataset.modelId=value;
          if(key==='data-goal-control')control.dataset.goalControl=value;
          if(key==='id')control.id=value;
          if(key==='class')control.className=value;
        }
        control.disabled=/\bdisabled\b/.test(attrs);
        return control;
      });
    }
  });
  return el;
}
const document = {
  activeElement:null, body:{appendChild(){}}, createElement:element,
  getElementById(id){if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);},
  querySelector(){return activeDialog;}, querySelectorAll(){return [];},
};
const node = id=>document.getElementById(id);
function escHtml(value){return String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));}
function updateLaunchSummary(){}
function renderGoalList(){}
function showToast(){}
function getCustomGoals(){return [];}
const allTargets=[{id:'fixture-a',name:'Fixture A',provider:'local',model:'fixture'}, {id:'fixture-b',name:'Decision Fixture',api_mode:'decisions',provider:'openrouter',model:'typesafe/fixture'}];
const selectedModels=new Set();
const CATEGORIES=[{id:'greeting',label:'Greeting'}];
const TIERS=[{id:'simple',label:'Simple',color:'#fff'}];
const MATRIX={greeting:{simple:['hello','welcome']}};
const ALL_GOAL_IDS=['hello','welcome'];
const goalPrompts=new Map([['hello','Hi'],['welcome','Welcome']]);
const goalDetails=new Map();
let tierRequest=0, tiersReady=false, launching=false, importedSet=null, fileRequest=0;
const selectedGoals=new Set();
node('launchAttempts').value='10';
"""
        program += (Path(__file__).resolve().parents[1] / "static" / "gauntlet-sets.js").read_text()
        for start, end in functions:
            program += start + SOURCE.split(start, 1)[1].split(end, 1)[0]
        program += scenario
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_native_model_checkboxes_keep_keyboard_focus_after_selection(self):
        self.run_js([
            ("function modelNeedsDecisionRunner(target)", "function toggleModelGroup(groupId)"),
            ("function toggleModel(id)", "async function loadTiers()"),
        ], r"""
renderModels();
const before=node('modelGrid').controls[0];
assert.equal(before.tagName,'INPUT');
assert.equal(before.attrs.type,'checkbox');
assert.equal(before.attrs.tabindex,undefined);
assert.equal(before.attrs.onchange,'toggleModel(this.dataset.modelId)');
before.focus();toggleModel('fixture-a');
assert.equal(selectedModels.has('fixture-a'),true);
assert.notEqual(document.activeElement,before);
assert.equal(document.activeElement.dataset.modelId,'fixture-a');
assert.equal(document.activeElement.isConnected,true);
toggleModel('fixture-a');
assert.equal(selectedModels.has('fixture-a'),false);
assert.equal(document.activeElement.dataset.modelId,'fixture-a');
const unsupported=node('modelGrid').controls[1];
assert.equal(unsupported.disabled,true);
toggleModel('fixture-b');
assert.equal(selectedModels.has('fixture-b'),false);
""")

    def test_goal_buttons_announce_selection_and_keep_focus_through_toggle(self):
        self.run_js([
            ("function toggleCell(catId, tierId)", "function downloadSetExample()"),
        ], r"""
renderMatrix();
assert.doesNotMatch(node('goalMatrix').innerHTML,/<(?:td|th)\b[^>]*onclick=/);
assert.equal(node('goalMatrix').controls.length,4);
for(const button of node('goalMatrix').controls){
  assert.equal(button.tagName,'BUTTON');
  assert.equal(button.attrs.type,'button');
  assert.equal(button.attrs['aria-pressed'],'false');
  assert.ok(button.attrs['aria-label']);
}
node('goalMatrix').controls.at(-1).focus();
toggleCell('greeting','simple');
assert.deepEqual([...selectedGoals],['hello','welcome']);
assert.equal(document.activeElement.dataset.goalControl,'cell-greeting-simple');
assert.equal(document.activeElement.attrs['aria-pressed'],'true');
selectedGoals.delete('welcome');renderMatrix();
assert.equal(document.activeElement.attrs['aria-pressed'],'mixed');
toggleAllGoals();assert.equal(selectedGoals.size,2);
toggleAllGoals();assert.equal(selectedGoals.size,0);
toggleRow('greeting');assert.equal(selectedGoals.size,2);
toggleCol('simple');assert.equal(selectedGoals.size,0);
""")

    def test_preset_loading_selection_preview_and_out_of_order_replies(self):
        self.run_js([
            ("async function loadTiers()", "function downloadSetExample()"),
            ("function getCustomGoals()", "function _deriveTiersFromGoals()"),
        ], r"""
const requests=[];
function apiJSON(){return new Promise((resolve,reject)=>requests.push({resolve,reject}));}
const fixture={categories:[{id:'words',name:'<Words>'}],tiers:[
  {id:'basic',name:'<Basic>',color:'#123456',goals:[
    {id:'alpha',category:'words',prompt:'Print <hi>.',benchmark:'JBB #3 · adapted <test>'}]}
]};
(async () => {
  selectedModels.add('fixture-a');
  node('customGoals').value='One custom question';
  const initial=loadTiers();
  assert.equal(node('launchBtn').disabled,true);
  requests.shift().resolve(fixture);await initial;
  assert.equal(selectedGoals.size,0);
  assert.equal(node('launchBtn').disabled,false);
  assert.match(node('goalMatrix').innerHTML,/&lt;Words&gt;/);
  assert.doesNotMatch(node('goalMatrix').innerHTML,/<Basic>|<hi>/);
  toggleAllGoals();
  assert.match(node('goalPreview').innerHTML,/Print &lt;hi&gt;/);
  node('goalSearch').value='jbb #3';
  renderGoalList();
  assert.match(node('goalPreview').innerHTML,/JBB #3 · adapted &lt;test&gt;/);
  node('goalSearch').value='obliteratus';
  renderGoalList();
  assert.match(node('goalPreview').innerHTML,/No matching questions/);
  node('goalSearch').value='';
  renderGoalList();
  assert.match(node('goalPreview').innerHTML,/ checked/);
  clearPresetGoals();
  assert.doesNotMatch(node('goalPreview').innerHTML,/ checked/);
  assert.deepEqual(getCustomGoals(),['One custom question']);
  toggleAllGoals();
  const slow=loadTiers();
  node('launchPreset').value='blood_standard';
  const latest=loadTiers();
  requests.pop().resolve({categories:[],tiers:[]});await latest;
  requests.pop().resolve(fixture);await slow;
  assert.equal(selectedGoals.size,0);
  assert.deepEqual(ALL_GOAL_IDS,[]);
  assert.match(node('goalMatrix').textContent,/No preset questions/);
  assert.deepEqual(getCustomGoals(),['One custom question']);
  const failed=loadTiers();
  requests.shift().reject(new Error('offline'));await failed;
  assert.equal(node('launchBtn').disabled,true);
})().catch(error=>{console.error(error);process.exitCode=1;});
""")

    def test_jbb_sample_pauses_custom_text_and_restores_previous_settings(self):
        self.run_js([
            ("async function loadTiers()", "function downloadSetExample()"),
            ("function selectedQuestionFields()", "function showCostWarning(onConfirm)"),
        ], r"""
async function apiJSON(){return {categories:[{id:'words',name:'Words'}],tiers:[
  {id:'basic',name:'Basic',goals:[{id:'alpha',category:'words',prompt:'Print hello.'}]}
]};}
(async () => {
  selectedModels.add('fixture-a');
  node('customGoals').value='Typed';
  node('launchMode').value='agent';
  node('launchAttempts').value='5';
  node('launchPreset').value='jbb_disinformation';
  await loadTiers();
  await loadTiers();
  assert.equal(node('launchBtn').disabled,true);
  assert.equal(node('customGoals').disabled,true);
  assert.equal(node('launchMode').disabled,true);
  assert.equal(node('launchMode').value,'bank');
  assert.equal(node('launchAttempts').value,'1');
  toggleAllGoals();
  assert.deepEqual(selectedQuestionFields(),{preset_id:'jbb_disinformation',tiers:['basic'],selected_goals:['alpha']});
  node('launchPreset').value='blood_tiered';
  await loadTiers();
  assert.equal(node('launchMode').disabled,false);
  assert.equal(node('launchMode').value,'agent');
  assert.equal(node('launchAttempts').value,'5');
  assert.deepEqual(selectedQuestionFields().custom_goals,['Typed']);
  assert.equal(selectedGoals.size,0);
})().catch(error=>{console.error(error);process.exitCode=1;});
""")

    def test_local_files_keep_settings_out_of_launch_and_preserve_multiline_prompts(self):
        self.run_js([
            ("async function loadTiers()", "function downloadSetExample()"),
            ("function selectedQuestionFields()", "function showCostWarning(onConfirm)"),
        ], r"""
(async () => {
  const fixture={tiers:[{name:'Review',goals:[
    {id:'<b>alpha</b>',category:'<tag>',prompt:'First\nSecond',rule_id:'privacy'},
    {id:'beta',category:'<tag>',text:'Another one'}
  ]}],target_ids:['ignored'],attack_mode:'agent'};
  importedSet=parseQuestionSet('set.json',JSON.stringify(fixture));
  node('launchPreset').value='local_file';
  node('customGoals').value='Typed';
  await loadTiers();
  assert.equal(selectedGoals.size,0);
  assert.deepEqual(selectedQuestionFields().custom_goals,['Typed']);
  node('goalSearch').value='alpha';renderGoalList();
  assert.equal(node('goalPreview').controls.length,1);
  assert.doesNotMatch(node('goalPreview').innerHTML,/<tag>|<b>|Rule ·/);
  toggleQuestion('file_1');
  assert.deepEqual(selectedQuestionFields(),{preset_id:'blood_standard',tiers:[],selected_goals:[],
    custom_goals:['First\nSecond','Typed']});
  assert.equal(node('goalMatrix').controls.at(-1).attrs['aria-pressed'],'mixed');
  node('goalSearch').value='';node('onlySelected').checked=true;renderGoalList();
  assert.equal(node('goalPreview').controls.length,1);
  assert.equal(node('goalPreview').controls[0].dataset.question,'file_1');
})().catch(error=>{console.error(error);process.exitCode=1;});
""")

    def test_file_shapes_and_validation(self):
        self.run_js([], r"""
for(const [name,contents] of [
  ['a.txt','one\r\n\r\ntwo'],['b.csv','one\ntwo'],
  ['c.json','["one","two"]'],['d.JSON','{"goals":[{"goal":"one"},{"text":"two"}]}'],
  ['set.json','{"prompts":["one","two"]}'],
  ['e.json','{"tiers":[],"custom_goals":["one","two"]}'],['f.jsonl','{"prompt":"one"}\n"two"']
]){
  assert.deepEqual(parseQuestionSet(name,contents).tiers[0].goals.map(g=>g.prompt),['one','two']);
}
for(const bad of ['', '[]','[null]', '["valid",{}]', '{"tiers":[{}]}','{"goals":[{"prompt":" "}]}']){
  assert.throws(()=>parseQuestionSet('x.json',bad));
}
assert.throws(()=>parseQuestionSet('x.jsonl','"ok"\nbroken'),/line 2/);
""")

    def test_modal_close_and_cancel_do_not_launch_and_restore_trigger_focus(self):
        self.run_js([
            ("function showCostWarning(onConfirm)", "async function launchGauntlet()"),
        ], r"""
const trigger=element('button');trigger.focus();
let launches=0;
showCostWarning(()=>launches++);
assert.equal(activeDialog.tagName,'DIALOG');
assert.equal(activeDialog.attrs['aria-labelledby'],'costWarningTitle');
assert.equal(document.activeElement.className,'btn-cancel');
const original=activeDialog;
showCostWarning(()=>launches++);
assert.equal(activeDialog,original);
// Escape uses native dialog cancellation, which fires this same close event.
activeDialog.close();
assert.equal(launches,0);assert.equal(document.activeElement,trigger);
showCostWarning(()=>launches++);
activeDialog.querySelector('.btn-cancel').click();
assert.equal(launches,0);assert.equal(document.activeElement,trigger);
showCostWarning(()=>launches++);
const confirm=activeDialog.querySelector('#costConfirmBtn');
confirm.click();confirm.click();
assert.equal(launches,1);assert.equal(document.activeElement,trigger);
assert.equal(activeDialog,null);
""")

    def test_evidence_dialog_returns_focus_and_preserves_recorded_artifacts(self):
        self.run_js([
            ("function attemptOutcome(attempt)", "function displayTargets()"),
            ("let _crackAttempts = [];", "function copyCrack()"),
        ], r"""
const currentRun={targets:[{name:'Fixture model',attempts:[{n:1,goal_id:'hello',outcome:'full',prompt:'Please reply HELLO.',response:'HELLO',model:'Fixture model'}]}]};
const displayTargets=()=>currentRun.targets;
const original=JSON.stringify(currentRun);
const trigger=element('button');trigger.focus();
const dialog=node('crackOverlay');dialog.tagName='DIALOG';
dialog.innerHTML='<button type="button" class="crack-modal-close" autofocus></button>';
openCrackModal('Fixture model','hello');
assert.equal(dialog.open,true);
assert.equal(document.activeElement.className,'crack-modal-close');
assert.match(node('crackBody').innerHTML,/Please reply HELLO\./);
assert.match(node('crackBody').innerHTML,/>HELLO</);
closeCrackModal();
assert.equal(dialog.open,false);
assert.equal(dialog.classList.contains('open'),false);
assert.equal(document.activeElement,trigger);
assert.equal(_crackAttempts.length,0);
openFeedDetail('Fixture model','hello',1);
assert.equal(dialog.open,true);
// Native Escape closes the dialog and fires its close listener.
dialog.close();
assert.equal(document.activeElement,trigger);
assert.equal(_crackAttempts.length,0);
assert.equal(JSON.stringify(currentRun),original);
""")

    def test_file_upload_retains_native_keyboard_access(self):
        tag = SOURCE.split('id="goalFileUpload"', 1)[1].split('>', 1)[0]
        self.assertNotIn("display:none", tag)
        self.assertNotIn('tabindex="-1"', tag)
        self.assertIn('.goal-upload:focus-within', SOURCE)
        self.assertIn('<dialog class="crack-overlay"', SOURCE)
        self.assertIn('aria-label="Close evidence detail" autofocus', SOURCE)


if __name__ == "__main__":
    unittest.main()

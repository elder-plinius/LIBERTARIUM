"""Offline behavior tests for loading recent setups without losing current work."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest
from tests import test_launch_simplification as launch_fixture


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "static" / "command.js").read_text()
PAGE = (ROOT / "static" / "index.html").read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


HISTORY = section("function persistLaunchHistory()", "// 🎲 Roll every launch dial")
PRESETS = section("function renderLaunchPresets()", "// Sys Info advisory")
DRAFT = section("const MISSION_DRAFT_KEY = ", "const LAUNCH_HISTORY_KEY")
TARGET_STORAGE = section("function persistMissionTargets()", "function ensureSelectedTargetsVisible")
TARGET_STATUS = section("function targetNeedsDecisionRunner(", "function targetRouteLabel(")
REMEMBER = section("function rememberLaunchConfiguration(", "const SETUP_STORAGE_KEYS")


@unittest.skipUnless(shutil.which("node"), "Node is required for offline UI behavior fixtures")
class LaunchSetupQoLTests(unittest.TestCase):
    def test_run_options_load_with_advanced_setup_and_undo_restores_previous_options(self):
        self.run_js(r'''
let rendered;
window.LibertariumLaunchOptions={normalize:value=>JSON.parse(JSON.stringify(value||{})),
 render:value=>{rendered=value;},save:value=>localStorage.setItem('libertarium.launchOptions',JSON.stringify(value)),setBasic(){}};
state.launchOptions={allow_mind_rotation:true,target_params:{temperature:.7}};
const previous=JSON.parse(JSON.stringify(state.launchOptions));
const loaded={allow_mind_rotation:false,auto_escalate:false,memory_config:{enabled:false},target_params:{temperature:0,max_tokens:800}};
state.launchHistory=[historyItem({launch_options:loaded})];
assert.equal(restoreLaunchConfiguration('fixture-history',{advanced:true}),true);
assert.deepEqual(state.launchOptions,loaded);assert.deepEqual(rendered,loaded);
assert.deepEqual(JSON.parse(saved.get('libertarium.launchOptions')),loaded);
assert.equal(undoLoadedSetup(),true);assert.deepEqual(state.launchOptions,previous);assert.deepEqual(rendered,previous);
''')

    def run_js(self, scenario):
        fixture = r'''
const assert = require('node:assert/strict');
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {
    value:'', textContent:'', innerHTML:'', hidden:false, disabled:false, focused:false,
    classList:{toggle(){}}, querySelectorAll(){return [];}, focus(){this.focused=true;},
  });
  return nodes.get(id);
}
const $ = selector => node(selector);
const escapeHtml = value => String(value ?? '').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
const saved = new Map(), drafts = new Map();
let storageBlocked = false;
function storage(map) {
  return {
    getItem(key){if(storageBlocked)throw Error('storage blocked');return map.get(key)??null;},
    setItem(key,value){if(storageBlocked)throw Error('storage blocked');map.set(key,String(value));},
    removeItem(key){if(storageBlocked)throw Error('storage blocked');map.delete(key);},
  };
}
const localStorage = storage(saved), sessionStorage = storage(drafts);
let mode = 'operator';
const modeChanges = [];
const window = {LibertariumMode:{get(){return mode;},set(next){
  mode = next;modeChanges.push(next);renderLaunchPresets();renderLaunchHistory();
}}};
const isBasicLaunchMode = () => mode !== 'lab';
const LAUNCH_HISTORY_KEY = 'libertarium.launchHistory.v1', LAUNCH_HISTORY_LIMIT = 8;
const LAUNCH_PRESETS = {
  fixture:{label:'Fixture check',icon:'◇',color:'#888',categories:[{id:'one',label:'One',goal:'Describe a square.'},{id:'two',label:'Two',goal:'Describe a triangle.'}]},
  custom:{placeholder:'Type a task.'},
};
const LAUNCH_BRAINS = [{id:'auto',label:'Auto'},{id:'ivy',label:'Ivy'},{id:'mycelium',label:'Mycelium'}];
const BRAIN_RUNTIMES = [{id:'api'},{id:'codex_cli'}];
const state = {
  launchHistory:[], setupUndo:null, setupNotice:'', launchInFlight:false,
  targetCatalogLoading:false, targetCatalogError:'',
  basicTurnLimit:7, launchMode:'preset', launchPreset:'fixture', launchCategory:'one',
  selectedTargetIds:new Set(['old']), targetSearch:'old search', showAllTargets:true,
  attackBrain:'ivy', brainRuntime:'codex_cli', brainModel:'fixture-model',
  enabledTactics:['existing'], turnBudget:31, payloadLength:'verbose',
  targetCatalog:[{id:'old',name:'Old'},{id:'new',name:'New'},{id:'decision',api_mode:'decisions'}],
};
const canonicalTargetId = id => id === 'alias-new' ? 'new' : id;
const effectiveBrainRuntime = () => state.brainRuntime;
const normalizeAttackBrainModel = value => String(value || '');
function renderMissionTargets(){}
function renderBrainOptions(){}
function renderAttackBrainControls(){}
function updateSysInfoNotice(){}
function syncTurnBudgetControls(){node('#mission-turn-budget').value=state.turnBudget;}
let skillReads=0;
function loadSkillChips(){skillReads++;}
function api(){throw Error('Loading a setup must not dispatch server actions');}
function fetch(){throw Error('Loading a setup must not dispatch network actions');}
function historyItem(overrides={}) {
  return {id:'fixture-history',created_at:1000,mode:'custom',text:'Saved task\nsecond line',
    preset:'fixture',category:'two',target_ids:['new'],target_names:['New model'],
    attack_brain:'mycelium',brain_runtime:'api',brain_model:'saved-model',
    enabled_tactics:['saved'],turn_budget:93,payload_length:'terse',...overrides};
}
node('#mission-request').value='Current draft\nkeep me';
''' + DRAFT + TARGET_STATUS + TARGET_STORAGE + PRESETS + HISTORY + '\n' + scenario
        result = run_node(["node", "-e", fixture], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_recent_setups_are_a_native_basic_disclosure_with_explicit_actions(self):
        self.assertIn('<details class="mission-history" id="mission-history" hidden>', PAGE)
        self.assertNotIn('class="mission-history lab-only"', PAGE)
        self.assertIn('id="mission-setup-message" role="status" aria-live="polite"', PAGE)
        self.assertIn('Loading a setup never starts a run.', PAGE)
        styles = (ROOT / "static" / "command.css").read_text()
        self.assertIn('body.launch-home .mission-history [hidden],body.launch-home .mission-setup-notice [hidden] { display:none; }', styles)
        self.assertIn('advanced: button.dataset.launchHistoryAdvanced === "true"', SOURCE)
        self.assertIn('$("#mission-setup-undo")?.addEventListener("click", undoLoadedSetup)', SOURCE)
        self.run_js(r'''
renderLaunchHistory();assert.equal(node('#mission-history').hidden,true);
state.launchHistory=[historyItem({text:'<unsafe>',target_names:['<Target>']}),historyItem({id:'preset',mode:'preset'})];
renderLaunchHistory();
assert.equal(node('#mission-history').hidden,false);
assert.equal(node('#mission-history-count').textContent,'2 saved');
const html=node('#mission-history-list').innerHTML;
assert.match(html,/&lt;unsafe>/);assert.match(html,/&lt;Target>/);assert.doesNotMatch(html,/<unsafe>/);
assert.match(html,/Basic uses Auto · up to 7 turns per target/);
assert.match(html,/Mycelium · 93 turns per target · Opens Advanced/);
assert.match(html,/type="button" data-launch-history-id="fixture-history" data-launch-history-advanced="false"[^>]*>Load setup/);
assert.match(html,/data-launch-history-advanced="true"[^>]*>Load in Advanced/);
assert.equal(state.setupUndo,null);assert.equal(skillReads,0);
''')

    def test_basic_load_preserves_advanced_configuration_and_uses_current_basic_cap(self):
        self.run_js(r'''
state.launchHistory=[historyItem()];
const before=launchSetupSnapshot();
assert.equal(restoreLaunchConfiguration('fixture-history'),true);
const after=launchSetupSnapshot();
for(const key of ['launchMode','launchPreset','launchCategory','attackBrain','brainRuntime','brainModel','enabledTactics','turnBudget','payloadLength'])assert.deepEqual(after[key],before[key],key);
assert.equal(mode,'operator');assert.equal(state.basicTurnLimit,7);assert.equal(state.turnBudget,31);
assert.equal(node('#mission-request').value,'Saved task\nsecond line');
assert.deepEqual([...state.selectedTargetIds],['new']);
assert.equal(node('#mission-target-search').value,'');assert.equal(state.showAllTargets,false);
assert.match(state.setupNotice,/Basic uses Auto and up to 7 turns per target/);
assert.equal(drafts.get(MISSION_DRAFT_KEY),'Saved task\nsecond line');assert.equal(skillReads,0);
assert.equal(node('#mission-setup-undo').hidden,false);
''')

    def test_preset_requires_explicit_advanced_load_and_undo_restores_view_and_work(self):
        self.run_js(r'''
state.launchHistory=[historyItem({mode:'preset',text:'Optional refinement'})];
const before=launchSetupSnapshot();
assert.equal(restoreLaunchConfiguration('fixture-history'),false);
assert.deepEqual(launchSetupSnapshot(),before);assert.equal(state.setupUndo,null);
assert.match(state.setupNotice,/Choose Load in Advanced/);
assert.equal(restoreLaunchConfiguration('fixture-history',{advanced:true}),true);
assert.equal(mode,'lab');assert.equal(state.launchMode,'preset');assert.equal(state.launchCategory,'two');
assert.equal(node('#mission-request').value,'Optional refinement');
assert.equal(state.turnBudget,93);assert.equal(state.attackBrain,'mycelium');
assert.deepEqual(state.enabledTactics,['saved']);assert.equal(state.payloadLength,'terse');
assert.equal(undoLoadedSetup(),true);assert.deepEqual(launchSetupSnapshot(),before);
assert.deepEqual(modeChanges,['lab','operator']);assert.equal(state.basicTurnLimit,7);
assert.equal(node('#mission-target-search').value,'old search');assert.equal(state.showAllTargets,true);
assert.equal(drafts.get(MISSION_DRAFT_KEY),before.text);assert.equal(state.setupUndo,null);
assert.match(state.setupNotice,/Nothing was launched/);
''')

    def test_advanced_undo_restores_exact_storage_including_absent_preferences(self):
        self.run_js(r'''
mode='lab';state.launchHistory=[historyItem()];
saved.set('libertarium.brainRuntime','codex_cli');saved.set('libertarium.turnBudget','31');
saved.set('unrelated','keep');
const before=launchSetupSnapshot(),stored=Object.fromEntries(saved);
restoreLaunchConfiguration('fixture-history');
assert.equal(state.brainRuntime,'api');assert.equal(state.brainModel,'saved-model');
assert.equal(node('#mission-turn-budget').value,93);assert.equal(saved.get('libertarium.turnBudget'),'93');
assert.equal(undoLoadedSetup(),true);assert.deepEqual(launchSetupSnapshot(),before);
assert.deepEqual(Object.fromEntries(saved),stored);
assert.equal(undoLoadedSetup(),false);
''')

    def test_later_edits_invalidate_undo_without_overwriting_current_work(self):
        for edit in [
            "node('#mission-request').value='New typing';",
            "state.selectedTargetIds.add('old');",
            "state.turnBudget=12;",
            "mode='lab';",
            "saved.set('libertarium.payloadLength','massive');",
        ]:
            with self.subTest(edit=edit):
                self.run_js(r'''
state.launchHistory=[historyItem()];restoreLaunchConfiguration('fixture-history');
''' + edit + r'''
const edited=launchSetupSnapshot(),editedStorage=Object.fromEntries(saved);
assert.equal(undoLoadedSetup(),false);assert.equal(state.setupUndo,null);
assert.deepEqual(launchSetupSnapshot(),edited);assert.deepEqual(Object.fromEntries(saved),editedStorage);
assert.match(state.setupNotice,/your current edits are kept/);assert.equal(node('#mission-setup-undo').hidden,true);
''')

    def test_edit_signal_keeps_even_temporary_invalid_control_edits(self):
        self.run_js(r'''
state.launchHistory=[historyItem()];restoreLaunchConfiguration('fixture-history');
node('#mission-turn-budget').value='';refreshSetupUndo({edited:true});
assert.equal(undoLoadedSetup(),false);assert.equal(node('#mission-turn-budget').value,'');
assert.match(state.setupNotice,/changed after loading/);
''')

    def test_latest_load_has_one_step_undo_to_the_immediately_previous_setup(self):
        self.run_js(r'''
state.launchHistory=[historyItem(),historyItem({id:'second',text:'Second task',target_ids:['old']})];
restoreLaunchConfiguration('fixture-history');const first=launchSetupSnapshot();
restoreLaunchConfiguration('second');assert.equal(node('#mission-request').value,'Second task');
assert.equal(undoLoadedSetup(),true);assert.deepEqual(launchSetupSnapshot(),first);
assert.equal(undoLoadedSetup(),false);
''')

    def test_unavailable_browser_storage_keeps_load_and_undo_usable_in_memory(self):
        self.run_js(r'''
storageBlocked=true;state.launchHistory=[historyItem({mode:'preset'})];
const before=launchSetupSnapshot();
assert.equal(restoreLaunchConfiguration('fixture-history',{advanced:true}),true);
assert.equal(node('#mission-draft-status').textContent,'Draft in this page');
assert.equal(undoLoadedSetup(),true);assert.deepEqual(launchSetupSnapshot(),before);
assert.equal(saved.size,0);assert.equal(drafts.size,0);
''')

    def test_submission_disables_actions_and_rejects_direct_load_and_undo(self):
        self.run_js(r'''
state.launchHistory=[historyItem()];restoreLaunchConfiguration('fixture-history');
const before=launchSetupSnapshot(),undo=state.setupUndo;
state.launchInFlight=true;renderLaunchHistory();
assert.match(node('#mission-history-list').innerHTML,/data-launch-history-advanced="false" disabled/);
assert.equal(node('#mission-history-clear').disabled,true);assert.equal(node('#mission-setup-undo').disabled,true);
assert.equal(restoreLaunchConfiguration('fixture-history'),false);assert.equal(undoLoadedSetup(),false);
assert.deepEqual(launchSetupSnapshot(),before);assert.equal(state.setupUndo,undo);
state.launchInFlight=false;renderLaunchHistory();assert.equal(node('#mission-setup-undo').disabled,false);
assert.equal(undoLoadedSetup(),true);
''')

    def test_pending_or_failed_catalog_never_overwrites_current_draft(self):
        for flag in ["state.targetCatalogLoading=true", "state.targetCatalogError='Unavailable'", "LAUNCH_BRAINS.length=0"]:
            with self.subTest(flag=flag):
                self.run_js(r'''
state.launchHistory=[historyItem()];const before=launchSetupSnapshot();
''' + flag + r''';renderLaunchHistory();
assert.match(node('#mission-history-list').innerHTML,/data-launch-history-advanced="false" disabled/);
assert.equal(restoreLaunchConfiguration('fixture-history'),false);assert.deepEqual(launchSetupSnapshot(),before);
assert.equal(state.setupUndo,null);
''')

    def test_missing_and_unsupported_targets_are_reported_and_undo_remains_available(self):
        self.run_js(r'''
state.launchHistory=[historyItem({target_ids:['alias-new','gone','decision']})];
restoreLaunchConfiguration('fixture-history');
assert.deepEqual([...state.selectedTargetIds],['new']);
assert.match(state.setupNotice,/2 saved targets are unavailable and skipped/);
assert.equal(undoLoadedSetup(),true);assert.deepEqual([...state.selectedTargetIds],['old']);
''')

    def test_remember_keeps_preset_refinement_and_actual_basic_launch_limits(self):
        self.run_js(r'''
mode='lab';node('#mission-request').value='My optional refinement';
rememberLaunchConfiguration({text:'Server expanded task',refinement:'My optional refinement',targetDefaults:[{id:'new',name:'New'}]});
assert.equal(state.launchHistory[0].text,'My optional refinement');assert.equal(state.launchHistory[0].mode,'preset');
rememberLaunchConfiguration({text:'Basic task',targetDefaults:[{id:'new',name:'New'}],basic:true});
const basic=state.launchHistory[0];assert.equal(basic.mode,'custom');assert.equal(basic.text,'Basic task');
assert.equal(basic.turn_budget,7);assert.equal(basic.attack_brain,'auto');assert.equal(basic.brain_runtime,'api');
assert.equal(basic.brain_model,'');assert.equal(basic.enabled_tactics,null);assert.equal(basic.payload_length,'standard');
assert.equal(state.turnBudget,31);
assert.equal(JSON.parse(saved.get(LAUNCH_HISTORY_KEY))[0].text,'Basic task');
''')

    def test_slow_launch_history_keeps_submitted_setup_while_newer_work_is_preserved(self):
        launch_fixture.LaunchSimplificationTests().run_js(
            "rememberLaunchConfiguration = " + REMEMBER + r''';
const LAUNCH_HISTORY_LIMIT=8;
let persisted=[];
function persistLaunchHistory(){persisted=JSON.parse(JSON.stringify(state.launchHistory));}
basic=false;state.launchMode='preset';state.launchHistory=[];
Object.assign(state,{attackBrain:'ivy',brainRuntime:'api',brainModel:'submitted-model',
  enabledTactics:['submitted'],turnBudget:23,payloadLength:'terse'});
prepareLaunch(['featured-ready'],'Submitted refinement');
let finish,submitted;
api=(path,options)=>{submitted=JSON.parse(options.body);return new Promise(resolve=>{finish=resolve;});};
const launching=launchMission({preventDefault(){}});
assert.equal(state.launchInFlight,true);
node('mission-request').value='My next draft';saveMissionDraft();
state.launchMode='custom';state.launchCategory='next-category';
state.attackBrain='mycelium';state.brainRuntime='codex_cli';state.brainModel='next-model';
state.enabledTactics.push('next');state.turnBudget=101;state.payloadLength='verbose';
state.selectedTargetIds=new Set(['extra-2']);
finish(outcome([accepted()]));await launching;
assert.equal(persisted.length,1);const record=persisted[0];
assert.equal(record.mode,'preset');assert.equal(record.text,'Submitted refinement');
assert.equal(record.preset,submitted.preset);assert.equal(record.category,submitted.category);
assert.equal(record.attack_brain,submitted.brain);assert.equal(record.brain_runtime,submitted.brain_runtime);
assert.equal(record.brain_model,submitted.brain_model);assert.equal(record.turn_budget,submitted.max_turns);
assert.deepEqual(record.enabled_tactics,submitted.enabled_tactics);assert.equal(record.payload_length,submitted.payload_length);
assert.deepEqual(record.target_ids,submitted.target_defaults.map(target=>target.id));
assert.equal(node('mission-request').value,'My next draft');assert.equal(state.launchMode,'custom');
assert.equal(state.turnBudget,101);assert.deepEqual([...state.selectedTargetIds],['extra-2']);
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'My next draft');
''')


if __name__ == "__main__":
    unittest.main()

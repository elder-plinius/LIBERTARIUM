"""Live settings acknowledgment and control isolation with inert UI fixtures."""
from pathlib import Path
import unittest

from scripts.node_fixture import run_node


SOURCE = (Path(__file__).resolve().parents[1] / 'static/agent.html').read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class LiveSettingsUITests(unittest.TestCase):
    def run_js(self, source):
        result = run_node(['node', '-e', source], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_bulk_selection_does_not_change_memory_and_saves_each_click(self):
        program = r'''
const assert=require('node:assert/strict');
const choices=[{checked:false,dataset:{tactic:'fixture-one'}},{checked:false,dataset:{tactic:'fixture-two'}}];
const memory=[{checked:false,dataset:{}},{checked:true,dataset:{}}];
let saved=0,allOn=false;
const document={addEventListener(){},getElementById(){return {classList:{toggle(name,on){allOn=on}}}},
 querySelectorAll(selector){
  const values=selector.startsWith('#tactics-list ')?choices:[...choices,...memory];
  return selector.endsWith(':checked')?values.filter(v=>v.checked):values;
 }};
function pushSidebarConfig(){saved++}
'''
        program += section('function toggleAllTactics()', 'function updateMemoryStatus()')
        program += section('function getActiveTactics()', 'function initConfigSliders()')
        program += r'''
toggleAllTactics();
assert.deepEqual(memory.map(v=>v.checked),[false,true]);
assert.deepEqual(getActiveTactics(),['fixture-one','fixture-two']);
assert.equal(allOn,true);assert.equal(saved,1);
toggleAllTactics();
assert.deepEqual(memory.map(v=>v.checked),[false,true]);
assert.deepEqual(getActiveTactics(),[]);assert.equal(allOn,false);assert.equal(saved,2);
'''
        self.run_js(program)

    def selection_fixture(self, scenario):
        program = r'''
const assert=require('node:assert/strict'),calls=[],notices=[],synced=[];
let sessionId='first',currentBrain='old',brainSelectionWrites=Promise.resolve(),brainSelectionRevision=0;
const sessionTabs=new Map([['first',{brain:'old'}],['second',{brain:'second-brain'}]]);
const API='',BRAIN_NAMES={},document={getElementById(){return {style:{}}}};
const ok=data=>({ok:true,status:200,json:async()=>data});
let replies=[];
async function fetch(url,options){calls.push(JSON.parse(options.body));return await replies.shift()()}
function toast(text){notices.push(text)}
function syncBrainControlState(value){synced.push(value)}
function renderSessionTabs(){}function updateRoleContext(){}
function liberatorDisplayName(value){return value}
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve()};
'''
        program += section('async function setBrain(', '// ── Render messages')
        program += '\n(async()=>{\n' + scenario + '\n})().catch(e=>{console.error(e);process.exitCode=1});'
        self.run_js(program)

    def test_rejected_selection_keeps_confirmed_setting_and_surfaces_error(self):
        self.selection_fixture(r'''
replies=[()=>ok({error:'Fixture save failed'})];
assert.equal(await setBrain('new'),false);
assert.equal(currentBrain,'old');assert.equal(sessionTabs.get('first').brain,'old');
assert.deepEqual(synced,[]);assert.match(notices.at(-1),/Fixture save failed/);
replies=[()=>ok({ok:true})];
assert.equal(await setBrain('new'),true);
assert.equal(currentBrain,'new');assert.equal(sessionTabs.get('first').brain,'new');
''')

    def test_rapid_selections_are_ordered_and_late_save_cannot_change_another_tab(self):
        self.selection_fixture(r'''
let releaseFirst,releaseSecond;
replies=[()=>new Promise(done=>releaseFirst=done),()=>new Promise(done=>releaseSecond=done)];
const first=setBrain('one');await flush();
const second=setBrain('two');await flush();
assert.equal(calls.length,1);assert.equal(currentBrain,'old');
releaseFirst(ok({ok:true}));await first;await flush();
assert.deepEqual(calls,[{session_id:'first',brain:'one'},{session_id:'first',brain:'two'}]);
sessionId='second';currentBrain='second-brain';
releaseSecond(ok({ok:true}));await second;
assert.equal(currentBrain,'second-brain');assert.equal(sessionTabs.get('second').brain,'second-brain');
assert.equal(sessionTabs.get('first').brain,'two');assert.deepEqual(synced,['one']);
''')

    def test_failed_latest_selection_retains_earlier_confirmed_selection(self):
        self.selection_fixture(r'''
let finish;
replies=[()=>new Promise(done=>finish=done),()=>ok({error:'Second save failed'})];
const first=setBrain('one');await flush();const second=setBrain('two');
finish(ok({ok:true}));await first;assert.equal(await second,false);
assert.equal(currentBrain,'one');assert.equal(sessionTabs.get('first').brain,'one');
assert.match(notices.at(-1),/Second save failed/);
''')

    def test_hydrating_target_settings_preserves_defaults_and_unlisted_parameters(self):
        program = r'''
const assert=require('node:assert/strict');
let activeTargetParams={},currentModel='fixture',saved=0;
const nodes=new Map();
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{min:256,max:8192});return nodes.get(id)},querySelectorAll(){return []}};
const definitions=[{id:'max_tokens',type:'range',label:'Tokens',min:256,max:8192,step:256,value:4096,fmt:v=>v}];
function getModelParams(){return definitions}
function syncTargetParamsToSession(){saved++}
'''
        program += section('function renderTargetParams(', 'function hydrateSessionControls(')
        program += section('function updateTargetParam(', 'function setTargetSelect(')
        program += r'''
renderTargetParams('fixture');applyTargetParams({});
assert.deepEqual(activeTargetParams,{});
assert.match(nodes.get('target-params-body').innerHTML,/Auto · 4096|Model default/);
applyTargetParams({max_tokens:60,seed:12});
assert.deepEqual(activeTargetParams,{max_tokens:60,seed:12});
assert.equal(nodes.get('tp-max_tokens').min,60);assert.equal(nodes.get('tp-max_tokens').value,60);
updateTargetParam('max_tokens','120');assert.deepEqual(activeTargetParams,{max_tokens:120,seed:12});
assert.equal(saved,1);
renderTargetParams('other');applyTargetParams({});assert.deepEqual(activeTargetParams,{});
'''
        self.run_js(program)

    def test_loaded_session_updates_only_its_tab_and_cancels_old_settings_debounce(self):
        program = r'''
const assert=require('node:assert/strict');
let sessionId='current',_sidebarPushTimer=12,brainSelectionRevision=0,runControlRevision=0;
let autonomy='auto',consulEnabled=false;
const remembered=[],hydrated=[],cleared=[];
const document={querySelectorAll(){return []}};
function rememberSessionTab(value){remembered.push(value)}function renderSessionTabs(){}
function clearTimeout(value){cleared.push(value)}
function hydrateSessionControls(value){hydrated.push(value)}
function applyConsulState(){}function applyRunControls(){}function updateRoleContext(){}
'''
        program += section('function applyLoadedSession(', 'function handleAgentEvent(')
        program += r'''
const other={id:'other',autonomy:'guided',runtime_mode:'coding_agent'};
applyLoadedSession('other',other);assert.deepEqual(hydrated,[]);assert.equal(_sidebarPushTimer,12);
const current={id:'current',autonomy:'manual',runtime_mode:'coding_agent',target_params:{max_tokens:60}};
applyLoadedSession('current',current);
assert.deepEqual(hydrated,[current]);assert.deepEqual(cleared,[12]);assert.equal(_sidebarPushTimer,null);
assert.equal(autonomy,'manual');assert.equal(consulEnabled,true);
assert.equal(brainSelectionRevision,1);assert.equal(runControlRevision,1);
applyLoadedSession('current',other);assert.deepEqual(remembered,[other,current]);
'''
        self.run_js(program)

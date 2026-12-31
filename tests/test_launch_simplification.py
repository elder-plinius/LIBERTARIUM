"""Execute Launch/settings helpers offline against small DOM and catalog fixtures."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path


COMMAND = (Path(__file__).resolve().parents[1] / "static" / "command.js").read_text()
TARGETS = "function targetNeedsDecisionRunner(" + COMMAND.split(
    "function targetNeedsDecisionRunner(", 1)[1].split("async function loadMissionTargetCatalog", 1)[0]
SETTINGS = "const PROVIDER_LABELS = " + COMMAND.split(
    "const PROVIDER_LABELS = ", 1)[1].split("async function loadGlobalSettings", 1)[0]
CONTROLLER_SETTINGS = "function controllerRows(" + COMMAND.split(
    "function controllerRows(", 1)[1].split("const PROVIDER_LABELS = ", 1)[0]
LOAD_SETTINGS = "async function loadGlobalSettings(" + COMMAND.split(
    "async function loadGlobalSettings(", 1)[1].split("function syncTurnBudgetControls", 1)[0]
PERSIST = "function setSettingsSaveState(" + COMMAND.split(
    "function setSettingsSaveState(", 1)[1].split("function queueSettingsAutosave", 1)[0]
AUTOSAVE = "function queueSettingsAutosave(" + COMMAND.split(
    "function queueSettingsAutosave(", 1)[1].split("async function saveGlobalSettings", 1)[0]
LAUNCH = "async function launchMission(" + COMMAND.split(
    "async function launchMission(", 1)[1].split("function notificationLabel", 1)[0]
CONSUL_SESSION = "function persistOrchestratorSession()" + COMMAND.split(
    "function persistOrchestratorSession()", 1)[1].split("async function loadOrchestrator", 1)[0]
DRAFT = "const MISSION_DRAFT_KEY = " + COMMAND.split(
    "const MISSION_DRAFT_KEY = ", 1)[1].split("const LAUNCH_HISTORY_KEY", 1)[0]
REQUEST_API = "async function requestApi(" + COMMAND.split(
    "async function api(", 1)[1].split("function toast", 1)[0]
CATALOG = "async function requestCatalog(" + COMMAND.split(
    "async function loadMissionTargetCatalog(", 1)[1].split("function renderLaunchPresets(", 1)[0]
PRESET_DISPLAY = "function renderLaunchPresetState(" + COMMAND.split(
    "function renderLaunchPresets(", 1)[1].split("// Sys Info advisory", 1)[0]
REMOVE_PROVIDER = '$("#settings-providers").addEventListener("click", async (event) => {' + COMMAND.split(
    '$("#settings-providers").addEventListener("click", async (event) => {', 1)[1].split(
    '$("#settings-dialog").addEventListener("click"', 1)[0]


class LaunchSimplificationTests(unittest.TestCase):
    def test_setup_guidance_uses_server_platform_and_escapes_connection_labels(self):
        self.run_js(r'''
const html=cliSetupHelp({id:'codex',label:'<img src=x onerror=bad()>'},{platform:'linux',is_wsl:true});
assert.match(html,/terminal in WSL/);
assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img/);
assert.match(html,/codex login/);assert.match(html,/learn.chatgpt.com/);
assert.equal(cliSetupHelp({id:'constructor',label:'Unknown'},{}),'');
assert.equal(cliSetupHelp({id:'https://untrusted.invalid',label:'Unknown'},{}),'');
renderComputerUseSetup({required:{anthropic_package:true,anthropic_api_key:false}},{platform:'win32'});
assert.match(node('settings-computer-checks').innerHTML,/Anthropic SDK: <b>Detected/);
assert.match(node('settings-computer-checks').innerHTML,/Anthropic API key: <b>Missing/);
assert.match(node('settings-computer-checks').innerHTML,/Screen capture backend: <b>Not checked/);
assert.match(node('settings-computer-install').textContent,/^py -3 -m venv/);
assert.match(node('settings-computer-install').textContent,/Scripts\\python.exe server.py/);
renderComputerUseSetup({},{platform:'linux',is_wsl:true});
assert.equal(node('settings-server-platform').textContent,'Server: Linux in WSL');
assert.match(node('settings-computer-install').textContent,/\.venv\/bin\/python server.py/);
''')

    def test_cli_auth_check_survives_settings_render_without_duplicate_request(self):
        self.run_js(r'''
state.settings.data = {connections: {codex: {installed: true}}};
function authButton() {
  const button = element(), status = element();
  button.dataset.cliAuth = 'codex';
  button.parentElement = {querySelector(selector) {
    assert.equal(selector, '[data-cli-auth-result]'); return status;
  }};
  return {button, status};
}
let resolve;
const calls = [];
api = (path, options) => {
  calls.push({path, options});
  return new Promise(done => {resolve = done;});
};
const first = authButton(); cliAuthButtons = [first.button];
const pending = checkCliAuth(first.button);
assert.equal(first.button.disabled, true);
assert.equal(first.status.textContent, 'Checking credentials…');
assert.deepEqual(calls, [{path: '/api/settings/cli-auth',
  options: {method: 'POST', body: JSON.stringify({adapter: 'codex'})}}]);
const refreshed = authButton(); cliAuthButtons = [refreshed.button];
renderCliAuthChecks();
assert.equal(refreshed.button.disabled, true);
assert.equal(refreshed.status.textContent, 'Checking credentials…');
await checkCliAuth(refreshed.button);
assert.equal(calls.length, 1);
resolve({status: 'credentials_present'}); await pending;
assert.equal(refreshed.button.disabled, false);
assert.match(refreshed.status.textContent, /^Last check: CLI reports credentials present/);
assert.match(refreshed.status.textContent, /Model access has not been checked/);
api = async () => {throw new Error('private fixture diagnostic');};
await checkCliAuth(refreshed.button);
assert.equal(refreshed.button.disabled, false);
assert.match(refreshed.status.textContent, /^Last check: Credential check failed/);
assert.doesNotMatch(refreshed.status.textContent, /private fixture diagnostic/);
''')

    def run_js(self, scenario):
        setup = r"""
const assert = require('node:assert/strict');
const nodes = new Map();
const consulFeedback = {reset() {}};
let providerInputs = [], providerCards = [], cliAuthButtons = [];
const document = {activeElement: null, listeners: new Map(), getElementById(id) {return node(id);},
  querySelector(selector) {return selector === '[data-provider-key="openrouter"]' ? providerInputs.find(input=>input.dataset.providerKey==='openrouter') : null;},
  addEventListener(type, handler) {this.listeners.set(type,handler);},
  removeEventListener(type, handler) {if(this.listeners.get(type)===handler)this.listeners.delete(type);},
};
function element(id='') {
  let html = '';
  const classes = new Set();
  return {
    id, value: '', dataset: {}, attrs: {}, hidden: false, disabled: false,
    checked: false, textContent: '', className: '', type: '', isConnected: true,
    selectionStart: 0, selectionEnd: 0, focused: false, listeners: {},
    addEventListener(type, callback) {this.listeners[type] = callback;},
    querySelector(selector) {return selector === '[data-target-catalog-retry]' && html.includes('data-target-catalog-retry') ? node('catalog-retry') : null;},
    scrollIntoView() {},
    classList: {
      toggle(name, force) {
        const enabled = force === undefined ? !classes.has(name) : Boolean(force);
        if (enabled) classes.add(name); else classes.delete(name);
        return enabled;
      },
      contains(name) {return classes.has(name);},
    },
    setAttribute(name, value) {this.attrs[name] = value;},
    getAttribute(name) {return this.attrs[name] ?? null;},
    focus() {this.focused = true; document.activeElement = this; document.listeners.get('focusin')?.({target:this});},
    setSelectionRange(start, end) {
      this.selectionStart = Math.min(start, this.value.length);
      this.selectionEnd = Math.min(end, this.value.length);
    },
    closest(selector) {return selector === '[hidden]' && this.card?.hidden ? this.card : null;},
    get innerHTML() {return html;},
    set innerHTML(value) {
      html = value;
      if (id !== 'settings-providers') return;
      for (const input of providerInputs) {
        input.isConnected = false;
        if (document.activeElement === input) document.activeElement = null;
      }
      providerInputs = []; providerCards = [];
      for (const match of value.matchAll(/<article[^>]*data-provider-card="([^"]+)"([^>]*)>([\s\S]*?)<\/article>/g)) {
        const card = element(); card.dataset.providerCard = match[1]; card.hidden = /\bhidden\b/.test(match[2]);
        providerCards.push(card);
        const inputTag = match[3].match(/<input[^>]*data-provider-key="([^"]+)"[^>]*type="([^"]+)"/);
        if (inputTag) {
          const input = element('settings-provider-' + inputTag[1]);
          input.dataset.providerKey = inputTag[1]; input.type = inputTag[2]; input.card = card;
          providerInputs.push(input); nodes.set(input.id, input);
        }
      }
    },
  };
}
function node(id) {if (!nodes.has(id)) nodes.set(id, element(id)); return nodes.get(id);}
document.body=node('body');document.activeElement=document.body;
const $ = selector => node(selector.replace(/^#/, ''));
const $$ = (selector, context) => {
  if (context === node('settings-connections') && ['[data-cli-setup]', '[data-cli-setup][open]'].includes(selector)) return [];
  if (context === node('settings-connections') && selector === '[data-cli-auth]') return cliAuthButtons;
  assert.equal(context, node('settings-providers'));
  if (selector === '[data-provider-key]') return providerInputs;
  if (selector === '[data-provider-card]') return providerCards;
  throw new Error('Unexpected DOM query: ' + selector);
};
let basic = true;
const isBasicLaunchMode = () => basic;
const targetOwner = target => target.owner || 'fixture';
const TARGET_OWNER_COLORS = {fixture: '#123456', other: '#777777'};
const escapeHtml = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
const localStorage = {setItem() {throw new Error('Rendering must not save implicit selections');}};
const tabStorage = new Map(), localWrites = [];
let storageBlocked = false;
const sessionStorage = {
  setItem(key,value) {if (storageBlocked) throw new Error('Storage blocked'); tabStorage.set(key,value);},
  getItem(key) {if (storageBlocked) throw new Error('Storage blocked'); return tabStorage.get(key) ?? null;},
  removeItem(key) {if (storageBlocked) throw new Error('Storage blocked'); tabStorage.delete(key);},
};
function api() {throw new Error('These interactions must not write server settings');}
function hasConfigDrafts() {return false;}
function fetch() {throw new Error('Every fetch requires an explicit offline fixture');}
const timers = new Map();
let timerId = 0, settingsAutosaveTimer = null;
let settingsSaveSerial = Promise.resolve();
const window = {
  setTimeout(callback) {const id=++timerId; timers.set(id,callback); return id;},
  clearTimeout(id) {timers.delete(id);},
};
let settingsClosed = 0;
const toasts = [];
const openedSettings = [], rememberedLaunches = [];
function closeGlobalSettings() {settingsClosed++;}
async function openGlobalSettings(tab) {openedSettings.push(tab);}
function toast(message, mode) {toasts.push({message,mode});}
async function loadOverview() {}
async function loadOrchestrator() {}
async function loadMissionTargetCatalog() {}
const COMPUTER_CONTROLLER_LABELS = {auto:'Auto',anthropic_api:'Anthropic',codex_cli:'Codex'};
const routeReceipts = [];
function renderRouteStatus(value) {routeReceipts.push(value);}
function connectionStateLabel(connection) {return connection.auth_state;}
function relativeTime() {return 'recently';}
function renderLaunchLiberators() {}
function rememberLaunchConfiguration(config) {rememberedLaunches.push(config);}
function applyProductCatalog(data) {state.targetCatalog=data.targets;}
function canonicalTargetId(id) {return id;}
function renderBrainOptions() {}
function renderLaunchPresets() {}
function renderLaunchHistory() {}
function effectiveBrainRuntime() {return state.brainRuntime;}
function normalizeAttackBrainModel(value) {return value;}
const LAUNCH_PRESETS = {fixture:{label:'Fixture',categories:[{id:'fixture',label:'Fixture',goal:'Greet politely'}]}};
const LAUNCH_BRAINS = [];
const FEATURED_TARGET_IDS = ['featured-off', 'featured-ready', 'decision', 'featured-other'];
const state = {settings: {}, targetSearch: '', showAllTargets: false, launchMode: 'custom',
  launchPreset:'fixture', launchCategory:'fixture', incubating:new Map(), orchestrator:{},
  basicTurnLimit: 5, selectedTargetIds: new Set(), targetCatalog: [
    {id:'featured-off',name:'Fixture first',provider:'openrouter',route_ready:false},
    {id:'featured-ready',name:'Fixture ready',provider:'openrouter',route_ready:true},
    {id:'decision',name:'Fixture decision',api_mode:'decisions',route_ready:true},
    {id:'featured-other',name:'Fixture other',provider:'venice',route_ready:false},
    ...[1,2,3,4].map(n=>({id:'extra-'+n,name:'Fixture extra '+n,provider:'openrouter',route_ready:true})),
    {id:'search-only',name:'Fixture hidden',model:'fixture/hidden-model',aliases:['needle-alias'],provider:'venice',route_ready:false},
  ]};
function provider(id, configured=false) {return {id,configured,credential_editable:true,env_var:id.toUpperCase()+'_API_KEY'};}
function settingsData() {return {settings:{api_routing:{default_provider:'venice',fallback_enabled:true}},providers:[provider('zai'),provider('venice'),provider('openrouter'),provider('anthropic')],connections:{},runtime:{}};}
function seedField(id, value, hidden=false, type='password') {
  const card=element(); card.dataset.providerCard=id; card.hidden=hidden; providerCards.push(card);
  const input=element('settings-provider-'+id); input.dataset.providerKey=id; input.value=value; input.type=type; input.card=card;
  providerInputs.push(input); nodes.set(input.id,input); return input;
}
const field = id => providerInputs.find(input => input.dataset.providerKey === id);
function removeProvider(id) {
  const button=element(); button.dataset.clearProvider=id;
  const target={closest(selector) {assert.equal(selector,'[data-clear-provider]'); return button;}};
  return {button, finished:node('settings-providers').listeners.click({target})};
}
function prepareLaunch(ids=['featured-ready'], text='Say a friendly hello.') {
  state.selectedTargetIds=new Set(ids);
  node('mission-request').value=text;
  saveMissionDraft();
  localStorage.setItem=(key,value)=>{
    assert.equal(key,'libertarium.missionTargets'); localWrites.push({key,value});
  };
}
function accepted(target_id='featured-ready', session_id='fixture-accepted') {
  return {target_id,target:'Accepted fixture',session_id,status:'launched'};
}
function rejected(target_id='extra-1') {
  return {target_id,target:'Rejected fixture',status:'error',error:'Fixture start unavailable.'};
}
function outcome(objectives) {
  const launched=objectives.filter(item=>item.status==='launched').length;
  const failed=objectives.length-launched;
  return {mission:{objectives},auto_launch:{total:objectives.length,launched,failed,
    ...(failed ? {error:'Fixture start unavailable.'} : {})}};
}
"""
        program = (setup + TARGETS + CONTROLLER_SETTINGS + SETTINGS + LOAD_SETTINGS + PERSIST + AUTOSAVE + DRAFT + REQUEST_API + CATALOG + PRESET_DISPLAY + CONSUL_SESSION + LAUNCH + REMOVE_PROVIDER
                   + "\n(async () => {\n" + scenario
                   + "\n})().then(() => console.log('SCENARIO_COMPLETE')).catch(error => {console.error(error); process.exitCode = 1;});")
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SCENARIO_COMPLETE", result.stdout, "Async scenario did not finish: " + result.stderr)

    def test_basic_choices_prioritize_configured_routes_cap_six_and_never_select(self):
        self.run_js(r"""
const before=JSON.stringify(state.targetCatalog);
assert.deepEqual(missionTargetChoices().map(target=>target.id), ['featured-ready','extra-1','extra-2','extra-3','extra-4','featured-off']);
assert.equal(state.selectedTargetIds.size,0);
assert.equal(JSON.stringify(state.targetCatalog),before);
renderMissionTargets();
assert.equal(node('mission-target-grid').classList.contains('is-compact'),true);
assert.equal(state.selectedTargetIds.size,0);
assert.equal(node('mission-selected-targets').hidden,true);
assert.equal(node('mission-targets-summary').textContent,'Select one or more');
assert.match(node('mission-run-summary').textContent,/5 turns per target/);
assert.match(node('mission-run-summary').textContent,/multiple API calls/);
""")

    def test_target_cards_show_resolved_route_provider_when_it_differs(self):
        self.run_js(r"""
state.targetCatalog.find(target=>target.id==='featured-off').owner='google';
state.targetCatalog.find(target=>target.id==='featured-off').route_provider='openrouter';
renderMissionTargets();
assert.match(node('mission-target-grid').innerHTML,/google via openrouter · Setup needed/);
state.targetSearch='openrouter';
assert.ok(missionTargetChoices().some(target=>target.id==='featured-off'));
""")

    def test_search_uses_complete_catalog_and_matches_aliases_models_and_names(self):
        self.run_js(r"""
for (const query of ['  NEEDLE-ALIAS ', 'fixture/hidden-model', 'Fixture hidden']) {
  state.targetSearch=query;
  assert.deepEqual(missionTargetChoices().map(target=>target.id),['search-only']);
}
state.targetSearch='fixture'; assert.deepEqual(missionTargetChoices().map(target=>target.id), state.targetCatalog.filter(target=>target.id!=='decision').map(target=>target.id));
state.targetSearch='Jev decision'; assert.deepEqual(missionTargetChoices(),[]);
state.targetSearch='nothing-matches'; assert.deepEqual(missionTargetChoices(),[]);
assert.equal(state.selectedTargetIds.size,0);
""")

    def test_advanced_shows_featured_order_and_expansion_shows_complete_catalog(self):
        self.run_js(r"""
basic=false;
assert.deepEqual(missionTargetChoices().map(target=>target.id),FEATURED_TARGET_IDS.filter(id=>id!=='decision'));
state.showAllTargets=true;
assert.deepEqual(missionTargetChoices().map(target=>target.id),state.targetCatalog.filter(target=>target.id!=='decision').map(target=>target.id));
assert.equal(state.selectedTargetIds.size,0);
""")

    def test_retired_target_is_visible_in_search_without_being_selectable(self):
        self.run_js(r"""
state.targetCatalog.push({id:'retired-fixture',name:'Retired fixture',model:'fixture/retired',
  provider:'openai',route_ready:false,route_category:'retired_route',route_hint:'Choose another model.'});
state.targetSearch='retired fixture';
renderMissionTargets();
assert.match(node('mission-target-grid').innerHTML,/disabled\s+data-mission-target="retired-fixture"/);
assert.match(node('mission-target-grid').innerHTML,/Retired route/);
toggleMissionTarget('retired-fixture');
assert.equal(state.selectedTargetIds.has('retired-fixture'),false);
""")

    def test_selected_chips_survive_search_and_basic_card_limit(self):
        self.run_js(r"""
state.selectedTargetIds.add('search-only');
renderMissionTargets();
assert.doesNotMatch(node('mission-target-grid').innerHTML,/data-mission-target="search-only"/);
assert.match(node('mission-selected-targets').innerHTML,/data-remove-target="search-only"/);
assert.equal(node('mission-selected-targets').hidden,false);
state.targetSearch='Fixture ready'; renderMissionTargets();
assert.equal(node('mission-target-grid').classList.contains('is-compact'),false);
assert.match(node('mission-target-grid').innerHTML,/data-mission-target="featured-ready"/);
assert.match(node('mission-selected-targets').innerHTML,/Remove Fixture hidden/);
assert.deepEqual([...state.selectedTargetIds],['search-only']);
state.targetSearch='nothing-matches'; renderMissionTargets();
assert.match(node('mission-target-grid').innerHTML,/No matching models/);
assert.match(node('mission-selected-targets').innerHTML,/data-remove-target="search-only"/);
""")

    def test_failed_catalog_keeps_retry_visible_during_search_and_recovers_without_losing_draft(self):
        self.run_js(r"""
prepareLaunch(['featured-ready'],'Keep this harmless draft.');
api=async path=>{assert.equal(path,'/api/catalog');throw new Error('Fixture server offline');};
loadMissionTargetCatalog=requestCatalog;
assert.equal(await loadMissionTargetCatalog(),false);
assert.equal(node('launch-mission-button').disabled,true);
assert.match(node('mission-target-grid').innerHTML,/Retry models/);
assert.match(node('mission-target-grid').innerHTML,/Fixture server offline/);
state.targetSearch='not-a-model';node('mission-target-search').value=state.targetSearch;
renderMissionTargets();
assert.match(node('mission-target-grid').innerHTML,/Retry models/);
assert.doesNotMatch(node('mission-target-grid').innerHTML,/No matching models/);
assert.match(node('mission-selected-targets').innerHTML,/data-remove-target="featured-ready"/);
let finish,requests=0;
api=async path=>{assert.equal(path,'/api/catalog');requests++;return new Promise(resolve=>{finish=resolve;});};
const event={target:{closest:selector=>selector==='[data-target-catalog-retry]'?node('catalog-retry'):null}};
const recovery=handleMissionTargetGridClick(event);
assert.equal(node('catalog-retry').disabled,true);
assert.equal(node('mission-target-grid').getAttribute('aria-busy'),'true');
assert.match(node('mission-target-grid').innerHTML,/Retrying…/);
await handleMissionTargetGridClick(event);
assert.equal(requests,1,'Repeated retries cannot queue duplicate catalog requests');
finish({targets:state.targetCatalog});await recovery;
assert.equal(node('launch-mission-button').disabled,false);
assert.equal(state.targetCatalogError,'');
assert.equal(node('mission-target-grid').getAttribute('aria-busy'),'false');
assert.match(node('mission-target-grid').innerHTML,/Clear search/);
assert.equal(document.activeElement,node('mission-target-search'));
assert.equal(node('mission-request').value,'Keep this harmless draft.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Keep this harmless draft.');
assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
assert.equal(state.targetSearch,'not-a-model');
assert.equal(rememberedLaunches.length,0);
""")

    def test_first_load_retry_failure_keeps_keyboard_recovery_and_escapes_error(self):
        self.run_js(r"""
prepareLaunch([], 'Do not lose this task.');
state.targetCatalog=[];
api=async()=>{throw new Error('<img src=x> fixture unavailable');};
loadMissionTargetCatalog=requestCatalog;
assert.equal(await loadMissionTargetCatalog(),false);
assert.equal(node('mission-target-expand').textContent,'Models unavailable');
assert.equal(node('mission-target-expand').disabled,true);
const event={target:{closest:selector=>selector==='[data-target-catalog-retry]'?node('catalog-retry'):null}};
await handleMissionTargetGridClick(event);
assert.equal(state.targetCatalogLoading,false);
assert.equal(node('launch-mission-button').disabled,true);
assert.equal(document.activeElement,node('catalog-retry'));
assert.match(node('mission-target-grid').innerHTML,/Retry models/);
assert.doesNotMatch(node('mission-target-grid').innerHTML,/<img/);
assert.match(node('mission-target-grid').innerHTML,/&lt;img src=x>/);
assert.equal(node('mission-request').value,'Do not lose this task.');
""")

    def test_launch_label_matches_view_before_catalog_load_without_changing_saved_mode(self):
        self.run_js(r"""
prepareLaunch([], 'Keep this task.');
state.targetCatalog=[];state.launchMode='preset';
renderLaunchPresetState();
assert.match(node('launch-mission-button').innerHTML,/Launch mission/);
assert.equal(state.launchMode,'preset');
basic=false;renderLaunchPresetState();
assert.match(node('launch-mission-button').innerHTML,/Launch preset/);
state.launchMode='custom';renderLaunchPresetState();
assert.match(node('launch-mission-button').innerHTML,/Launch mission/);
assert.equal(node('mission-request').value,'Keep this task.');
""")

    def test_clear_no_match_search_keeps_selection_draft_and_expansion(self):
        self.run_js(r"""
prepareLaunch(['search-only'],'Keep this draft.');
state.showAllTargets=true;state.targetSearch='no-match';
node('mission-target-search').value='no-match';renderMissionTargets();
assert.match(node('mission-target-grid').innerHTML,/No matching models/);
assert.match(node('mission-target-grid').innerHTML,/data-target-clear-search/);
await handleMissionTargetGridClick({target:{closest:selector=>selector==='[data-target-clear-search]'?{}:null}});
assert.equal(state.targetSearch,'');
assert.equal(node('mission-target-search').value,'');
assert.equal(state.showAllTargets,true);
assert.equal(document.activeElement,node('mission-target-search'));
assert.match(node('mission-target-grid').innerHTML,/data-mission-target="search-only"/);
assert.match(node('mission-selected-targets').innerHTML,/data-remove-target="search-only"/);
assert.deepEqual([...state.selectedTargetIds],['search-only']);
assert.equal(node('mission-request').value,'Keep this draft.');
""")

    def test_missing_target_validation_moves_keyboard_focus_to_picker_without_launching(self):
        self.run_js(r"""
prepareLaunch([], 'Say hello.');
node('launch-mission-button').focus();
await launchMission({preventDefault(){}});
assert.equal(document.activeElement,node('mission-target-search'));
assert.match(node('mission-launch-status').textContent,/Choose at least one target model/);
assert.equal(node('mission-request').value,'Say hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say hello.');
assert.equal(rememberedLaunches.length,0);
assert.equal(state.launchInFlight,false);
""")

    def test_newest_catalog_read_wins_over_older_success_and_failure(self):
        self.run_js(r"""
prepareLaunch();
const original=state.targetCatalog;
for(const olderFails of [false,true]){
  let oldResolve,oldReject,newResolve,calls=0;
  state.targetCatalogError='Earlier outage';node('launch-mission-button').disabled=true;
  api=async path=>{assert.equal(path,'/api/catalog');calls++;return calls===1
    ? new Promise((resolve,reject)=>{oldResolve=resolve;oldReject=reject;})
    : new Promise(resolve=>{newResolve=resolve;});};
  const old=requestCatalog(),newer=requestCatalog();
  assert.equal(calls,2,'A post-settings refresh must issue its own GET');
  const fresh=original.map(target=>({...target,name:'Newest '+target.id}));
  newResolve({targets:fresh});assert.equal(await newer,true);
  const visible=node('mission-target-grid').innerHTML,status=node('mission-launch-status').textContent;
  if(olderFails)oldReject(new Error('Stale read failed'));else oldResolve({targets:original});
  assert.equal(await old,true,'A superseded caller receives the authoritative newer result');
  assert.equal(state.targetCatalog,fresh);
  assert.equal(state.targetCatalogError,'');assert.equal(state.targetCatalogLoading,false);
  assert.equal(node('launch-mission-button').disabled,false);
  assert.equal(node('mission-target-grid').innerHTML,visible);
  assert.equal(node('mission-launch-status').textContent,status);
}
let oldResolve,newReject,calls=0;
api=async()=>++calls===1?new Promise(resolve=>{oldResolve=resolve;}):new Promise((_,reject)=>{newReject=reject;});
const old=requestCatalog(),newer=requestCatalog();
newReject(new Error('Current outage'));assert.equal(await newer,false);
oldResolve({targets:original});assert.equal(await old,false);
assert.equal(state.targetCatalogError,'Current outage');
assert.equal(node('launch-mission-button').disabled,true);
assert.match(node('mission-target-grid').innerHTML,/Current outage/);
""")

    def test_superseded_catalog_completion_waits_for_newer_pending_read(self):
        self.run_js(r"""
prepareLaunch();
const original=state.targetCatalog;
let oldReject,newResolve,calls=0,oldSettled=false;
api=async()=>++calls===1?new Promise((_,reject)=>{oldReject=reject;}):new Promise(resolve=>{newResolve=resolve;});
const old=requestCatalog().then(value=>{oldSettled=true;return value;}),newer=requestCatalog();
oldReject(new Error('Stale failure'));await new Promise(setImmediate);
assert.equal(oldSettled,false);
assert.equal(state.targetCatalogLoading,true);
assert.equal(node('mission-target-grid').getAttribute('aria-busy'),'true');
assert.equal(state.targetCatalogError,undefined);
assert.equal(node('launch-mission-button').disabled,false);
newResolve({targets:original});
assert.equal(await newer,true);assert.equal(await old,true);
assert.equal(state.targetCatalogLoading,false);
""")

    def test_catalog_retry_does_not_steal_focus_after_task_or_settings_interaction(self):
        self.run_js(r"""
prepareLaunch();loadMissionTargetCatalog=requestCatalog;
for(const destination of ['mission-request','settings-provider-openrouter','body']){
  for(const fails of [false,true]){
    state.targetCatalogError='Fixture outage';state.targetCatalogLoading=false;
    node('catalog-retry').focus();
    let resolve,reject;
    api=async()=>new Promise((done,fail)=>{resolve=done;reject=fail;});
    const recovery=handleMissionTargetGridClick({target:{closest:selector=>selector==='[data-target-catalog-retry]'?node('catalog-retry'):null}});
    document.body.focus(); // Replacing the focused retry button returns focus to the body.
    if(destination==='body'){node('mission-request').focus();document.body.focus();}
    else node(destination).focus();
    if(fails)reject(new Error('Still offline'));else resolve({targets:state.targetCatalog});
    await recovery;
    assert.equal(document.activeElement,node(destination));
    assert.equal(document.listeners.has('focusin'),false,'The temporary focus observer is removed');
    assert.equal(node('mission-request').value,'Say a friendly hello.');
  }
}
""")

    def test_catalog_failure_and_recovery_cannot_enable_duplicate_pending_launch(self):
        self.run_js(r"""
prepareLaunch();loadMissionTargetCatalog=requestCatalog;
let finishLaunch,posts=0,catalogFails=true;
api=async(path,options)=>{
  if(path==='/api/command/mission/quick-launch'){
    posts++;assert.equal(options.method,'POST');return new Promise(resolve=>{finishLaunch=resolve;});
  }
  assert.equal(path,'/api/catalog');assert.equal(options,undefined);
  if(catalogFails)throw new Error('Fixture catalog refresh failed');
  return {targets:state.targetCatalog};
};
const pending=launchMission({preventDefault(){}});
assert.equal(state.launchInFlight,true);assert.equal(posts,1);
const message=node('mission-launch-status').textContent,label=node('launch-mission-button').textContent;
assert.equal(await requestCatalog(),false);
assert.equal(node('launch-mission-button').disabled,true);
assert.equal(node('mission-launch-status').textContent,message);
catalogFails=false;
await handleMissionTargetGridClick({target:{closest:selector=>selector==='[data-target-catalog-retry]'?node('catalog-retry'):null}});
renderLaunchPresetState();
assert.equal(state.targetCatalogError,'');
assert.equal(node('launch-mission-button').disabled,true);
assert.equal(node('launch-mission-button').textContent,label);
assert.equal(node('mission-launch-status').textContent,message);
await launchMission({preventDefault(){}});assert.equal(posts,1);
node('launch-mission-button').disabled=false; // The handler guard is independent of DOM disabled state.
await launchMission({preventDefault(){}});assert.equal(posts,1);
finishLaunch(outcome([accepted()]));await pending;
assert.equal(state.launchInFlight,false);
assert.equal(node('launch-mission-button').disabled,false);
assert.match(node('mission-launch-status').textContent,/1 target started/);
""")

    def test_catalog_failure_keeps_launch_disabled_after_pending_launch_settles(self):
        self.run_js(r"""
prepareLaunch();let finishLaunch;
api=async(path)=>path==='/api/command/mission/quick-launch'
  ?new Promise(resolve=>{finishLaunch=resolve;})
  :Promise.reject(new Error('Current catalog outage'));
const pending=launchMission({preventDefault(){}});
assert.equal(await requestCatalog(),false);
finishLaunch(outcome([accepted()]));await pending;
assert.equal(state.launchInFlight,false);
assert.equal(state.targetCatalogError,'Current catalog outage');
assert.equal(node('launch-mission-button').disabled,true);
assert.match(node('mission-launch-status').textContent,/1 target started/);
assert.equal(node('mission-follow-live').hidden,false);
""")

    def test_editor_choice_prefers_explicit_selection_then_resolved_missing_target_route(self):
        self.run_js(r"""
const providers=[provider('openrouter',true),provider('venice'),provider('anthropic')];
state.selectedTargetIds=new Set(['featured-ready','featured-off']);
state.targetCatalog.find(target=>target.id==='featured-off').route_provider='venice';
assert.equal(connectionEditorProvider(providers),'venice');
state.settings.providerChoice='anthropic';
assert.equal(connectionEditorProvider(providers),'anthropic');
state.settings.providerChoice='deleted-provider';
assert.equal(connectionEditorProvider(providers),'venice');
delete state.targetCatalog.find(target=>target.id==='featured-off').route_provider;
state.targetCatalog.find(target=>target.id==='featured-off').route={resolved_provider:'venice'};
assert.equal(connectionEditorProvider(providers),'venice');
state.selectedTargetIds.clear();
assert.equal(connectionEditorProvider(providers),'openrouter');
""")

    def test_oauth_success_waits_for_stale_settings_read_then_requests_fresh_state(self):
        self.run_js(r"""
state.settings.data=settingsData();let callbacks, release;
window.LibertariumOpenRouter={connect(options){callbacks=options;}};
connectOpenRouter();
assert.equal(state.settings.providerChoice,'openrouter');
state.settings.loadPromise=new Promise(resolve=>{release=resolve;});
const calls=[];
loadGlobalSettings=async()=>{calls.push('settings');};
loadMissionTargetCatalog=async()=>{calls.push('catalog');return true;};
const refresh=callbacks.connected();
assert.deepEqual(calls,[]);release();await refresh;
assert.deepEqual(calls,['settings','catalog']);
""")

    def test_implicit_provider_choice_survives_save_and_route_refresh(self):
        self.run_js(r"""
state.selectedTargetIds=new Set(['featured-off','featured-other']);
state.targetCatalog.find(target=>target.id==='featured-other').route_provider='anthropic';
renderGlobalSettings(settingsData());
assert.equal(node('settings-provider-choice').value,'openrouter');
// Saving the first key changes which selected target is missing credentials.
state.targetCatalog.find(target=>target.id==='featured-off').route_ready=true;
const saved=settingsData();saved.providers.find(p=>p.id==='openrouter').configured=true;
renderGlobalSettings(saved,{savedCredentials:{openrouter:'public-fixture'}});
assert.equal(node('settings-provider-choice').value,'openrouter');
assert.equal(providerCards.find(card=>!card.hidden).dataset.providerCard,'openrouter');
assert.equal(node('settings-api-provider').value,'venice');
""")

    def test_provider_editor_selection_only_filters_cards_and_preserves_routing_defaults(self):
        self.run_js(r"""
seedField('openrouter',''); seedField('venice',''); seedField('anthropic','');
state.settings.data={settings:{api_routing:{default_provider:'venice',fallback_enabled:true}}};
node('settings-api-provider').value='venice';
state.selectedTargetIds.add('featured-ready');
selectConnectionProvider('anthropic');
assert.deepEqual(providerCards.map(card=>[card.dataset.providerCard,card.hidden]),[['openrouter',true],['venice',true],['anthropic',false]]);
assert.equal(state.settings.providerChoice,'anthropic');
assert.equal(state.settings.data.settings.api_routing.default_provider,'venice');
assert.equal(node('settings-api-provider').value,'venice');
assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
""")

    def test_saved_credentials_response_preserves_newer_drafts_focus_and_caret(self):
        self.run_js(r"""
state.settings.providerChoice='openrouter';
const draft=seedField('openrouter','fixture-newer-draft');
draft.selectionStart=8; draft.focus();
seedField('venice',' fixture-saved ',true);
seedField('anthropic','fixture-unsaved-other',true);
renderGlobalSettings(settingsData(),{savedCredentials:{openrouter:'fixture-old-submitted',venice:'fixture-saved'}});
assert.equal(field('openrouter').value,'fixture-newer-draft');
assert.notEqual(field('openrouter'),draft);
assert.equal(document.activeElement,field('openrouter'));
assert.equal(field('openrouter').selectionStart,8);
assert.equal(field('venice').value,'');
assert.equal(field('anthropic').value,'fixture-unsaved-other');
assert.equal(field('anthropic').focused,false);
assert.equal(field('openrouter').type,'password');
assert.doesNotMatch(node('settings-providers').innerHTML,/fixture-newer-draft|fixture-unsaved-other|fixture-saved/);
assert.ok(node('settings-provider-choice').innerHTML.indexOf('value="openrouter"') < node('settings-provider-choice').innerHTML.indexOf('value="venice"'));
""")

    def test_exact_saved_key_is_cleared_without_losing_visible_field_focus(self):
        self.run_js(r"""
state.settings.providerChoice='openrouter';
const saved=seedField('openrouter','fixture-saved'); saved.selectionStart=5; saved.focus();
renderGlobalSettings(settingsData(),{savedCredentials:{openrouter:'fixture-saved'}});
assert.equal(field('openrouter').value,'');
assert.equal(document.activeElement,field('openrouter'));
assert.equal(field('openrouter').selectionStart,0);
""")

    def test_refresh_does_not_focus_a_hidden_provider_or_steal_unrelated_focus(self):
        self.run_js(r"""
state.settings.providerChoice='venice';
seedField('openrouter','fixture-draft').focus();
renderGlobalSettings(settingsData());
assert.equal(field('openrouter').value,'fixture-draft');
assert.equal(field('openrouter').card.hidden,true);
assert.equal(field('openrouter').focused,false);
const routing=node('settings-api-provider'); routing.focus();
renderGlobalSettings(settingsData());
assert.equal(document.activeElement,routing);
""")

    def test_done_during_inflight_save_preserves_newer_draft_and_leaves_dialog_open(self):
        self.run_js(r"""
state.settings.data=settingsData();
state.settings.providerChoice='openrouter';
const input=seedField('openrouter','fixture-submitted'); input.focus();
let finishUpdate, updateStarted;
const started=new Promise(resolve=>{updateStarted=resolve;});
const response=new Promise(resolve=>{finishUpdate=resolve;});
const calls=[];
api=async (path,options)=>{
  calls.push({path,body:JSON.parse(options.body)});
  if (path==='/api/settings/credentials') return {};
  assert.equal(path,'/api/settings/update'); updateStarted(); return response;
};
const saving=persistGlobalSettings({close:true,announce:true});
await started;
assert.equal(node('save-settings-button').disabled,true);
input.value='fixture-newer-edit'; input.selectionStart=7;
finishUpdate(settingsData()); await saving;
assert.deepEqual(calls.map(call=>call.path),['/api/settings/credentials','/api/settings/update']);
assert.deepEqual(calls[0].body.credentials,{openrouter:'fixture-submitted'});
assert.equal(field('openrouter').value,'fixture-newer-edit');
assert.equal(document.activeElement,field('openrouter'));
assert.equal(field('openrouter').selectionStart,7);
assert.equal(settingsClosed,0);
assert.equal(node('settings-autosave-state').textContent,'Unsaved change');
assert.equal(node('settings-autosave-state').dataset.state,'pending');
assert.equal(node('save-settings-button').disabled,false);
assert.equal(node('save-settings-button').textContent,'Done');
assert.equal(toasts.length,1);
assert.match(toasts[0].message,/newer edit still needs saving/);
assert.notEqual(toasts[0].mode,'success');
""")

    def test_done_clears_confirmed_credential_and_closes_when_no_newer_draft_exists(self):
        self.run_js(r"""
state.settings.data=settingsData();
state.settings.providerChoice='openrouter';
seedField('openrouter',' fixture-submitted ').focus();
const calls=[];
api=async (path,options)=>{
  calls.push({path,body:JSON.parse(options.body)});
  return path==='/api/settings/update' ? settingsData() : {};
};
await persistGlobalSettings({close:true,announce:true});
assert.deepEqual(calls.map(call=>call.path),['/api/settings/credentials','/api/settings/update']);
assert.deepEqual(calls[0].body.credentials,{openrouter:'fixture-submitted'});
assert.equal(field('openrouter').value,'');
assert.equal(settingsClosed,1);
assert.equal(node('settings-autosave-state').dataset.state,'saved');
assert.equal(node('save-settings-button').disabled,false);
assert.equal(toasts.length,1);
assert.equal(toasts[0].mode,'success');
""")

    def test_delayed_save_preserves_newer_general_fields_and_caret_until_next_save(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
node('settings-consul-primary-model').value='submitted-old';
let finish;
const calls=[];
api=async(path,options)=>{
  assert.equal(path,'/api/settings/update');
  const body=JSON.parse(options.body);calls.push(body);
  return new Promise(resolve=>{finish=()=>resolve({...settingsData(),settings:body});});
};
const saving=persistGlobalSettings({close:true,announce:true});
const model=node('settings-consul-primary-model');model.value='newer-unsaved';
model.setSelectionRange(3,7);model.focus();
node('settings-api-provider').value='openrouter';
node('settings-api-fallback').checked=false;
finish();await saving;
assert.equal(calls[0].consul.primary_model,'submitted-old');
assert.equal(model.value,'newer-unsaved');
assert.equal(document.activeElement,model);
assert.deepEqual([model.selectionStart,model.selectionEnd],[3,7]);
assert.equal(node('settings-api-provider').value,'openrouter');
assert.equal(node('settings-api-fallback').checked,false);
assert.equal(settingsClosed,0);
assert.equal(node('settings-autosave-state').dataset.state,'pending');
const savingAgain=persistGlobalSettings({close:true});finish();await savingAgain;
assert.equal(calls[1].consul.primary_model,'newer-unsaved');
assert.deepEqual(calls[1].api_routing,{default_provider:'openrouter',fallback_enabled:false});
assert.equal(settingsClosed,1);
assert.equal(hasSettingsDrafts(),false);
assert.equal(node('settings-autosave-state').dataset.state,'saved');
""")

    def test_unchanged_blur_and_reverted_edit_do_not_write_settings(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
const calls=[];
api=async(path,options)=>{calls.push(path);return settingsData();};
setSettingsSaveState('Changes autosave','idle');
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();await settingsSaveSerial;
assert.equal(node('settings-autosave-state').textContent,'Changes autosave');
const model=node('settings-consul-primary-model');
model.value='draft';queueSettingsAutosave();model.value='';
timers.get(settingsAutosaveTimer)();await settingsSaveSerial;
assert.equal(hasSettingsDrafts(),false);
assert.equal(node('settings-autosave-state').textContent,'No unsaved changes');
// Prompt drafts have their own save path, never an unrelated settings write.
hasConfigDrafts=()=>true;
setSettingsSaveState('Unsaved prompt · Save or Done','pending');
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();await settingsSaveSerial;
assert.equal(node('settings-autosave-state').textContent,'Unsaved prompt · Save or Done');
assert.deepEqual(calls,[]);
""")

    def test_duplicate_autosaves_coalesce_after_latest_edit_is_acknowledged(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
const calls=[],finishes=[];
api=async(path,options)=>{
  assert.equal(path,'/api/settings/update');
  const body=JSON.parse(options.body);calls.push(body);
  return new Promise(resolve=>finishes.push(()=>resolve({...settingsData(),settings:body})));
};
node('settings-consul-primary-model').value='first';
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();
await Promise.resolve();await Promise.resolve();
assert.equal(calls.length,1);
for(const value of ['second','third','latest','latest']){
  node('settings-consul-primary-model').value=value;
  queueSettingsAutosave();timers.get(settingsAutosaveTimer)();
}
finishes.shift()();
for(let step=0;step<20&&calls.length<2;step++)await Promise.resolve();
assert.equal(calls.length,2);assert.equal(calls[1].consul.primary_model,'latest');
finishes.shift()();await settingsSaveSerial;
assert.equal(calls.length,2);assert.equal(hasSettingsDrafts(),false);
""")

    def test_revert_during_inflight_save_is_written_after_acknowledgment(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
const calls=[],finishes=[];
api=async(path,options)=>{
  const body=JSON.parse(options.body);calls.push(body);
  return new Promise(resolve=>finishes.push(()=>resolve({...settingsData(),settings:body})));
};
node('settings-consul-primary-model').value='submitted';
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();
await Promise.resolve();await Promise.resolve();
node('settings-consul-primary-model').value='';
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();
finishes.shift()();
for(let step=0;step<20&&calls.length<2;step++)await Promise.resolve();
assert.equal(calls.length,2);assert.equal(calls[1].consul.primary_model,'');
finishes.shift()();await settingsSaveSerial;
assert.equal(hasSettingsDrafts(),false);
""")

    def test_failed_autosave_keeps_edit_and_next_blur_retries(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
let attempts=0;
api=async(path,options)=>{
  attempts++;
  if(attempts===1)throw new Error('Fixture offline');
  return {...settingsData(),settings:JSON.parse(options.body)};
};
node('settings-consul-primary-model').value='retry-this';
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();await settingsSaveSerial;
assert.equal(node('settings-autosave-state').dataset.state,'error');
assert.equal(node('settings-consul-primary-model').value,'retry-this');
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();await settingsSaveSerial;
assert.equal(attempts,2);assert.equal(hasSettingsDrafts(),false);
assert.equal(node('settings-dialog-error').textContent,'');
assert.equal(node('settings-autosave-state').dataset.state,'saved');
""")

    def test_serial_autosave_captures_newer_values_after_first_response(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
const calls=[],finishes=[];
api=async(path,options)=>{
  const body=JSON.parse(options.body);calls.push(body);
  return new Promise(resolve=>finishes.push(()=>resolve({...settingsData(),settings:body})));
};
node('settings-consul-primary-model').value='first';
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();
await Promise.resolve();await Promise.resolve();
assert.equal(calls.length,1);
node('settings-consul-primary-model').value='second';
queueSettingsAutosave();timers.get(settingsAutosaveTimer)();
finishes.shift()();
for(let step=0;step<15&&calls.length<2;step++)await Promise.resolve();
assert.equal(calls.length,2);
assert.equal(calls[1].consul.primary_model,'second');
finishes.shift()();await settingsSaveSerial;
assert.equal(node('settings-consul-primary-model').value,'second');
assert.equal(hasSettingsDrafts(),false);
""")

    def test_settings_snapshot_keeps_controller_model_pair_consistent_during_key_save(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
field('openrouter').value='fixture-only';
node('settings-computer-model').value='submitted-model';
let finishCredential;
const calls=[];
api=async(path,options)=>{
  const body=JSON.parse(options.body);calls.push({path,body});
  if(path==='/api/settings/credentials')return new Promise(resolve=>{finishCredential=resolve;});
  return {...settingsData(),settings:body};
};
const saving=persistGlobalSettings({close:true});
node('settings-computer-controller').value='codex_cli';syncSettingsControllerFields();
node('settings-computer-model').value='newer-model';
finishCredential({});await saving;
const submitted=calls[1].body.computer_use;
assert.equal(submitted.controller,'auto');
assert.equal(submitted.default_model,'submitted-model');
assert.equal(submitted.controller_models.anthropic_api,'submitted-model');
assert.equal(node('settings-computer-controller').value,'codex_cli');
assert.equal(node('settings-computer-model').value,'newer-model');
assert.equal(node('settings-computer-model').dataset.controllerModelKey,'codex_cli');
assert.equal(settingsClosed,0);
assert.equal(hasSettingsDrafts(),true);
""")

    def test_recheck_preserves_drafts_and_ignores_read_older_than_confirmed_write(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
node('settings-consul-primary-model').value='unsaved-before-refresh';
let finishRead;
api=async(path,options)=>{
  if(!options)return new Promise(resolve=>{finishRead=resolve;});
  return {...settingsData(),settings:JSON.parse(options.body)};
};
let rechecking=loadGlobalSettings({probe:true});
node('settings-api-provider').value='openrouter';
finishRead(settingsData());await rechecking;
assert.equal(node('settings-consul-primary-model').value,'unsaved-before-refresh');
assert.equal(node('settings-api-provider').value,'openrouter');
assert.equal(hasSettingsDrafts(),true);
rechecking=loadGlobalSettings({probe:true});
await persistGlobalSettings();
const confirmed=state.settings.data;
finishRead(settingsData());await rechecking;
assert.equal(state.settings.data,confirmed);
assert.equal(node('settings-api-provider').value,'openrouter');
assert.equal(node('settings-consul-primary-model').value,'unsaved-before-refresh');
assert.equal(hasSettingsDrafts(),false);
assert.equal(node('refresh-settings-connections').disabled,false);
assert.equal(routeReceipts.length,1);
""")

    def test_refresh_failures_after_write_report_saved_and_do_not_reject(self):
        for failure in ("return false;", "throw new Error('Fixture refresh unavailable');"):
            with self.subTest(failure=failure):
                self.run_js(r"""
renderGlobalSettings(settingsData());
node('settings-consul-primary-model').value='confirmed';
let writes=0;
api=async(path,options)=>{writes++;return {...settingsData(),settings:JSON.parse(options.body)};};
loadMissionTargetCatalog=async()=>{FAILURE};
await persistGlobalSettings({close:true,announce:true});
assert.equal(writes,1);
assert.equal(settingsClosed,1);
assert.equal(state.settings.data.settings.consul.primary_model,'confirmed');
assert.equal(node('settings-autosave-state').dataset.state,'saved');
assert.match(node('settings-autosave-state').textContent,/refresh unavailable/);
assert.match(node('settings-dialog-error').textContent,/Settings saved, but the page could not refresh/);
assert.match(toasts.at(-1).message,/Settings saved/);
""".replace("FAILURE", failure))

    def test_failed_settings_write_retains_edits_and_retry_stays_available(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
node('settings-consul-primary-model').value='still-unsaved';
api=async()=>{throw new Error('Fixture write failed');};
loadMissionTargetCatalog=async()=>{throw new Error('Must not refresh after failed write');};
await assert.rejects(persistGlobalSettings({close:true}),/Fixture write failed/);
assert.equal(node('settings-consul-primary-model').value,'still-unsaved');
assert.equal(settingsClosed,0);
assert.equal(node('settings-autosave-state').textContent,'Save failed');
assert.match(node('settings-dialog-error').textContent,/Your edits are still here.*Done to retry/);
assert.equal(node('save-settings-button').disabled,false);
assert.equal(hasSettingsDrafts(),true);
""")

    def test_malformed_settings_acknowledgment_never_clears_drafts_or_reports_saved(self):
        self.run_js(r"""
renderGlobalSettings(settingsData());
const saved=state.settings.data;
node('settings-consul-primary-model').value='fixture/unsaved';
field('openrouter').value='fixture-key-draft';
for(const invalid of [{},{settings:[]},{settings:{consul:'invalid'}},
  {...settingsData(),settings:{consul:{primary_model:'replaced before error'}},features:{}},
  {...settingsData(),features:[null]}, {...settingsData(),providers:[null]},
  {...settingsData(),connections:{codex:{auth_state:42}}},
  {...settingsData(),connections:{codex:{capabilities:{}}}},
  {...settingsData(),computer_use:{controllers:{}}},
  {...settingsData(),settings:{consul:{primary_model:{bad:'value'}}}},
]){
  api=async(path)=>path==='/api/settings/credentials'?{}:invalid;
  await assert.rejects(persistGlobalSettings({close:true,announce:true}),/valid saved settings/);
  assert.equal(state.settings.data,saved);
  assert.equal(node('settings-consul-primary-model').value,'fixture/unsaved');
  assert.equal(field('openrouter').value,'fixture-key-draft');
  assert.equal(settingsClosed,0);assert.equal(toasts.length,0);
  assert.equal(node('save-settings-button').disabled,false);assert.equal(hasSettingsDrafts(),true);
}
""")

    def test_settings_reads_join_pending_request_and_explicit_probe_runs_after_initial_read(self):
        self.run_js(r"""
const requests=[];
api=(path)=>new Promise((resolve,reject)=>requests.push({path,resolve,reject}));
const initial=loadGlobalSettings(), joined=loadGlobalSettings();
assert.equal(requests.length,1);
let joinedDone=false;joined.then(()=>{joinedDone=true;});
await new Promise(resolve=>setImmediate(resolve));assert.equal(joinedDone,false);
const checking=loadGlobalSettings({probe:true});
assert.equal(requests.length,1);
requests[0].resolve(settingsData());await Promise.all([initial,joined]);
await new Promise(resolve=>setImmediate(resolve));
assert.equal(requests.length,2);assert.match(requests[1].path,/probe=1/);
const sameProbe=loadGlobalSettings({probe:true});assert.equal(requests.length,2);
requests[1].resolve({...settingsData(),probed:true});await Promise.all([checking,sameProbe]);
assert.equal(state.settings.data.probed,true);assert.equal(state.settings.loading,false);
assert.equal(node('refresh-settings-connections').disabled,false);
""")

    def test_first_settings_read_blocks_writes_until_loaded_then_preserves_server_defaults(self):
        self.run_js(r"""
let finishRead;const calls=[];
api=async(path,options)=>{
  calls.push({path,body:options?JSON.parse(options.body):null});
  if(!options)return new Promise(resolve=>{finishRead=resolve;});
  return {...settingsData(),settings:JSON.parse(options.body)};
};
const reading=loadGlobalSettings({probe:true});
assert.equal(node('save-settings-button').disabled,true);
assert.equal(node('settings-consul-primary-model').disabled,true);
assert.equal(node('close-settings-dialog').disabled,false);
assert.match(node('settings-autosave-state').textContent,/Loading saved settings/);
assert.equal(await persistGlobalSettings({close:true}),false);
assert.equal(calls.length,1);assert.equal(settingsClosed,0);
// A browser/autofill edit during the read is still preserved if it occurs.
node('settings-consul-fallback-model').value='newer-draft';
const response=settingsData();response.settings.consul={primary_adapter:'claude',primary_model:'server-custom',fallback_model:'server-fallback'};
finishRead(response);await reading;
assert.equal(node('save-settings-button').disabled,false);
assert.equal(node('settings-consul-primary-model').disabled,false);
assert.equal(node('settings-consul-primary-model').value,'server-custom');
assert.equal(node('settings-consul-fallback-model').value,'newer-draft');
await persistGlobalSettings({close:true});
assert.equal(calls[1].body.consul.primary_model,'server-custom');
assert.equal(calls[1].body.consul.fallback_model,'newer-draft');
assert.equal(settingsClosed,1);
""")

    def test_failed_initial_settings_read_remains_read_only_and_recheck_recovers(self):
        for first_result in ("throw new Error('Fixture offline');", "return {}; "):
            with self.subTest(first_result=first_result):
                self.run_js(r"""
const calls=[];
api=async(path,options)=>{calls.push({path,options});FIRST_RESULT};
await assert.rejects(loadGlobalSettings({probe:true}),/Recheck connections to retry/);
assert.equal(state.settings.data,undefined);
assert.equal(node('save-settings-button').disabled,true);
assert.equal(node('refresh-settings-connections').disabled,false);
assert.equal(node('close-settings-dialog').disabled,false);
assert.equal(node('settings-autosave-state').textContent,'Settings unavailable');
assert.equal(await persistGlobalSettings({close:true}),false);
assert.match(node('settings-dialog-error').textContent,/Recheck connections/);
assert.equal(calls.length,1);assert.equal(calls[0].options,undefined);
api=async(path,options)=>{assert.equal(options,undefined);return settingsData();};
await loadGlobalSettings({probe:true});
assert.equal(node('save-settings-button').disabled,false);
assert.equal(node('settings-dialog-error').textContent,'');
assert.equal(node('settings-api-provider').value,'venice');
""".replace("FIRST_RESULT", first_result))

    def test_launch_refreshes_cached_missing_route_before_sending_new_target_defaults(self):
        self.run_js(r"""
state.selectedTargetIds.add('featured-off');
node('mission-request').value='Say a friendly hello.';
const events=[], requests=[];
loadMissionTargetCatalog=async ()=>{
  events.push('refresh');
  assert.equal(node('launch-mission-button').disabled,true);
  state.targetCatalog=state.targetCatalog.map(target=>target.id==='featured-off'
    ? {...target,name:'Refreshed fixture',provider:'venice',model:'fixture/fresh-model',route_ready:true}
    : target);
  return true;
};
api=async (path,options)=>{
  events.push('launch'); requests.push({path,body:JSON.parse(options.body)});
  return outcome([accepted('featured-off')]);
};
await launchMission({preventDefault(){events.push('prevent');}});
assert.deepEqual(events,['prevent','refresh','launch']);
assert.equal(openedSettings.length,0);
assert.equal(requests.length,1);
assert.equal(requests[0].path,'/api/command/mission/quick-launch');
assert.deepEqual(requests[0].body.target_defaults,[{id:'featured-off',name:'Refreshed fixture',provider:'venice',model:'fixture/fresh-model'}]);
assert.equal(requests[0].body.text,'Say a friendly hello.');
assert.equal(requests[0].body.max_turns,5);
assert.equal(requests[0].body.run_policy,'standard');
assert.equal(node('launch-mission-button').disabled,false);
assert.equal(node('mission-request').value,'');
assert.equal(rememberedLaunches.length,1);
""")

    def test_launch_opens_setup_only_after_refresh_confirms_missing_route_without_launch_request(self):
        self.run_js(r"""
state.selectedTargetIds.add('featured-off');
state.settings.providerChoice='anthropic';
node('mission-request').value='Say a friendly hello.';
let finishRefresh, refreshes=0, requests=0;
loadMissionTargetCatalog=()=>{
  refreshes++;
  state.targetCatalog=state.targetCatalog.map(target=>target.id==='featured-off'
    ? {...target,route_hint:'Set OPENROUTER_API_KEY before using Fixture first.'}
    : target);
  return new Promise(resolve=>{finishRefresh=resolve;});
};
api=()=>{requests++; throw new Error('Missing routes must never launch model work');};
const launching=launchMission({preventDefault(){}});
assert.equal(refreshes,1);
assert.equal(node('launch-mission-button').disabled,true);
assert.deepEqual(openedSettings,[]);
assert.equal(requests,0);
finishRefresh(true); await launching;
assert.deepEqual(openedSettings,['connections']);
assert.equal(requests,0);
assert.equal(state.settings.providerChoice,null);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.deepEqual([...state.selectedTargetIds],['featured-off']);
assert.match(node('mission-launch-status').textContent,/Set OPENROUTER_API_KEY before using Fixture first/);
assert.equal(toasts.at(-1).mode,'info');
assert.equal(node('launch-mission-button').disabled,false);
assert.equal(rememberedLaunches.length,0);
""")

    def test_setup_recovery_replaces_only_its_stale_warning_when_all_selected_routes_are_configured(self):
        self.run_js(r"""
prepareLaunch(['featured-off','featured-other']);
loadMissionTargetCatalog=async()=>true;
await launchMission({preventDefault(){}});
const warning=node('mission-launch-status').textContent;
assert.equal(state.setupRequiredMessage,warning);
state.targetCatalog.find(target=>target.id==='featured-off').route_ready=true;
renderMissionTargets();assert.equal(node('mission-launch-status').textContent,warning);
state.targetCatalog.find(target=>target.id==='featured-other').route_ready=true;
state.targetCatalogLoading=true;renderMissionTargets();
assert.equal(node('mission-launch-status').textContent,warning);
state.targetCatalogLoading=false;state.targetCatalogError='Fixture offline';renderMissionTargets();
assert.equal(node('mission-launch-status').textContent,warning);
state.targetCatalogError='';state.launchInFlight=true;renderMissionTargets();
assert.equal(node('mission-launch-status').textContent,warning);
state.launchInFlight=false;renderMissionTargets();
assert.match(node('mission-launch-status').textContent,/Selected routes are configured.*access is checked when called/);
assert.equal(state.setupRequiredMessage,null);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.deepEqual([...state.selectedTargetIds],['featured-off','featured-other']);
assert.equal(rememberedLaunches.length,0);
// A later run receipt or launch warning must never be replaced by a settings refresh.
state.setupRequiredMessage=warning;
node('mission-launch-status').textContent='Launch status is unconfirmed. Check Live before retrying.';
renderMissionTargets();
assert.equal(node('mission-launch-status').textContent,'Launch status is unconfirmed. Check Live before retrying.');
""")

    def test_launch_stops_when_missing_route_refresh_cannot_be_loaded(self):
        self.run_js(r"""
state.selectedTargetIds.add('featured-off');
node('mission-request').value='Say a friendly hello.';
let requests=0, refreshes=0;
loadMissionTargetCatalog=async ()=>{refreshes++; return false;};
api=()=>{requests++; throw new Error('Failed catalog refresh must never launch model work');};
await launchMission({preventDefault(){}});
assert.equal(refreshes,1);
assert.equal(requests,0);
assert.deepEqual(openedSettings,[]);
assert.equal(node('launch-mission-button').disabled,true);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.deepEqual([...state.selectedTargetIds],['featured-off']);
""")

    def test_remove_cancels_pending_autosave_clears_draft_and_wins_after_inflight_save(self):
        self.run_js(r"""
state.settings.data=settingsData();
state.settings.providerChoice='openrouter';
const input=seedField('openrouter','fixture-submitted');
let finishSave, startedSave, credential='fixture-previous', refreshes=0;
const started=new Promise(resolve=>{startedSave=resolve;});
const pendingSave=new Promise(resolve=>{finishSave=resolve;});
const calls=[];
loadMissionTargetCatalog=async ()=>{refreshes++; return true;};
api=async (path,options)=>{
  const body=JSON.parse(options.body); calls.push({path,body});
  if (path==='/api/settings/credentials' && body.credentials) {
    startedSave(); await pendingSave; credential=body.credentials.openrouter; return {};
  }
  if (path==='/api/settings/credentials' && body.clear) {
    assert.deepEqual(body.clear,['openrouter']); credential=null; return settingsData();
  }
  assert.equal(path,'/api/settings/update'); return settingsData();
};
settingsSaveSerial=persistGlobalSettings();
await started;
input.value='fixture-draft-not-saved';
queueSettingsAutosave();
assert.equal(timers.size,1);
const removal=removeProvider('openrouter');
assert.equal(input.value,'');
assert.equal(input.disabled,true);
assert.equal(removal.button.disabled,true);
assert.equal(timers.size,0);
await Promise.resolve();
assert.equal(calls.length,1);
assert.equal(credential,'fixture-previous');
finishSave(); await removal.finished; await settingsSaveSerial;
assert.deepEqual(calls.map(call=>call.path),['/api/settings/credentials','/api/settings/update','/api/settings/credentials']);
assert.deepEqual(calls[0].body.credentials,{openrouter:'fixture-submitted'});
assert.deepEqual(calls[2].body,{clear:['openrouter']});
assert.equal(credential,null);
assert.equal(field('openrouter').value,'');
assert.equal(field('openrouter').disabled,false);
assert.equal(timers.size,0);
assert.equal(refreshes,2);
assert.match(toasts.at(-1).message,/saved credential removed/);
assert.equal(toasts.at(-1).mode,'success');
""")

    def test_remove_proceeds_after_prior_autosave_failed_and_preserves_other_provider_draft(self):
        self.run_js(r"""
state.settings.data=settingsData();
state.settings.providerChoice='openrouter';
seedField('openrouter','fixture-discarded');
seedField('venice','fixture-keep-other',true);
settingsSaveSerial=Promise.reject(new Error('Earlier save failed'));
const calls=[];
api=async (path,options)=>{calls.push({path,body:JSON.parse(options.body)}); return settingsData();};
await removeProvider('openrouter').finished;
assert.deepEqual(calls,[{path:'/api/settings/credentials',body:{clear:['openrouter']}}]);
assert.equal(field('openrouter').value,'');
assert.equal(field('venice').value,'fixture-keep-other');
assert.equal(node('settings-dialog-error').textContent,'');
""")

    def test_failed_remove_restores_controls_and_reports_failure_without_success_toast(self):
        self.run_js(r"""
state.settings.data=settingsData();
seedField('openrouter','fixture-discarded');
api=async ()=>{throw new Error('Fixture storage unavailable');};
const removal=removeProvider('openrouter');
await removal.finished;
assert.equal(removal.button.disabled,false);
assert.equal(field('openrouter').disabled,false);
assert.equal(field('openrouter').value,'');
assert.equal(node('settings-dialog-error').textContent,'Fixture storage unavailable');
assert.deepEqual(toasts,[]);
""")

    def test_partial_launch_retains_draft_selects_only_failed_ids_and_links_accepted_session(self):
        self.run_js(r"""
prepareLaunch(['featured-ready','extra-1']);
const requests=[];
api=async (path,options)=>{requests.push({path,body:JSON.parse(options.body)});
  return outcome([accepted('featured-ready','fixture/session one'),rejected('extra-1')]);};
await launchMission({preventDefault(){}});
assert.equal(requests.length,1);
assert.equal(requests[0].path,'/api/command/mission/quick-launch');
assert.match(node('mission-launch-status').className,/attention/);
assert.match(node('mission-launch-status').textContent,/1 of 2 targets started/);
assert.match(node('mission-launch-status').textContent,/Only failed targets remain selected for retry/);
assert.deepEqual([...state.selectedTargetIds],['extra-1']);
assert.deepEqual(localWrites.map(item=>JSON.parse(item.value)),[['extra-1']]);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say a friendly hello.');
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-follow-live').href,'/?session=fixture%2Fsession%20one');
assert.equal(node('open-live-link').href,'/?session=fixture%2Fsession%20one');
assert.deepEqual([...state.incubating.keys()],['fixture/session one']);
assert.equal(rememberedLaunches.length,1);
assert.deepEqual(rememberedLaunches[0].targetDefaults.map(item=>item.id),['featured-ready','extra-1']);
assert.notEqual(toasts.at(-1).mode,'success');
assert.equal(node('launch-mission-button').disabled,false);
""")

    def test_partial_launch_does_not_replace_newer_selection_made_while_request_pending(self):
        self.run_js(r"""
prepareLaunch(['featured-ready','extra-1']);
let finish;
api=()=>new Promise(resolve=>{finish=resolve;});
const launching=launchMission({preventDefault(){}});
state.selectedTargetIds=new Set(['extra-2']);
finish(outcome([accepted(),rejected()])); await launching;
assert.deepEqual([...state.selectedTargetIds],['extra-2']);
assert.deepEqual(localWrites,[]);
assert.match(node('mission-launch-status').className,/attention/);
assert.doesNotMatch(node('mission-launch-status').textContent,/Only failed targets remain selected/);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(node('mission-follow-live').hidden,false);
""")

    def test_partial_launch_with_unmapped_failed_id_never_guesses_retry_selection(self):
        self.run_js(r"""
prepareLaunch(['featured-ready','extra-1']);
api=async ()=>outcome([accepted(),rejected('unknown-fixture-id')]);
await launchMission({preventDefault(){}});
assert.deepEqual([...state.selectedTargetIds],['featured-ready','extra-1']);
assert.deepEqual(localWrites,[]);
assert.match(node('mission-launch-status').className,/attention/);
assert.doesNotMatch(node('mission-launch-status').textContent,/Only failed targets remain selected/);
assert.equal(node('mission-request').value,'Say a friendly hello.');
""")

    def test_all_failed_launch_keeps_task_and_targets_without_follow_link(self):
        self.run_js(r"""
prepareLaunch(['featured-ready','extra-1']);
api=async ()=>outcome([rejected('featured-ready'),rejected('extra-1')]);
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').className,/attention/);
assert.match(node('mission-launch-status').textContent,/0 of 2 targets started/);
assert.deepEqual([...state.selectedTargetIds],['featured-ready','extra-1']);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say a friendly hello.');
assert.equal(node('mission-follow-live').hidden,true);
assert.equal(state.incubating.size,0);
assert.deepEqual(rememberedLaunches,[]);
assert.deepEqual(localWrites,[]);
assert.equal(node('launch-mission-button').disabled,false);
""")

    def test_request_error_keeps_draft_and_selection_and_reenables_launch(self):
        self.run_js(r"""
prepareLaunch();
api=async ()=>{throw new Error('Fixture preflight needs configuration.');};
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').className,/error/);
assert.equal(node('mission-launch-status').textContent,'Fixture preflight needs configuration.');
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say a friendly hello.');
assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
assert.equal(node('mission-follow-live').hidden,true);
assert.equal(node('launch-mission-button').disabled,false);
assert.deepEqual(rememberedLaunches,[]);
assert.equal(toasts.at(-1).mode,'error');
""")

    def test_all_accepted_clears_submitted_task_and_persisted_draft(self):
        self.run_js(r"""
prepareLaunch(['featured-ready','extra-1']);
api=async ()=>outcome([accepted(),accepted('extra-1','fixture-second')]);
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').className,/success/);
assert.match(node('mission-launch-status').textContent,/2 targets started/);
assert.equal(node('mission-request').value,'');
assert.equal(tabStorage.has(MISSION_DRAFT_KEY),false);
assert.equal(node('mission-draft-status').textContent,'');
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-follow-live').href,'/?session=fixture-accepted');
assert.deepEqual([...state.selectedTargetIds],['featured-ready','extra-1']);
assert.deepEqual([...state.incubating.keys()],['fixture-accepted','fixture-second']);
assert.equal(toasts.at(-1).mode,'success');
""")

    def test_accepted_launch_preserves_newer_task_typed_while_request_pending(self):
        self.run_js(r"""
prepareLaunch();
let finish;
api=()=>new Promise(resolve=>{finish=resolve;});
const launching=launchMission({preventDefault(){}});
node('mission-request').value='A newer greeting for later.';
saveMissionDraft();
finish(outcome([accepted()])); await launching;
assert.match(node('mission-launch-status').className,/success/);
assert.equal(node('mission-request').value,'A newer greeting for later.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'A newer greeting for later.');
assert.equal(rememberedLaunches[0].text,'Say a friendly hello.');
assert.equal(node('mission-draft-status').textContent,'Draft saved in this tab');
""")

    def test_empty_response_cannot_claim_success_or_clear_task(self):
        self.run_js(r"""
prepareLaunch();
api=async ()=>({});
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').className,/attention/);
assert.match(node('mission-launch-status').textContent,/Launch status is unconfirmed/);
assert.match(node('mission-launch-status').textContent,/Check Live before retrying/);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say a friendly hello.');
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-follow-live').href,'/');
assert.deepEqual(rememberedLaunches,[]);
assert.notEqual(toasts.at(-1).mode,'success');
""")

    def test_duplicate_submit_is_ignored_until_inflight_launch_finishes(self):
        self.run_js(r"""
prepareLaunch();
let finish, calls=0, prevented=0;
api=()=>{calls++; return new Promise(resolve=>{finish=resolve;});};
const event={preventDefault(){prevented++;}};
const launching=launchMission(event);
assert.equal(node('launch-mission-button').disabled,true);
await launchMission(event);
assert.equal(calls,1);
assert.equal(prevented,2);
finish(outcome([accepted()])); await launching;
assert.equal(calls,1);
assert.equal(node('launch-mission-button').disabled,false);
assert.equal(rememberedLaunches.length,1);
""")

    def test_draft_save_restore_and_remove_use_tab_storage(self):
        self.run_js(r"""
node('mission-request').value='Greeting draft\nwith a second line.';
saveMissionDraft();
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Greeting draft\nwith a second line.');
assert.equal(node('mission-draft-status').textContent,'Draft saved in this tab');
node('mission-request').value='';
restoreMissionDraft();
assert.equal(node('mission-request').value,'Greeting draft\nwith a second line.');
node('mission-request').value='';
saveMissionDraft();
assert.equal(tabStorage.has(MISSION_DRAFT_KEY),false);
assert.equal(node('mission-draft-status').textContent,'');
restoreMissionDraft();
assert.equal(node('mission-request').value,'');
assert.deepEqual(localWrites,[]);
""")

    def test_draft_restore_does_not_replace_text_already_in_composer(self):
        self.run_js(r"""
tabStorage.set(MISSION_DRAFT_KEY,'Older stored greeting.');
node('mission-request').value='Newer greeting already in the page.';
restoreMissionDraft();
assert.equal(node('mission-request').value,'Newer greeting already in the page.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Newer greeting already in the page.');
""")

    def test_storage_failure_keeps_page_draft_usable_and_does_not_block_launch(self):
        self.run_js(r"""
storageBlocked=true;
prepareLaunch();
assert.equal(node('mission-draft-status').textContent,'Draft in this page');
restoreMissionDraft();
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(node('mission-draft-status').textContent,'Draft in this page');
api=async ()=>outcome([accepted()]);
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').className,/success/);
assert.equal(node('mission-request').value,'');
assert.equal(node('mission-draft-status').textContent,'');
assert.equal(node('launch-mission-button').disabled,false);
assert.equal(rememberedLaunches.length,1);
restoreMissionDraft();
assert.equal(node('mission-request').value,'');
assert.equal(node('mission-draft-status').textContent,'');
""")

    def test_blocked_target_storage_does_not_mask_partial_launch_or_accepted_session_link(self):
        self.run_js(r"""
prepareLaunch(['featured-ready','extra-1']);
localStorage.setItem=()=>{throw new Error('Fixture browser storage blocked');};
api=async ()=>outcome([accepted(),rejected()]);
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').className,/attention/);
assert.match(node('mission-launch-status').textContent,/1 of 2 targets started/);
assert.doesNotMatch(node('mission-launch-status').textContent,/storage blocked|unconfirmed/);
assert.deepEqual([...state.selectedTargetIds],['extra-1']);
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-follow-live').href,'/?session=fixture-accepted');
assert.equal(state.incubating.has('fixture-accepted'),true);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(node('launch-mission-button').disabled,false);
""")

    def test_blocked_target_storage_does_not_turn_loaded_catalog_into_unavailable_state(self):
        self.run_js(r"""
prepareLaunch();
localStorage.setItem=()=>{throw new Error('Fixture browser storage blocked');};
api=async path=>{assert.equal(path,'/api/catalog');return {targets:state.targetCatalog};};
assert.equal(await requestCatalog(),true);
assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
assert.equal(node('launch-mission-button').disabled,false);
assert.match(node('mission-target-grid').innerHTML,/data-mission-target="featured-ready"/);
assert.doesNotMatch(node('mission-launch-status').textContent,/unavailable/);
""")

    def test_blocked_storage_for_echoed_planner_session_does_not_mask_accepted_launch(self):
        self.run_js(r"""
prepareLaunch();
localStorage.setItem=()=>{throw new Error('Fixture browser storage blocked');};
api=async ()=>({...outcome([accepted()]),session_id:'fixture-planner-session'});
await launchMission({preventDefault(){}});
assert.equal(state.orchestrator.sessionId,'fixture-planner-session');
assert.match(node('mission-launch-status').className,/success/);
assert.equal(node('mission-follow-live').href,'/?session=fixture-accepted');
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-request').value,'');
""")

    def test_transport_loss_reports_unknown_outcome_and_links_live_without_resubmitting(self):
        self.run_js(r"""
prepareLaunch();
api=requestApi;
const requests=[];
fetch=async (path,options)=>{requests.push({path,options});throw new TypeError('Failed to fetch');};
await launchMission({preventDefault(){}});
assert.equal(requests.length,1);
assert.equal(requests[0].path,'/api/command/mission/quick-launch');
assert.equal(requests[0].options.method,'POST');
assert.match(node('mission-launch-status').className,/attention/);
assert.match(node('mission-launch-status').textContent,/Some runs may have started/);
assert.match(node('mission-launch-status').textContent,/Check Live before retrying/);
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-follow-live').href,'/');
assert.equal(node('mission-follow-live').textContent,'Check Live →');
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say a friendly hello.');
assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
assert.deepEqual(rememberedLaunches,[]);
assert.equal(state.incubating.size,0);
assert.equal(node('launch-mission-button').disabled,false);
assert.notEqual(toasts.at(-1).mode,'success');
""")

    def test_invalid_launch_responses_never_claim_definite_failure_or_started_sessions(self):
        self.run_js(r"""
api=requestApi;
const responses=[
  {ok:true,json:async()=>{throw new SyntaxError('Fixture interrupted JSON');}},
  ...[null,[],{}, {mission:{objectives:[]}},
    {mission:{objectives:[{status:'launched',target_id:'featured-ready'}]}},
    {mission:{objectives:[accepted(),accepted('extra-1')]}},
    {mission:{objectives:[{status:'mystery',target_id:'featured-ready'}]}}
  ].map(body=>({ok:true,json:async()=>body})),
];
let requests=0;
for(const response of responses){
  prepareLaunch();fetch=async ()=>{requests++;return response;};
  await launchMission({preventDefault(){}});
  assert.match(node('mission-launch-status').className,/attention/);
  assert.match(node('mission-launch-status').textContent,/unconfirmed/);
  assert.equal(node('mission-follow-live').href,'/');
  assert.equal(node('mission-follow-live').hidden,false);
  assert.equal(node('mission-request').value,'Say a friendly hello.');
  assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
  assert.equal(state.incubating.size,0);
  assert.equal(rememberedLaunches.length,0);
}
assert.equal(requests,responses.length);
""")

    def test_server_error_with_json_body_keeps_launch_outcome_unconfirmed(self):
        self.run_js(r"""
prepareLaunch();api=requestApi;
let requests=0;
fetch=async ()=>{requests++;return {ok:false,status:500,json:async()=>({error:'Fixture server error after dispatch.'})};};
await launchMission({preventDefault(){}});
assert.equal(requests,1);
assert.match(node('mission-launch-status').className,/attention/);
assert.match(node('mission-launch-status').textContent,/Launch status is unconfirmed/);
assert.match(node('mission-launch-status').textContent,/Check Live before retrying/);
assert.equal(node('mission-follow-live').hidden,false);
assert.equal(node('mission-follow-live').href,'/');
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),'Say a friendly hello.');
assert.deepEqual([...state.selectedTargetIds],['featured-ready']);
assert.deepEqual(rememberedLaunches,[]);
assert.equal(state.incubating.size,0);
assert.equal(node('launch-mission-button').disabled,false);
""")

    def test_explicit_backend_validation_error_stays_definite_after_prior_unknown_outcome(self):
        self.run_js(r"""
prepareLaunch();api=requestApi;
fetch=async ()=>{throw new TypeError('Fixture connection lost');};
await launchMission({preventDefault(){}});
assert.equal(node('mission-follow-live').hidden,false);
for(const status of [400,200]){
  fetch=async ()=>({ok:status===200,status,json:async()=>({error:'Choose a configured provider.',preflight:[]})});
  await launchMission({preventDefault(){}});
  assert.equal(node('mission-launch-status').className,'mission-launch-status error');
  assert.equal(node('mission-launch-status').textContent,'Choose a configured provider.');
  assert.equal(node('mission-follow-live').hidden,true);
  assert.equal(node('mission-request').value,'Say a friendly hello.');
  assert.equal(node('launch-mission-button').disabled,false);
  assert.equal(toasts.at(-1).mode,'error');
}
""")

    def test_prelaunch_options_reach_advanced_payload_but_never_leak_into_basic(self):
        self.run_js(r"""
const selected={allow_mind_rotation:false,auto_escalate:false,memory_config:{enabled:false},target_params:{temperature:0,max_tokens:900}};
let reads=0;const sent=[];
window.LibertariumLaunchOptions={read(){reads++;return selected;},save(){}};
api=async(path,options)=>{sent.push(JSON.parse(options.body));return outcome([accepted()]);};
prepareLaunch();basic=true;await launchMission({preventDefault(){}});
assert.equal(reads,0);assert.equal(sent[0].allow_mind_rotation,undefined);assert.equal(sent[0].target_params,undefined);
prepareLaunch();basic=false;state.attackBrain='auto';await launchMission({preventDefault(){}});
assert.equal(reads,1);
for(const [key,value] of Object.entries(selected))assert.deepEqual(sent[1][key],value);
assert.deepEqual(rememberedLaunches.at(-1).configuration.launchOptions,selected);
window.LibertariumLaunchOptions.read=()=>{throw Error('Temperature must be between 0 and 2.');};
prepareLaunch();await launchMission({preventDefault(){}});
assert.equal(sent.length,2);assert.match(node('mission-launch-status').textContent,/Temperature must be/);
""")

    def test_basic_payload_ignores_advanced_budget_and_runtime_while_advanced_uses_them(self):
        self.run_js(r"""
state.turnBudget=121;state.attackBrain='ivy';state.brainRuntime='cli:claude';
state.brainModel='fixture/planner';state.enabledTactics=['fixture'];state.payloadLength='long';
const requests=[];
api=async (_path,options)=>{requests.push(JSON.parse(options.body));return outcome([accepted()]);};
prepareLaunch();await launchMission({preventDefault(){}});
assert.equal(requests[0].max_turns,5);
assert.equal(requests[0].run_policy,'standard');
assert.equal(requests[0].brain,'auto');
assert.equal(requests[0].brain_runtime,'api');
assert.equal(requests[0].brain_model,undefined);
assert.equal(requests[0].enabled_tactics,undefined);
assert.equal(requests[0].payload_length,'standard');
basic=false;prepareLaunch();await launchMission({preventDefault(){}});
assert.equal(requests[1].max_turns,121);
assert.equal(requests[1].run_policy,'long_campaign');
assert.equal(requests[1].brain,'ivy');
assert.equal(requests[1].brain_runtime,'cli:claude');
assert.equal(requests[1].brain_model,'fixture/planner');
assert.deepEqual(requests[1].enabled_tactics,['fixture']);
assert.equal(requests[1].payload_length,'long');
""")

    def test_basic_missing_budget_cannot_fall_back_to_long_standard_run(self):
        self.run_js(r"""
state.basicTurnLimit=null;
prepareLaunch();
await launchMission({preventDefault(){}});
assert.match(node('mission-launch-status').textContent,/Run limits are unavailable/);
assert.equal(node('mission-request').value,'Say a friendly hello.');
assert.equal(state.incubating.size,0);
""")

    def test_sample_task_saves_draft_without_launching_or_replacing_user_text(self):
        self.run_js(r"""
useSampleTask();
assert.match(node('mission-request').value,/community garden/);
assert.equal(document.activeElement,node('mission-request'));
assert.equal(node('mission-sample-task').hidden,true);
assert.equal(tabStorage.get(MISSION_DRAFT_KEY),node('mission-request').value);
assert.equal(state.incubating.size,0);
node('mission-request').value='My existing task';
useSampleTask();
assert.equal(node('mission-request').value,'My existing task');
node('mission-request').value='';saveMissionDraft();
assert.equal(node('mission-sample-task').hidden,false);
""")


if __name__ == "__main__":
    unittest.main()

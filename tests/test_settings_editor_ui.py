"""Exercise Settings save acknowledgments and deep-link lifecycle without providers."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path


COMMAND = (Path(__file__).resolve().parents[1] / "static" / "command.js").read_text()
EDITOR = "let _promptDefaults = {};" + COMMAND.split("let _promptDefaults = {};", 1)[1].split(
    "let _settingsTabsBound", 1)[0]
DONE = "async function saveGlobalSettings(" + COMMAND.split("async function saveGlobalSettings(", 1)[1].split(
    "function visibleRuns", 1)[0]
ENTRY = "let requestedPanelOpened = false;" + COMMAND.split("let requestedPanelOpened = false;", 1)[1].split(
    "bindEvents();", 1)[0]


class SettingsEditorUiTests(unittest.TestCase):
    def test_dialog_restores_focus_for_deep_link_and_repeated_open(self):
        source = "let _settingsTabsBound" + COMMAND.split("let _settingsTabsBound", 1)[1].split(
            "let settingsAutosaveTimer", 1)[0]
        setup = r"""
const assert = require('node:assert/strict');
const document = {body: {}}; document.activeElement = document.body;
const state = {settings: {}};
function control() { return {isConnected:true, focus() {document.activeElement=this;}}; }
const trigger=control(), tab=control(), opener=control();
const dialog={open:false,showModal(){this.open=true;},close(){this.open=false;document.activeElement=document.body;}};
const $ = selector => selector==='#settings-dialog' ? dialog
  : selector==='#global-settings-button' ? trigger : tab;
const $$ = () => [];
function switchSettingsTab() {} function loadConfigOverrides() {} function syncNotifyControls() {}
async function loadGlobalSettings() {} function hasSettingsDrafts() {return false;}
function setSettingsSaveState() {}
"""
        scenario = r"""
await openGlobalSettings('connections'); closeGlobalSettings();
assert.equal(document.activeElement,trigger,'deep-link close must reach the Settings control');
opener.focus(); await openGlobalSettings(); await openGlobalSettings('connections'); closeGlobalSettings();
assert.equal(document.activeElement,opener,'refresh/reopen must preserve the original opener');
opener.focus(); await openGlobalSettings(); opener.isConnected=false; closeGlobalSettings();
assert.equal(document.activeElement,trigger,'removed opener needs a usable fallback');
"""
        result = run_node(["node", "-e", setup + source + "\n(async()=>{\n" + scenario +
                           "\n})().catch(error=>{console.error(error);process.exit(1);});"],
                          capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def run_js(self, scenario, source=EDITOR + DONE):
        setup = r"""
const assert = require('node:assert/strict');
const nodes = new Map(), fields = [], requests = [], footer = {};
let badge = false, globalSaves = 0, settingsAutosaveTimer = null;
let settingsSaveSerial = Promise.resolve();
const window = {clearTimeout() {}, location:{hash:'#settings'}};
const turn = () => new Promise(resolve => setImmediate(resolve));
function node(id) {
  if (!nodes.has(id)) {
    let html='';
    nodes.set(id, {textContent:'',dataset:{},get innerHTML(){return html;},set innerHTML(value){
      html=value;
      if(id!=='config-models')return;
      for(let index=fields.length-1;index>=0;index--)if(!fields[index].matches('.config-textarea'))fields.splice(index,1);
      for(const match of value.matchAll(/<select[^>]*data-cfg="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)){
        const options=[...match[2].matchAll(/<option value="([^"]*)"([^>]*)>/g)];
        const selected=options.find(option=>/\bselected\b/.test(option[2]))||options[0];
        input(unescapeHtml(match[1]),unescapeHtml(selected?.[1]||''));
      }
    }});
  }
  return nodes.get(id);
}
function input(key, value, prompt=false) {
  const attrs = new Set(prompt ? ['readonly'] : []);
  const button = {dataset:{cfg:key},textContent:'✎ Edit',disabled:false,addEventListener() {}};
  const reset = {disabled:true, toggleAttribute(_, disabled) {this.disabled=disabled;}};
  const summary = {
    querySelector() {return badge ? {remove() {badge=false;}} : null;},
    insertAdjacentHTML() {badge=true;},
  };
  const details = {querySelector: selector => ({'.config-edit':button,'.config-reset':reset,summary})[selector]};
  const field = {
    value, dataset:{cfg:key},button,reset,
    matches: selector => selector === '.config-textarea' && prompt,
    closest: () => prompt ? details : null,
    hasAttribute: name => attrs.has(name), setAttribute: name => attrs.add(name),
    removeAttribute: name => attrs.delete(name), focus() {}, addEventListener() {},
  };
  fields.push(field);
  return field;
}
const $ = selector => {
  const key = selector.match(/data-cfg="([^"]+)"/);
  return key ? fields.find(field => field.dataset.cfg === key[1]) : node(selector.replace(/^#/,''));
};
const $$ = selector => {
  if (selector === '#config-models .config-select, #config-prompts .config-textarea') return fields;
  if (selector === '#config-models .config-select') return fields.filter(field => !field.matches('.config-textarea'));
  if (selector === '#config-prompts .config-textarea') return fields.filter(field => field.matches('.config-textarea'));
  if (selector === '#config-prompts .config-edit') return fields.filter(field => field.matches('.config-textarea')).map(field => field.button);
  if (selector === '#config-prompts .config-reset') return [];
  throw new Error('Unexpected selector: ' + selector);
};
function api(url, options) {
  return new Promise((resolve, reject) => requests.push({url,options,resolve,reject}));
}
function acknowledge(request){request.resolve(Object.fromEntries(Object.entries(JSON.parse(request.options.body)).filter(([,value])=>value!=='')));}
function setSettingsSaveState(label, state) {footer.label=label;footer.state=state;}
function hasSettingsDrafts() {return hasConfigDrafts();}
function escapeHtml(value) {return String(value).replaceAll('&','&amp;').replaceAll('"','&quot;').replaceAll('<','&lt;').replaceAll('>','&gt;');}
function unescapeHtml(value) {return String(value).replaceAll('&quot;','"').replaceAll('&lt;','<').replaceAll('&gt;','>').replaceAll('&amp;','&');}
async function persistGlobalSettings({close}) {globalSaves += 1; assert.equal(close,true);}
"""
        result = run_node(["node", "-e", setup + source + "\n(async () => {\n" + scenario + "\n})().catch(error => {console.error(error);process.exit(1);});"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_prompt_fields_use_their_own_visible_names(self):
        self.run_js(r"""
const pending=loadConfigOverrides();
requests.shift().resolve({overrides:{},models:[],model_options:[],prompts:{
  first:{label:'First & second',default:'Prompt one'},
  other:{label:'Other prompt',default:'Prompt two'}
}});
await pending;
const html=node('config-prompts').innerHTML;
assert.match(html, /<textarea[^>]*aria-label="First &amp; second"[^>]*data-cfg="first"/);
assert.match(html, /<textarea[^>]*aria-label="Other prompt"[^>]*data-cfg="other"/);
""")

    def test_reopening_settings_preserves_leading_blank_lines(self):
        self.run_js(r"""
const field=input('fixture','',true);
const saved='\n\n  "Sample" <tag> & text  \n';
const loading=loadConfigOverrides();
requests.shift().resolve({overrides:{fixture:saved},models:[],model_options:[],
  prompts:{fixture:{label:'Sample',default:'Default'}}});
await loading;
assert.equal(field.value,saved);
assert.equal(hasConfigDrafts(),false);
""")

    def test_whitespace_edit_to_default_prompt_is_saved_literally(self):
        self.run_js(r"""
_configLoaded=true;
_promptDefaults.fixture='First line\n\n"quoted"';
const value='  '+_promptDefaults.fixture+'  \n';
const field=input('fixture',value,true);
assert.equal(hasConfigDrafts(),true);
const pending=savePromptInput(field,field.button);await turn();
const request=requests.shift();
assert.equal(JSON.parse(request.options.body).fixture,value);
acknowledge(request);await pending;
assert.equal(hasConfigDrafts(),false);
field.value=_promptDefaults.fixture;
assert.equal(configOverrideValue(field),'');
_promptDefaults.fixture=field.value.replaceAll('\n','\r\n');
assert.equal(configOverrideValue(field),'');
""")

    def test_failed_prompt_keeps_editable_draft_and_successful_retry_locks(self):
        self.run_js(r"""
_configLoaded=true;_promptDefaults.fixture='Original';
const field=input('fixture','Original',true);
await togglePromptEdit(field.button);field.value='Benign edited instructions';
const pending=togglePromptEdit(field.button);await turn();
assert.equal(field.button.disabled,true);
assert.equal(field.hasAttribute('readonly'),false);
assert.equal(badge,false);
requests.shift().reject(new Error('Fixture storage unavailable'));await pending;
assert.equal(field.hasAttribute('readonly'),false);
assert.equal(field.button.textContent,'✓ Save');
assert.equal(field.button.disabled,false);
assert.equal(badge,false);
assert.equal(hasConfigDrafts(),true);
assert.match(node('config-status').textContent,/Your edit is still here/);
assert.equal(footer.state,'error');
const retry=togglePromptEdit(field.button);await turn();
acknowledge(requests.shift());await retry;
assert.equal(field.hasAttribute('readonly'),true);
assert.equal(badge,true);assert.equal(hasConfigDrafts(),false);
""")

    def test_done_saves_prompt_draft_and_stays_open_on_failure(self):
        self.run_js(r"""
_configLoaded=true;_promptDefaults.fixture='Original';
const field=input('fixture','New benign instructions',true);field.removeAttribute('readonly');
const done=saveGlobalSettings({preventDefault(){}});await turn();
assert.equal(globalSaves,0);
requests.shift().reject(new Error('Fixture save rejected'));await done;
assert.equal(globalSaves,0);assert.equal(hasConfigDrafts(),true);
const retry=saveGlobalSettings({preventDefault(){}});await turn();
acknowledge(requests.shift());await retry;
assert.equal(globalSaves,1);assert.equal(hasConfigDrafts(),false);
""")

    def test_done_retries_failed_model_choice_and_serializes_newer_selection(self):
        self.run_js(r"""
_configLoaded=true;
const field=input('model.fixture','first-model');
const first=saveConfigOverride(field.dataset.cfg,field.value);await turn();
field.value='second-model';const second=saveConfigOverride(field.dataset.cfg,field.value);
assert.equal(requests.length,1);
acknowledge(requests.shift());await first;await turn();
assert.equal(JSON.parse(requests[0].options.body)['model.fixture'],'second-model');
requests.shift().reject(new Error('Fixture second save failed'));await second;
assert.equal(hasConfigDrafts(),true);assert.equal(field.value,'second-model');
const done=saveGlobalSettings({preventDefault(){}});await turn();
assert.equal(JSON.parse(requests[0].options.body)['model.fixture'],'second-model');
acknowledge(requests.shift());await done;
assert.equal(globalSaves,1);assert.equal(hasConfigDrafts(),false);
""")

    def test_newer_prompt_edit_is_not_claimed_saved(self):
        self.run_js(r"""
_configLoaded=true;_promptDefaults.fixture='Original';
const field=input('fixture','First edit',true);field.removeAttribute('readonly');
const saving=togglePromptEdit(field.button);await turn();
field.value='Newer unsaved edit';acknowledge(requests.shift());await saving;
assert.equal(field.value,'Newer unsaved edit');
assert.equal(field.hasAttribute('readonly'),false);assert.equal(hasConfigDrafts(),true);
assert.equal(footer.state,'pending');
""")

    def test_reopen_and_delayed_reload_preserve_prompt_draft(self):
        self.run_js(r"""
_configLoaded=true;_promptDefaults.fixture='Original';
const field=input('fixture','Original',true);
const reload=loadConfigOverrides();await turn();
field.value='Draft written during reload';field.removeAttribute('readonly');
requests.shift().resolve({overrides:{},models:[],prompts:{}});await reload;
assert.equal(field.value,'Draft written during reload');assert.equal(hasConfigDrafts(),true);
await loadConfigOverrides();assert.equal(requests.length,0);
""")

    def test_failed_reset_retains_saved_badge_until_acknowledged(self):
        self.run_js(r"""
_configLoaded=true;_promptDefaults.fixture='Original';_configSavedValues.fixture='Saved customization';badge=true;
const field=input('fixture','Saved customization',true);
const resetting=resetPrompt('fixture');await turn();
requests.shift().reject(new Error('Fixture reset failed'));await resetting;
assert.equal(badge,true);assert.equal(hasConfigDrafts(),true);
assert.equal(field.value,'Original');assert.equal(field.hasAttribute('readonly'),false);
const retry=togglePromptEdit(field.button);await turn();acknowledge(requests.shift());await retry;
assert.equal(badge,false);assert.equal(hasConfigDrafts(),false);
""")

    def test_untouched_saved_pin_outside_catalog_remains_selected_and_done_does_not_clear_it(self):
        self.run_js(r"""
const savedPin='retired/vendor-alias<fixture>';
const loading=loadConfigOverrides();await turn();
requests.shift().resolve({overrides:{judge_model:savedPin},models:[{key:'judge_model',label:'Judge',default:'current/model'}],model_options:['current/model'],prompts:{}});
await loading;
assert.equal(fields.length,1);assert.equal(fields[0].value,savedPin);
assert.match(node('config-models').innerHTML,/saved choice \(not in current list\)/);
assert.doesNotMatch(node('config-models').innerHTML,/<fixture>/);
assert.equal(hasConfigDrafts(),false);
await saveGlobalSettings({preventDefault(){}});
assert.equal(requests.length,0,'Done must not POST a clear for an untouched saved model');
assert.equal(globalSaves,1);assert.equal(_configSavedValues.judge_model,savedPin);
fields[0].value='';const clear=saveConfigDrafts();await turn();
assert.equal(JSON.parse(requests[0].options.body).judge_model,'');
acknowledge(requests.shift());assert.equal(await clear,true);
""")

    def test_http_success_without_matching_override_acknowledgment_is_a_failed_save(self):
        self.run_js(r"""
_configLoaded=true;_configSavedValues.judge_model='old/model';
const field=input('judge_model','new/model');
for(const result of [
  {judge_model:'old/model',rejected:{judge_model:'new/model'},warning:'Model is no longer available'},
  {judge_model:'different/canonical-value'},
  {},null,
]){
  const saving=saveConfigOverride('judge_model','new/model');await turn();
  requests.shift().resolve(result);assert.equal(await saving,false);
  assert.equal(_configSavedValues.judge_model,'old/model');
  assert.equal(field.value,'new/model');assert.equal(hasConfigDrafts(),true);
  assert.equal(footer.state,'error');assert.equal(node('config-status').dataset.state,'error');
}
""")

    def test_stale_get_success_and_failure_cannot_replace_pending_or_acknowledged_edit(self):
        for settled in (False, True):
            for failed in (False, True):
                with self.subTest(post_completed=settled, get_failed=failed):
                    self.run_js('const settlePostFirst=' + str(settled).lower() + ';const failGet=' + str(failed).lower() + ';\n' + r"""
_configLoaded=true;_configSavedValues.judge_model='old/model';
const field=input('judge_model','old/model');
const loading=loadConfigOverrides();await turn();const stale=requests.shift();
field.value='new/model';const saving=saveConfigOverride('judge_model',field.value);await turn();
if(settlePostFirst){acknowledge(requests.shift());assert.equal(await saving,true);}
if(failGet)stale.reject(new Error('Fixture old request failed'));
else stale.resolve({overrides:{judge_model:'old/model'},models:[{key:'judge_model',label:'Judge',default:'old/model'}],model_options:['old/model'],prompts:{}});
await loading;
assert.equal(fields[0],field,'stale response must not replace current controls');
assert.equal(field.value,'new/model');
assert.doesNotMatch(node('config-models').innerHTML,/Could not load config/);
if(!settlePostFirst){acknowledge(requests.shift());assert.equal(await saving,true);}
assert.equal(_configSavedValues.judge_model,'new/model');assert.equal(hasConfigDrafts(),false);
await saveGlobalSettings({preventDefault(){}});assert.equal(requests.length,0);assert.equal(globalSaves,1);
""")

    def test_failed_reload_keeps_draft_before_any_post(self):
        self.run_js(r"""
_configLoaded=true;_configSavedValues.judge_model='old/model';
const field=input('judge_model','old/model');const loading=loadConfigOverrides();await turn();
field.value='unsaved/model';requests.shift().reject(new Error('Fixture read failed'));await loading;
assert.equal(fields[0],field);assert.equal(field.value,'unsaved/model');assert.equal(hasConfigDrafts(),true);
assert.doesNotMatch(node('config-models').innerHTML,/Could not load config/);
assert.equal(node('config-status').dataset.state,'pending');
assert.match(node('config-status').textContent,/current edits kept/);
""")

    def test_connections_link_opens_provider_editor_once_for_requested_provider(self):
        self.run_js(r"""
globalThis.state={settings:{}};let opened=[];
window.location={hash:'#connections',search:'?provider=openrouter'};
globalThis.openGlobalSettings=async(tab)=>{opened.push(tab);};
openRequestedPanel();openRequestedPanel();await turn();
assert.deepEqual(opened,['connections']);
assert.equal(state.settings.providerChoice,'openrouter');
""", source=ENTRY)

    def test_deep_link_opens_only_once_even_after_closed(self):
        self.run_js(r"""
let opens=0, open=false, finish;
globalThis.openGlobalSettings = () => {opens+=1;open=true;return new Promise(resolve=>{finish=resolve;});};
globalThis.openNotificationDialog = () => {throw new Error('Wrong panel');};
globalThis.openBrowserDialog = () => {throw new Error('Wrong panel');};
globalThis.toast = () => {throw new Error('Unexpected failure');};
openRequestedPanel();assert.equal(open,true);open=false;
finish();await turn();openRequestedPanel();
assert.equal(opens,1);assert.equal(open,false);
""", source=ENTRY)
        tail = COMMAND.split("bindEvents();", 1)[1]
        self.assertEqual(tail.count("openRequestedPanel();"), 1)
        self.assertNotIn('window.setTimeout(openGlobalSettings', tail)
        self.assertNotIn('window.setTimeout(() => { try { openGlobalSettings()', tail)

    def test_initial_config_failure_has_retry_and_valid_retry_loads(self):
        self.run_js(r"""
const first=loadConfigOverrides(), joined=loadConfigOverrides();await turn();
assert.equal(requests.length,1);assert.equal(node('config-retry').disabled,true);
assert.match(node('config-status').textContent,/Loading models/);
requests.shift().reject(new Error('Fixture unavailable'));await Promise.all([first,joined]);
assert.equal(_configLoaded,false);assert.equal(node('config-retry').hidden,false);
assert.equal(node('config-retry').disabled,false);
assert.match(node('config-status').textContent,/Retry models & prompts/);
const retry=loadConfigOverrides();await turn();
requests.shift().resolve({overrides:{judge_model:'fixture/model'},models:[{key:'judge_model',label:'Judge',default:'fixture/default'}],model_options:['fixture/model'],prompts:{}});
await retry;assert.equal(_configLoaded,true);assert.equal(node('config-retry').hidden,true);
assert.equal(fields[0].value,'fixture/model');assert.equal(hasConfigDrafts(),false);
""")

    def test_failed_or_malformed_refresh_retains_loaded_editor_and_drafts(self):
        self.run_js(r"""
_configLoaded=true;_configSavedValues.judge_model='fixture/saved';
const field=input('judge_model','fixture/saved');node('config-models').innerHTML='<p>Saved editor</p>';
for(const result of [{}, {overrides:{},models:[],model_options:[],prompts:{bad:'invalid'}},
  {overrides:{judge_model:{bad:'value'}},models:[{key:'judge_model',label:'Judge'}],model_options:[],prompts:{}},
]){
  const reading=loadConfigOverrides();await turn();requests.shift().resolve(result);await reading;
  assert.equal(field.value,'fixture/saved');assert.equal(_configSavedValues.judge_model,'fixture/saved');
  assert.equal(node('config-models').innerHTML,'<p>Saved editor</p>');assert.equal(node('config-retry').hidden,false);
  assert.match(node('config-status').textContent,/Previously loaded values/);
}
field.value='fixture/unsaved';await loadConfigOverrides();
assert.equal(requests.length,0);assert.equal(field.value,'fixture/unsaved');
""")


if __name__ == "__main__":
    unittest.main()

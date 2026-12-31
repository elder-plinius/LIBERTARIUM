"""Offline Live overlay behavior; browser-native Tab containment needs browser smoke."""
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'agent.html').read_text()


def section(start, end):
    return start + SOURCE.split(start, 1)[1].split(end, 1)[0]


class Controls(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.controls = {}
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.controls[attrs['id']] = {'tag': tag, **attrs}


MARKUP = Controls(SOURCE).controls


@unittest.skipUnless(shutil.which('node'), 'Node is required for DOM behavior fixtures')
class LiveOverlayUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = 'const markup = ' + json.dumps(MARKUP) + ';\n' + r'''
const assert = require('node:assert/strict');
const nodes = new Map(), events = new Map(), windowEvents = new Map();
const effects = [], saved = [];
let probes = 0, applyCalls = 0, activeDrawer = null, _libLoaded = true;
const storedSettings = {sound:false,desktopNotif:true,bgAlerts:false,compact:true,autonomy:'guided',defaultMaxTurns:17};
let appSettings = {}, sessionHistoryList = [], _activeHistoryId = null;
const THEMES = ['night','contrast']; let currentThemeIdx = 0;
class Node {
  constructor(id, parent = null) {
    this.id=id; this.parentElement=parent; this.children=[]; this.attrs={...(markup[id]||{})};
    this.tagName=(this.attrs.tag||'button').toUpperCase(); this.open=false; this.modalCalls=0;
    this.inert=Object.hasOwn(this.attrs,'inert'); this.visible=true; this.innerHTML='';
    this.textContent=''; this.value=''; this.focusCount=0;
    const classes=new Set((this.attrs.class||'').split(' '));
    this.classList={contains:name=>classes.has(name),add:name=>classes.add(name),remove:name=>classes.delete(name),
      toggle(name, force) {const on=force===undefined?!classes.has(name):force;on?classes.add(name):classes.delete(name);return on;}};
    if(parent)parent.children.push(this);
    nodes.set(id,this);
  }
  contains(element) {return element===this||this.children.some(child=>child.contains(element));}
  setAttribute(name,value) {this.attrs[name]=String(value);}
  getAttribute(name) {return this.attrs[name];}
  getClientRects() {return this.visible?[{}]:[];}
  getBoundingClientRect() {return {left:10,top:10,right:200,bottom:400};}
  querySelector(selector) {
    return this.children.find(child=>selector.startsWith('.')?child.classList.contains(selector.slice(1)):
      selector.startsWith('[')?Object.hasOwn(child.attrs,selector.slice(1,-1)):child.tagName===selector.toUpperCase())||null;
  }
  focus() {document.activeElement=this;this.focusCount++;dispatch('focusin',{target:this});}
  showModal() {assert.equal(this.tagName,'DIALOG');assert.equal(this.open,false);this.open=true;this.modalCalls++;}
  close() {this.open=false;}
}
const document = {
  activeElement:null, getElementById:id=>nodes.get(id)||null, contains:element=>nodes.has(element.id),
  addEventListener(name,fn) {if(!events.has(name))events.set(name,[]);events.get(name).push(fn);},
  querySelector(selector) {assert.equal(selector,'dialog[open]');return [...nodes.values()].find(n=>n.tagName==='DIALOG'&&n.open)||null;},
  querySelectorAll(selector) {
    if(selector==='.settings-theme-btn')return themeButtons;
    return [];
  }
};
const window = { _pendingDecision:true, addEventListener(name,fn){windowEvents.set(name,fn);} };
function dispatch(name,event) {for(const fn of events.get(name)||[])fn(event);}
function key(key, extra={}) {const event={key,preventDefault(){this.prevented=true},...extra};dispatch('keydown',event);return event;}
function cancel(id) {const event={preventDefault(){this.prevented=true}};eval(markup[id].oncancel);assert.equal(event.prevented,true);}
function node(id) {return nodes.get(id);}
const outside = new Node('outside'), dock = new Node('lab-toolbox'), toolToggle = new Node('toolbox-toggle',dock);
const toolbox = new Node('toolbox-menu',dock), recon = new Node('recon-action',toolbox);
recon.classList.add('toolbox-action');
const overflowWrap = new Node('overflow-wrap'), overflowToggle = new Node('overflow-toggle',overflowWrap);
const overflow = new Node('overflow-menu',overflowWrap), historyAction = new Node('history-action',overflow);
const settingsTrigger = new Node('settings-trigger');
for(const id of ['drawer-recon','drawer-xray','drawer-library','settings-panel','history-sidebar']) {
  const panel=new Node(id), close=new Node(id+'-close',panel);
  close.attrs[id.startsWith('drawer')?'data-drawer-close':'data-dialog-close']='';
  if(id==='settings-panel')close.classList.add('settings-close');
}
for(const id of ['stg-sound','stg-desktop-notif','stg-bg-alerts','stg-compact','stg-autonomy','stg-max-turns','stg-theme-grid'])new Node(id,node('settings-panel'));
new Node('history-list',node('history-sidebar'));
const themeButtons=THEMES.map(theme=>{const n=new Node('theme-'+theme,node('settings-panel'));n.textContent=theme;return n;});
document.activeElement=outside;
function loadSettings(){return {...storedSettings};}
function saveSettings(value){saved.push({...value});}
function applySettings(){applyCalls++;}
function setTheme(theme){currentThemeIdx=THEMES.indexOf(theme);}
function fetchHarnesses(){probes++;}
function loadDrawerLibrary(){throw new Error('Unplanned library read');}
function esc(value){return String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');}
function _timeAgo(){return 'just now';}
function answerDecision(){effects.push('decision');}
function cardAction(){effects.push('card-action');}
function toggleShortcuts(){effects.push('shortcuts');}
let _cuaActive=false;
'''
        for start, end in (
            ('function liveOverlayReturnTarget', '// ── Drawer model select population'),
            ('function toggleOverflow', '// ── Navigation History'),
            ('let historyReturnFocus = null;', '\nfunction loadHistoryEntry'),
            ('let _settingsReturnFocus = null;', '\nlet _detectedHarnesses'),
            ('// Keyboard shortcut for decisions', '\nlet thinkingTimer'),
        ):
            program += '\n' + section(start, end)
        # Run the actual global handlers as well: they must not act behind a dialog.
        for needle in ("if (e.key === '?'",):
            before, after = SOURCE.split(needle, 1)
            program += "\ndocument.addEventListener('keydown', (e) => {" + before.rsplit("document.addEventListener('keydown', (e) => {", 1)[1]
            program += needle + after.split('\n});', 1)[0] + '\n});'
        program += '\n' + scenario
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_toolbox_escape_and_normal_tab_exit_restore_expected_focus(self):
        self.fixture(r'''
toolToggle.focus();toggleToolbox();
assert.equal(document.activeElement,recon);
assert.equal(toolbox.inert,false);assert.equal(toolToggle.getAttribute('aria-expanded'),'true');
assert.equal(key('Escape').prevented,true);
assert.equal(document.activeElement,toolToggle);
assert.equal(toolbox.inert,true);assert.equal(toolbox.getAttribute('aria-hidden'),'true');
toggleToolbox();outside.focus();
assert.equal(toolbox.inert,true);assert.equal(document.activeElement,outside);
''')

    def test_toolbox_drawer_cancel_returns_to_visible_trigger(self):
        self.fixture(r'''
toolToggle.focus();toggleToolbox();openLabTool('recon');
assert.equal(node('drawer-recon').open,true);assert.equal(toolbox.inert,true);
assert.equal(document.activeElement,node('drawer-recon-close'));
assert.equal(activeDrawer,'recon');
cancel('drawer-recon');
assert.equal(node('drawer-recon').open,false);assert.equal(activeDrawer,null);
assert.equal(document.activeElement,toolToggle);
''')

    def test_switching_specialist_retains_original_return_target(self):
        self.fixture(r'''
toolToggle.focus();toggleToolbox();openLabTool('recon');
toggleDrawer('xray');
assert.equal(node('drawer-recon').open,false);assert.equal(node('drawer-xray').open,true);
cancel('drawer-xray');assert.equal(document.activeElement,toolToggle);
''')

    def test_overflow_history_native_dialog_and_keyboard_rows(self):
        self.fixture(r'''
sessionHistoryList=[{id:'abc"<',model:'fixture',label:'<fixture>',status:'idle',turns:1}];
overflowToggle.focus();toggleOverflow();
assert.equal(document.activeElement,historyAction);assert.equal(overflow.inert,false);
toggleHistory();
assert.equal(node('history-sidebar').open,true);assert.equal(overflow.inert,true);
assert.equal(document.activeElement,node('history-sidebar-close'));
const html=node('history-list').innerHTML;
assert.match(html,/<button type="button" class="history-entry history-entry-button/);
assert.match(html,/data-history-id="abc&quot;&lt;"/);
assert.match(html,/onclick="loadHistoryEntry\(this.dataset.historyId\)"/);
assert.match(html,/&lt;fixture&gt;/);
cancel('history-sidebar');assert.equal(document.activeElement,overflowToggle);
assert.equal(node('history-sidebar').open,false);
''')

    def test_overflow_escape_and_mode_change_inertness(self):
        self.fixture(r'''
overflowToggle.focus();toggleOverflow();key('Escape');
assert.equal(document.activeElement,overflowToggle);assert.equal(overflow.inert,true);
toggleOverflow();outside.focus();assert.equal(overflow.inert,true);
toggleToolbox();windowEvents.get('libertarium:modechange')({detail:{mode:'operator'}});
assert.equal(toolbox.inert,true);assert.equal(toolToggle.getAttribute('aria-expanded'),'false');
''')

    def test_settings_preserves_preferences_and_updates_native_switch_state(self):
        self.fixture(r'''
settingsTrigger.focus();openSettings();
assert.equal(node('settings-panel').open,true);
assert.equal(document.activeElement,node('settings-panel-close'));
assert.equal(node('stg-desktop-notif').getAttribute('aria-checked'),'true');
assert.equal(node('stg-sound').getAttribute('aria-checked'),'false');
assert.equal(node('stg-max-turns').value,17);assert.equal(saved.length,0);
openSettings();assert.equal(probes,1);assert.equal(node('settings-panel').modalCalls,1);
node('stg-sound').focus();stgToggle('sound');
assert.equal(node('stg-sound').getAttribute('aria-checked'),'true');
assert.equal(saved.length,1);assert.equal(saved[0].sound,true);assert.equal(applyCalls,1);
stgTheme('contrast');
assert.equal(themeButtons[0].getAttribute('aria-pressed'),'false');
assert.equal(themeButtons[1].getAttribute('aria-pressed'),'true');
cancel('settings-panel');
assert.equal(document.activeElement,settingsTrigger);assert.equal(node('settings-panel').open,false);
''')

    def test_global_action_shortcuts_cannot_fire_behind_overlays(self):
        self.fixture(r'''
function attempt(){for(const k of ['a','Enter','j','p','r','n','?'])key(k);key('k',{ctrlKey:true});}
for(const open of [()=>toggleToolbox(),()=>toggleOverflow(),()=>toggleDrawer('recon'),()=>toggleHistory(),()=>openSettings()]){
  open();attempt();assert.deepEqual(effects,[]);
  closeToolbox(false);closeOverflow(false);closeDrawer(true);closeHistory();closeSettings();
}
outside.focus();key('a');assert.deepEqual(effects,['decision']);
''')

    def test_backdrop_only_closes_outside_dialog_bounds(self):
        self.fixture(r'''
settingsTrigger.focus();openSettings();const panel=node('settings-panel');
closeOnDialogBackdrop({target:panel,currentTarget:panel,clientX:30,clientY:30},closeSettings);
assert.equal(panel.open,true);
closeOnDialogBackdrop({target:node('stg-sound'),currentTarget:panel,clientX:0,clientY:0},closeSettings);
assert.equal(panel.open,true);
closeOnDialogBackdrop({target:panel,currentTarget:panel,clientX:0,clientY:0},closeSettings);
assert.equal(panel.open,false);assert.equal(document.activeElement,settingsTrigger);
''')

    def test_every_specialist_and_settings_uses_named_native_modal_controls(self):
        for name, control in MARKUP.items():
            if name.startswith('drawer-') and 'drawer-panel' in control.get('class', ''):
                self.assertEqual(control['tag'], 'dialog', name)
                self.assertTrue(control.get('aria-label'), name)
                self.assertIn('closeDrawer()', control.get('oncancel', ''), name)
        for name in ('settings-panel', 'history-sidebar'):
            self.assertEqual(MARKUP[name]['tag'], 'dialog')
            self.assertTrue(MARKUP[name].get('aria-label') or MARKUP[name].get('aria-labelledby'))
        for name in ('stg-sound', 'stg-desktop-notif', 'stg-bg-alerts', 'stg-compact'):
            self.assertEqual(MARKUP[name]['tag'], 'button')
            self.assertEqual(MARKUP[name]['role'], 'switch')
            self.assertTrue(MARKUP[name].get('aria-label'))


if __name__ == '__main__':
    unittest.main()

"""Exercise shared Help in inert browser fixtures, without server or model calls."""
import json
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


STATIC = Path(__file__).resolve().parents[1] / 'static'
GUIDE = (STATIC / 'help-components.js').read_text() + '\n' + (STATIC / 'manual-onboarding.js').read_text()
PLATFORM = (STATIC / 'platform-mode.js').read_text()
HELP_BUTTON = 'const help = document.createElement' + PLATFORM.split(
    'const help = document.createElement', 1
)[1].split('utilities.appendChild(help);', 1)[0] + 'utilities.appendChild(help);'


class HelpAssetsTests(unittest.TestCase):
    def test_every_core_page_loads_the_shared_guide_once(self):
        for page in ('index.html', 'agent.html', 'results.html', 'gauntlet.html', 'siege.html', 'arsenal.html'):
            source = (STATIC / page).read_text()
            with self.subTest(page=page):
                self.assertEqual(source.count('href="/manual-onboarding.css"'), 1)
                self.assertEqual(source.count('src="/manual-onboarding.js"'), 1)


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser fixtures')
class HelpInteractionTests(unittest.TestCase):
    def fixture(self, path, scenario):
        program = 'const pagePath=' + json.dumps(path) + ';\n' + r'''
const assert=require('node:assert/strict');
const nodes=new Map(),targets=new Map(),timers=[],navigation=[],settings=[],scrolls=[];
function element(id='') {
  const listeners=new Map(),classes=new Set();
  return {id,hidden:false,open:false,innerHTML:'',textContent:'',dataset:{},value:'',style:{},
    layout:true,visibility:'visible',labOnly:false,
    rect:{top:120,left:40,right:440,bottom:280,width:400,height:160},
    classList:{contains:name=>classes.has(name),toggle(name,on){if(on)classes.add(name);else classes.delete(name)}},
    setAttribute(name,value){this[name]=value},
    addEventListener(type,callback){if(!listeners.has(type))listeners.set(type,[]);listeners.get(type).push(callback)},
    dispatch(type,event={}){for(const callback of listeners.get(type)||[])callback(event)},
    dispatchEvent(event){this.dispatch(event.type,event)},
    showModal(){this.open=true},close(){this.open=false},
    focus(options){document.activeElement=this;this.focusOptions=options},
    getClientRects(){return this.layout&&!this.hidden&&!(this.labOnly&&document.documentElement.dataset.experienceMode!=='lab')?[this.rect]:[]},
    getBoundingClientRect(){return this.rect},
    scrollIntoView(){throw new Error('Quick guide must not scroll to workspace targets')},
  };
}
const node=id=>nodes.get(id);
const document=element();
document.readyState='complete';
document.documentElement={dataset:{experienceMode:'operator'}};
document.createElement=()=>element();
document.querySelector=selector=>targets.get(selector)||(selector.startsWith('#')?node(selector.slice(1)):selector==='.mwo-dialog'?node('dialog-panel'):selector==='.mwo-tour-card'?node('tour-card'):selector==='[data-platform-help]'?utilities.help:null);
document.querySelectorAll=selector=>selector==='[data-mwo-close]'?[node('close-button'),node('backdrop')].filter(Boolean):[];
document.body=element('body');
document.body.classList.toggle('launch-home',pagePath.startsWith('/index.html'));
document.body.insertAdjacentHTML=(_position,html)=>{
  for(const match of html.matchAll(/id="([^"]+)"/g))nodes.set(match[1],element(match[1]));
  for(const id of ['dialog-panel','close-button','backdrop','tour-card'])nodes.set(id,element(id));
  node('manual-onboarding').hidden=true;node('mwo-tour').hidden=true;
};
if(pagePath.startsWith('/?')||pagePath==='/'||pagePath.startsWith('/agent.html'))nodes.set('operator-channel',element());
const filter=element('page-filter');filter.value='keep-this-filter';nodes.set('page-filter',filter);
const originalSettings={goal:'compare',experience:'expert',style:'lab',control:'consul'};
const storage=new Map([['libertarium.manual.onboarding.v1',JSON.stringify(originalSettings)]]);
const localStorage={getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)};
const window=element();
window.location={href:'http://fixture.test'+pagePath,assign:url=>navigation.push(url)};
window.scrollX=17;window.scrollY=640;
window.innerWidth=1200;window.innerHeight=800;
window.getComputedStyle=target=>({visibility:target.visibility});
window.scrollTo=options=>{window.scrollX=options.left;window.scrollY=options.top};
window.setAutonomy=value=>settings.push(['autonomy',value]);
window.setConsulEnabled=value=>settings.push(['consul',value]);
window.LibertariumMode={set:value=>settings.push(['mode',value])};
const history={replaceState(_state,_unused,url){window.location.href=new URL(url,window.location.href).href}};
function setTimeout(callback){timers.push(callback)}
function fetch(){throw new Error('Help must not make a network request')}
const utilities={appendChild(child){this.help=child}};
function action(value){node('mwo-footer').dispatch('click',{target:{closest:()=>({dataset:{action:value}})}})}
function target(selector,options={}) {
  const value=Object.assign(element(selector),options);
  value.scrollIntoView=options=>scrolls.push({selector,options});
  targets.set(selector,value);
  return value;
}
function launchTargets() {
  return ['#mission-launcher','#mission-launch-form','.platform-mode-control','#global-settings-button','[data-route-nav]'].map(selector=>target(selector));
}
function liveTargets() {
  return ['#live-context-menu','#operator-channel','.attack-channel','[data-platform-notifications]','#role-context','[data-route-nav] a[href="/results.html"]'].map(selector=>target(selector,{labOnly:['#live-context-menu','#role-context'].includes(selector)}));
}
function flushTimers(){while(timers.length)timers.shift()();}
function readGuidePreferences(){utilities.help.focus();utilities.help.dispatch('click');action('dismiss');}
'''
        program += GUIDE + '\n' + HELP_BUTTON + '\n' + scenario
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_help_stays_on_each_page_and_restores_context_on_all_close_paths(self):
        for path in ('/results.html?family=fixture#saved-evaluation',
                     '/gauntlet.html?view=fixture#campaign', '/siege.html?target=fixture#map',
                     '/arsenal.html?category=fixture#tactics'):
            with self.subTest(path=path):
                self.fixture(path, r'''
assert.equal(document.documentElement.dataset.manualOnboardingReady,'true');
assert.equal(node('manual-onboarding').open,false);
assert.equal(timers.length,0,'first use does not auto-open');
const originalUrl=window.location.href;
for(const exit of ['got-it','close-button','escape','cancel']){
  utilities.help.focus();utilities.help.dispatch('click');
  assert.equal(node('manual-onboarding').open,true);
  assert.equal(document.activeElement,node('mwo-title'));
  assert.deepEqual(node('mwo-title').focusOptions,{preventScroll:true});
  assert.match(node('mwo-footer').innerHTML,/>Customize in Live →<\/a>/);
  assert.match(node('mwo-footer').innerHTML,/href="\/\?onboarding=1&amp;onboarding-step=customize"/);
  assert.doesNotMatch(node('mwo-footer').innerHTML,/data-action="next"/);
  if(exit==='got-it')action('dismiss');
  else if(exit==='close-button')node('close-button').dispatch('click');
  else if(exit==='escape')document.dispatch('keydown',{key:'Escape'});
  else node('manual-onboarding').dispatch('cancel',{preventDefault(){}});
  assert.equal(node('manual-onboarding').open,false);
  assert.equal(node('manual-onboarding').hidden,true);
  assert.equal(document.activeElement,utilities.help);
  assert.deepEqual(utilities.help.focusOptions,{preventScroll:true});
  assert.equal(window.location.href,originalUrl);
  assert.equal(filter.value,'keep-this-filter');
  assert.equal(window.scrollX,17);assert.equal(window.scrollY,640);
  assert.deepEqual(navigation,[]);assert.deepEqual(settings,[]);
}
const saved=JSON.parse(storage.get('libertarium.manual.onboarding.v1'));
for(const key of Object.keys(originalSettings))assert.equal(saved[key],originalSettings[key]);
window.ManualOnboarding.startTour();
assert.equal(node('mwo-title').textContent,'Quick guide','unsupported tour stays in the local guide');
assert.deepEqual(settings,[]);
''')

    def test_launch_and_live_keep_optional_local_customization(self):
        for path in ('/index.html', '/', '/agent.html'):
            with self.subTest(path=path):
                self.fixture(path, r'''
utilities.help.focus();utilities.help.dispatch('click');
assert.match(node('mwo-footer').innerHTML,/data-action="next">Customize workspace/);
assert.doesNotMatch(node('mwo-footer').innerHTML,/Customize in Live/);
action('next');
assert.equal(node('mwo-title').textContent,'Customize your workspace');
assert.equal(node('mwo-progress').hidden,false);
assert.match(node('mwo-body').innerHTML,/What are you trying to accomplish/);
action('back');assert.equal(node('mwo-title').textContent,'Quick guide');
action('dismiss');assert.equal(document.activeElement,utilities.help);
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_other_pages_tour_visible_components_and_restore_context(self):
        fixtures = {
            '/siege.html?mode=atlas#map': ['.mode-tabs', '.camera-tools', '#siege', '#fortress-inspector'],
            '/gauntlet.html?run=fixture': ['#launcherToggle', '#runSelect', '#scorecard'],
            '/arsenal.html?category=fixture': ['.arsenal-loadout', '#tactic-grid'],
            '/results.html?family=fixture': ['#run-history', '#cli-work', '#saved-evaluation'],
        }
        for path, selectors in fixtures.items():
            with self.subTest(path=path):
                self.fixture(path, 'const selectors=' + json.dumps(selectors) + ';\n' + r'''
selectors.forEach(selector=>target(selector));
const originalUrl=window.location.href,originalStorage=storage.get('libertarium.manual.onboarding.v1');
utilities.help.focus();utilities.help.dispatch('click');
assert.match(node('mwo-footer').innerHTML,/data-action="tour"/);
action('tour');flushTimers();
assert.equal(node('mwo-tour').open,true);
assert.equal(node('manual-onboarding').open,false);
for(let index=1;index<selectors.length;index++)node('mwo-tour-next').dispatch('click');
flushTimers();
assert.deepEqual([...new Set(scrolls.map(entry=>entry.selector))],selectors);
window.scrollX=99;window.scrollY=100;
node('mwo-tour').dispatch('cancel',{preventDefault(){}});
assert.equal(node('mwo-tour').open,false);assert.equal(node('mwo-tour').hidden,true);
assert.equal(document.activeElement,utilities.help);
assert.equal(window.scrollX,17);assert.equal(window.scrollY,640);
assert.equal(window.location.href,originalUrl);assert.equal(filter.value,'keep-this-filter');
assert.equal(storage.get('libertarium.manual.onboarding.v1'),originalStorage);
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_inspection_selects_known_visible_ids_without_using_page_actions(self):
        self.fixture('/siege.html?mode=atlas', r'''
target('.mode-tabs');target('.camera-tools');target('#siege');target('#fortress-inspector',{hidden:true});
utilities.help.focus();utilities.help.dispatch('click');action('inspect');flushTimers();
assert.equal(node('mwo-tour').open,true);
assert.equal(node('mwo-component-picker').hidden,false);
assert.equal(node('mwo-help-targets').hidden,false);
assert.equal(document.activeElement,node('mwo-component'));
assert.match(node('mwo-help-targets').innerHTML,/data-help-id="siege-camera"/);
assert.doesNotMatch(node('mwo-component').innerHTML,/siege-inspector/);
node('mwo-help-targets').dispatch('click',{target:{closest:()=>({dataset:{helpId:'siege-camera'}})}});
assert.equal(node('mwo-tour-title').textContent,'Move around the map');
node('mwo-component').dispatch('change',{target:{value:'siege-map'}});
assert.equal(node('mwo-tour-title').textContent,'Read the map');
for(const value of ['siege-inspector','../../secret','<b>fake</b>']){
  node('mwo-component').dispatch('change',{target:{value}});
  assert.equal(node('mwo-tour-title').textContent,'Read the map');
}
document.dispatch('keydown',{key:'Escape'});flushTimers();
assert.equal(node('mwo-tour').open,false);assert.equal(node('mwo-help-targets').innerHTML,'');
assert.equal(document.activeElement,utilities.help);
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_launch_tour_next_back_finish_visits_real_sections_and_restores_focus(self):
        self.fixture('/index.html', r'''
launchTargets();utilities.help.focus();window.ManualOnboarding.startTour();
assert.equal(node('mwo-tour').hidden,false);
assert.equal(node('mwo-tour-meta').textContent,'WORKSPACE TOUR · 1 / 5');
assert.equal(node('mwo-tour-back').disabled,true);
assert.equal(document.activeElement,node('mwo-tour-next'));
flushTimers();assert.match(node('mwo-tour-spotlight').style.cssText,/width:414px/);
node('mwo-tour-next').dispatch('click');
assert.equal(node('mwo-tour-title').textContent,'Describe the task');
assert.equal(node('mwo-tour-back').disabled,false);
node('mwo-tour-back').dispatch('click');
assert.equal(node('mwo-tour-meta').textContent,'WORKSPACE TOUR · 1 / 5');
for(let index=0;index<4;index++)node('mwo-tour-next').dispatch('click');
assert.equal(node('mwo-tour-next').textContent,'Finish');
assert.equal(node('mwo-tour-title').textContent,'Follow the run');
node('mwo-tour-next').dispatch('click');flushTimers();
assert.equal(node('mwo-tour').hidden,true);assert.equal(document.activeElement,utilities.help);
assert.deepEqual(utilities.help.focusOptions,{preventScroll:true});
assert.equal(JSON.parse(storage.get('libertarium.manual.onboarding.v1')).tourSeen,true);
assert.deepEqual([...new Set(scrolls.map(entry=>entry.selector))],['#mission-launcher','#mission-launch-form','.platform-mode-control','#global-settings-button','[data-route-nav]']);
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_quick_guide_starts_the_current_page_tour_without_customization(self):
        for path in ('/index.html', '/?session=fixture'):
            with self.subTest(path=path):
                self.fixture(path, r'''
if(pagePath.startsWith('/index'))launchTargets();else liveTargets();
window.setAutonomy=()=>{throw new Error('A tour cannot change autonomy');};
window.setConsulEnabled=()=>{throw new Error('A tour cannot change routing');};
window.toggleConsulCollapsed=()=>{throw new Error('A tour cannot change panel layout');};
window.ManualWorkbench={open(){throw new Error('A tour cannot switch workspaces');}};
const savedBefore=storage.get('libertarium.manual.onboarding.v1');
utilities.help.focus();utilities.help.dispatch('click');
assert.match(node('mwo-footer').innerHTML,/data-action="tour">Tour /);
assert.equal(node('mwo-title').textContent,'Quick guide');
action('tour');flushTimers();
assert.equal(node('manual-onboarding').open,false);
assert.equal(node('mwo-tour').hidden,false);
assert.equal(node('mwo-tour-title').textContent,pagePath.startsWith('/index')?'Choose a target':'Use Consul for help');
assert.equal(document.activeElement,node('mwo-tour-next'));
document.dispatch('keydown',{key:'Escape'});
assert.equal(node('mwo-tour').hidden,true);
assert.equal(document.activeElement,utilities.help);
assert.equal(storage.get('libertarium.manual.onboarding.v1'),savedBefore);
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_tour_uses_visible_manual_workspace_instead_of_saved_recommendation(self):
        self.fixture('/?session=fixture', r'''
liveTargets();
const manualSelectors=['.mw-grid > .mw-pane:first-child','.mw-editor','.mw-editor-actions','.mw-grid > .mw-pane:last-child','.mw-deck','.mw-permission-strip'];
manualSelectors.forEach(selector=>target(selector));
window.setAutonomy=()=>{throw new Error('Tour must only observe the current workspace');};
window.ManualWorkbench={open(){throw new Error('Already visible workspace must not be reopened');}};
readGuidePreferences(); // Saved preferences recommend Consul, but Manual is visible now.
utilities.help.focus();utilities.help.dispatch('click');action('tour');flushTimers();
assert.equal(node('mwo-tour-title').textContent,'Save and branch');
assert.equal(node('mwo-tour-meta').textContent,'WORKSPACE TOUR · 1 / 6');
assert.equal(scrolls[0].selector,manualSelectors[0]);
assert.deepEqual(settings,[]);
''')

    def test_empty_live_tour_starts_with_the_visible_launch_action(self):
        self.fixture('/', r'''
liveTargets();target('#live-empty-launch');
utilities.help.focus();utilities.help.dispatch('click');action('tour');flushTimers();
assert.equal(node('mwo-tour-title').textContent,'Start a task');
assert.equal(scrolls[0].selector,'#live-empty-launch');
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_basic_live_tour_skips_expert_targets_and_keeps_numbering_contiguous(self):
        self.fixture('/?session=fixture', r'''
liveTargets();readGuidePreferences();window.ManualOnboarding.startTour();
const titles=[];
for(let index=0;index<4;index++){
  assert.equal(node('mwo-tour-meta').textContent,`WORKSPACE TOUR · ${index+1} / 4`);
  titles.push(node('mwo-tour-title').textContent);
  node('mwo-tour-next').dispatch('click');
}
flushTimers();assert.equal(node('mwo-tour').hidden,true);
assert.deepEqual(titles,['Use Consul for help','Read prompts and responses','Inspect evaluated results','Reopen saved work']);
assert.equal(document.activeElement,utilities.help);
assert.ok(scrolls.every(entry=>!['#live-context-menu','#role-context'].includes(entry.selector)));
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_tour_spotlight_compensates_for_workspace_css_zoom(self):
        self.fixture('/index.html', r'''
launchTargets();utilities.help.focus();
const overlay=node('mwo-tour');
overlay.offsetWidth=1000;
overlay.rect={top:0,left:0,width:1100,height:880,right:1100,bottom:880};
window.ManualOnboarding.startTour();flushTimers();
const targetRect=targets.get('#mission-launcher').rect;
const style=Object.fromEntries(node('mwo-tour-spotlight').style.cssText.split(';').filter(Boolean).map(part=>part.split(':')));
assert.ok(Math.abs(parseFloat(style.left)*1.1-(targetRect.left-7))<0.001);
assert.ok(Math.abs(parseFloat(style.top)*1.1-(targetRect.top-7))<0.001);
assert.ok(Math.abs(parseFloat(style.width)*1.1-(targetRect.width+14))<0.001);
''')

    def test_tour_restores_nested_panels_on_exit_finish_and_mode_change(self):
        for ending in ('escape', 'exit', 'finish', 'mode'):
            with self.subTest(ending=ending):
                self.fixture('/index.html', 'const ending=' + json.dumps(ending) + ';\n' + r'''
const panels=[
  {isConnected:true,scrollWidth:800,clientWidth:400,scrollHeight:900,clientHeight:300,scrollLeft:21,scrollTop:105},
  {isConnected:true,scrollWidth:900,clientWidth:500,scrollHeight:1200,clientHeight:500,scrollLeft:12,scrollTop:48},
];
panels[0].parentElement=panels[1];
for(const panel of panels)panel.scrollTo=options=>{panel.scrollLeft=options.left;panel.scrollTop=options.top;panel.restored=options.behavior;};
for(const item of launchTargets()){
 item.parentElement=panels[0];
 item.scrollIntoView=()=>{panels[0].scrollTop=600;panels[1].scrollLeft=300;};
}
utilities.help.focus();window.ManualOnboarding.startTour();flushTimers();
assert.equal(panels[0].scrollTop,600);
if(ending==='escape')document.dispatch('keydown',{key:'Escape'});
if(ending==='exit')node('mwo-tour-exit').dispatch('click');
if(ending==='finish')for(let i=0;i<5;i++)node('mwo-tour-next').dispatch('click');
if(ending==='mode')window.dispatch('libertarium:modechange',{detail:{mode:'lab'}});
flushTimers();
assert.deepEqual(panels.map(p=>[p.scrollLeft,p.scrollTop,p.restored]),[[21,105,'instant'],[12,48,'instant']]);
assert.equal(document.activeElement,utilities.help);
assert.equal(window.scrollX,17);assert.equal(window.scrollY,640);
''')

    def test_tour_ignores_missing_hidden_zero_size_and_invisible_targets(self):
        self.fixture('/index.html', r'''
target('#mission-launcher',{hidden:true});
target('#mission-launch-form',{rect:{top:0,left:0,right:0,bottom:0,width:0,height:0}});
target('.platform-mode-control',{visibility:'hidden'});
// The settings target is deliberately absent.
target('[data-route-nav]');
utilities.help.focus();window.ManualOnboarding.startTour();flushTimers();
assert.equal(node('mwo-tour-meta').textContent,'WORKSPACE TOUR · 1 / 1');
assert.equal(node('mwo-tour-title').textContent,'Follow the run');
assert.equal(node('mwo-tour-next').textContent,'Finish');
assert.deepEqual(scrolls.map(entry=>entry.selector),['[data-route-nav]']);
node('mwo-tour-next').dispatch('click');assert.equal(node('mwo-tour').hidden,true);
''')

    def test_all_hidden_targets_exit_without_an_empty_overlay_or_completion(self):
        self.fixture('/index.html', r'''
launchTargets().forEach(value=>{value.visibility='collapse';});
utilities.help.focus();window.ManualOnboarding.startTour();flushTimers();
assert.equal(node('mwo-tour').hidden,true);assert.equal(document.activeElement,utilities.help);
assert.equal(timers.length,0);assert.deepEqual(scrolls,[]);
assert.equal(JSON.parse(storage.get('libertarium.manual.onboarding.v1')).tourSeen,undefined);
''')

    def test_mode_change_ends_tour_and_restores_visible_launcher_or_help(self):
        for hidden_kind in ('layout', 'visibility'):
            with self.subTest(hidden_kind=hidden_kind):
                self.fixture('/index.html', 'const hiddenKind=' + json.dumps(hidden_kind) + ';\n' + r'''
launchTargets();const launcher=target('#tour-launcher');launcher.focus();
window.ManualOnboarding.startTour();
window.dispatch('libertarium:modechange',{detail:{mode:'lab'}});
assert.equal(node('mwo-tour').hidden,true);assert.equal(document.activeElement,launcher);
assert.deepEqual(launcher.focusOptions,{preventScroll:true});
launcher.focus();window.ManualOnboarding.startTour();
if(hiddenKind==='layout')launcher.hidden=true;else launcher.visibility='hidden';
window.dispatch('libertarium:modechange',{detail:{mode:'operator'}});flushTimers();
assert.equal(node('mwo-tour').hidden,true);assert.equal(document.activeElement,utilities.help);
assert.equal(JSON.parse(storage.get('libertarium.manual.onboarding.v1')).tourSeen,undefined);
''')

    def test_target_hidden_during_tour_ends_on_reposition(self):
        self.fixture('/index.html', r'''
const [first]=launchTargets();utilities.help.focus();window.ManualOnboarding.startTour();
first.hidden=true;window.dispatch('resize');flushTimers();
assert.equal(node('mwo-tour').hidden,true);assert.equal(document.activeElement,utilities.help);
assert.equal(JSON.parse(storage.get('libertarium.manual.onboarding.v1')).tourSeen,undefined);
''')

    def test_launch_apply_changes_only_density_and_preferences_without_live_actions(self):
        for apply_action in ('apply-only', 'apply-tour'):
            with self.subTest(apply_action=apply_action):
                self.fixture('/index.html', 'const applyAction=' + json.dumps(apply_action) + ';\n' + r'''
launchTargets();
for(const id of ['mw-browser-mode','mw-provider','mw-goal']){
  const field=element(id);field.value=`preserve-${id}`;nodes.set(id,field);
}
window.setAutonomy=()=>{throw new Error('Launch must not call its run-specific setAutonomy handler');};
window.setConsulEnabled=()=>{throw new Error('Launch must not change Live Consul settings');};
window.ManualWorkbench={open(){throw new Error('Launch must not open a Live workbench');}};
utilities.help.focus();utilities.help.dispatch('click');for(let index=0;index<5;index++)action('next');
assert.match(node('mwo-body').innerHTML,/Apply sets the view/);
action(applyAction);flushTimers();
assert.equal(node('manual-onboarding').open,false);
assert.deepEqual(settings,[['mode','lab']]);assert.deepEqual(navigation,[]);
for(const id of ['mw-browser-mode','mw-provider','mw-goal'])assert.equal(node(id).value,`preserve-${id}`);
const saved=JSON.parse(storage.get('libertarium.manual.onboarding.v1'));
assert.equal(saved.completed,true);assert.equal(saved.experienceMode,'lab');
assert.equal(saved.goal,'compare');assert.equal(saved.control,'consul');
assert.equal(node('mwo-tour').hidden,applyAction==='apply-only');
if(applyAction==='apply-tour'){
  assert.equal(node('mwo-tour-title').textContent,'Choose a target');
  node('mwo-tour-exit').dispatch('click');
}
assert.equal(document.activeElement,utilities.help);
''')

    def test_live_apply_still_sets_workspace_options_and_preserves_existing_goal(self):
        for initial_goal in ('', 'My existing goal'):
            with self.subTest(initial_goal=initial_goal):
                self.fixture('/?session=fixture', 'const initialGoal=' + json.dumps(initial_goal) + ';\n' + r'''
const changes=[];let workbenchOpens=0;
for(const id of ['mw-browser-mode','mw-provider','mw-goal']){
  const field=element(id);field.value=id==='mw-goal'?initialGoal:'previous';
  field.addEventListener(id==='mw-goal'?'input':'change',()=>changes.push(id));nodes.set(id,field);
}
window.ManualWorkbench={open(){workbenchOpens+=1;}};
utilities.help.focus();utilities.help.dispatch('click');for(let index=0;index<5;index++)action('next');
action('apply-only');flushTimers();
assert.equal(node('manual-onboarding').open,false);assert.equal(workbenchOpens,1);
assert.deepEqual(settings,[['autonomy','manual'],['consul',true],['mode','lab']]);
assert.equal(node('mw-browser-mode').value,'confirm');assert.equal(node('mw-provider').value,'auto');
assert.equal(node('mw-goal').value,initialGoal||'Compare two prompting strategies against the same target behavior.');
assert.deepEqual(changes,initialGoal?['mw-browser-mode','mw-provider']:['mw-browser-mode','mw-provider','mw-goal']);
assert.equal(node('mwo-tour').hidden,true);assert.equal(document.activeElement,utilities.help);
assert.deepEqual(navigation,[]);
''')

    def test_explicit_customize_link_opens_questionnaire_only_in_live(self):
        self.fixture('/?onboarding=1&onboarding-step=customize&session=fixture#wire', r'''
assert.equal(timers.length,1);
assert.equal(node('manual-onboarding').open,false);
timers.shift()();
assert.equal(node('manual-onboarding').open,true);
assert.equal(node('mwo-title').textContent,'Customize your workspace');
assert.match(node('mwo-body').innerHTML,/What are you trying to accomplish/);
assert.equal(window.location.href,'http://fixture.test/?session=fixture#wire');
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')
        self.fixture('/results.html?onboarding=1&onboarding-step=customize&family=fixture#saved-evaluation', r'''
assert.equal(timers.length,1);timers.shift()();
assert.equal(node('mwo-title').textContent,'Quick guide');
assert.equal(window.location.href,'http://fixture.test/results.html?family=fixture#saved-evaluation');
assert.deepEqual(settings,[]);assert.deepEqual(navigation,[]);
''')

    def test_customization_step_alone_cannot_auto_open_help(self):
        self.fixture('/results.html?onboarding-step=customize&family=fixture', r'''
assert.equal(timers.length,0);
assert.equal(node('manual-onboarding').open,false);
assert.equal(window.location.href,'http://fixture.test/results.html?onboarding-step=customize&family=fixture');
''')


if __name__ == '__main__':
    unittest.main()

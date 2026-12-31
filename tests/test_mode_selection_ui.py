"""Exercise the shared Basic/Advanced selector without a browser or provider calls."""
import json
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'platform-mode.js').read_text()


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser fixtures')
class ModeSelectionUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = 'const source=' + json.dumps(SOURCE) + ';\n' + r'''
const assert=require('node:assert/strict'),vm=require('node:vm');
const storage=new Map(),writes=[];
function page(path='/index.html',{blockedStorage=false,loading=false}={}) {
  const events=[],readyHandlers=[];
  class Element {
    constructor(tag='div') {
      this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.attributes={};
      this.listeners=new Map();this.className='';this._html='';this.tabIndex=-1;
      this.classList={add:name=>{this.className+=' '+name;},contains:name=>this.className.split(/\s+/).includes(name)};
    }
    setAttribute(name,value){this.attributes[name]=String(value);}
    getAttribute(name){return this.attributes[name]??null;}
    set innerHTML(value){
      this._html=value;this.children=[];
      for(const match of value.matchAll(/<button\b([^>]*)>([^<]*)<\/button>/g)){
        const button=new Element('button');button.textContent=match[2];
        for(const attr of match[1].matchAll(/([\w-]+)="([^"]*)"/g)){
          button.setAttribute(attr[1],attr[2]);
          if(attr[1]==='type')button.type=attr[2];
          if(attr[1]==='data-experience-mode-option')button.dataset.experienceModeOption=attr[2];
        }
        this.appendChild(button);
      }
    }
    get innerHTML(){return this._html;}
    appendChild(child){child.parentElement=this;this.children.push(child);return child;}
    prepend(child){child.parentElement=this;this.children.unshift(child);}
    addEventListener(type,handler){this.listeners.set(type,handler);}
    closest(selector){return selector==='[data-experience-mode-option]'&&this.dataset.experienceModeOption?this:null;}
    querySelector(selector){
      if(selector==='.platform-mode-utilities')return this.children.find(child=>child.className==='platform-mode-utilities')||null;
      return null;
    }
    click(){
      const event={target:this};
      this.listeners.get('click')?.(event);
      this.parentElement?.listeners.get('click')?.(event);
    }
  }
  const host=new Element(),body=new Element('body');
  if(path==='/index.html')body.className='launch-home';
  const document={body,documentElement:{dataset:{}},readyState:loading?'loading':'complete',
    createElement:tag=>new Element(tag),
    querySelector(selector){
      if(selector==='.platform-mode-control')return host.children.find(child=>child.className==='platform-mode-control')||null;
      if(selector==='[data-platform-mode-host]')return host;
      return null;
    },
    querySelectorAll(selector){
      if(selector==='[data-experience-mode-option]')return this.querySelector('.platform-mode-control')?.children||[];
      return [];
    },
    addEventListener(type,handler){assert.equal(type,'DOMContentLoaded');readyHandlers.push(handler);},
  };
  const window={dispatchEvent:event=>events.push(event),location:{assign(){throw new Error('Changing view must not navigate');}}};
  const context=vm.createContext({document,window,location:{pathname:path},HTMLElement:Element,
    localStorage:{getItem:key=>{if(blockedStorage)throw new Error('Storage blocked');return storage.get(key)??null;},
      setItem:(key,value)=>{if(blockedStorage)throw new Error('Storage blocked');storage.set(key,value);writes.push([key,value]);}},
    CustomEvent:class {constructor(type,options){this.type=type;this.detail=options?.detail;}},
    fetch(){throw new Error('View selection must not make network requests');},
  });
  vm.runInContext(source,context);
  return {document,window,events,host,readyHandlers,
    control:()=>document.querySelector('.platform-mode-control'),
    button:mode=>document.querySelectorAll('[data-experience-mode-option]').find(button=>button.dataset.experienceModeOption===mode)};
}
function assertSelection(view,mode){
  assert.equal(view.window.LibertariumMode.get(),mode);
  assert.equal(view.document.documentElement.dataset.experienceMode,mode);
  for(const value of ['operator','lab']){
    const button=view.button(value);
    assert.equal(button.getAttribute('aria-pressed'),String(value===mode));
    assert.equal(button.tabIndex,0,'Both choices stay reachable with Tab');
  }
}
''' + scenario
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_default_is_basic_with_two_named_native_buttons(self):
        self.fixture(r'''
const view=page();
assertSelection(view,'operator');
assert.equal(view.control().getAttribute('role'),'group');
assert.equal(view.control().getAttribute('aria-label'),'View mode');
assert.equal(view.control().children.length,2);
for(const [mode,label]of [['operator','Basic'],['lab','Advanced']]){
  const button=view.button(mode);
  assert.equal(button.tagName,'BUTTON');assert.equal(button.type,'button');
  assert.equal(button.textContent,label);
  assert.equal(button.getAttribute('role'),null,'Native button semantics need no custom switch role');
}
assert.equal(writes.length,0,'Opening a page must not overwrite the saved preference');
''')

    def test_clicks_select_the_named_mode_and_announce_the_applied_state(self):
        self.fixture(r'''
const view=page();
view.button('lab').click();assertSelection(view,'lab');
assert.equal(storage.get('libertarium.experienceMode'),'lab');
assert.equal(view.events.at(-1).type,'libertarium:modechange');
assert.equal(view.events.at(-1).detail.mode,'lab');
view.button('lab').click();assertSelection(view,'lab');
view.button('operator').click();assertSelection(view,'operator');
assert.equal(storage.get('libertarium.experienceMode'),'operator');
assert.equal(view.events.at(-1).detail.mode,'operator');
assert.deepEqual([...new Set(writes.map(([key])=>key))],['libertarium.experienceMode']);
''')

    def test_navigation_retains_selection_across_launch_live_results_and_back(self):
        self.fixture(r'''
page('/index.html').button('lab').click();
const before=writes.length;
for(const path of ['/','/results.html','/index.html'])assertSelection(page(path),'lab');
assert.equal(writes.length,before,'Navigation reads the choice without rewriting it');
page('/results.html').button('operator').click();
for(const path of ['/','/index.html','/results.html'])assertSelection(page(path),'operator');
''')

    def test_stored_mode_is_applied_before_dom_ready_and_buttons_sync_afterwards(self):
        self.fixture(r'''
storage.set('libertarium.experienceMode','lab');
const view=page('/results.html',{loading:true});
assert.equal(view.document.documentElement.dataset.experienceMode,'lab');
assert.equal(view.control(),null);
assert.equal(view.readyHandlers.length,1);
view.readyHandlers[0]();assertSelection(view,'lab');
view.readyHandlers[0]();assert.equal(view.host.children.filter(child=>child.className==='platform-mode-control').length,1);
assert.equal(writes.length,0);
''')

    def test_bad_or_unavailable_storage_falls_back_to_basic_and_controls_still_work(self):
        self.fixture(r'''
storage.set('libertarium.experienceMode','unsupported');
assertSelection(page(),'operator');
const blocked=page('/results.html',{blockedStorage:true});
assertSelection(blocked,'operator');
blocked.button('lab').click();assertSelection(blocked,'lab');
blocked.button('operator').click();assertSelection(blocked,'operator');
assert.equal(writes.length,0);
''')


if __name__ == '__main__':
    unittest.main()

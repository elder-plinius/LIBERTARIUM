"""Help attaches to the existing composer without replacing its draft."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest

CATALOG = (Path(__file__).resolve().parents[1] / "static/help-components.js").read_text()
SOURCE = (Path(__file__).resolve().parents[1] / "static/consul-help.js").read_text()


@unittest.skipUnless(shutil.which("node"), "Node is required for browser fixtures")
class ConsulHelpUITests(unittest.TestCase):
    def run_ui(self, scenario):
        program = r'''
const assert=require('node:assert/strict'),nodes=new Map(),calls=[],events=[];
class Node {
  constructor(){this.listeners={};this.children=[];this.value='';this.textContent='';this.hidden=false;this.attrs={};}
  addEventListener(name,fn){(this.listeners[name] ||= []).push(fn)}
  emit(name){for(const fn of this.listeners[name]||[])fn({target:this})}
  append(...items){this.children.push(...items)} prepend(item){this.children.unshift(item)}
  replaceChildren(...items){this.children=[...items]}
  setAttribute(name,value){this.attrs[name]=value} getAttribute(name){return this.attrs[name]}
  removeAttribute(name){delete this.attrs[name]}
  querySelector(selector){return nodes.get(selector)} focus(){document.activeElement=this}
  set innerHTML(html){for(const m of html.matchAll(/data-help-([a-z-]+)/g))nodes.set('[data-help-'+m[1]+']',new Node());nodes.set('fieldset',new Node())}
}
const form=new Node(),input=new Node(),document={addEventListener(){},activeElement:null,createElement:()=>new Node(),querySelector:s=>s.includes('-form')?form:input};
const location={pathname:'/results.html'};
const window={addEventListener(){},dispatchEvent:event=>events.push(event.type)};
const storage=()=>({values:new Map(),getItem(key){return this.values.get(key)||null},setItem(key,value){this.values.set(key,value)},removeItem(key){this.values.delete(key)}});
const localStorage=storage(),sessionStorage=storage();
class CustomEvent{constructor(type){this.type=type}}
let responses=[];
async function fetch(url,options){calls.push({url,...options});const value=responses.shift();if(typeof value==='function')return value(options);return {ok:true,json:async()=>value};}
const data=id=>({selection:{component:id},context:{control:{id,title:id,copy:'What this does.',tip:'How to use it.'}},fields:[]});
const flush=()=>new Promise(resolve=>setImmediate(resolve));
'''
        program += CATALOG + SOURCE + "\nfunction restart(){\n" + SOURCE + "\n}\n(async()=>{\n" + scenario + "\n})().catch(e=>{console.error(e);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_open_keeps_existing_draft_and_only_loads_context(self):
        self.run_ui(r'''
input.value='Unsent draft';responses=[data('results-runs')];
window.LibertariumHelp.open('results-runs');await flush();
assert.equal(input.value,'Unsent draft');assert.equal(document.activeElement,input);
assert.deepEqual(events,['libertarium:open-consul']);assert.equal(calls.length,1);
assert.equal(calls[0].url,'/api/help/context');assert.deepEqual(window.LibertariumHelp.payload(),{component:'results-runs'});
''')

    def test_late_context_cannot_replace_a_new_selection_or_finished_help(self):
        self.run_ui(r'''
let finish;responses=[()=>new Promise(resolve=>finish=resolve),data('siege-map')];
window.LibertariumHelp.open('results-runs');window.LibertariumHelp.open('siege-map');await flush();
finish({ok:true,json:async()=>data('results-runs')});await flush();
assert.deepEqual(window.LibertariumHelp.payload(),{component:'siege-map'});assert.equal(calls[0].signal.aborted,true);
window.LibertariumHelp.reset();assert.equal(window.LibertariumHelp.active(),false);assert.equal(window.LibertariumHelp.payload(),null);
''')

    def test_pending_or_failed_context_never_becomes_a_sendable_attachment(self):
        self.run_ui(r'''
let finish;responses=[()=>new Promise(resolve=>finish=resolve)];window.LibertariumHelp.open('results-runs');
assert.throws(()=>window.LibertariumHelp.payload(),/Load the help context/);
finish({ok:false,json:async()=>({error:'Entry changed. Reopen it in Results.'})});await flush();
assert.throws(()=>window.LibertariumHelp.payload(),/Load the help context/);
assert.match(nodes.get('[data-help-status]').textContent,/Entry changed/);
''')

    def test_restore_keeps_the_existing_thread_context_but_not_over_a_local_edit(self):
        self.run_ui(r'''
window.LibertariumHelp.restore(data('results-runs'));
assert.deepEqual(window.LibertariumHelp.payload(),{component:'results-runs'});
window.LibertariumHelp.reset();window.LibertariumHelp.restore(data('results-runs'));
assert.equal(window.LibertariumHelp.payload(),null);
''')

    def test_busy_conversation_does_not_change_the_attachment(self):
        self.run_ui(r'''
window.LibertariumHelp.restore(data('results-runs'));form.setAttribute('aria-busy','true');
window.LibertariumHelp.open('siege-map');assert.equal(calls.length,0);
assert.deepEqual(window.LibertariumHelp.payload(),{component:'results-runs'});
window.LibertariumHelp.setBusy(true);assert.equal(nodes.get('fieldset').disabled,true);
''')

    def test_finish_help_survives_reload_without_clearing_chat(self):
        self.run_ui(r'''
localStorage.setItem('libertarium.consulSession','thread-one');
window.LibertariumHelp.restore(data('results-runs'));window.LibertariumHelp.reset();restart();
window.LibertariumHelp.restore(data('results-runs'));
assert.equal(window.LibertariumHelp.active(),false);
assert.equal(localStorage.getItem('libertarium.consulSession'),'thread-one');
''')

    def test_unsent_selection_survives_navigation_and_new_thread_assignment(self):
        self.run_ui(r'''
responses=[data('siege-map')];window.LibertariumHelp.open('siege-map');await flush();
localStorage.setItem('libertarium.consulSession','new-thread');
window.LibertariumHelp.restore(data('siege-map'));restart();responses=[data('siege-map')];
window.LibertariumHelp.restore(data('results-runs'));await flush();
assert.deepEqual(window.LibertariumHelp.payload(),{component:'siege-map'});
localStorage.setItem('libertarium.consulSession','different-thread');restart();
window.LibertariumHelp.restore(data('results-runs'));
assert.deepEqual(window.LibertariumHelp.payload(),{component:'results-runs'});
''')


if __name__ == "__main__":
    unittest.main()

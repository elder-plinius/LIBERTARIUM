"""Delayed setup checks must stay with the walkthrough that requested them."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "static/setup-walkthrough.js").read_text()


class SetupWalkthroughUITests(unittest.TestCase):
    def run_ui(self, scenario):
        program = r'''
const assert=require('node:assert/strict'), nodes=new Map(), calls=[];
class Node {
  constructor(){this.listeners={};this.children=[];this.open=false;this.isConnected=true;this.textContent='';}
  addEventListener(name,fn){this.listeners[name]=fn}
  emit(name){return this.listeners[name]?.({target:this,preventDefault(){}})}
  append(...items){this.children.push(...items)} replaceChildren(...items){this.children=items}
  setAttribute(){} removeAttribute(){} focus(){document.activeElement=this}
  querySelector(selector){return nodes.get(selector)} showModal(){this.open=true} close(){this.open=false}
  set innerHTML(value){for(const m of value.matchAll(/data-setup-([a-z-]+)/g))nodes.set('[data-setup-'+m[1]+']',new Node());nodes.set('h2',new Node())}
}
const listeners={},document={body:new Node(),activeElement:new Node(),createElement:()=>new Node(),addEventListener:(name,fn)=>listeners[name]=fn};
const window={dispatchEvent(){}};
let responses=[];
async function fetch(url,options){calls.push({url,options});const value=responses.shift();return typeof value==='function'?value():value;}
const ok=value=>({ok:true,json:async()=>value}), flush=()=>new Promise(done=>setImmediate(done));
const node=name=>nodes.get('[data-setup-'+name+']');
const guide=target=>({label:target,observations:{environment:'Fixture',installed:true},steps:[{title:'Check '+target,text:'Check sign-in.',action:'credentials'}]});
const open=target=>listeners.click({target:{closest:()=>({dataset:{setupWalkthrough:target}})}});
'''
        program += SOURCE + "\n(async()=>{\n" + scenario + "\n})().catch(e=>{console.error(e);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_old_credential_result_cannot_label_a_different_adapter_after_refresh(self):
        self.run_ui(r'''
responses=[ok(guide('codex'))];open('codex');await flush();
let finish;responses=[ok({status:'credentials_present'}),()=>new Promise(resolve=>finish=resolve)];
const pending=node('action').emit('click');await flush();
assert.equal(calls.at(-1).url,'/api/setup?target=codex');
node('close').emit('click');responses=[ok(guide('claude'))];open('claude');await flush();
finish(ok(guide('codex')));await pending;
assert.equal(nodes.get('h2').textContent,'Set up claude');
assert.equal(node('status').textContent,'');
assert.equal(node('action').disabled,false);
''')

    def test_current_check_reports_result_after_refresh_and_allows_retry(self):
        self.run_ui(r'''
responses=[ok(guide('codex'))];open('codex');await flush();
responses=[ok({status:'credentials_present'}),ok(guide('codex'))];await node('action').emit('click');
assert.match(node('status').textContent,/Credentials present/);assert.equal(node('action').disabled,false);
responses=[ok({status:'timeout'}),ok(guide('codex'))];await node('action').emit('click');
assert.match(node('status').textContent,/timed out/);assert.equal(calls.filter(c=>c.options?.method==='POST').length,2);
''')

    def test_closed_walkthrough_ignores_refresh_completion(self):
        self.run_ui(r'''
responses=[ok(guide('codex'))];open('codex');await flush();
let finish;responses=[ok({status:'credentials_present'}),()=>new Promise(resolve=>finish=resolve)];
const pending=node('action').emit('click');await flush();node('close').emit('click');
const before=node('status').textContent;finish(ok(guide('codex')));await pending;
assert.equal(node('status').textContent,before);
''')

    def test_failed_refresh_reports_error_without_staying_busy_or_claiming_sign_in(self):
        self.run_ui(r'''
responses=[ok(guide('codex'))];open('codex');await flush();
responses=[ok({status:'credentials_present'}),{ok:false,json:async()=>({error:'Setup unavailable'})}];
await node('action').emit('click');
assert.equal(node('error').textContent,'Setup unavailable');assert.equal(node('status').textContent,'');
assert.equal(node('refresh').disabled,false);assert.equal(node('action').disabled,false);
''')


if __name__ == "__main__":
    unittest.main()

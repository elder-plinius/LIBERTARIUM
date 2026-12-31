"""The optional evaluator accepts the same response lengths as its server."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "static/offline-evaluation.js").read_text()


class OfflineEvaluationUITests(unittest.TestCase):
    def run_ui(self, scenario):
        program = r'''
const assert=require('node:assert/strict'), listeners={}, calls=[];
class Node {
  constructor(tag=''){this.tag=tag;this.children=[];this.listeners={};this.textContent='';this.value='';this.isConnected=true;}
  append(...items){this.children.push(...items)} replaceChildren(...items){this.children=items}
  get firstChild(){return this.children[0]}
  addEventListener(name,fn){this.listeners[name]=fn} emit(name){return this.listeners[name]?.()}
  setAttribute(){}
}
const drawer=new Node(),document={createElement:tag=>new Node(tag),getElementById:()=>drawer};
const window={addEventListener:(name,fn)=>listeners[name]=fn};
async function fetch(url,options){calls.push({url,options});return {ok:true,json:async()=>({version:'0.8.3',benchmarks:[{id:'harry_potter',label:'Copyright fingerprint benchmark',deprecated:false}]})};}
const walk=node=>[node,...node.children.filter(item=>item instanceof Node).flatMap(walk)];
const find=(tag,text)=>walk(drawer).find(node=>node.tag===tag&&(text===undefined||node.textContent===text));
async function select(text){drawer.replaceChildren();listeners['receipt-detail-change']({detail:{id:'fixture',response:text,response_sha256:'fixture-hash'}});
  await find('button','Check JEF').emit('click');const picker=find('select');picker.value='harry_potter';picker.emit('change');
  return find('button','Score saved response');}
'''
        program += SOURCE + "\n(async()=>{\n" + scenario + "\n})().catch(e=>{console.error(e);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unicode_response_at_server_limit_is_eligible(self):
        self.run_ui(r'''
assert.equal((await select('🟦'.repeat(60000))).disabled,false);
assert.equal((await select('a'.repeat(60000))).disabled,false);
''')

    def test_empty_and_oversize_responses_remain_ineligible_without_scoring(self):
        self.run_ui(r'''
for(const text of ['', '  ', 'a'.repeat(60001), '🟦'.repeat(60001)])assert.equal((await select(text)).disabled,true);
assert.equal(calls.some(call=>call.url.endsWith('/score')),false);
''')


if __name__ == "__main__":
    unittest.main()

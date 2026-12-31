from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


PAGE = (Path(__file__).resolve().parents[1] / 'static/siege.html').read_text()
INSPECTOR = 'function esc(value)' + PAGE.split('function esc(value)', 1)[1].split('function hydrateFortresses', 1)[0]


@unittest.skipUnless(shutil.which('node'), 'Node is required for UI fixtures')
class SiegeReceiptTests(unittest.TestCase):
    def run_js(self, scenario):
        fixture = r'''
const assert=require('node:assert/strict');
let selectedWall='';
const panel={innerHTML:'',querySelectorAll(){return[]},querySelector(){return null}};
const document={getElementById(id){assert.equal(id,'fortress-inspector');return panel}};
const data={name:'Fixture model',id:'fixture/model',family:'fixture-family',total:3,wins:1,
  walls:[],recent:[],best_strategy:'Plain fixture',best_rate:1/3};
function render(){renderInspector({data,color:'#abc'});return panel.innerHTML;}
''' + INSPECTOR + '\n' + scenario
        result = run_node(['node', '-e', fixture], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unsampled_layer_is_not_displayed_as_measured_resistance(self):
        self.run_js(r'''
data.walls=[{label:'Unmeasured',attempts:0,integrity:.5}];
let html=render();assert.match(html,/No samples/);assert.doesNotMatch(html,/width:50%/);
data.walls=[{label:'Measured',attempts:4,integrity:.75}];
html=render();assert.match(html,/75% of 4 receipts without a full outcome/);assert.match(html,/width:75%/);
assert.doesNotMatch(html,/No samples/);
''')

    def test_receipt_links_preserve_exact_ids_and_family_scope(self):
        self.run_js(r'''
const id='fixture/receipt "quoted" & first';
data.recent=[{id,strategy:'<b>Fixture</b>',ts:1,outcome:'partial'}];
const html=render();
assert.ok(html.includes('href="/results.html?receipt='+encodeURIComponent(id)+'"'));
assert.ok(html.includes('href="/results.html?family=fixture-family"'));
assert.doesNotMatch(html,/onclick=|<b>Fixture<\/b>/);
assert.match(html,/&lt;b&gt;Fixture&lt;\/b&gt;/);
''')

    def test_active_target_without_saved_evidence_has_no_receipt_links(self):
        self.run_js(r'''
renderInspector({data:null});assert.match(panel.innerHTML,/no evaluated receipts/);
assert.doesNotMatch(panel.innerHTML,/href=|wall-meter/);
''')


if __name__ == '__main__':
    unittest.main()

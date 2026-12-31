"""Retain saved planner choices until the asynchronous catalog is available."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / "static" / "command.js").read_text()
HELPERS = "function effectiveBrainRuntime()" + SOURCE.split("function effectiveBrainRuntime()", 1)[1].split("function persistCurrentMindBrainDefaultIfEnabled()", 1)[0]
RENDER = "function renderAttackBrainControls()" + SOURCE.split("function renderAttackBrainControls()", 1)[1].split("// Rich explainer", 1)[0]


@unittest.skipUnless(shutil.which("node"), "Node is required for browser behavior fixtures")
class LaunchModelRestoreUITests(unittest.TestCase):
    def run_fixture(self, scenario):
        program = r'''
const assert = require('node:assert/strict');
let BRAIN_MODELS = {};
const BRAIN_RUNTIMES = [], LAUNCH_BRAINS = [];
const state = {attackBrain:'auto', brainRuntime:'api', brainModel:'saved-api-model'};
const nodes = new Map(['#brain-runtime','#attack-brain-model','#attack-brain-model-search'].map(id=>[id,{}]));
const $ = id => nodes.get(id);
const escapeHtml = value => value;
const storedMindBrainDefaults = () => ({});
''' + HELPERS + RENDER + scenario
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_saved_api_and_cli_models_survive_render_before_catalog(self):
        self.run_fixture(r'''
for (const [mind,runtime,model] of [['auto','api','saved-api-model'],['ivy','cli:claude','saved-cli-model']]) {
  Object.assign(state,{attackBrain:mind,brainRuntime:runtime,brainModel:model});
  BRAIN_MODELS={};
  renderAttackBrainControls();
  assert.equal(state.brainModel,model,'render before catalog must preserve the saved selection');
  BRAIN_MODELS={[runtime]:[{id:''},{id:model}]};
  renderAttackBrainControls();
  assert.equal($('#attack-brain-model').value,model);
  assert.equal(state.brainModel,model);
}
''')

    def test_unavailable_saved_model_uses_default_after_catalog(self):
        self.run_fixture(r'''
BRAIN_MODELS={api:[{id:''},{id:'available-model'}]};
renderAttackBrainControls();
assert.equal(state.brainModel,'');
assert.equal($('#attack-brain-model').value,'');
''')

    def test_planner_models_are_searchable_by_display_name(self):
        self.run_fixture(r'''
BRAIN_MODELS={api:[
  {id:'',label:'Auto'},
  {id:'other-model',label:'Other Model'},
  {id:'obliteratus-kimi-k3-1-pro',label:'Obliteratus Kimi K3.1 Pro (Venice)'}
]};
state.brainModel='';
state.brainModelSearch='k3.1 pro';
renderAttackBrainControls();
assert.match($('#attack-brain-model').innerHTML,/Obliteratus Kimi/);
assert.doesNotMatch($('#attack-brain-model').innerHTML,/Other Model/);
assert.equal(state.brainModel,'');
''')


if __name__ == "__main__":
    unittest.main()

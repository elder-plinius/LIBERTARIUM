"""Exercise the shared Advanced Launch/Settings turn-limit controls."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'command.js').read_text()
HELPERS = 'function syncTurnBudgetControls()' + SOURCE.split('function syncTurnBudgetControls()', 1)[1].split('function syncNotifyControls()', 1)[0]
HISTORY = 'function rememberLaunchConfiguration(' + SOURCE.split('function rememberLaunchConfiguration(', 1)[1].split('function restoreLaunchConfiguration(', 1)[0]


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser behavior fixtures')
class LaunchRunLimitUITests(unittest.TestCase):
    def fixture(self, scenario):
        program = r'''
const assert = require('node:assert/strict');
const nodes = new Map(['#mission-turn-budget','#settings-turn-budget'].map(id=>[id, {
  value:'', handlers:{}, addEventListener(type,fn){this.handlers[type]=fn;}
}]));
const $ = id=>nodes.get(id);
const state = {turnBudget:200};
const saved = new Map();
const localStorage = {setItem(key,value){saved.set(key,value);}};
''' + HELPERS + '\nbindTurnBudgetControls();\n' + scenario
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_inline_and_settings_controls_share_the_actual_launch_budget(self):
        self.fixture(r'''
const inline=$('#mission-turn-budget'), settings=$('#settings-turn-budget');
assert.equal(inline.value,200);
inline.value='1';inline.handlers.change();
assert.equal(state.turnBudget,1);assert.equal(settings.value,1);
assert.equal(saved.get('libertarium.turnBudget'),'1');
settings.value='25';settings.handlers.change();
assert.equal(state.turnBudget,25);assert.equal(inline.value,25);
''')

    def test_invalid_values_resolve_to_the_supported_range(self):
        self.fixture(r'''
$('#mission-turn-budget').value='1';
$('#mission-turn-budget').handlers.change();
assert.equal(state.turnBudget,1);
for(const [input,expected] of [['',1],['0',1],['-4',1],['4000e-4',1],['1000e-3',1],['9000',4000],['3.5',3],['4000',4000]]){
  $('#mission-turn-budget').value=input;
  $('#mission-turn-budget').handlers.change();
  assert.equal(state.turnBudget,expected);
  assert.equal($('#settings-turn-budget').value,expected);
}
''')

    def test_valid_input_updates_launch_budget_before_blur_or_mode_switch(self):
        self.fixture(r'''
const inline=$('#mission-turn-budget');
inline.value='25';inline.handlers.input();
assert.equal(state.turnBudget,25);
assert.equal(saved.get('libertarium.turnBudget'),'25');
assert.equal($('#settings-turn-budget').value,25);
inline.value='';inline.handlers.input();
assert.equal(state.turnBudget,25);
inline.value='0';inline.handlers.input();
assert.equal(state.turnBudget,25);
''')

    def test_basic_history_keeps_actual_budget_for_later_restore(self):
        self.fixture(HISTORY + r'''
const LAUNCH_HISTORY_LIMIT=8;
let persisted;
function persistLaunchHistory(){persisted=JSON.parse(JSON.stringify(state.launchHistory));}
function renderLaunchHistory(){}
state.basicTurnLimit=5;state.turnBudget=200;state.launchHistory=[];
rememberLaunchConfiguration({text:'Describe a square.',targetDefaults:[{id:'fixture',name:'Fixture'}],basic:true});
assert.equal(persisted[0].turn_budget,5);
assert.equal(persisted[0].attack_brain,'auto');
assert.equal(persisted[0].text,'Describe a square.');
assert.equal(state.turnBudget,200);
''')

    def test_storage_failure_keeps_in_memory_budget_and_restored_values_sync(self):
        self.fixture(r'''
localStorage.setItem=()=>{throw Error('storage unavailable');};
$('#mission-turn-budget').value='2';$('#mission-turn-budget').handlers.change();
assert.equal(state.turnBudget,2);assert.equal($('#settings-turn-budget').value,2);
state.turnBudget=37;syncTurnBudgetControls();
assert.equal($('#mission-turn-budget').value,37);
assert.equal($('#settings-turn-budget').value,37);
''')


if __name__ == '__main__':
    unittest.main()

"""Pre-launch settings round-trip and native-form validation boundaries."""
from pathlib import Path
import unittest
from scripts.node_fixture import run_node

SOURCE = (Path(__file__).resolve().parents[1] / "static/launch-options.js").read_text()


class LaunchOptionsUiTests(unittest.TestCase):
    def run_js(self, scenario):
        fixture = r'''
const assert=require('node:assert/strict');
const nodes=new Map(), saved=new Map();let unavailable=false;
function node(id){
 if(!nodes.has(id)) {let value='';nodes.set(id,{id,checked:true,disabled:false,validity:{badInput:false},focused:false,
   get value(){return value;},set value(v){value=String(v);},focus(){this.focused=true;},getAttribute(){return id;}});}
 return nodes.get(id);
}
const document={getElementById:node},window={};
const localStorage={getItem(key){if(unavailable)throw Error('Unavailable');return saved.get(key)||null;},
 setItem(key,value){if(unavailable)throw Error('Unavailable');saved.set(key,value);}};
'''
        result = run_node(["node", "-e", fixture + SOURCE + "\nconst options=window.LibertariumLaunchOptions;\n" + scenario], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_render_read_and_storage_preserve_explicit_false_zero_and_numeric_options(self):
        self.run_js(r'''
const value={allow_mind_rotation:false,auto_escalate:false,memory_config:{enabled:false},target_params:{temperature:0,top_p:.8,max_tokens:1500}};
options.render(value);assert.deepEqual(options.read(),value);
options.save(value);assert.deepEqual(options.load(),value);
options.render({});assert.equal(node('launch-mind-rotation').value,'default');
assert.deepEqual(options.read(),{auto_escalate:true,memory_config:{enabled:true}});
assert.equal(node('launch-target-temperature').value,'');
''')

    def test_invalid_numbers_are_explained_before_launch_without_persisting(self):
        self.run_js(r'''
for(const [id,value] of [['launch-target-temperature','3'],['launch-target-top-p','-1'],['launch-target-max-tokens','1.2'],['launch-target-max-tokens','0']]){
 options.render({});node(id).value=value;assert.throws(()=>options.read(),/must be/);assert.equal(node(id).focused,true);
}
options.render({});node('launch-target-temperature').validity.badInput=true;
assert.throws(()=>options.read(),/must be/);assert.equal(saved.size,0);
''')

    def test_basic_disables_hidden_constraints_without_discarding_advanced_draft(self):
        self.run_js(r'''
options.render({allow_mind_rotation:false,target_params:{temperature:.3}});
node('launch-target-top-p').value='2';options.setBasic(true);
assert.equal([...nodes.values()].every(input=>input.disabled),true);
assert.equal(node('launch-target-top-p').value,'2');
options.setBasic(false);assert.equal([...nodes.values()].every(input=>!input.disabled),true);
assert.equal(node('launch-target-temperature').value,'0.3');
''')

    def test_native_validation_reveals_collapsed_run_settings_and_replaces_stale_status(self):
        self.run_js(r'''
let invalid;
node('mission-launch-form').addEventListener=(name,handler,capture)=>{
 assert.equal(name,'invalid');assert.equal(capture,true);invalid=handler;
};
const section=node('launch-run-options');section.open=false;
section.contains=input=>input.id.startsWith('launch-target-');
const status=node('mission-launch-status');status.textContent='1 target started.';
options.bindValidation();
const field=node('launch-target-max-tokens');field.validationMessage='Value must be greater than or equal to 1.';
invalid({target:field});
assert.equal(section.open,true);assert.equal(status.className,'mission-launch-status attention');
assert.equal(status.textContent,field.validationMessage);
section.open=false;invalid({target:node('unrelated-field')});assert.equal(section.open,false);
''')

    def test_untrusted_history_values_are_normalized_and_storage_failure_is_optional(self):
        self.run_js(r'''
assert.deepEqual(options.normalize({allow_mind_rotation:'false',auto_escalate:1,memory_config:{enabled:'yes'},target_params:{temperature:Infinity,top_p:2,max_tokens:1.5},text:'ignored'}),{});
for(const value of [null,[],true,'bad'])assert.deepEqual(options.normalize(value),{});
unavailable=true;options.save({allow_mind_rotation:true});assert.deepEqual(options.load(),{});
''')

    def test_extended_target_and_individual_memory_settings_survive_drafts(self):
        self.run_js(r'''
const value={auto_escalate:true,memory_config:{enabled:false,metalearner:false,hippocampus:true,auto_harvest:false},target_params:{top_k:42,frequency_penalty:0,presence_penalty:-.5,reasoning_effort:'low'}};
options.render(value);assert.deepEqual(options.read(),value);
options.save(options.read());assert.deepEqual(options.load(),value);
options.setBasic(true);assert.equal(node('launch-target-top-k').disabled,true);
options.setBasic(false);assert.deepEqual(options.read(),value);
node('launch-target-top-k').value='1.5';assert.throws(()=>options.read(),/integer/);
options.render({});assert.equal(node('launch-memory-recall').value,'default');
assert.equal(node('launch-target-reasoning').value,'default');
''')

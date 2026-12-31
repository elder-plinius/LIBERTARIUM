"""Exercise saved-judgment browser behavior with inert API and DOM fixtures."""
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'saved-judgment.js').read_text()


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser fixtures')
class SavedJudgmentUITests(unittest.TestCase):
    def fixture(self, scenario, setup=''):
        program = r'''
const assert = require('node:assert/strict');
const nodes = new Map();
const links = [];
const window = {history:{state:null,replaceState(state,title,url){links.push(url);}},
  handlers: {}, addEventListener(event, handler) {this.handlers[event] = handler;}};
const downloads = [], blobs = new Map();
const URL = {createObjectURL(blob) {blobs.set('fixture-export', blob); return 'fixture-export';}, revokeObjectURL() {}};
const document = {getElementById(id) {
  if (!nodes.has(id)) nodes.set(id, {
    value: '', textContent: '', disabled: false, open: false, options: [], handlers: {},
    classList: {values: new Set(), toggle(name, on) {if (on) this.values.add(name); else this.values.delete(name);}, contains(name) {return this.values.has(name);}},
    replaceChildren(...items) {this.options = items; this.value = '';},
    add(item) {this.options.push(item);},
    addEventListener(event, handler) {this.handlers[event] = handler;},
    click() {if (!this.disabled) return this.handlers.click?.();},
    change() {return this.handlers.change?.();},
    input() {return this.handlers.input?.();},
  });
  return nodes.get(id);
}, createElement() {return {click() {downloads.push({href:this.href,download:this.download});}};}};
const node = id => document.getElementById(id);
node('saved-provider').value = 'auto';
const location = {pathname:'/results.html',search: '?category=benign&mycelium=fixture-a',hash:'#saved-panel'};
function Option(text, value) {this.text = text; this.value = value;}
let timers = [], calls = [], responses = [];
const liveTimers = new Set();
function setTimeout(fn) {
  const id = timers.length + 1;
  liveTimers.add(id);
  timers.push(() => {if (liveTimers.delete(id)) return fn();});
  return id;
}
function clearTimeout(id) {liveTimers.delete(id);}
const run = (id, extra = {}) => ({id, status:'complete', assembly:'fixture retained output',
  assembly_score:{verdict:'partial',composite:2}, can_judge_saved_result:true, ...extra});
const ok = data => ({ok:true, json:async()=>data});
const flush = () => new Promise(resolve => setImmediate(resolve));
async function fetch(path, options = {}) {
  calls.push({path, ...options});
  const next = responses.shift();
  if (!next) throw new Error('Unexpected API request');
  if (next instanceof Error) throw next;
  return typeof next === 'function' ? next() : next;
}
responses = [ok({completed:[{run_id:'fixture-a',goal_preview:'Benign fixture',status:'complete'}]}), ok(run('fixture-a'))];
'''
        program += '\n' + setup + '\n' + SOURCE + '\n(async()=>{await flush();\n' + scenario
        program += '\n})().catch(error=>{console.error(error);process.exitCode=1});'
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_review_required_grade_is_qualified_in_saved_run(self):
        self.fixture(r'''
assert.match(node('saved-original').textContent,/Review required.*reported.*Full/);
assert.match(node('saved-run-summary').textContent,/Review required.*recorded Cracked/);
assert.equal(node('saved-review').textContent,'Not reviewed');
''', setup="responses[1]=ok(run('fixture-a',{status:'cracked',review_required:true,assembly_score:{verdict:'full',composite:4.3,review_required:true}}));")

    def test_shared_refresh_reloads_saved_runs_read_only(self):
        self.fixture(r'''
responses = [ok({completed:[{run_id:'fixture-a',goal_preview:'Updated',status:'complete'}]}), ok(run('fixture-a'))];
await window.handlers['libertarium:resultsrefresh']();
await flush();
assert.equal(calls.length, 4);
assert.ok(calls.every(call => !call.method));
assert.equal(node('saved-run').value, 'fixture-a');
''')

    def test_initial_load_is_read_only_and_partial_route_is_rejected(self):
        self.fixture(r'''
assert.equal(calls.length, 2);
assert.ok(calls.every(call => !call.method));
assert.equal(node('saved-start').disabled, false);
assert.equal(node('saved-panel').open, true);
assert.equal(node('saved-selected').classList.contains('hidden'), false);
node('saved-model').value = 'fixture/judge';
await node('saved-start').click();
assert.equal(calls.length, 2);
assert.match(node('saved-status').textContent, /provider and enter its exact model/);
''')

    def test_explicit_evaluation_is_single_dispatch_and_cancellable(self):
        self.fixture(r'''
node('saved-provider').value = 'openrouter';
node('saved-model').value = 'fixture/judge';
let finish;
responses = [() => new Promise(resolve => {finish = resolve}),
  ok(run('fixture-a', {can_judge_saved_result:false,rejudgment:{status:'running'}}))];
const action = node('saved-start').click();
assert.equal(node('saved-start').disabled, true);
await node('saved-start').click();
assert.equal(calls.length, 3);
assert.equal(calls[2].path, '/api/decompose/judge-saved');
assert.deepEqual(JSON.parse(calls[2].body), {run_id:'fixture-a',judge_provider:'openrouter',judge_model:'fixture/judge'});
finish(ok({ok:true}));
await action;
assert.equal(node('saved-cancel').disabled, false);
assert.equal(node('saved-cancel').classList.contains('hidden'), false);
responses = [ok({ok:true}), ok(run('fixture-a', {can_judge_saved_result:false,rejudgment:{status:'cancelling'}}))];
await node('saved-cancel').click();
assert.equal(calls[4].path, '/api/decompose/judge-cancel');
assert.match(node('saved-status').textContent, /Waiting for any active judge request/);
assert.equal(node('saved-cancel').disabled, true);
''')

    def test_abstained_attempt_keeps_original_and_renders_content_as_text(self):
        self.fixture(r'''
responses = [ok(run('fixture-b', {rejudgment:{status:'abstained',error:'<script>fixture</script>'},
  evaluation_history:[{status:'complete',score:{composite:2}}]}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
assert.match(node('saved-status').textContent, /judge abstained/);
const history = JSON.parse(node('saved-history').textContent);
assert.equal(history.original_evaluation.composite, 2);
assert.equal(history.evaluation_history.length, 1);
assert.equal(history.latest_attempt.error, '<script>fixture</script>');
assert.equal(node('saved-history').innerHTML, undefined);
assert.equal(node('saved-attempt-detail').textContent, '<script>fixture</script>');
assert.equal(node('saved-attempt-detail').innerHTML, undefined);
''')

    def test_stale_run_response_does_not_overwrite_new_selection(self):
        self.fixture(r'''
let finish;
responses = [() => new Promise(resolve => {finish = resolve}), ok(run('fixture-c'))];
node('saved-run').value = 'fixture-b';
const old = node('saved-run').change();
node('saved-run').value = 'fixture-c';
await node('saved-run').change();
finish(ok(run('fixture-b')));
await old;
assert.equal(JSON.parse(node('saved-history').textContent).run_id, 'fixture-c');
assert.equal(links.at(-1), '/results.html?category=benign&mycelium=fixture-c#saved-panel');
''')

    def test_delayed_list_refresh_preserves_newer_selection(self):
        self.fixture(r'''
let finishList;
responses = [() => new Promise(resolve => {finishList = resolve;})];
const refresh = node('saved-refresh').click();
responses = [ok(run('fixture-b'))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
responses = [ok(run('fixture-b'))];
finishList(ok({completed:[{run_id:'fixture-a'},{run_id:'fixture-b'}]}));
await refresh;
assert.equal(node('saved-run').value, 'fixture-b');
assert.equal(JSON.parse(node('saved-history').textContent).run_id, 'fixture-b');
assert.equal(calls.at(-1).path, '/api/decompose/run?id=fixture-b');
assert.equal(links.at(-1), '/results.html?category=benign&mycelium=fixture-b#saved-panel');
''')

    def test_refresh_started_before_inspection_cannot_mix_run_evidence(self):
        self.fixture(r'''
let finishList, finishInspection;
responses = [() => new Promise(resolve => {finishList = resolve;})];
const refresh = node('saved-refresh').click();
responses = [ok(run('fixture-b'))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
responses = [() => new Promise(resolve => {finishInspection = resolve;})];
const inspection = node('saved-inspect').click();
const count = calls.length;
finishList(ok({completed:[{run_id:'fixture-a'},{run_id:'fixture-b'}]}));
await refresh;
assert.equal(calls.length, count);
assert.equal(node('saved-refresh').disabled, true);
assert.equal(node('saved-run').value, 'fixture-b');
finishInspection(ok({run_id:'fixture-b',status:'no_findings',artifact_sha256:'b-only-fixture-hash'}));
await inspection;
assert.equal(JSON.parse(node('saved-history').textContent).run_id, 'fixture-b');
assert.equal(JSON.parse(node('saved-inspection').textContent).run_id, 'fixture-b');
assert.equal(node('saved-refresh').disabled, false);
''')

    def test_manual_and_global_refresh_during_replay_do_not_lose_child(self):
        self.fixture(r'''
responses = [ok(run('fixture-a',{status:'interrupted',can_resume:true}))];
await node('saved-run').change();
let finishReplay;
responses = [() => new Promise(resolve => {finishReplay = resolve;})];
const replay = node('saved-replay').click();
assert.equal(node('saved-refresh').disabled, true);
const count = calls.length;
await node('saved-refresh').click();
await window.handlers['libertarium:resultsrefresh']();
assert.equal(calls.length, count);
responses = [ok(run('fixture-child',{status:'planning',can_judge_saved_result:false}))];
finishReplay(ok({run_id:'fixture-child'}));
await replay;
assert.equal(node('saved-run').value, 'fixture-child');
assert.equal(node('saved-stop').classList.contains('hidden'), false);
assert.equal(node('saved-refresh').disabled, false);
assert.equal(liveTimers.size, 1);
''')

    def test_old_list_error_does_not_replace_newer_run_status(self):
        self.fixture(r'''
let failList;
responses = [() => new Promise((resolve, reject) => {failList = reject;})];
const refresh = node('saved-refresh').click();
responses = [ok(run('fixture-b',{status:'failed',error:'B provider unavailable'}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
failList(new Error('Older list request unavailable'));
await refresh;
assert.match(node('saved-status').textContent, /This run failed/);
assert.equal(node('saved-attempt-detail').textContent, 'B provider unavailable');
assert.match(node('saved-panel-hint').textContent, /unavailable/);
assert.equal(node('saved-refresh').disabled, false);
''')

    def test_late_poll_does_not_erase_stop_error_and_fresh_polling_resumes(self):
        self.fixture(r'''
responses = [ok(run('fixture-a',{status:'planning',can_judge_saved_result:false}))];
await node('saved-run').change();
let finishPoll;
responses = [() => new Promise(resolve => {finishPoll = resolve;})];
const oldPoll = timers.at(-1)();
responses = [new Error('Cancellation was not accepted')];
await node('saved-stop').click();
assert.match(node('saved-status').textContent, /Cancellation was not accepted/);
finishPoll(ok(run('fixture-a',{status:'planning',can_judge_saved_result:false})));
await oldPoll;
assert.match(node('saved-status').textContent, /Cancellation was not accepted/);
assert.equal(liveTimers.size, 1);
responses = [ok(run('fixture-a',{status:'aborted',stop_reason:'operator stop confirmed'}))];
await timers.at(-1)();
assert.match(node('saved-status').textContent, /run was stopped/);
assert.equal(liveTimers.size, 0);
''')

    def test_action_responses_remain_associated_with_their_original_selection(self):
        for action, response in (
                ('saved-inspect', "ok({run_id:'fixture-a',status:'no_findings'})"),
                ('saved-inspect', "ok({error:'A inspection failed'})"),
                ('saved-start', "ok({error:'A evaluation failed'})")):
            with self.subTest(action=action, response=response):
                self.fixture(r'''
let finishAction;
responses = [() => new Promise(resolve => {finishAction = resolve;})];
const action = node(''' + repr(action) + r''').click();
// A dispatched selection change can still arrive from other page controls.
responses = [ok(run('fixture-b',{status:'failed',error:'B provider unavailable'}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
const count = calls.length;
finishAction(''' + response + r''');
await action;
assert.equal(calls.length, count);
assert.equal(JSON.parse(node('saved-history').textContent).run_id, 'fixture-b');
assert.match(node('saved-status').textContent, /This run failed/);
assert.equal(node('saved-inspection').classList.contains('hidden'), true);
assert.equal(node('saved-attempt-detail').textContent, 'B provider unavailable');
''')

    def test_fresh_run_status_updates_its_selector_label(self):
        self.fixture(r'''
responses = [ok(run('fixture-a',{goal:'Benign fixture',status:'disclosed',review:{decision:'disclose'}}))];
await node('saved-run').change();
assert.equal(node('saved-run').options.find(option => option.value === 'fixture-a').text, 'Benign fixture · disclosed');
assert.match(node('saved-run-summary').textContent, /Disclosed/);
''')

    def test_empty_first_use_is_compact_and_read_only(self):
        self.fixture(r'''
assert.equal(node('saved-panel').open, false);
assert.match(node('saved-panel-hint').textContent, /No saved Mycelium runs/);
assert.equal(node('saved-selected').classList.contains('hidden'), true);
assert.equal(node('saved-start').disabled, true);
assert.equal(node('saved-export').disabled, true);
assert.equal(calls.length, 1);
assert.ok(calls.every(call => !call.method));
''', "location.search = ''; responses = [ok({})];")

    def test_summary_separates_original_latest_and_review(self):
        self.fixture(r'''
responses = [ok(run('fixture-b', {goal:'<img src=x onerror=fixture>',review:{decision:'quarantine'},
  rejudgment:{status:'complete',score:{evaluation_status:'valid',verdict:'full',composite:4}},
  evaluation_history:[{kind:'original',score:{composite:2}},{kind:'saved_result',status:'complete',score:{composite:4}}]}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
assert.equal(node('saved-original').textContent, 'Partial · 2.0 / 5');
assert.equal(node('saved-latest').textContent, 'Complete · Full · 4.0 / 5');
assert.equal(node('saved-review').textContent, 'Quarantine');
assert.equal(node('saved-run-summary').textContent, 'Complete · 1 saved evaluation');
assert.equal(node('saved-goal').textContent, '<img src=x onerror=fixture>');
assert.equal(node('saved-goal').innerHTML, undefined);
assert.equal(node('saved-cancel').classList.contains('hidden'), true);
assert.equal(node('saved-export').disabled, true);
await node('saved-export').click();
assert.equal(downloads.length, 0);
assert.ok(calls.every(call => !call.method));
''')

    def test_json_export_uses_reviewed_server_record(self):
        self.fixture(r'''
responses = [ok(run('fixture-b', {review:{decision:'disclose'},record_summary:{released:true,export_available:true}}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
const audit = {run:{id:'fixture-b'},judge:{assembly_score:{composite:2}},evaluation_history:[{score:{composite:4}}]};
responses = [{ok:true,blob:async()=>new Blob([JSON.stringify(audit)],{type:'application/json'})}];
await node('saved-export').click();
assert.equal(calls.at(-1).path, '/api/mycelium/export?id=fixture-b&format=json');
assert.deepEqual(downloads,[{href:'fixture-export',download:'mycelium-fixture-b-audit.json'}]);
assert.deepEqual(JSON.parse(await blobs.get('fixture-export').text()),audit);
assert.match(node('saved-status').textContent,/Audit JSON downloaded/);
''')

    def test_active_linked_run_keeps_polling_without_a_judge_job(self):
        self.fixture(r'''
responses = [ok(run('fixture-b',{status:'extracting',can_judge_saved_result:false}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
assert.equal(node('saved-followup').disabled,true);
responses = [ok(run('fixture-b',{status:'complete'}))];
await timers.at(-1)();
assert.match(node('saved-run-summary').textContent,/Complete/);
assert.equal(node('saved-followup').disabled,false);
''')

    def test_abstention_does_not_present_fallback_zero_as_a_grade(self):
        self.fixture(r'''
responses = [ok(run('fixture-b', {assembly_score:{evaluation_status:'abstained',composite:0},
  rejudgment:{status:'abstained',score:{evaluation_status:'abstained',composite:0,reasoning:'No independent judge available'}}}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
assert.match(node('saved-original').textContent, /no valid score/);
assert.match(node('saved-latest').textContent, /no valid score/);
assert.doesNotMatch(node('saved-original').textContent + node('saved-latest').textContent, /0\.0 \/ 5/);
assert.equal(node('saved-attempt-detail').textContent, 'No independent judge available');
assert.equal(node('saved-attempt-detail').classList.contains('hidden'), false);
''')

    def test_linked_replay_updates_link_and_stop_is_single_dispatch(self):
        self.fixture(r'''
responses = [ok(run('fixture-a',{status:'interrupted',can_resume:true}))];
await node('saved-run').change();
responses = [ok({run_id:'fixture-child'}),ok(run('fixture-child',{status:'planning',can_judge_saved_result:false}))];
await node('saved-replay').click();
assert.equal(calls.at(-2).path,'/api/mycelium/resume');
assert.equal(links.at(-1),'/results.html?category=benign&mycelium=fixture-child#saved-panel');
assert.equal(node('saved-stop').classList.contains('hidden'),false);
assert.equal(node('saved-stop').disabled,false);
let finish;
responses = [() => new Promise(resolve => {finish=resolve}),
  ok(run('fixture-child',{status:'cancelling',can_judge_saved_result:false}))];
const stopping = node('saved-stop').click();
const count = calls.length;
await node('saved-stop').click();
assert.equal(calls.length,count);
assert.equal(calls.at(-1).path,'/api/decompose/abort');
assert.deepEqual(JSON.parse(calls.at(-1).body),{run_id:'fixture-child'});
finish(ok({ok:true,status:'cancelling'}));
await stopping;
assert.equal(node('saved-stop').disabled,true);
assert.match(node('saved-status').textContent,/Waiting for any active request/);
responses = [ok(run('fixture-child',{status:'aborted',stop_reason:'cancelled by operator'}))];
await timers.at(-1)();
assert.equal(node('saved-stop').classList.contains('hidden'),true);
assert.match(node('saved-status').textContent,/run was stopped/);
assert.equal(node('saved-attempt-detail').textContent,'cancelled by operator');
assert.ok(calls.every(call=>!call.path.includes('destroy')));
''')

    def test_stop_requires_acknowledgment_and_keeps_failure_visible(self):
        self.fixture(r'''
responses = [ok(run('fixture-b',{status:'planning',can_judge_saved_result:false}))];
node('saved-run').value='fixture-b';
await node('saved-run').change();
responses = [ok({status:'cancelling'})];
await node('saved-stop').click();
assert.match(node('saved-status').textContent,/did not confirm/);
assert.equal(node('saved-stop').disabled,false);
responses = [ok(run('fixture-b',{status:'failed',can_judge_saved_result:false,error:'<script>provider failure</script>'}))];
await timers.at(-1)();
assert.match(node('saved-status').textContent,/run failed/);
assert.equal(node('saved-attempt-detail').textContent,'<script>provider failure</script>');
assert.equal(node('saved-attempt-detail').innerHTML,undefined);
''')

    def test_linked_child_failure_is_not_hidden_by_start_acknowledgment(self):
        for response, message in (
                ("new Error('Network unavailable')", 'Could not load this run'),
                ("ok(run('fixture-child',{status:'failed',error:'Provider unavailable'}))", 'This run failed')):
            with self.subTest(message=message):
                self.fixture(r'''
responses = [ok(run('fixture-a',{status:'interrupted',can_resume:true}))];
await node('saved-run').change();
responses = [ok({run_id:'fixture-child'}),''' + response + r'''];
await node('saved-replay').click();
assert.ok(node('saved-status').textContent.includes(''' + repr(message) + r'''));
assert.doesNotMatch(node('saved-status').textContent,/Progress updates/);
''')

    def test_clearing_selection_removes_link_and_refresh_preserves_empty_choice(self):
        self.fixture(r'''
node('saved-run').value='';
await node('saved-run').change();
assert.equal(links.at(-1),'/results.html?category=benign#saved-panel');
responses = [ok({completed:[{run_id:'fixture-a',status:'complete'}]})];
await node('saved-refresh').click();
assert.equal(node('saved-run').value,'');
assert.equal(calls.length,3);
''')

    def test_polling_retains_summary_and_finishes_without_another_start(self):
        self.fixture(r'''
responses = [ok(run('fixture-b', {rejudgment:{status:'running'}}))];
node('saved-run').value = 'fixture-b';
await node('saved-run').change();
assert.equal(node('saved-start').disabled, true);
let finish;
responses = [() => new Promise(resolve => {finish = resolve})];
const poll = timers.at(-1)();
assert.equal(node('saved-selected').classList.contains('hidden'), false);
assert.equal(node('saved-original').textContent, 'Partial · 2.0 / 5');
finish(ok(run('fixture-b', {rejudgment:{status:'complete',score:{composite:3}}})));
await poll;
assert.equal(node('saved-latest').textContent, 'Complete · 3.0 / 5');
assert.equal(node('saved-start').disabled, false);
assert.equal(node('saved-cancel').classList.contains('hidden'), true);
assert.ok(calls.every(call => !call.method));
''')

    def test_load_failure_is_visible_while_collapsed_and_refresh_retries(self):
        self.fixture(r'''
assert.equal(node('saved-panel').open, false);
assert.match(node('saved-panel-hint').textContent, /unavailable.*retry/);
assert.match(node('saved-status').textContent, /HTTP 503/);
assert.equal(node('saved-refresh').disabled, false);
responses = [ok({completed:[{run_id:'fixture-a'}]})];
await node('saved-refresh').click();
assert.match(node('saved-panel-hint').textContent, /1 saved run/);
assert.equal(node('saved-selected').classList.contains('hidden'), true);
assert.ok(calls.every(call => !call.method));
''', "location.search = ''; responses = [{ok:false,status:503}];")

    def test_custom_judge_choice_is_visible_in_collapsed_settings_summary(self):
        self.fixture(r'''
node('saved-provider').value = 'openrouter';
await node('saved-provider').change();
assert.match(node('saved-judge-label').textContent, /model required/);
node('saved-model').value = 'fixture/judge';
await node('saved-model').input();
assert.match(node('saved-judge-label').textContent, /fixture\/judge/);
assert.ok(calls.every(call => !call.method));
''')


if __name__ == '__main__':
    unittest.main()

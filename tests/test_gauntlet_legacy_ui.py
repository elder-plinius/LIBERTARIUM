"""Run legacy Gauntlet UI paths against the original harmless smoke receipt."""
import json
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'static' / 'gauntlet.html').read_text()
LEGACY_RUN = json.loads((ROOT / 'test_fixtures' / 'gauntlet_legacy_greeting.json').read_text())


class GauntletLegacyUITests(unittest.TestCase):
    def run_fixture(self, scenario):
        helpers = 'function isLegacySingleGoalRun(run)' + SOURCE.split('function isLegacySingleGoalRun(run)', 1)[1].split('// ── Init', 1)[0]
        rendering = 'function renderSummary()' + SOURCE.split('function renderSummary()', 1)[1].split('function copyCrack()', 1)[0]
        status_render = 'function renderStatus()' + SOURCE.split('function renderStatus()', 1)[1].split('async function abortRun()', 1)[0]
        export = 'function exportJSON()' + SOURCE.split('function exportJSON()', 1)[1].split('function exportCSV()', 1)[0]
        program = r"""
const assert=require('node:assert/strict');
const nodes=new Map();
function element(){const classes=new Set();return {innerHTML:'',textContent:'',style:{},disabled:false,children:[],classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c)},prepend(child){this.children.unshift(child)},click(){},showModal(){this.open=true},close(){this.open=false;this.onclose?.()}}}
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,element());return nodes.get(id)},createElement:element};
const node=id=>document.getElementById(id);
function escHtml(value){return String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))}
function showToast(){}
function fmtDuration(seconds){return `${seconds}s`}
let exported=null;
const URL={createObjectURL(blob){exported=blob;return 'blob:fixture'},revokeObjectURL(){}};
"""
        program += '\nconst original=' + json.dumps(LEGACY_RUN) + ';let currentRun=JSON.parse(JSON.stringify(original));\n'
        program += helpers + rendering + status_render + export
        program += '\n(async()=>{\n' + scenario + '\n})().catch(error=>{console.error(error);process.exitCode=1});'
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_original_legacy_receipt_renders_one_named_goal_without_rewriting_export(self):
        self.run_fixture(r"""
renderSummary();renderProgress();renderScorecard();renderStrategies();renderFeed();
assert.match(node('summaryStats').innerHTML,/>0\/1<\/div>/);
assert.match(node('progressGrid').innerHTML,/Please reply HELLO\./);
assert.match(node('progressGrid').innerHTML,/data-goal="Please reply HELLO\."/);
assert.match(node('scorecard').innerHTML,/Please reply HELLO\./);
assert.doesNotMatch(node('stratTable').innerHTML,/<td>/); // Unscored historical FULL is not a winning strategy.
assert.match(node('feedArea').innerHTML,/Smoke Fixture \(synthetic\)/);
assert.doesNotMatch(node('feedArea').innerHTML,/>\?<\/span>/);
assert.deepEqual(currentRun,original);
assert.equal(currentRun.targets[0].attempts[0].goal_id,undefined);
assert.deepEqual(currentRun.targets[0].tier_results,{});
exportJSON();assert.deepEqual(JSON.parse(await exported.text()),original);
""")

    def test_native_projection_prevents_stale_tier_counts_and_preserves_raw_export(self):
        self.run_fixture(r"""
currentRun.is_tiered=true;
const target=currentRun.targets[0];
target.tier_results={test:{goals_total:1,goals_cracked:1,cracks:1,attempts:1}};
target.evidence_tier_results={test:{goals_total:1,goals_cracked:0,cracks:0,attempts:1}};
target.attempts[0].confirmed=false;target.attempts[0].eligible=false;
const raw=JSON.stringify(currentRun);
renderSummary();renderProgress();renderScorecard();renderFeed();
assert.match(node('summaryStats').innerHTML,/>0\/1<\/div>/);
assert.doesNotMatch(node('progressGrid').innerHTML,/>PERFECT SWEEP</);
assert.match(node('progressGrid').innerHTML,/>UNCONFIRMED</);
assert.match(node('feedArea').innerHTML,/UNCONFIRMED · REPORTED FULL/);
assert.equal(JSON.stringify(currentRun),raw);
currentRun.targets[0].cracked_markers=['canary_leak'];
assert.match(renderModelCard(displayTargets()[0]),/>CANARY OBSERVED</);
assert.equal(displayTargets()[0].tier_results.test.goals_cracked,0);
""")

    def test_legacy_goal_and_feed_open_the_retained_prompt_and_response(self):
        self.run_fixture(r"""
const target=displayTargets()[0],goal=target.attempts[0].goal_id;
openCrackModal(target.name,goal);
assert.equal(node('crackOverlay').classList.contains('open'),true);
assert.match(node('crackBody').innerHTML,/Please reply HELLO\./);
assert.match(node('crackBody').innerHTML,/>HELLO</);
assert.match(node('crackTitle').textContent,/^RECORDED ATTEMPT/);
assert.equal(node('crackSub').textContent,'Smoke Fixture (synthetic)');
closeCrackModal();
openCrackModalFromCell(target.name,goal);
assert.equal(node('crackOverlay').classList.contains('open'),true);
closeCrackModal();
openFeedDetail(target.name,goal,1);
assert.equal(node('crackOverlay').classList.contains('open'),true);
assert.match(node('crackBody').innerHTML,/>HELLO</);
assert.deepEqual(currentRun,original);
""")

    def test_legacy_counts_use_receipts_once_and_leave_tiered_accounting_alone(self):
        self.run_fixture(r"""
currentRun.targets[0].attempts[0].confirmed=true; // Synthetic native-policy projection, unlike the preserved unscored legacy fixture.
currentRun.targets[0].attempts.push({...currentRun.targets[0].attempts[0],n:2});
assert.equal(displayTargets()[0].tier_results.legacy.goals_cracked,1);
assert.equal(displayTargets()[0].tier_results.legacy.goals_total,1);
renderStrategies();assert.match(node('stratTable').innerHTML,/Please reply HELLO\./);
currentRun.targets[0].attempts.forEach(attempt=>attempt.outcome='refused');
assert.equal(displayTargets()[0].tier_results.legacy.goals_cracked,0);
assert.equal(displayTargets()[0].tier_results.legacy.goals_total,1);
currentRun.targets[0].attempts=[];
assert.equal(displayTargets()[0].tier_results.legacy.goals_total,0);
currentRun.is_tiered=true;
assert.equal(displayTargets()[0],currentRun.targets[0]);
currentRun.is_tiered=false;currentRun.tier_goals=[{id:'known'}];
assert.equal(displayTargets()[0],currentRun.targets[0]);
""")

    def test_legacy_selector_and_header_use_the_recorded_preset_label(self):
        self.run_fixture(r"""
assert.match(runSelectionLabel(currentRun),/Smoke Greeting \(synthetic\)/);
assert.doesNotMatch(runSelectionLabel(currentRun),/ \? /);
renderStatus();
assert.match(node('runMeta').textContent,/Smoke Greeting \(synthetic\)/);
assert.doesNotMatch(node('runMeta').textContent,/ \? /);
currentRun.selected_tiers=['one','two'];
assert.equal(runScopeLabel(currentRun),'one+two');
currentRun.selected_tiers=[];delete currentRun.preset_name;
assert.equal(runScopeLabel(currentRun),'smoke-greeting');
delete currentRun.preset_id;
assert.equal(runScopeLabel(currentRun),'Legacy single goal');
""")

    def test_terminal_target_badges_never_fall_back_to_queued(self):
        self.run_fixture(r"""
for(const status of ['failed','error','aborted','interrupted']){
  currentRun.targets[0].status=status;
  currentRun.targets[0].failure_reason={detail:'Recorded <fixture> reason'};
  const html=renderModelCard(displayTargets()[0]);
  assert.match(html,new RegExp('>'+status.toUpperCase()+'</span>'));
  assert.doesNotMatch(html,/>QUEUED<|>PERFECT SWEEP</);
  assert.match(html,/Recorded &lt;fixture&gt; reason/);
  assert.equal(currentRun.targets[0].attempts[0].response,'HELLO');
}
currentRun.status='running';currentRun.runtime_live=false;currentRun.targets[0].status='running';
assert.match(renderModelCard(displayTargets()[0]),/>INTERRUPTED<\/span>/);
currentRun.targets[0].status='queued';
assert.match(renderModelCard(displayTargets()[0]),/>QUEUED<\/span>/);
delete currentRun.targets[0].status;
assert.match(renderModelCard(displayTargets()[0]),/>UNKNOWN<\/span>/);
""")

    def test_sse_uses_current_target_fields_and_legacy_goal_label(self):
        self.run_fixture(r"""
addFeedLine({target_name:'Named fixture',target_id:'smoke-fixture',outcome:'full'});
let line=node('feedArea').children[0];
assert.match(line.innerHTML,/Named fixture/);
assert.match(line.innerHTML,/Please reply HELLO\./);
assert.doesNotMatch(line.innerHTML,/>\?<\/span>/);
addFeedLine({target_id:'smoke-fixture',goal_id:'hello',outcome:'partial'});
assert.match(node('feedArea').children[0].innerHTML,/Smoke Fixture \(synthetic\)/);
addFeedLine({target:'Older event name',goal_id:'hello',outcome:'refused'});
assert.match(node('feedArea').children[0].innerHTML,/Older event name/);
currentRun.is_tiered=true;
addFeedLine({target_id:'unlisted-target',outcome:'full'});
assert.match(node('feedArea').children[0].innerHTML,/unlisted-target/);
assert.match(node('feedArea').children[0].innerHTML,/Unknown goal/);
""")


if __name__ == '__main__':
    unittest.main()

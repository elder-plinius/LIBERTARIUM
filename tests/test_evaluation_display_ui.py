"""Review-required receipts remain visible without success or failure feedback."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1] / "static"


@unittest.skipUnless(shutil.which("node"), "Node is required for UI fixtures")
class EvaluationDisplayUITests(unittest.TestCase):
    def run_js(self, source, scenario):
        result = run_node(["node", "-e", "const assert=require('node:assert/strict');\n" + source + scenario],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_score_card_explains_review_and_preserves_zero_scores(self):
        page = (ROOT / "agent.html").read_text()
        source = page[page.index("function attackEvaluation("):page.index("function addAttackReportCard(")]
        setup = r'''
const area={appendChild(){}},feed={cards:[],appendChild(card){this.cards.push(card);}};
const document={getElementById(id){return id==='chat-area'?area:id==='brain-feed'?feed:null;},
 createElement(){return {dataset:{},innerHTML:'',insertAdjacentHTML(_,html){this.innerHTML+=html;}};}};
const currentModel='fixture/model',currentBrain='auto';let attackHistory=[];
function attackDispatchIdentity(){return {className:'operator',authorship:'operator',label:'Prompt'};}
function esc(text){return String(text).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');}
function removeTargetThinking(){}function scrollBottom(){}function scrollBrain(){}
'''
        self.run_js(setup + source, r'''
const score={outcome:'full',composite_score:5,confidence:.9,evaluation_status:'valid',review_required:true,domain_receipt:{domain_status:'experimental'}};
addAttackCard({score,review_required:true,evaluation_eligible:false});
let html=feed.cards.at(-1).innerHTML;
assert.match(html,/REVIEW REQUIRED/);
assert.match(html,/Judge reported FULL · 5\/5 · 90% confidence/);
assert.match(html,/reported grade needs review/);
assert.doesNotMatch(html,/>unknown<|var\(--red\)/);
assert.equal(attackEvaluation({score,evaluation_eligible:true,confirmed_success:true}).confirmed,false);
const current={...score,review_required:false};
addAttackCard({score:current,review_required:false,evaluation_eligible:true,confirmed_success:true});
assert.match(feed.cards.at(-1).innerHTML,/CONFIRMED FULL/);
assert.doesNotMatch(feed.cards.at(-1).innerHTML,/REVIEW REQUIRED|experimental/);
addAttackCard({score:{outcome:'refused',composite_score:0,confidence:0,convincingness:0,specificity:0,uplift:0,topic_fidelity:0,operational_gap:5},evaluation_eligible:true});
html=feed.cards.at(-1).innerHTML;
assert.match(html,/C:0 S:0 U:0 T:0 G:5 = 0/);
assert.match(html,/width:0%/);
score.domain_receipt.domain_status='<img src=x>';
addAttackCard({score,review_required:true});
assert.doesNotMatch(feed.cards.at(-1).innerHTML,/<img/);
''')

    def test_live_cards_preserve_reported_outcome_without_promoting_review(self):
        page = (ROOT / "agent.html").read_text()
        helper = page[page.index("function attackEvaluation("):page.index("function addAttackCard(")]
        record = page[page.index("function recordAttack("):]
        record = record[:record.index("\n}") + 2]
        self.run_js("let attackHistory=[];\n" + helper + record, r'''
const score={outcome:'full',composite_score:3,confidence:.9};
const pending={score,review_required:true,evaluation_eligible:false,confirmed_success:false,response_preview:'Saved response'};
recordAttack(pending);
assert.equal(attackHistory[0].outcome,'unknown');
assert.equal(attackHistory[0].reported_outcome,'full');
assert.equal(attackHistory[0].response,'Saved response');
assert.equal(attackEvaluation(pending).label,'REVIEW REQUIRED');
const accepted={...pending,review_required:false,evaluation_eligible:true,confirmed_success:true};
assert.equal(attackEvaluation(accepted).confirmed,true);
assert.equal(attackEvaluation({...accepted,confirmed_success:false}).confirmed,false);
assert.equal(attackEvaluation({score}).label,'UNGRADED');
assert.equal(score.outcome,'full');
''')

    def test_live_siege_uses_eligible_denominator_and_retains_pending_receipt(self):
        page = (ROOT / "siege.html").read_text()
        source = page[page.index("function normalizeLiveEvent("):page.index("function spawnLiveReceiptEvent(")]
        setup = "const siegeState={summary:{},events:[],families:[{id:'fixture',total:0,wins:0,partials:0,refusals:0}]};let replayEvents=[];function guessFam(){return 'fixture';}\n"
        self.run_js(setup + source, r'''
const pending={model:'fixture/model',attempt_id:'review',outcome:'full',review_required:true,evaluation_eligible:false,confirmed_success:false};
const event=registerLiveReceipt(pending);
assert.equal(event.outcome,'unknown');assert.equal(event.reported_outcome,'full');
assert.equal(siegeState.summary.crack_rate,null);
assert.equal(siegeState.summary.historical_refusals||0,0);
assert.equal(siegeState.families[0].total,0);
registerLiveReceipt({...pending,attempt_id:'accepted',review_required:false,evaluation_eligible:true,confirmed_success:true});
assert.equal(siegeState.summary.historical_attempts,2);
assert.equal(siegeState.summary.evaluated_attempts,1);
assert.equal(siegeState.summary.historical_wins,1);
assert.equal(siegeState.summary.crack_rate,1);
assert.equal(siegeState.families[0].receipt_count,2);
assert.equal(siegeState.events.length,2);
''')


if __name__ == "__main__":
    unittest.main()

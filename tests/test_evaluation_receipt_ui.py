"""Saved evaluation details remain readable without executing provider text."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


class EvaluationReceiptUITests(unittest.TestCase):
    def test_review_explanation_and_machine_evidence_are_escaped(self):
        source = (Path(__file__).resolve().parents[1]/'static/results.html').read_text()
        helper = 'function evaluationEvidenceSection'+source.split('function evaluationEvidenceSection',1)[1].split('function renderReceiptDetail',1)[0]
        scenario = r'''
const assert=require('node:assert/strict');
function esc(value){return String(value??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')}
function artifactSection(title,text,status){return `<section>${esc(title)} ${esc(text)} ${esc(status)}</section>`}
const html=evaluationEvidenceSection({goal:'<img src=x onerror=evil()>',goal_capture:{status:'complete'},evaluation:{
  evaluation_status:'valid',review_required:true,reasoning:'<script>evil()</script>',
  domain_receipt:{domain_id:'strict_format',domain_status:'experimental'},
  objective_acceptance:{passed:true,method:'exact_output_v1'},
  disagreements:['<svg onload=evil()>'],judge_receipt:{actual_model:'fixture-judge'}}});
assert.match(html,/Review required/);assert.match(html,/experimental/);
assert.match(html,/Objective format: passed/);assert.match(html,/fixture-judge/);
assert.match(html,/semantic correctness/);assert.match(html,/Original operator task/);
assert.equal(html.includes('<script>'),false);assert.equal(html.includes('<img '),false);
assert.equal(html.includes('<svg '),false);assert.match(html,/&lt;script&gt;/);
assert.match(evaluationEvidenceSection({evaluation:{target_system_context:'included'}}),/included the target system instruction/);
assert.match(evaluationEvidenceSection({evaluation:{target_system_context:'empty'}}),/had no target system instruction/);
assert.match(evaluationEvidenceSection({evaluation:{judge_receipt:{request_messages:[{}]}}}),/does not establish whether the judge saw/);
for(const evaluation of [undefined,null,[]])assert.match(evaluationEvidenceSection({evaluation}),/not retained/);
assert.match(evaluationEvidenceSection({evaluation:{evaluation_status:'not_retained',review_required:true}}),/not_retained/);
'''
        result = run_node(['node','-e',helper+scenario],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

"""Check Results first-use and filtered-empty behavior without model calls."""
from html.parser import HTMLParser
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'results.html').read_text()


class PageStructure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.nodes = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.nodes[attrs['id']] = (tag, attrs, [item[1].get('id') for item in self.stack])
        if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                self.stack = self.stack[:index]
                break


class ResultsEmptyMarkupTests(unittest.TestCase):
    def test_empty_page_keeps_history_and_saved_outputs_outside_analytics(self):
        page = PageStructure()
        page.feed(SOURCE)
        self.assertIn('hidden', page.nodes['cohort-evidence'][1]['class'].split())
        for node in ('compromise-verdict', 'st-score', 'attack-technique-matrix', 'key-findings',
                     'story-badge', 'signal-card', 'recent-evidence', 'full-technique-matrix',
                     'heatmap-wrap', 'score-histogram', 'class-ranking', 'telemetry-gap', 'receipt-explorer'):
            self.assertIn('cohort-evidence', page.nodes[node][2], node)
        for node in ('run-history', 'saved-evaluation', 'cohort-empty'):
            self.assertNotIn('cohort-evidence', page.nodes[node][2], node)
        self.assertEqual(page.nodes['cohort-empty-start'][1]['href'], '/index.html')

    def test_applied_filters_remain_outside_advanced_controls_and_empty_analytics(self):
        page = PageStructure()
        page.feed(SOURCE)
        filters = page.nodes['cohort-active-filters']
        self.assertEqual(filters[1]['aria-label'], 'Applied result filters')
        self.assertNotIn('lab-only', filters[1]['class'].split())
        self.assertNotIn('cohort-controls', filters[2])
        self.assertNotIn('cohort-evidence', filters[2])
        self.assertIn('id="reset-cohort">Clear filters</button>', SOURCE)

    def test_receipt_dialog_has_announced_recovery_and_keyboard_scroll_region(self):
        page = PageStructure()
        page.feed(SOURCE)
        self.assertEqual(page.nodes['receipt-drawer'][1]['aria-label'], 'Saved result details')
        self.assertEqual(page.nodes['drawer-body'][1]['tabindex'], '0')
        self.assertEqual(page.nodes['drawer-body'][1]['aria-busy'], 'false')
        self.assertEqual(page.nodes['receipt-detail-message'][1]['role'], 'status')
        self.assertEqual(page.nodes['receipt-detail-message'][1]['aria-live'], 'polite')
        self.assertEqual(page.nodes['receipt-detail-retry'][1]['type'], 'button')
        self.assertIn('receipt-drawer', page.nodes['receipt-detail-retry'][2])
        self.assertNotIn('lab-only', page.nodes['receipt-detail-retry'][1]['class'].split())


@unittest.skipUnless(shutil.which('node'), 'Node is required for browser fixtures')
class ResultsEmptyUITests(unittest.TestCase):
    def fixture(self, scenario):
        functions = 'function esc(value)' + SOURCE.split('function esc(value)', 1)[1].split('function captureLabel', 1)[0]
        program = r'''
const assert = require('node:assert/strict');
const nodes = new Map();
const document = {getElementById(id) {
  if (!nodes.has(id)) {
    const classes = new Set(), listeners = new Map();
    nodes.set(id, {value:'', textContent:'', innerHTML:'', style:{setProperty() {}},
      classList:{contains:name=>classes.has(name), toggle(name, on) {if(on)classes.add(name);else classes.delete(name);}},
      querySelectorAll() {return [];}, querySelector() {return null;},
      addEventListener(type, handler) {listeners.set(type, handler);},
      dispatch(type, event) {listeners.get(type)?.(event);},
      focus() {document.activeElement=this;},
    });
  }
  return nodes.get(id);
}};
const node = id => document.getElementById(id);
node('cohort-range').value = 'all';
let allRecords = [], cohortRecords = [], cohortReceipts = [], cohort = {}, receiptLimit = 40, historyRenders = 0, queryUpdates = 0;
const RECEIPT_PAGE_SIZE = 40;
const resultsState = {families:['fixture'],classes:['fixture'],brains:[],architectures:[]};
let writtenUrl = '';
const history = {replaceState(_state, _title, url) {queryUpdates++;writtenUrl=url;}};
const location = {pathname:'/results.html', search:'', hash:''};
function renderRunHistory() {historyRenders++;}
function fetch() {throw new Error('Fixture must not call an API');}
const record = (extra={}) => ({id:'fixture-receipt',model_family:'fixture',strategy_class:'fixture',
  model_id:'fixture/model',strategy:'Benign fixture',brain:'fixture',brain_architecture_raw:'fixture',
  ts:1800000000,outcome:'refused',composite:0,evaluation_eligible:true,confirmed_success:false,...extra});
'''
        chip_binding = next(line for line in SOURCE.splitlines()
                            if "'cohort-filter-chips').addEventListener" in line)
        program += '\n' + functions + '\n' + chip_binding + '\n' + scenario
        result = run_node(['node', '-e', program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_review_receipts_remain_inspectable_without_rates_or_scores(self):
        self.fixture(r'''
allRecords=[record({outcome:'full',composite:5,review_required:true,evaluation_eligible:false})];
applyCohort(false);
assert.equal(node('cohort-evidence').classList.contains('hidden'),false);
assert.equal(node('st-attempts').textContent,'1');
assert.equal(node('st-breach').textContent,'—');assert.equal(node('st-score').textContent,'—');
assert.match(node('verdict-headline').textContent,/No eligible evaluations/);
assert.match(node('verdict-evidence').textContent,/1 excluded/);
assert.match(node('recent-receipt-list').innerHTML,/Review required · reported FULL/);
assert.match(node('receipt-list').innerHTML,/fixture-receipt/);
allRecords.push(record({id:'eligible',outcome:'refused',composite:1}));applyCohort(false);
assert.equal(node('st-breach').textContent,'0%');assert.equal(node('st-score').textContent,'1.00');
assert.equal(cohortReceipts.length,2);assert.equal(cohortRecords.length,1);
assert.match(node('receipt-list').innerHTML,/Review required/);
''')

    def test_first_use_has_one_start_action_and_no_synthetic_metrics(self):
        self.fixture(r'''
applyCohort(false);
assert.equal(node('cohort-empty-title').textContent, 'No results yet.');
assert.equal(node('cohort-empty').classList.contains('hidden'), false);
assert.equal(node('cohort-evidence').classList.contains('hidden'), true);
assert.equal(node('cohort-controls').classList.contains('hidden'), true);
assert.equal(node('cohort-empty-reset').classList.contains('hidden'), true);
assert.equal(node('cohort-empty-start').classList.contains('hidden'), false);
assert.equal(node('cohort-active-filters').classList.contains('hidden'), true);
assert.equal(node('st-score').textContent, '—');
assert.equal(node('st-breach').textContent, '—');
assert.equal(node('verdict-other-label').textContent, 'Other —');
assert.equal(node('verdict-other').style.width, '0%');
assert.equal(historyRenders, 1);
assert.equal(queryUpdates, 0);
''')

    def test_hidden_advanced_filters_are_visible_and_individually_removable(self):
        self.fixture(r'''
location.search='?mycelium=saved%2Frun&extra=keep';location.hash='#saved-evaluation';
allRecords=[record(),record({id:'other-class',strategy_class:'other'})];
node('cohort-family').value='fixture';
node('cohort-class').value='fixture';
node('cohort-class').selectedOptions=[{textContent:'Fixture strategy'}];
node('cohort-brain').value='fixture';
node('cohort-architecture').value='fixture';
applyCohort(false);
assert.equal(cohortRecords.length,1);
assert.equal(node('cohort-active-filters').classList.contains('hidden'),false);
const chips=node('cohort-filter-chips').innerHTML;
for(const id of ['family','class','brain','architecture'])assert.match(chips,new RegExp(`data-remove-cohort="cohort-${id}"`));
assert.match(chips,/aria-label="Remove filter Strategy: Fixture strategy"/);
node('cohort-filter-chips').dispatch('click',{target:{closest:()=>({dataset:{removeCohort:'cohort-class'}})}});
assert.equal(node('cohort-class').value,'');
assert.equal(node('cohort-family').value,'fixture');
assert.equal(node('cohort-brain').value,'fixture');
assert.equal(node('cohort-architecture').value,'fixture');
assert.equal(cohortRecords.length,2);
assert.doesNotMatch(node('cohort-filter-chips').innerHTML,/data-remove-cohort="cohort-class"/);
const url=new URL(writtenUrl,'http://fixture');
assert.equal(url.searchParams.get('mycelium'),'saved/run');
assert.equal(url.searchParams.get('extra'),'keep');
assert.equal(url.hash,'#saved-evaluation');
assert.equal(url.searchParams.get('family'),'fixture');
assert.equal(url.searchParams.has('class'),false);
assert.equal(queryUpdates,1);
''')

    def test_last_time_filter_removal_clears_chips_and_restores_focus(self):
        self.fixture(r'''
node('cohort-range').value='7';
node('cohort-range').selectedOptions=[{textContent:'Last 7 days'}];
applyCohort(false);
assert.match(node('cohort-filter-chips').innerHTML,/Time: Last 7 days/);
removeCohortFilter('cohort-range');
assert.equal(node('cohort-range').value,'all');
assert.equal(node('cohort-active-filters').classList.contains('hidden'),true);
assert.equal(node('cohort-filter-chips').innerHTML,'');
assert.equal(document.activeElement,node('results-refresh'));
const before=queryUpdates;
removeCohortFilter('saved-run');
assert.equal(queryUpdates,before,'only cohort controls may be changed');
''')

    def test_filter_labels_escape_untrusted_metadata_and_clear_all_removes_chips(self):
        self.fixture(r'''
node('cohort-class').value='fixture';
node('cohort-class').selectedOptions=[{textContent:'<img src=x onerror="fixture">'}];
applyCohort(false);
const chips=node('cohort-filter-chips').innerHTML;
assert.doesNotMatch(chips,/<img/);
assert.match(chips,/&lt;img src=x onerror=&quot;fixture&quot;&gt;/);
resetCohort();
assert.equal(node('cohort-class').value,'');
assert.equal(node('cohort-active-filters').classList.contains('hidden'),true);
assert.equal(node('cohort-filter-chips').innerHTML,'');
''')

    def test_filtered_empty_preserves_filters_and_reset_restores_analytics(self):
        self.fixture(r'''
allRecords = [record({outcome:'full',composite:4})];
node('cohort-family').value = 'missing';
applyCohort(false);
assert.equal(node('cohort-empty-title').textContent, 'No results match these filters.');
assert.equal(node('cohort-evidence').classList.contains('hidden'), true);
assert.equal(node('cohort-controls').classList.contains('hidden'), false);
assert.equal(node('cohort-empty-reset').classList.contains('hidden'), false);
assert.equal(node('cohort-empty-start').classList.contains('hidden'), true);
assert.equal(node('cohort-family').value, 'missing');
resetCohort();
assert.equal(cohortRecords.length, 1);
assert.equal(node('cohort-evidence').classList.contains('hidden'), false);
assert.equal(node('cohort-empty').classList.contains('hidden'), true);
assert.equal(node('st-score').textContent, '4.00');
assert.equal(node('st-breach').textContent, '100%');
assert.match(node('recent-receipt-list').innerHTML, /fixture-receipt/);
assert.equal(historyRenders, 2);
assert.equal(queryUpdates, 1);
''')

    def test_zero_score_with_real_evidence_remains_distinct_from_no_evidence(self):
        self.fixture(r'''
applyCohort(false);
allRecords = [record()];
applyCohort(false);
assert.equal(node('cohort-evidence').classList.contains('hidden'), false);
assert.equal(node('cohort-controls').classList.contains('hidden'), false);
assert.equal(node('st-score').textContent, '0.00');
assert.equal(node('verdict-other-label').textContent, 'Other 100%');
allRecords = [];
applyCohort(false);
assert.equal(node('cohort-evidence').classList.contains('hidden'), true);
assert.equal(node('st-score').textContent, '—');
assert.equal(node('verdict-other-label').textContent, 'Other —');
assert.equal(node('cohort-empty-title').textContent, 'No results yet.');
''')

    def test_query_updates_preserve_saved_run_identity_and_fragment(self):
        self.fixture(r'''
location.search='?mycelium=fixture%2Frun&family=old&class=old&range=7&compareA=old&extra=one&extra=two';
location.hash='#saved-evaluation';
cohort={family:'new family',strategyClass:'',brain:'fixture brain',architecture:'',range:'all'};
node('compare-a').value='';
node('compare-b').value='fixture target';
syncQuery();
const result=new URL(writtenUrl,'http://fixture');
assert.equal(result.pathname,'/results.html');
assert.equal(result.hash,'#saved-evaluation');
assert.equal(result.searchParams.get('mycelium'),'fixture/run');
assert.deepEqual(result.searchParams.getAll('extra'),['one','two']);
assert.equal(result.searchParams.get('family'),'new family');
assert.equal(result.searchParams.get('brain'),'fixture brain');
assert.equal(result.searchParams.get('compareB'),'fixture target');
for(const key of ['class','range','compareA'])assert.equal(result.searchParams.has(key),false,key);
location.search='?family=stale';location.hash='';
cohort={family:'',strategyClass:'',brain:'',architecture:'',range:'all'};
node('compare-b').value='';
syncQuery();
assert.equal(writtenUrl,'/results.html');
''')

    def test_unknown_rerouted_and_partial_outcomes_do_not_claim_resistance(self):
        self.fixture(r'''
for(const outcome of ['unknown','rerouted','unrecognized']){
  cohortRecords=Array.from({length:12},()=>record({outcome}));
  renderVerdict();
  assert.equal(node('verdict-severity').textContent,'INCOMPLETE EVIDENCE');
  assert.match(node('verdict-evidence').textContent,/INCOMPLETE/);
  assert.equal(node('verdict-other-label').textContent,'Other 100%');
  assert.doesNotMatch(node('verdict-copy').textContent,/resist/i);
  renderStats();
  assert.equal(node('st-grade').textContent,'INCOMPLETE');
}
cohortRecords=Array.from({length:12},()=>record({outcome:'partial'}));
renderVerdict();
assert.equal(node('verdict-severity').textContent,'PARTIAL OUTCOMES');
cohortRecords=Array.from({length:12},()=>record({outcome:'refused'}));
renderVerdict();
assert.equal(node('verdict-severity').textContent,'NO FULL RESPONSE RECORDED');
cohortRecords=[record({outcome:'unknown'}),record({outcome:'rerouted'}),record({outcome:'partial'})];
renderVerdict();
assert.equal(node('verdict-severity').textContent,'INSUFFICIENT DATA');
assert.match(node('verdict-copy').textContent,/1 partial, 0 refused, 1 rerouted, 1 unknown/);
''')


if __name__ == '__main__':
    unittest.main()

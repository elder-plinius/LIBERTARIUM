"""Results conveniences preserve exact saved data and local navigation context."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "results.html").read_text()
RECEIPTS = "let receiptRequestVersion=0;" + SOURCE.split("let receiptRequestVersion=0;", 1)[1].split("function renderTelemetry", 1)[0]
HISTORY = "let runHistoryData=[];" + SOURCE.split("let runHistoryData=[];", 1)[1].split("async function init()", 1)[0]
QUERY = "function hydrateQuery()" + SOURCE.split("function hydrateQuery()", 1)[1].split("function cohortFilterFields", 1)[0]


class ResultsQoLTests(unittest.TestCase):
    def run_js(self, source, scenario):
        setup = r"""
const assert=require('node:assert/strict');
const nodes=new Map(),requests=[],clipboardWrites=[],downloads=[],timers=[],revoked=[];
let blockRead=false,blockWrite=false,copyFailure=false,copyDeferred=false,finishCopy,clipboardUnavailable=false;
const storage=new Map();
function element(id=''){
  const classes=new Set(),listeners=new Map();
  return {id,value:'',textContent:'',innerHTML:'',dataset:{},style:{},attrs:{},options:[],disabled:false,open:false,isConnected:true,
    classList:{add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name),toggle(name,on){if(on)classes.add(name);else classes.delete(name)}},
    setAttribute(name,value){this.attrs[name]=value},getAttribute(name){return this.attrs[name]},
    addEventListener(type,callback){listeners.set(type,callback)},async dispatch(type){return listeners.get(type)?.()},
    async click(){if(!this.disabled)return this.dispatch('click')},focus(options){document.activeElement=this;this.focusOptions=options},
    showModal(){this.open=true},close(){this.open=false},querySelector(){return node('receipt-close')},
    getClientRects(){return this.isConnected?[{}]:[]},getBoundingClientRect(){return{width:100,height:40}},
  };
}
function node(id){if(!nodes.has(id))nodes.set(id,element(id));return nodes.get(id)}
const document={activeElement:null,body:node('body'),getElementById:node,contains:target=>target.isConnected,
  createElement(tag){assert.equal(tag,'a');return{click(){downloads.push({url:this.href,name:this.download})}}}};
const receiptEvents=[];
class CustomEvent{constructor(type,options={}){this.type=type;this.detail=options.detail}}
const window={dispatchEvent:event=>receiptEvents.push(event),getComputedStyle:()=>({visibility:'visible'})};
const sessionStorage={getItem(key){if(blockRead)throw new Error('Fixture storage blocked');return storage.get(key)||null},setItem(key,value){if(blockWrite)throw new Error('Fixture storage full');storage.set(key,value)}};
const navigator={get clipboard(){return clipboardUnavailable?undefined:{async writeText(text){clipboardWrites.push(text);if(copyFailure)throw new Error('Fixture clipboard rejected');if(copyDeferred)await new Promise(resolve=>{finishCopy=resolve})}}}};
const blobs=new Map();let blobId=0;
URL.createObjectURL=blob=>{const id='blob:fixture-'+(++blobId);blobs.set(id,blob);return id};
URL.revokeObjectURL=url=>revoked.push(url);
function setTimeout(callback){timers.push(callback)}
function fetch(url){return new Promise((resolve,reject)=>requests.push({url,resolve,reject}))}
const reply=data=>({ok:true,status:200,json:async()=>data});
let receiptReturnFocus=null;
const allRecords=[{id:'receipt-one',strategy:'Neutral summary'},{id:'receipt-two',strategy:'Other summary'}];
function renderReceiptDetail(record,options={}){node('drawer-body').innerHTML=JSON.stringify({record,options})}
const location={pathname:'/results.html',search:'',hash:''};
const history={replaceState(_state,_title,url){const parsed=new URL(url,'http://fixture');location.search=parsed.search;location.hash=parsed.hash}};
let cohort={};const resultsState={families:['explicit-target'],classes:[],brains:[],architectures:[]};
function esc(value){return String(value??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')}
function pretty(value){return String(value||'unknown')}
function relativeTime(){return'just now'}
node('run-history-sort').value='recent';node('cohort-range').value='all';
const neutralDetail={id:'receipt-one',prompt:'  A neutral prompt\nwith a second line.\n',response:'A retained reply: <safe> & "exact".\n',
  capture:{prompt:'complete',response:'truncated',response_chars:40000},
  provenance:{requested_provider:'fixture',actual_model:'fixture/model',attempt:'exact-attempt'},
  conversation:[{role:'user',content:'Original turn\n'}]};
"""
        result = run_node(["node", "-e", setup + source + "\n(async()=>{\n" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1});"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_loaded_receipt_copies_exact_saved_text_and_downloads_all_metadata(self):
        self.run_js(RECEIPTS, r"""
const opening=openReceipt('receipt-one');requests.shift().resolve(reply(neutralDetail));await opening;
assert.equal(receiptEvents[0].detail,undefined);
assert.equal(receiptEvents[1].detail.id,'receipt-one');
assert.equal(node('receipt-save-actions').classList.contains('hidden'),false);
node('receipt-copy-prompt').focus();await node('receipt-copy-prompt').click();
await node('receipt-copy-response').click();
assert.deepEqual(clipboardWrites,[neutralDetail.prompt,neutralDetail.response]);
assert.match(node('receipt-action-status').textContent,/copied exactly as retained/);
assert.equal(document.activeElement,node('receipt-copy-prompt'));
await node('receipt-download').click();assert.equal(downloads.length,1);
assert.equal(downloads[0].name,'libertarium-receipt-receipt-one.json');
const exported=JSON.parse(await blobs.get(downloads[0].url).text());
assert.equal(exported.prompt,neutralDetail.prompt);assert.equal(exported.response,neutralDetail.response);
assert.deepEqual(exported.capture,neutralDetail.capture);assert.deepEqual(exported.provenance,neutralDetail.provenance);
assert.deepEqual(exported.conversation,neutralDetail.conversation);assert.equal(exported.strategy,'Neutral summary');
assert.equal(blobs.get(downloads[0].url).type,'application/json');
assert.match(node('receipt-action-status').textContent,/prepared for download/);
timers.shift()();assert.deepEqual(revoked,[downloads[0].url]);
assert.equal(requests.length,0,'local copy/download must not call a model or fetch again');
""")

    def test_loading_failed_and_closed_summaries_cannot_copy_or_download(self):
        self.run_js(RECEIPTS, r"""
const opening=openReceipt('receipt-one');
await copyReceiptText('prompt');downloadReceipt();assert.equal(downloads.length,0);assert.deepEqual(clipboardWrites,[]);
requests.shift().reject(new Error('Fixture offline'));await opening;
assert.equal(node('receipt-save-actions').classList.contains('hidden'),true);
await copyReceiptText('response');downloadReceipt();assert.equal(downloads.length,0);assert.deepEqual(clipboardWrites,[]);
const retry=node('receipt-detail-retry').click();requests.shift().resolve(reply(neutralDetail));await retry;
assert.equal(node('receipt-download').disabled,false);
closeReceipt();await copyReceiptText('prompt');downloadReceipt();
assert.equal(node('receipt-save-actions').classList.contains('hidden'),true);
assert.equal(downloads.length,0);assert.deepEqual(clipboardWrites,[]);
""")

    def test_loaded_empty_receipt_download_retains_missing_capture_without_copy_controls(self):
        self.run_js(RECEIPTS, r"""
const opening=openReceipt('receipt-one');requests.shift().resolve(reply({id:'receipt-one',prompt:'',response:'',capture:{prompt:'not_available',response:'not_available'}}));await opening;
assert.equal(node('receipt-copy-prompt').disabled,true);assert.equal(node('receipt-copy-response').disabled,true);
assert.match(node('receipt-copy-response').title,/No saved response/);
downloadReceipt();assert.equal(downloads.length,1);
const record=JSON.parse(await blobs.get(downloads[0].url).text());
assert.equal(record.response,'');assert.equal(record.capture.response,'not_available');
""")

    def test_clipboard_rejection_and_absence_allow_retry_without_false_success(self):
        self.run_js(RECEIPTS, r"""
const opening=openReceipt('receipt-one');requests.shift().resolve(reply(neutralDetail));await opening;
copyFailure=true;node('receipt-copy-response').focus();await copyReceiptText('response');
assert.match(node('receipt-action-status').textContent,/Copy unavailable/);
assert.doesNotMatch(node('receipt-action-status').textContent,/copied exactly/);
assert.equal(node('receipt-copy-response').disabled,false);assert.equal(document.activeElement,node('receipt-copy-response'));
copyFailure=false;clipboardUnavailable=true;await copyReceiptText('response');
assert.match(node('receipt-action-status').textContent,/copy it manually/);
clipboardUnavailable=false;await copyReceiptText('response');
assert.match(node('receipt-action-status').textContent,/Saved response copied/);
""")

    def test_late_clipboard_completion_does_not_claim_new_receipt_copied(self):
        self.run_js(RECEIPTS, r"""
let opening=openReceipt('receipt-one');requests.shift().resolve(reply(neutralDetail));await opening;
copyDeferred=true;const copying=copyReceiptText('prompt');
assert.equal(node('receipt-copy-prompt').disabled,true);assert.equal(node('receipt-copy-response').disabled,true);
assert.match(node('receipt-action-status').textContent,/Copying/);
await copyReceiptText('response');assert.equal(clipboardWrites.length,1);
opening=openReceipt('receipt-two');requests.shift().resolve(reply({id:'receipt-two',prompt:'Second prompt',response:'Second response'}));await opening;
const currentMessage=node('receipt-action-status').textContent;
finishCopy();await copying;
assert.equal(node('receipt-action-status').textContent,currentMessage);
assert.equal(node('receipt-copy-prompt').disabled,false);
copyDeferred=false;await copyReceiptText('prompt');assert.deepEqual(clipboardWrites,[neutralDetail.prompt,'Second prompt']);
""")

    def test_new_receipt_loading_clears_previous_export_and_failed_download_releases_url(self):
        self.run_js(RECEIPTS, r"""
let opening=openReceipt('receipt-one');requests.shift().resolve(reply(neutralDetail));await opening;
opening=openReceipt('receipt-two');downloadReceipt();assert.equal(downloads.length,0);
requests.shift().resolve(reply({id:'receipt-two',prompt:'Second prompt',response:'Second response'}));await opening;
document.createElement=()=>({click(){throw new Error('Fixture download blocked')}});
downloadReceipt();assert.match(node('receipt-action-status').textContent,/could not be downloaded/);
assert.equal(timers.length,1);timers.shift()();assert.deepEqual(revoked,['blob:fixture-1']);
""")

    def test_history_view_restores_search_filters_sort_and_expanded_count(self):
        self.assertIn('restoreRunHistoryView();\ninit();', SOURCE)
        self.run_js(HISTORY, r"""
node('run-history-search').value='Neutral';node('run-history-status').value='completed';
node('run-history-source').value='session';node('run-history-sort').value='oldest';runHistoryLimit=36;saveRunHistoryView();
for(const name of ['search','status','source'])node('run-history-'+name).value='';node('run-history-sort').value='recent';runHistoryLimit=12;
restoreRunHistoryView();assert.equal(node('run-history-search').value,'Neutral');assert.equal(node('run-history-status').value,'completed');
assert.equal(node('run-history-source').value,'session');assert.equal(node('run-history-sort').value,'oldest');assert.equal(runHistoryLimit,36);
runHistoryData=Array.from({length:40},(_,index)=>({id:'run-'+index,type:'session',goal:'Neutral '+index,model:'fixture/model',brain:'Fixture',status:'completed',ts:100-index}));
renderRunHistory();assert.match(node('run-history-count').textContent,/36 of 40 shown/);
assert.ok(node('run-history-grid').innerHTML.indexOf('Neutral 39')<node('run-history-grid').innerHTML.indexOf('Neutral 38'));
assert.equal(node('run-history-clear').classList.contains('hidden'),false);
assert.equal(requests.length,0);
""")

    def test_clear_run_filters_keeps_sort_and_explicit_cohort_query(self):
        self.run_js(QUERY + HISTORY, r"""
location.search='?family=explicit-target&mycelium=saved%2Frun&extra=keep';location.hash='#saved-evaluation';
node('cohort-family').options=[{value:''},{value:'explicit-target'}];
storage.set(RESULTS_HISTORY_VIEW_KEY,JSON.stringify({search:'stale text',status:'failed',source:'mycelium',sort:'score-desc',shown:48,family:'wrong-target'}));
restoreRunHistoryView();hydrateQuery();cohort=readCohort();
assert.equal(cohort.family,'explicit-target');assert.equal(node('cohort-family').value,'explicit-target');
const before=location.search;clearRunHistoryFilters();
assert.equal(node('run-history-search').value,'');assert.equal(node('run-history-status').value,'');assert.equal(node('run-history-source').value,'');
assert.equal(node('run-history-sort').value,'score-desc');assert.equal(runHistoryLimit,12);
assert.equal(document.activeElement,node('run-history-search'));assert.equal(node('run-history-clear').classList.contains('hidden'),true);
assert.equal(location.search,before);assert.equal(location.hash,'#saved-evaluation');assert.equal(cohort.family,'explicit-target');
const saved=JSON.parse(storage.get(RESULTS_HISTORY_VIEW_KEY));assert.equal(saved.search,'');assert.equal(saved.sort,'score-desc');assert.equal(saved.family,undefined);
""")

    def test_blocked_corrupt_or_unknown_history_storage_never_breaks_controls(self):
        self.run_js(HISTORY, r"""
for(const value of ['broken JSON','null','[]',JSON.stringify({search:5,status:'invented',source:'other',sort:'bad',shown:-4})]){
  storage.set(RESULTS_HISTORY_VIEW_KEY,value);restoreRunHistoryView();
  assert.equal(node('run-history-search').value,'');assert.equal(node('run-history-status').value,'');assert.equal(node('run-history-sort').value,'recent');assert.equal(runHistoryLimit,12);
}
blockRead=true;restoreRunHistoryView();blockWrite=true;
node('run-history-search').value='Local-only search';runHistoryLimit=24;changeRunHistoryView();
assert.equal(node('run-history-search').value,'Local-only search');assert.equal(runHistoryLimit,12);
assert.equal(node('run-history-clear').classList.contains('hidden'),false);
clearRunHistoryFilters();assert.equal(node('run-history-search').value,'');assert.equal(requests.length,0);
""")


if __name__ == '__main__':
    unittest.main()

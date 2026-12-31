"""Execute activity dialog loading against delayed, inert responses."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "static/session-activity.js").read_text()


class SessionActivityUITests(unittest.TestCase):
    def run_ui(self, scenario, before=""):
        program = r'''
const assert=require('node:assert/strict');
class Node {
  constructor(){this.children=[];this.text='';this.listeners={};this.value='';this.open=false;this.isConnected=true;this.disabled=false;this.hidden=false;this.dataset={};}
  set textContent(value){this.text=String(value);this.children=[]}
  get textContent(){return this.text+this.children.map(c=>c.textContent).join(' ')}
  set innerHTML(value){throw new Error('Activity must render text, not HTML')}
  append(...items){this.children.push(...items)}
  replaceChildren(...items){this.text='';this.children=[...items]}
  querySelector(){return this.children[0]}
  addEventListener(name,handler){this.listeners[name]=handler}
  emit(name,event={preventDefault(){}}){return this.listeners[name]?.(event)}
  setAttribute(){} focus(){document.activeElement=this} showModal(){this.open=true} close(){this.open=false}
}
const nodes=new Map(),node=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id)};
const document={getElementById:node,createElement:()=>new Node(),activeElement:new Node()},window={location:{search:''}};
let responses=[],calls=[];
async function fetch(url){calls.push(url);const value=responses.shift();if(value instanceof Error)throw value;return typeof value==='function'?value():value;}
const ok=data=>({ok:true,json:async()=>data}),bad=error=>({ok:false,json:async()=>({error})});
const entry={id:'view-1',kind:'message',source:'history',state:'unknown',timestamp:null,metadata:{role:'user'},fields:{text:{retained_chars:5,clipped:false}}};
const page=(id,snapshot='snapshot-1',extra={})=>ok({session:{id},snapshot,total:1,next_offset:null,entries:[entry],notice:'retained only',retention:{},...extra});
const detail=(snapshot='snapshot-1')=>ok({snapshot,entry:{...entry,fields:{text:{text:'<b>fixture</b>',retained_chars:14,clipped:false}}}});
const flush=()=>new Promise(done=>setImmediate(done));
const first=()=>node('activity-entries').children[0].children[0];
'''
        program += before + SOURCE + "\n(async()=>{\n" + scenario + "\n})().catch(e=>{console.error(e);process.exitCode=1});"
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_session_link_opens_the_current_index_without_requiring_an_entry(self):
        self.run_ui(r'''
await flush();assert.equal(node('session-activity').open,true);
assert.equal(calls.length,1);assert.match(calls[0],/id=fixture/);
assert.ok(!calls[0].includes('entry=')&&!calls[0].includes('snapshot='));
assert.match(node('activity-title').textContent,/fixture/);
''', before="window.location.search='?activity_session=fixture';responses=[page('fixture')];\n")

    def test_summary_is_lazy_and_expansion_fetches_once_as_text(self):
        self.run_ui(r'''
responses=[page('fixture'),detail()];window.SessionActivity.open('fixture');await flush();
assert.equal(calls.length,1);assert.ok(!calls[0].includes('entry='));
const row=first();row.open=true;row.emit('toggle');await flush();
assert.match(calls[1],/entry=view-1/);assert.match(calls[1],/snapshot=snapshot-1/);
assert.match(row.textContent,/<b>fixture<\/b>/);
row.open=false;row.emit('toggle');row.open=true;row.emit('toggle');await flush();assert.equal(calls.length,2);
''')

    def test_attempt_index_drills_into_linked_entries_with_same_snapshot(self):
        self.run_ui(r'''
responses=[page('fixture'),page('fixture','snapshot-1',{entries:undefined,view:'attempts',total:1,unlinked_entries:2,attempts:[{attempt_id:'exact-attempt',entries:3,kinds:{target:1,message:2}}]}),page('fixture')];
window.SessionActivity.open('fixture');await flush();
node('activity-view').value='attempts';node('activity-view').emit('change');await flush();
assert.match(calls[1],/view=attempts/);assert.match(node('activity-status').textContent,/2 entries have no attempt ID/);
assert.equal(first().textContent,'exact-attempt');first().emit('click');await flush();
assert.match(calls[2],/attempt_id=exact-attempt/);assert.match(calls[2],/snapshot=snapshot-1/);
assert.equal(node('activity-view').value,'entries');assert.equal(node('activity-all-attempts').hidden,false);
''')

    def test_clipped_unicode_notice_counts_code_points_like_the_server(self):
        self.run_ui(r'''
responses=[page('fixture'),ok({snapshot:'snapshot-1',entry:{...entry,fields:{
  text:{text:'🟦'.repeat(4096),retained_chars:9000,clipped:true}
}}})];
window.SessionActivity.open('fixture');await flush();
const row=first();row.open=true;row.emit('toggle');await flush();
assert.match(row.textContent.slice(0,200),/Showing 4096 of 9000 retained characters\./);
assert.doesNotMatch(row.textContent.slice(0,200),/Showing 8192/);
''')

    def test_ask_consul_closes_activity_before_handing_off_the_selection(self):
        self.run_ui(r'''
responses=[page('fixture'),detail()];window.SessionActivity.open('fixture');await flush();
const row=first();row.open=true;row.emit('toggle');await flush();
const walk=n=>[n,...n.children.flatMap(walk)];
let selected;
window.LibertariumHelp={open(component,evidence){assert.equal(node('session-activity').open,false);selected={component,evidence}}};
walk(row).find(n=>n.text==='Ask Consul about this entry').emit('click');
assert.deepEqual(selected,{component:'results-runs',evidence:{session_id:'fixture',snapshot:'snapshot-1',entry:'view-1',field:''}});
''')

    def test_delayed_summary_cannot_replace_another_session(self):
        self.run_ui(r'''
let finish;responses=[()=>new Promise(resolve=>finish=resolve),page('other')];
window.SessionActivity.open('fixture');window.SessionActivity.open('other');await flush();
finish(page('fixture','old',{entries:[]}));await flush();
assert.match(node('activity-title').textContent,/other/);assert.equal(node('activity-entries').children.length,1);
''')

    def test_delayed_detail_cannot_write_after_selection_changes(self):
        self.run_ui(r'''
let finish;responses=[page('fixture'),()=>new Promise(resolve=>finish=resolve),page('other','new')];
window.SessionActivity.open('fixture');await flush();const old=first();old.open=true;old.emit('toggle');
window.SessionActivity.open('other');await flush();finish(detail());await flush();
assert.doesNotMatch(first().textContent,/<b>fixture/);assert.doesNotMatch(old.textContent,/<b>fixture/);
''')

    def test_changed_snapshot_requires_refresh_and_never_appends_another_page(self):
        self.run_ui(r'''
responses=[page('fixture','old',{next_offset:20,total:21}),bad('Session activity changed. Refresh.'),page('fixture','new')];
window.SessionActivity.open('fixture');await flush();node('activity-more').emit('click');await flush();
assert.match(node('activity-status').textContent,/changed/);assert.equal(node('activity-entries').children.length,1);
assert.equal(node('activity-more').hidden,true);node('activity-refresh').emit('click');await flush();
assert.ok(!calls[2].includes('snapshot='));assert.equal(node('activity-entries').children.length,1);
''')

    def test_close_invalidates_pending_request_and_returns_focus(self):
        self.run_ui(r'''
const original=document.activeElement;let finish;responses=[()=>new Promise(resolve=>finish=resolve)];
window.SessionActivity.open('fixture');window.SessionActivity.close();finish(page('fixture'));await flush();
assert.equal(node('session-activity').open,false);assert.equal(node('activity-entries').children.length,0);
assert.equal(document.activeElement,original);
''')

    def test_selected_evidence_opens_exact_snapshot_and_rejects_mismatch(self):
        self.run_ui(r'''
responses=[ok({session:{id:'fixture'},snapshot:'snapshot-1',entry,notice:'retained only'})];
window.SessionActivity.open('fixture',{entry:'view-1',snapshot:'snapshot-1'});await flush();
assert.match(calls[0],/entry=view-1/);assert.match(calls[0],/snapshot=snapshot-1/);
assert.equal(first().open,true);assert.match(node('activity-status').textContent,/Selected entry/);
responses=[ok({session:{id:'fixture'},snapshot:'changed',entry})];
window.SessionActivity.open('fixture',{entry:'view-1',snapshot:'snapshot-1'});await flush();
assert.equal(node('activity-entries').children.length,0);assert.match(node('activity-status').textContent,/changed/);
''')

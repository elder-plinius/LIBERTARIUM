"""Execute browser handoff and setup-link behavior without a provider account."""
from pathlib import Path
import unittest

from scripts.node_fixture import run_node

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "static/openrouter-connect.js").read_text()


class OpenRouterUiTests(unittest.TestCase):
    def run_js(self, scenario, source=SOURCE):
        setup = r'''
const assert = require('node:assert/strict');
const events=[], requests=[], messages=[];
let before=0, connected=0;
const popup={opener:{},closed:true,location:{replace(url){events.push(['navigate',url]);}},close(){events.push(['close']);}};
const window={open(){events.push(['open']);return popup;},setTimeout(fn){queueMicrotask(fn);}};
const options={
  async api(path,opts){
    requests.push([path,JSON.parse(opts.body)]);
    if(path.endsWith('/start'))return {id:'fixture-id',authorization_url:'https://openrouter.ai/auth?state=fixture-state'};
    return {status:'connected'};
  },
  async beforeStart(){events.push(['save']);before++;},
  async connected(){connected++;},
  changed(){messages.push(window.LibertariumOpenRouter.message);},
};
'''
        result = run_node(["node", "-e", setup + source + "\n(async()=>{\n" + scenario + "\n})().catch(e=>{console.error(e);process.exit(1);});"],
                          capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_popup_opens_before_async_save_and_coop_does_not_imply_cancellation(self):
        self.run_js(r'''
await window.LibertariumOpenRouter.connect(options);
assert.deepEqual(events.slice(0,2),[['open'],['save']]);
assert.equal(popup.opener,null);
assert.equal(before,1);assert.equal(connected,1);
assert.equal(requests[0][0],'/api/settings/openrouter/start');
assert.deepEqual(requests[1][1],{id:'fixture-id',cancel:false});
assert.equal(window.LibertariumOpenRouter.pending,false);
assert.match(window.LibertariumOpenRouter.message,/saved locally.*not been checked/);
''')

    def test_blocked_popup_or_failed_pending_save_never_starts_authorization(self):
        self.run_js(r'''
window.open=()=>null;
await window.LibertariumOpenRouter.connect(options);
assert.equal(requests.length,0);assert.equal(before,0);
assert.match(window.LibertariumOpenRouter.message,/popup/);
window.open=()=>popup;
options.beforeStart=async()=>{throw Error('Settings save failed');};
await window.LibertariumOpenRouter.connect(options);
assert.equal(requests.length,0);assert.equal(connected,0);
assert.equal(window.LibertariumOpenRouter.pending,false);
assert.match(window.LibertariumOpenRouter.message,/Settings save failed/);
''')

    def test_double_click_does_not_start_two_flows_and_cancel_before_start_is_effective(self):
        self.run_js(r'''
let release;
options.beforeStart=()=>new Promise(resolve=>{release=resolve;});
const first=window.LibertariumOpenRouter.connect(options);
assert.equal(window.LibertariumOpenRouter.pending,true);
await window.LibertariumOpenRouter.connect(options);
window.LibertariumOpenRouter.cancel();release();await first;
assert.equal(events.filter(e=>e[0]==='open').length,1);
assert.equal(requests.length,0);assert.equal(connected,0);
assert.match(window.LibertariumOpenRouter.message,/cancelled/);
''')

    def test_cancel_pending_flow_and_expiry_leave_existing_configuration_alone(self):
        for status in ("cancelled", "expired", "error"):
            self.run_js(r'''
const realApi=options.api;
options.api=async(path,opts)=>{
 if(path.endsWith('/start')){window.LibertariumOpenRouter.cancel();return realApi(path,opts);}
 assert.equal(JSON.parse(opts.body).cancel,true);
 return {status:STATUS,message:'Fixture connection ended'};
};
await window.LibertariumOpenRouter.connect(options);
assert.equal(connected,0);assert.equal(window.LibertariumOpenRouter.pending,false);
assert.equal(window.LibertariumOpenRouter.message,'Fixture connection ended');
'''.replace("STATUS", repr(status)))

    def test_refresh_failure_does_not_claim_that_saved_credentials_failed(self):
        self.run_js(r'''
options.connected=async()=>{throw Error('refresh failed');};
await window.LibertariumOpenRouter.connect(options);
assert.match(window.LibertariumOpenRouter.message,/key saved.*Recheck connections/);
assert.equal(window.LibertariumOpenRouter.pending,false);
''')

    def test_unexpected_redirect_destination_is_never_opened(self):
        self.run_js(r'''
options.api=async()=>({id:'fixture-id',authorization_url:'https://elsewhere.invalid/auth'});
await window.LibertariumOpenRouter.connect(options);
assert.equal(events.filter(e=>e[0]==='navigate').length,0);
assert.equal(connected,0);assert.match(window.LibertariumOpenRouter.message,/invalid OpenRouter/);
''')

    def test_live_setup_link_carries_resolved_provider_and_missing_hint_is_actionable(self):
        live = (ROOT / "static/agent.html").read_text()
        functions = "function targetRouteRequirement(" + live.split("function targetRouteRequirement(", 1)[1].split("function setAttackMode(", 1)[0]
        self.run_js(r'''
assert.match(targetRouteRequirement(),/Settings & Connections/);
assert.equal(targetConnectionSettingsUrl(),'/index.html?provider=openrouter#connections');
route={configured:false,resolved_provider:'vertex-anthropic'};
assert.equal(targetConnectionSettingsUrl(),'/index.html?provider=vertex-anthropic#connections');
route={configured:true};assert.equal(targetRouteRequirement(),'');
''', source="let route={configured:false,resolved_provider:'openrouter',required_env:'OPENROUTER_API_KEY'};const pickerModel='fixture';const targetNeedsDecisionRunner=()=>false;const targetRouteInfo=()=>route;" + functions)

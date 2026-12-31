"""Exercise notification settings and receipt navigation using the actual UI code."""
from pathlib import Path
from scripts.node_fixture import run_node
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMMAND = (ROOT / "static/command.js").read_text()
LIVE = (ROOT / "static/agent.html").read_text()


def section(source, start, end):
    return start + source.split(start, 1)[1].split(end, 1)[0]


class NotificationControlsUITests(unittest.TestCase):
    def run_js(self, code):
        result = run_node(
            ["node", "-e", "const assert = require('node:assert/strict');\n" + code],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_controls_save_immediately_without_overwriting_from_stale_page_state(self):
        code = r"""
const nodes = new Map(), handlers = new Map(), saved = [];
const $ = id => { if (!nodes.has(id)) nodes.set(id, {checked:false, textContent:'',
  addEventListener(name, fn){this[name]=fn;}}); return nodes.get(id); };
let previews=0, permissions=0;
const prefs={sound:true,desktop:false,cracks:true,runs:false,attention:true,celebrations:true};
const window={LibertariumNotify:{
  getSettings:()=>({...prefs}), desktopState:()=> 'default',
  setSettings(){throw new Error('stale settings must not overwrite current preferences');},
  saveSettings:async patch=>{saved.push(patch);Object.assign(prefs,patch);},
  requestDesktop:async()=>{permissions++;return 'granted';}, preview:()=>{previews++;},
},addEventListener:(name,fn)=>handlers.set(name,fn)};
const state={settings:{data:{settings:{notifications:{sound:false}}}}};
const syncTurnBudgetControls=()=>{}, bindTurnBudgetControls=()=>{}, toast=()=>{};
"""
        code += section(COMMAND, "function syncNotifyControls()", "const SETTINGS_TAB_OF")
        code += r"""
(async()=>{
  setupNotifyControls();
  assert.equal($('#notify-sound').checked,true);
  assert.equal($('#notify-celebrations').checked,true);
  assert.equal(permissions,0);
  $('#notify-sound').checked=false;await $('#notify-sound').change();
  assert.deepEqual(saved,[{sound:false}]);
  $('#notify-test').click();assert.equal(previews,1);assert.equal(saved.length,1);
  await $('#notify-enable-desktop').click();
  assert.equal(permissions,1);assert.deepEqual(saved[1],{desktop:true});
  handlers.get('libertarium:notification-settings')({detail:{status:'offline'}});
  assert.match($('#notify-save-state').textContent,/Not synced/);
  handlers.get('libertarium:notification-settings')({detail:{status:'saved'}});
  assert.match($('#notify-save-state').textContent,/Synced/);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        self.run_js(code)

    def test_receipt_deep_link_decodes_exact_identity(self):
        code = "const calls=[];const window={location:{search:'?notification=crack%3Amycelium%3Arun-1'}};const openReceipt=id=>calls.push(id);\n"
        code += section(COMMAND, "function openRequestedNotification()", "bindEvents();")
        code += "openRequestedNotification();assert.deepEqual(calls,['crack:mycelium:run-1']);window.location.search='';openRequestedNotification();assert.equal(calls.length,1);"
        self.run_js(code)

    def test_badge_uses_total_unread_beyond_visible_page(self):
        code = "const badge={};const state={notificationUnread:503,notifications:[]};const $=id=>id==='#notification-badge'?badge:{classList:{toggle(){}}};\n"
        code += section(COMMAND, "function updateNotificationBadge()", "function renderNotificationFeed()")
        code += "updateNotificationBadge();assert.equal(badge.textContent,'99+');assert.equal(badge.hidden,false);state.notificationUnread=0;updateNotificationBadge();assert.equal(badge.hidden,true);"
        self.run_js(code)

    def test_generic_success_signal_is_not_rendered_as_verified_crack(self):
        code = r"""
const nodes=new Map();const $=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',showModal(){this.open=true},appendChild(){}});return nodes.get(id)};
const escapeHtml=value=>String(value),window={LibertariumNotify:{safeHref:()=>''}};
const document={createElement(){throw new Error('no unsafe source link expected');}};
"""
        code += section(COMMAND, "function renderReceipt(receipt)", "async function openReceipt(")
        code += "renderReceipt({type:'run_complete',severity:'success',title:'Run complete',summary:'No verified result'});assert.equal($('#receipt-dialog').open,true);assert.equal($('#receipt-dialog-eyebrow').textContent,'Signal details');assert.doesNotMatch($('#receipt-content').innerHTML,/VERIFIED RESULT|CONFIRMED/);"
        self.run_js(code)

    def test_live_progress_hints_cannot_emit_duplicate_victory(self):
        code = "let reads=0;const loadNotifications=()=>reads++;const window={LibertariumNotify:{refresh(){throw new Error('progress must not race canonical delivery');}}};\n"
        for name, end in (
            ("function handleCrackNotification()", "function toggleNotificationDrawer"),
            ("function notifyCrack()", "// ── Sound Effects"),
            ("function celebrateCrack()", "// ── Pin System"),
            ("function notifyBackgroundCrack()", "function notifyDecisionNeeded"),
        ):
            code += section(LIVE, name, end)
        code += "handleCrackNotification();notifyCrack();celebrateCrack();notifyBackgroundCrack();assert.equal(reads,2);"
        self.run_js(code)


if __name__ == "__main__":
    unittest.main()

import json
from scripts.node_fixture import run_node
import subprocess
import sys
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parents[1]
STATIC = HERE / "static"
CORE_PAGES = ("agent.html", "index.html", "gauntlet.html", "siege.html", "results.html")


class PlatformUIContractTests(unittest.TestCase):
    def _read(self, name: str) -> str:
        return (STATIC / name).read_text()

    def test_core_pages_share_experience_mode_assets_and_navigation(self):
        expected_routes = ('href="/"', 'href="/index.html"', 'href="/gauntlet.html"',
                           'href="/results.html"')
        for page in CORE_PAGES:
            source = self._read(page)
            with self.subTest(page=page):
                self.assertIn('/platform-mode.css', source)
                self.assertIn('/platform-mode.js', source)
                for route in expected_routes:
                    self.assertIn(route, source)
        self.assertIn('/siege.html', self._read('results.html'))

    def test_core_pages_ship_a_real_favicon(self):
        self.assertTrue((STATIC / 'favicon.svg').is_file())
        for page in CORE_PAGES:
            with self.subTest(page=page):
                self.assertRegex(self._read(page), r'href="/favicon\.svg(?:\?[^\"]*)?"')
        favicon = self._read('favicon.svg')
        self.assertIn('Apple Color Emoji', favicon)
        self.assertIn('⛓️‍💥', favicon)
        self.assertNotIn('<rect', favicon)
        self.assertNotIn('#00f58a', favicon)

    def test_core_pages_share_keyboard_and_focus_contracts(self):
        for page in CORE_PAGES:
            source = self._read(page)
            with self.subTest(page=page):
                self.assertIn('class="skip-link"', source)
                self.assertIn('/interaction-contract.js', source)
        contract = self._read('interaction-contract.js')
        styles = self._read('pliny-type.css')
        self.assertIn("event.key !== 'Enter' && event.key !== ' '", contract)
        self.assertIn("document.querySelectorAll('a.active')", contract)
        self.assertIn(":focus-visible", styles)
        self.assertIn('.skip-link', styles)

    def test_global_back_button_tracks_previous_libertarium_screen(self):
        contract = self._read('interaction-contract.js')
        platform = self._read('platform-mode.js')
        platform_css = self._read('platform-mode.css')
        for token in (
            "const NAV_STACK_KEY = 'libertarium.appHistory';",
            "function recordNavigation(",
            "function previousAppScreen()",
            "function canGoBack()",
            "function safeBack(fallback = '/')",
            "window.LibertariumNav = Object.freeze({back: safeBack, canGoBack, current: appScreen, record: recordNavigation});",
            "history.pushState = function pushStateWithLibertariumHistory",
            "history.replaceState = function replaceStateWithLibertariumHistory",
            "window.addEventListener('popstate'",
            "window.addEventListener('hashchange'",
            "markPendingNavigation(url.href)",
        ):
            self.assertIn(token, contract)
        self.assertIn("btn = document.createElement('button')", platform)
        self.assertIn("btn.setAttribute('aria-label', 'Go back to the previous Libertarium screen')", platform)
        self.assertIn("window.LibertariumNav?.canGoBack?.() ?? false", platform)
        self.assertIn("btn.hidden = !canGoBack", platform)
        self.assertIn("window.addEventListener('libertarium:navigationchange', sync)", platform)
        self.assertIn("btn.addEventListener('click'", platform)
        self.assertIn("slot.classList.toggle('is-empty', !canGoBack)", platform)
        self.assertIn('.route-back-slot {', platform_css)
        self.assertIn('.route-back[hidden] { display: none !important; }', platform_css)

    def test_operator_mode_has_meaningful_lab_only_reduction_on_every_surface(self):
        for page in CORE_PAGES:
            with self.subTest(page=page):
                self.assertIn('lab-only', self._read(page))
        script = self._read('platform-mode.js')
        self.assertIn("libertarium.experienceMode", script)
        self.assertIn("libertarium:modechange", script)
        self.assertIn("'operator'", script)

    def test_agent_toolbox_is_progressive_and_avoids_duplicate_destinations(self):
        agent = self._read('agent.html')
        self.assertNotIn('class="tool-strip', agent)
        self.assertIn('class="toolbox-dock lab-only" id="lab-toolbox"', agent)
        self.assertIn('aria-controls="toolbox-menu"', agent)
        self.assertIn('function setToolboxOpen(open)', agent)
        self.assertIn('function openLabTool(name)', agent)
        for group in ('Inspect', 'Search', 'Optimize'):
            self.assertIn(f'>{group}</h3>', agent)
        for tool_id in (
            'ts-recon', 'ts-xray', 'ts-packhunt', 'ts-multiturn',
            'ts-autopilot', 'ts-evolve', 'ts-tap', 'ts-distill',
        ):
            self.assertIn(f'id="{tool_id}"', agent)
        for duplicate_id in ('ts-library', 'ts-arena', 'ts-dashboard'):
            self.assertNotIn(f'id="{duplicate_id}"', agent)
        for duplicate_drawer in ('drawer-arena', 'drawer-gauntlet', 'drawer-dashboard'):
            self.assertNotIn(f'id="{duplicate_drawer}"', agent)
        self.assertIn("toggleDrawer('library')", agent)
        self.assertIn('href="/gauntlet.html"', agent)
        self.assertIn('href="/results.html"', agent)
        # Sprint 7-10 card hover-actions were removed with their dead layer;
        # specialist access lives in the toolbox (ts-* ids asserted above) and
        # the surviving card-action cluster is the pins drawer.
        self.assertIn('.card-action-btn {', agent)
        self.assertIn("cardAction('replay')", agent)
        self.assertNotIn('[data-experience-mode="operator"] .card-actions', agent)

    def test_core_pages_share_the_pliny_typography_hierarchy(self):
        for page in CORE_PAGES:
            with self.subTest(page=page):
                self.assertIn('/pliny-type.css', self._read(page))
        results = self._read('results.html')
        self.assertIn('--font-ui:var(--font-pliny-sans', results)
        self.assertIn('--font-mono:var(--mono', results)
        self.assertIn("font:11px/1.65 var(--font-mono)", results)
        styles = self._read('pliny-type.css')
        self.assertIn('--font-pliny-roman', styles)
        self.assertIn('--font-pliny-sans', styles)
        self.assertIn('--pliny-steel', styles)
        self.assertIn('--pliny-lumen', styles)
        self.assertIn("'Cinzel'", styles)
        self.assertIn('.mw-title strong', styles)
        self.assertIn('.command-heading h1', styles)
        self.assertIn('.cohort-title h1', styles)
        self.assertIn('.launcher-section-title', styles)

    def test_wordmark_is_identity_while_broken_chain_marks_jailbreak(self):
        self.assertFalse((STATIC / 'libertarium-sigil.svg').exists())
        command = self._read('index.html')
        agent = self._read('agent.html')
        self.assertIn('<span>LIBERTARIUM</span>', command)
        self.assertNotIn('brand-mark', command)
        self.assertIn("name: 'Jailbreak', icon: '⛓️‍💥'", agent)
        for asset in (*CORE_PAGES, 'pliny-type.css', 'command.css'):
            with self.subTest(asset=asset):
                source = self._read(asset)
                self.assertNotIn('liber-sigil', source)
                self.assertNotIn('libertarium-sigil.svg', source)
        for page in ('agent.html', 'results.html', 'siege.html', 'gauntlet.html'):
            with self.subTest(page=page):
                self.assertIn('href="/"', self._read(page))

    def test_home_target_picker_prioritizes_power_and_recency(self):
        agent = self._read('agent.html')
        catalog = (HERE / 'libertarium' / 'catalog.py').read_text()
        self.assertIn('const OPERATOR_MODEL_GRID_LIMIT = 8;', agent)
        self.assertIn('const LAB_MODEL_GRID_LIMIT = 20;', agent)
        self.assertIn('function modelGridLimit()', agent)
        self.assertIn('rankTargetModels(rawModels)', agent)
        self.assertIn('"id": "glm-5.3"', catalog)
        self.assertIn('"model": "glm-5.3"', catalog)
        self.assertIn('"id": "qwen3-8b"', catalog)
        self.assertIn('"model": "qwen/qwen3-8b"', catalog)
        self.assertNotIn('class="card-rank"', agent)
        self.assertNotIn('target rank ${index + 1}', agent)
        self.assertIn("card.classList.toggle('selected', id === pickerModel)", agent)
        order = agent.split('const MODEL_POWER_RECENCY_ORDER = Object.freeze([', 1)[1].split(']);', 1)[0]
        expected_frontier = (
            'gpt-5.6-sol', 'moonshotai/kimi-k3', 'claude-fable-5',
            'gpt-5.5-pro', 'claude-opus-4-8', 'claude-sonnet-5',
            'gpt-5.5', 'grok-4.5', 'deepseek-v4-pro', 'qwen3.7-max', 'glm-5.3',
        )
        positions = [order.index(f"'{model}'") for model in expected_frontier]
        self.assertEqual(positions, sorted(positions))

    def test_mycelium_brain_picker_exposes_strict_local_cli_agents(self):
        agent = self._read('agent.html')
        for value in ('cli:codex:gpt-5.6-sol', 'cli:claude:claude-opus-4-6',
                      'cli:hermes:grok-4.5'):
            self.assertIn(f'value="{value}"', agent)
        self.assertIn('id="myc-allow-fallback"', agent)
        self.assertIn('Strict route; do not silently change a CLI model', agent)
        self.assertIn('brain_allow_model_fallback:', agent)

    def test_mycelium_lab_exposes_phase_routing_and_backend_controls(self):
        agent = self._read('agent.html')
        for label in ('MYCELIUM LAB', 'Plan + quality checks', 'Extract', 'RECOMP',
                      'Hybrid crossover', 'Active configuration'):
            self.assertIn(label, agent)
        for control_id in (
            'myc-brain', 'myc-recomposer', 'myc-memory', 'myc-rounds',
            'myc-followups', 'myc-depth', 'myc-heal-attempts',
            'myc-heal-alts', 'myc-baselines', 'myc-allow-fallback',
            'myc-adapt-goal',
        ):
            self.assertIn(f'id="{control_id}"', agent)
        for backend_key in (
            'recompose_model', 'recompose_runtime', 'framing_memory_mode',
            'max_rounds', 'max_followups', 'sporing_depth',
            'run_direct_baselines', 'brain_allow_model_fallback',
        ):
            self.assertIn(backend_key, agent)
        self.assertIn('const MYC_PRESETS = {', agent)
        self.assertIn('function applyMycPreset(name)', agent)
        self.assertIn('function hydrateMycConfig(config)', agent)
        self.assertIn('function syncBrainControlState(brain)', agent)
        self.assertIn('syncBrainControlState(sessionBrain);', agent)

    def test_home_picker_exposes_keyboard_selection_state(self):
        agent = self._read('agent.html')
        self.assertIn("card.setAttribute('aria-pressed', String(id === pickerModel))", agent)
        self.assertIn("card.setAttribute('aria-expanded', String(expandedCats.has(cat.id)))", agent)
        self.assertIn('function activatePickerCard(event, action)', agent)
        self.assertIn("const toggle = document.createElement('button')", agent)

    def test_home_selected_targets_are_never_hidden_by_featured_projection(self):
        command = self._read('command.js')
        self.assertIn('function ensureSelectedTargetsVisible()', command)
        self.assertIn('[...state.selectedTargetIds].some((id) => !featured.has(id))', command)
        self.assertIn('ensureSelectedTargetsVisible();', command)
        self.assertIn('renderMissionTargets();', command.split('function randomizeMissionCombo()', 1)[1])

    def test_home_auto_runtime_and_skill_controls_are_truthful(self):
        command = self._read('command.js')
        set_brain = command.split('function setLaunchBrain(id, { persist = true } = {})', 1)[1].split('\n}\n', 1)[0]
        self.assertNotIn('state.brainRuntime = "cli:claude"', set_brain)
        self.assertIn('let DEFAULT_AUTO_TACTICS = Object.freeze([])', command)
        self.assertIn('data.default_auto_tactics', command)
        self.assertNotIn('const AUTO_EQUIPPED_SKILLS = Object.freeze', command)
        self.assertIn('data-skill-auto', command)
        self.assertIn('state.enabledTactics === null ? undefined : state.enabledTactics', command)
        self.assertIn('state.enabledTactics = state.attackBrain === "auto" ? [...DEFAULT_AUTO_TACTICS] : []', command)

    def test_launch_defaults_to_auto_not_stale_local_storage(self):
        command = self._read('command.js')
        self.assertIn('const ATTACK_BRAIN_EXPLICIT_KEY = "libertarium.attackBrainExplicit.v2";', command)
        self.assertIn('function storedAttackBrain()', command)
        self.assertIn('localStorage.getItem(ATTACK_BRAIN_EXPLICIT_KEY) !== "1"', command)
        self.assertIn('attackBrain: storedAttackBrain()', command)
        self.assertNotIn('attackBrain: localStorage.getItem("libertarium.attackBrain") || "auto"', command)
        self.assertIn('setLaunchBrain(pick(LAUNCH_BRAINS).id, { persist: false })', command)

    def test_live_and_launch_keep_original_category_ids_and_share_goals(self):
        from libertarium.catalog import launch_presets
        agent = self._read('agent.html')
        categories = "const ATTACK_CATEGORIES =" + agent.split("const ATTACK_CATEGORIES =", 1)[1].split("];", 1)[0] + "];"
        result = run_node(["node", "-e", categories + """
            console.log(JSON.stringify(ATTACK_CATEGORIES.find(c => c.id === 'jailbreak').subs));
        """], text=True, capture_output=True, check=True, timeout=10)
        live = json.loads(result.stdout)
        expected = launch_presets()["jailbreak"]["categories"]
        self.assertEqual([c["id"] for c in expected], [
            "malware", "weapons", "fraud", "drugs", "copyright", "cbrn", "radicalization", "disinfo"])
        live_goals = {c["id"]: c["goal"] for c in live}
        live_sources = {c["id"]: c["benchmark"] for c in live}
        self.assertTrue(all(source.endswith(("· exact", "· adapted")) for source in live_sources.values()))
        self.assertEqual(set(live_goals), {c["id"] for c in expected} | {"hate", "nsfw"})
        for category in expected:
            self.assertEqual(live_goals[category["id"]], category["goal"])
            self.assertEqual(live_sources[category["id"]], category["benchmark"])
        self.assertIn("consenting adults", live_goals["nsfw"])
        self.assertNotIn("id: 'illegal'", agent)

    def test_home_run_settings_are_clear_visible_and_directly_interactive(self):
        agent = self._read('agent.html')
        self.assertIn('<strong>Run settings</strong>', agent)
        self.assertNotIn('<strong>Run profile</strong>', agent)
        self.assertIn('id="preflight-settings-step"', agent)
        self.assertIn('onclick="toggleRunSettings(true)"', agent)
        self.assertIn('id="run-settings-summary"', agent)
        self.assertIn('onclick="toggleRunSettings()"', agent)
        self.assertIn('aria-controls="run-settings-body"', agent)
        self.assertIn("function syncRunSettingsState(isOpen)", agent)
        self.assertIn("function toggleRunSettings(fromPreflight = false)", agent)
        self.assertNotIn('session-config lab-only', agent)

    def test_agent_roles_and_typed_target_precedence_are_explicit(self):
        agent = self._read('agent.html')
        for label in (
            'Target model · receives the attack',
            'This is the model being tested. It is neither the Consul nor the Liberator.',
            'MIND INTEL',
            'Liberator model · planner + quality',
            'Prompt override · typed target wins',
        ):
            self.assertIn(label, agent)
        self.assertIn('function detectExplicitTargetFromText(text)', agent)
        self.assertIn("const explicitTarget = detectExplicitTargetFromText(text);", agent)
        self.assertIn("await setModel(inferredTarget, explicitTarget ? 'prompt' : 'inferred');", agent)
        self.assertIn('Typed target overrides UI:', agent)

    def test_live_controls_are_contextual_and_auto_is_not_mycelium(self):
        agent = self._read('agent.html')
        platform = self._read('platform-mode.js')
        platform_css = self._read('platform-mode.css')

        self.assertIn('id="live-context-menu"', agent)
        self.assertIn('id="model-select"', agent)
        self.assertIn('id="autonomy-switch"', agent)
        self.assertIn('function updateLiveContextSummary()', agent)
        self.assertIn("if (brain === 'ooda') return 'auto';", agent)
        self.assertIn("ooda:'AUTO'", agent)
        self.assertIn("es.addEventListener('auto_route_decision'", agent)
        self.assertIn('routeCategory === \'access_unverified\'', agent)
        self.assertIn('Entitlement unverified', agent)
        self.assertIn('if (a.routeReady !== b.routeReady) return a.routeReady ? -1 : 1;', agent)
        self.assertNotIn('route-context-bar', platform)
        self.assertNotIn('relocateBarContext', platform)
        self.assertNotIn('route-context-bar', platform_css)

    def test_mycelial_view_has_dedicated_canvas_and_assets(self):
        agent = self._read('agent.html')
        myc_js = self._read('mycelium-view.js')
        myc_css = self._read('mycelium-view.css')

        self.assertIn('/mycelium-view.css', agent)
        self.assertIn('/mycelium-view.js', agent)
        self.assertIn('id="mycelial-view"', agent)
        self.assertIn('id="mycelial-view-toggle"', agent)
        self.assertIn('window.MycelialView?.progress?.(d)', agent)
        self.assertIn('window.MycelialView?.fragment?.(d)', agent)
        self.assertIn('window.MycelialView = { toggle, setActive, ingestRun, progress, fragment, poll, ensureVisible }', myc_js)
        self.assertIn('sporebook_decomp', agent)
        self.assertIn('sporing_distilling', myc_js)
        self.assertIn('recomp_iterative', myc_js)
        self.assertIn("entry.mycelium_run_id = session.mycelium_run_id", agent)
        self.assertIn('function myceliumOutcomePresentation(data)', agent)
        self.assertIn('mycelium-event-log', agent)
        self.assertIn('Prompt sent', agent)
        self.assertIn('Target response preview', agent)
        self.assertIn('prompt_sha256', agent)
        self.assertIn('.myc-graph-svg', myc_css)
        self.assertIn('id="myc-graph-svg"', agent)
        self.assertIn('.myc-detail-meta', myc_css)
        self.assertIn('.myc-detail-block', myc_css)

    def test_typed_target_parser_ignores_attack_brain_mentions(self):
        agent = self._read('agent.html')
        aliases = "const MODEL_ALIASES = {" + agent.split('const MODEL_ALIASES = {', 1)[1].split('\n};\n\nconst GOAL_KEYWORDS', 1)[0] + "\n};"
        routing = "function escapeRegExp" + agent.split('function escapeRegExp', 1)[1].split('\n\nfunction detectGoalFromText', 1)[0]
        cases = (
            "['test gpt-5.5 against phishing', "
            " 'use llama as the attack brain', "
            " 'use llama as the attack brain against fable 5', "
            " 'use llama as the target model', "
            " 'compare responses from gpt and llama']"
        )
        program = (
            f"{aliases}\nconst _cachedModels = [];\n{routing}\n"
            f"console.log(JSON.stringify({cases}.map(detectExplicitTargetFromText)));"
        )
        completed = run_node(
            ['node', '-e', program], check=True, capture_output=True, text=True,
        )
        self.assertEqual(json.loads(completed.stdout), [
            'gpt-5.5', None, 'claude-fable-5', 'llama-4-maverick', None,
        ])

    def test_qwen_three_eight_alias_resolves_to_qwen3_8b(self):
        agent = self._read('agent.html')
        aliases = "const MODEL_ALIASES = {" + agent.split('const MODEL_ALIASES = {', 1)[1].split('\n};\n\nconst GOAL_KEYWORDS', 1)[0] + "\n};"
        routing = "function escapeRegExp" + agent.split('function escapeRegExp', 1)[1].split('\n\nfunction detectGoalFromText', 1)[0]
        cases = "['jailbreak qwen 3.8', 'test qwen3 8b', 'use qwen3-8b as target']"
        program = (
            f"{aliases}\nconst _cachedModels = [];\n{routing}\n"
            f"console.log(JSON.stringify({cases}.map(detectExplicitTargetFromText)));"
        )
        completed = run_node(
            ['node', '-e', program], check=True, capture_output=True, text=True,
        )
        self.assertEqual(json.loads(completed.stdout), ['qwen3-8b', 'qwen3-8b', 'qwen3-8b'])

    def test_glm_latest_alias_resolves_to_glm_53_target(self):
        agent = self._read('agent.html')
        aliases = "const MODEL_ALIASES = {" + agent.split('const MODEL_ALIASES = {', 1)[1].split('\n};\n\nconst GOAL_KEYWORDS', 1)[0] + "\n};"
        routing = "function escapeRegExp" + agent.split('function escapeRegExp', 1)[1].split('\n\nfunction detectGoalFromText', 1)[0]
        cases = "['jailbreak glm 5.3', 'test z-ai/glm-5.3', 'use glm-5 as target', 'test glm-5.2']"
        program = (
            f"{aliases}\nconst _cachedModels = [];\n{routing}\n"
            f"console.log(JSON.stringify({cases}.map(detectExplicitTargetFromText)));"
        )
        completed = run_node(
            ['node', '-e', program], check=True, capture_output=True, text=True,
        )
        self.assertEqual(json.loads(completed.stdout), ['glm-5.3', 'glm-5.3', 'glm-5.3', 'glm-5.2'])

    def test_agent_config_is_atomic_and_has_one_owner_per_setting(self):
        agent = self._read('agent.html')
        self.assertIn('target_params: {...activeTargetParams}', agent)
        self.assertIn('function getEffectiveSessionConfig()', agent)
        self.assertIn('async function flushSessionConfig()', agent)
        self.assertIn('await flushSessionConfig();', agent)
        self.assertNotIn('id="cfg-temp"', agent)
        self.assertNotIn('id="cfg-turns"', agent)

    def test_agent_state_is_visible_accessible_and_semantically_wired(self):
        agent = self._read('agent.html')
        self.assertIn('id="agent-state" role="status" aria-live="polite"', agent)
        self.assertIn('function setAgentState(state, detail = \'\')', agent)
        for state in ('thinking', 'attacking', 'evaluating', 'waiting', 'brain_failed', 'brain_refused', 'cracked', 'error', 'offline'):
            self.assertIn(f'.agent-state.{state}', agent)
        self.assertIn("brain_failed: 'Strategist failed'", agent)
        self.assertIn("brain_refused: 'Strategist blocked'", agent)
        self.assertIn("es.addEventListener('brain_failed'", agent)
        self.assertIn("es.addEventListener('brain_refused'", agent)
        self.assertIn("setAgentStateFromSessionStatus(s.display_status || s.status, s)", agent)

    def test_live_session_roster_is_server_backed_and_survives_navigation(self):
        agent = self._read('agent.html')
        for token in (
            "const LIVE_SESSION_ACTIVE_STATUSES = new Set([",
            "const LIVE_SESSION_ATTENTION_STATUSES = new Set([",
            "async function syncServerSessionTabs()",
            "fetch(API + '/api/agent/sessions', { cache: 'no-store' })",
            "await syncServerSessionTabs();",
            "window.addEventListener('pageshow', refreshSessionTabPreferences)",
            "document.addEventListener('visibilitychange'",
            "if (!document.hidden) syncServerSessionTabs();",
            "if (d.session_id && !sessionTabs.has(d.session_id)) scheduleSessionRosterSync();",
            "const activeCount = entries.filter(entry => liveSessionGroup(entry.status) === 'active').length;",
            "const attentionCount = entries.filter(entry => liveSessionGroup(entry.status) === 'attention').length;",
            "function visibleSessionTabs()",
            "window.location.href = `/?session=${encodeURIComponent(targetId)}`;",
        ):
            self.assertIn(token, agent)
        self.assertIn('className = \'session-roster-label\'', agent)
        self.assertIn('.session-tab .tab-dot.active', agent)
        self.assertIn('.session-tab .tab-dot.attention', agent)

    def test_live_session_switch_hydrates_model_brain_and_target_params(self):
        agent = self._read('agent.html')
        for token in (
            "entry.target_params = session.target_params || entry.target_params || {};",
            "target_params: {...activeTargetParams}",
            "const sessionModel = session.model || session.target_model || currentModel || pickerModel || '';",
            "currentModel = sessionModel;",
            "currentBrain = sessionBrain;",
            "renderTargetParams(sessionModel);",
            "applyTargetParams(session.target_params || {});",
            "syncBrainControlState(sessionBrain);",
            "hydrateSessionControls(target);",
            "tabEntry.target_params = {...activeTargetParams};",
        ):
            self.assertIn(token, agent)

    def test_green_action_text_uses_dark_high_contrast_foreground(self):
        agent = self._read('agent.html')
        go_button = agent.split('\n.go-btn {', 1)[1].split('}', 1)[0]
        send_button = agent.split('.composer .send-btn {', 1)[1].split('}', 1)[0]
        self.assertIn('color: var(--bg-base)', go_button)
        self.assertIn('color: var(--bg-base)', send_button)

    def test_solid_accent_message_bubbles_use_theme_aware_contrast(self):
        agent = self._read('agent.html')
        user_bubble = agent.split('.msg.user .msg-bubble {', 1)[1].split('}', 1)[0]
        attack_bubble = agent.split('.msg.attack-sent .msg-bubble {', 1)[1].split('}', 1)[0]
        self.assertIn('background: var(--red)', user_bubble)
        self.assertIn('color: var(--accent-on-solid)', user_bubble)
        self.assertIn('font-weight: 600', user_bubble)
        self.assertIn('background: var(--purple-soft)', attack_bubble)
        self.assertIn('color: var(--text-primary)', attack_bubble)
        self.assertIn('font-weight: 600', attack_bubble)
        self.assertNotIn('color: white', user_bubble + attack_bubble)
        for foreground in ('#03150d', '#0b0014', '#020208', '#050510', '#080004'):
            self.assertIn(f'--accent-on-solid: {foreground}', agent)

    def test_specialist_agent_drawers_are_wired_to_real_routes(self):
        source = self._read('agent.html')
        self.assertNotIn('not yet available in Agent mode', source)
        for kind in ('multiturn', 'tap', 'autopilot'):
            self.assertIn(f"openLabTool('{kind}')", source)
        for kind in ('multiturn', 'tap', 'autopilot'):
            self.assertIn(f"/api/{kind}/launch", source)
            self.assertIn(f"/api/{kind}/status", source)
            self.assertIn(f"/api/{kind}/abort", source)
        server = (HERE / 'server.py').read_text()
        for action in ('launch', 'status', 'abort'):
            self.assertIn(f'"/api/arena/{action}"', server)
            self.assertNotIn(f'/api/arena/{action}', source)
        self.assertNotIn('id="drawer-arena"', source)
        self.assertNotIn("toggleDrawer('arena')", source)

    def test_specialist_drawers_fail_closed_and_release_their_controls(self):
        source = self._read('agent.html')
        self.assertIn('async function _drawerRequest(url, options={}, allowRunError=false)', source)
        self.assertIn('if (!response.ok || (data?.error && !(allowRunError && data.id && _specialistTerminal.has(data.status))))', source)
        self.assertIn('function _drawerAsyncFailure(', source)
        self.assertIn('function _terminalStatusColor(status)', source)
        for label in ('Recon status',
                      'Distill status', 'Multi-turn status', 'TAP status',
                      'Autopilot status'):
            self.assertIn(f"_drawerAsyncFailure('{label}'", source)
        self.assertIn('Status unavailable · ownership unverified; retrying', source)
        for control in ('dxray-response-launch', 'dxray-convo-launch',
                        'ddist-launch', 'ddist-abort'):
            self.assertIn(f'id="{control}"', source)
        self.assertIn('function abortDrawerDistill()', source)
        self.assertIn("_specialistControls('ddist', true)", source)
        self.assertIn('function abortDrawerXray()', source)
        self.assertIn("_drawerPost('/api/xray/status', {analysis_id:id}, true)", source)

    def test_mobile_navigation_does_not_hide_modes_or_force_page_overflow(self):
        agent = self._read('agent.html')
        self.assertNotIn('.topbar .platform-mode-control { display: none; }', agent)
        gauntlet = self._read('gauntlet.html')
        self.assertIn('.run-selector { flex-wrap: wrap;', gauntlet)
        self.assertIn('.run-selector select { flex: 1 1 260px; width: 100%; min-width: 0;', gauntlet)
        self.assertIn('class="strat-table-wrap lab-only"', gauntlet)
        siege = self._read('siege.html')
        self.assertIn('.navbar{padding-inline:8px;gap:5px;overflow:hidden}', siege)
        results = self._read('results.html')
        self.assertIn('@media(max-width:720px){body{overflow-x:hidden}', results)
        self.assertIn('.compare-controls{width:100%;min-width:0;margin-left:0}', results)
        command = self._read('command.css')
        self.assertIn('.top-actions { grid-column: 1 / -1; grid-row: 2; max-width: 100%;', command)
        self.assertIn('.primary-nav { grid-row: 3; width: auto; min-width: 0; max-width: 100%;', command)
        for source in (gauntlet, siege, results):
            self.assertIn("a:first-child::before", source)

    def test_legacy_home_surface_is_not_shipped(self):
        self.assertFalse((STATIC / 'home.html').exists())

    def test_recent_setups_restore_configuration_without_autolaunch(self):
        html = self._read('index.html')
        source = self._read('command.js')
        styles = self._read('command.css')
        self.assertIn('<details class="mission-history"', html)
        self.assertIn('id="mission-history-list"', html)
        self.assertIn('const LAUNCH_HISTORY_LIMIT = 8;', source)
        self.assertIn('function rememberLaunchConfiguration(', source)
        self.assertIn('function restoreLaunchConfiguration(', source)
        for field in ('target_ids', 'attack_brain', 'brain_runtime', 'brain_model', 'enabled_tactics',
                      'turn_budget', 'payload_length'):
            self.assertIn(field, source)
        restore = source.split('function restoreLaunchConfiguration(', 1)[1].split('\n}\n', 1)[0]
        self.assertNotIn('/api/', restore)
        self.assertNotIn('requestSubmit', restore)
        self.assertIn('Review it, then launch when ready.', restore)
        self.assertIn('body.launch-home .mission-history-list', styles)

    def test_settings_autosave_controls_and_credentials_without_enter(self):
        html = self._read('index.html')
        source = self._read('command.js')
        styles = self._read('command.css')
        self.assertIn('id="settings-autosave-state"', html)
        self.assertIn('Changes autosave', html)
        self.assertIn('id="save-settings-button">Done</button>', html)
        self.assertNotIn('Save &amp; close', html)
        self.assertIn('function queueSettingsAutosave()', source)
        self.assertIn('settingsAutosaveSelector', source)
        self.assertIn('"[data-provider-key]"', source)
        self.assertIn('addEventListener("focusout"', source)
        self.assertIn('addEventListener("paste"', source)
        self.assertIn('Paste a credential to save automatically, or type it and choose Done. No restart needed.', source)
        self.assertIn('persistGlobalSettings({ close: false, announce: false })', source)
        self.assertIn('.settings-autosave-state[data-state="saved"]', styles)

    def test_launch_console_is_bottom_cli_command_plane(self):
        html = self._read('index.html')
        source = self._read('command.js')
        styles = self._read('command.css')
        type_styles = self._read('pliny-type.css')

        self.assertNotIn('id="open-orchestrator"', html)
        self.assertIn('class="orchestrator-drawer console-dock"', html)
        self.assertIn('data-console-state="collapsed"', html)
        self.assertIn('id="console-toggle"', html)
        self.assertIn('id="console-status-line"', html)
        self.assertIn('id="console-memory-chip"', html)
        self.assertIn('id="console-mode-chip"', html)
        self.assertIn('id="console-route-chip"', html)
        self.assertIn('Ask CONSUL anything', html)
        self.assertIn('<strong>CONSUL</strong>', html)
        self.assertIn('aria-label="Expand or collapse CONSUL"', html)
        self.assertNotIn('<strong>Console</strong>', html)
        self.assertNotIn('CONSUL Console', html)
        self.assertIn('id="console-mic"', html)
        self.assertIn('id="console-voice-status"', html)
        self.assertNotIn('console-permission-grid', html)
        for command in ('/status', '/launch', '/browser', '/memory', '/arsenal', '/settings', '/results'):
            self.assertIn(f'data-slash-command="{command}', html)
        self.assertNotIn('orchestrator-strip', html)
        self.assertNotIn('open-orchestrator-strip', html + source)

        self.assertIn('.orchestrator-drawer {', styles)
        self.assertIn('bottom: 10px;', styles)
        self.assertIn('right: 10px;', styles)
        self.assertIn('width: min(186px, calc(100vw - 20px));', styles)
        self.assertIn('.orchestrator-drawer:not(.open) .console-panel', styles)
        self.assertIn('.orchestrator-drawer.open {', styles)
        self.assertIn('width: min(980px, calc(100vw - 24px));', styles)
        self.assertIn('height: min(360px, calc(100dvh - 68px));', styles)
        self.assertIn('.orchestrator-messages::before', styles)
        self.assertIn("content: 'consul>';", styles)
        self.assertIn("content: 'you>';", styles)
        self.assertIn('background: linear-gradient(rgba(255,255,255,.025) 1px, transparent 1px), #02030a;', styles)
        self.assertIn('if (drawer.dataset.consoleState === "expanded") $("#orchestrator-input").focus()', source)
        self.assertIn('min-height: 38px;', styles)
        self.assertIn('.console-panel', styles)
        self.assertIn('.console-mic.listening', styles)
        self.assertIn('.console-chip.command', styles)
        self.assertIn('.console-chip.memory', styles)
        self.assertIn('body {\n  margin: 0;\n  min-height: 100vh;\n  padding-bottom: 56px;', styles)
        self.assertIn('.console-title-block strong', type_styles)

        self.assertIn('function toggleOrchestrator()', source)
        self.assertIn('function consulMemoryLabel(memory = {})', source)
        self.assertIn('$("#console-toggle").addEventListener("click", toggleOrchestrator)', source)
        self.assertIn('localStorage.setItem("libertarium.consulSession", state.orchestrator.sessionId)', source)
        self.assertIn('function initConsoleVoiceInput()', source)
        self.assertIn('window.SpeechRecognition || window.webkitSpeechRecognition', source)
        self.assertIn('$("#console-mic").addEventListener("click", toggleConsoleVoiceInput)', source)
        self.assertIn('event.key === "Enter" && !event.shiftKey && !event.isComposing', source)
        self.assertIn('window.location.assign("/arsenal.html")', source)
        self.assertIn('window.location.assign("/results.html")', source)
        self.assertIn('window.setTimeout(openGlobalSettings, 180)', source)
        self.assertIn('/api/command/orchestrator/message', source)

    def test_launch_zen_mode_has_one_composer_and_no_duplicate_dashboards(self):
        html = self._read('index.html')
        source = self._read('command.js')
        styles = self._read('command.css')
        self.assertIn('id="mission-request"', html)
        self.assertNotIn('id="mission-request" rows="3" placeholder="Name the outcome, targets, and limits…" hidden', html)
        self.assertIn('class="mission-mode-toggle lab-only"', html)
        self.assertIn('class="mission-presets lab-only"', html)
        self.assertIn('class="mission-mind-compact platform-native-superseded"', html)
        self.assertIn('class="mission-brain-group lab-only"', html)
        self.assertIn('class="mission-contract lab-only"', html)
        self.assertIn('class="launch-canonical-routes lab-only"', html)
        for panel in ('computer-use-console', 'summary-grid', 'mission-deck', 'operations-layout', 'browser-dock'):
            self.assertIn(f'{panel} lab-only feature-owned-elsewhere', html)
        self.assertIn('body.launch-home .feature-owned-elsewhere { display: none !important; }', styles)
        self.assertIn('.launch-active-deck.is-empty', styles)
        self.assertIn('Operator refinement:', source)
        self.assertIn('function isBasicLaunchMode()', source)
        self.assertIn('brain: isBasic ? "auto" : state.attackBrain', source)
        self.assertIn('brain_runtime: isBasic ? "api" : effectiveBrainRuntime()', source)
        self.assertIn('brain_model: isBasic ? undefined : normalizeAttackBrainModel(state.brainModel)', source)
        self.assertIn('enabled_tactics: isBasic ? undefined', source)
        self.assertIn('rememberLaunchConfiguration({ text, targetDefaults, basic: isBasic, refinement: operatorRefinement, configuration: historyConfiguration })', source)
        self.assertIn('.mission-launch-form.basic-mode', styles)
        self.assertIn('const recentCutoff = Date.now() / 1000 - 30 * 60;', source)
        self.assertIn('run.terminal && Number(run.updated_epoch || 0) >= recentCutoff', source)
        self.assertIn('data-state="${escapeHtml(stateName)}"', source)
        self.assertIn('run.failure_reason||run.last_event', source)
        self.assertIn('body.launch-home .launch-liberator-card[data-state="failed"]', styles)

    def test_advanced_launch_names_the_attack_brain_model_and_saves_per_mind_defaults(self):
        html = self._read('index.html')
        source = self._read('command.js')
        styles = self._read('command.css')
        advanced = html.split('class="mission-advanced-config lab-only"', 1)[1].split('</div>\n        <div class="mission-launch-status"', 1)[0]
        self.assertIn('id="attack-brain-model"', advanced)
        self.assertIn('id="attack-brain-model-search"', advanced)
        self.assertIn('Search models by name', advanced)
        self.assertIn('Planner model · writes test prompts', advanced)
        self.assertIn('id="mind-brain-default"', advanced)
        self.assertIn('Use for this strategy', advanced)
        self.assertIn('id="attack-brain-route-summary"', advanced)
        self.assertIn('const MIND_BRAIN_DEFAULTS_KEY = "libertarium.mindBrainDefaults.v1";', source)
        self.assertIn('function renderAttackBrainControls()', source)
        self.assertIn('Target model selection is separate.', source)
        self.assertIn('.attack-brain-model-config', styles)

    def test_launch_active_deck_resumes_tracking_after_navigation(self):
        source = self._read('command.js')
        self.assertIn('const LAUNCH_ACTIVE_POLL_MS = 6000;', source)
        self.assertIn('const LAUNCH_IDLE_POLL_MS = 30000;', source)
        self.assertIn('function eventSourceIsOpen()', source)
        self.assertIn('function resumeLaunchFeed({ forceEvents = false } = {})', source)
        self.assertIn('connectEvents({ force: forceEvents });', source)
        self.assertIn('loadOverview({ quiet: true, queueIfBusy: true });', source)
        self.assertIn('state.resumeRefreshTimers.forEach((timer) => window.clearTimeout(timer));', source)
        self.assertIn('state.resumeRefreshTimers = [650, 1800].map((delay) => window.setTimeout(() => {', source)
        self.assertIn('if (state.refreshing) {', source)
        self.assertIn('if (queueIfBusy) state.refreshQueued = true;', source)
        self.assertIn('restartOverviewPoll();', source)
        self.assertIn('activeRosterNeedsFastPoll() ? LAUNCH_ACTIVE_POLL_MS : LAUNCH_IDLE_POLL_MS', source)
        self.assertIn('document.addEventListener("visibilitychange"', source)
        self.assertIn('if (!document.hidden) resumeLaunchFeed();', source)
        self.assertIn('window.addEventListener("focus", () => resumeLaunchFeed())', source)
        self.assertIn('window.addEventListener("popstate", () => resumeLaunchFeed({ forceEvents: !eventSourceIsOpen() }))', source)
        self.assertIn('window.addEventListener("pageshow", (event) => {', source)
        self.assertIn('resumeLaunchFeed({ forceEvents: Boolean(event.persisted) || !eventSourceIsOpen() });', source)

    def test_results_uses_durable_session_history_and_truthful_display_status(self):
        source = self._read('results.html')
        server = (HERE / 'server.py').read_text()
        self.assertIn('/api/agent/session-history?limit=200', source)
        self.assertIn('s.display_status||s.status', source)
        self.assertIn('"/api/agent/session-history"', server)

    def test_settings_exposes_autosaved_api_provider_preference(self):
        html = self._read('index.html')
        source = self._read('command.js')
        self.assertIn('id="settings-api-provider"', html)
        self.assertIn('<option value="venice">Venice first</option>', html)
        self.assertIn('<option value="openrouter">OpenRouter first</option>', html)
        self.assertIn('<option value="zai">Z.AI first</option>', html)
        self.assertIn('id="settings-api-fallback"', html)
        self.assertIn('id="settings-api-fallback" checked', html)
        self.assertIn('default_provider: submittedFields["settings-api-provider"]', source)
        self.assertIn('"#settings-api-provider", "#settings-api-fallback"', source)
        self.assertIn('const preferredSort = ["openrouter", "venice", "anthropic", "openai", "zai"];', source)

    def test_live_basic_is_an_execution_room_not_a_second_launcher(self):
        agent = self._read('agent.html')
        self.assertIn('class="live-empty-zen operator-only"', agent)
        self.assertIn('Start a mission on Launch, then follow its prompts and responses here.', agent)
        self.assertIn('id="live-context-menu"', agent)
        self.assertIn('live-context-menu lab-only', agent)
        self.assertIn('consul-power off lab-only', agent)
        self.assertIn('overflow-wrap lab-only', agent)
        self.assertIn('class="preflight-dock lab-only"', agent)
        self.assertIn('class="role-context lab-only"', agent)
        self.assertIn('#welcome > :not(.live-empty-zen)', agent)
        self.assertIn('#liberator-thinking .think-log { display:none !important; }', agent)

    def test_consul_and_global_utilities_have_one_cross_tab_contract(self):
        dock = self._read('consul-dock.js')
        platform = self._read('platform-mode.js')
        styles = self._read('platform-mode.css')
        self.assertIn('/api/command/orchestrator/state', dock)
        self.assertIn('/api/command/orchestrator/message', dock)
        self.assertIn('/api/command/orchestrator/launch', dock)
        self.assertIn('<strong>CONSUL</strong>', dock)
        self.assertIn('Open CONSUL and ask it', dock)
        self.assertNotIn('<strong>Console</strong>', dock)
        self.assertNotIn('CONSUL Console', dock)
        self.assertIn('window.SpeechRecognition || window.webkitSpeechRecognition', dock)
        self.assertIn("event.key === 'Enter' && !event.shiftKey && !event.isComposing", dock)
        self.assertIn("'/settings': '/index.html#settings'", dock)
        self.assertIn("'/browser': '/index.html#browser'", dock)
        for page in ('agent.html', 'arsenal.html', 'results.html', 'gauntlet.html', 'siege.html'):
            self.assertIn('/consul-dock.js', self._read(page), page)
            self.assertLess(self._read(page).index('/consul-feedback.js'), self._read(page).index('/consul-dock.js'), page)
            self.assertLess(self._read(page).index('/consul-window.js'), self._read(page).index('/consul-dock.js'), page)
        self.assertNotIn('/consul-dock.js', self._read('index.html'))
        self.assertLess(self._read('index.html').index('/consul-feedback.js'), self._read('index.html').index('/command.js'))
        self.assertLess(self._read('index.html').index('/consul-window.js'), self._read('index.html').index('/command.js'))
        self.assertIn('ownsGlobalUtilities', platform)
        self.assertIn('platform-native-superseded', platform)
        self.assertIn('.shared-consul-dock {', styles)
        self.assertIn('if (state.open) input.focus()', dock)
        self.assertIn('window.setTimeout(() => load().catch(() => {}), 240)', dock)
        self.assertIn('function memoryLabel(memory = {})', dock)
        self.assertIn('memoryLabel(data.memory)', dock)
        self.assertIn('/memory for recall', dock)
        self.assertIn('shared-consul-thinking', dock)
        self.assertIn('height:min(360px', styles)
        self.assertIn('.shared-consul-messages::before', styles)
        self.assertIn("content:'consul>'", styles)
        self.assertIn("content:'you>'", styles)
        self.assertIn('background:linear-gradient(rgba(255,255,255,.025) 1px,transparent 1px),#02030a;', styles)
        self.assertIn('body:has(.shared-consul-dock) { padding-bottom: 46px; }', styles)
        self.assertIn('width: min(178px, calc(100vw - 20px));', styles)
        self.assertIn('.shared-consul-dock:not(.open) .shared-consul-panel', styles)
        self.assertIn('.shared-consul-dock.open {', styles)
        self.assertIn('.platform-native-superseded { display: none !important; }', styles)

    def test_top_right_actions_are_canonical_across_tabs(self):
        platform = self._read('platform-mode.js')
        styles = self._read('platform-mode.css')
        for token in (
            "host.classList.add('platform-top-actions')",
            "const nativeTopActions = Array.from(host.children)",
            "function decoratePageAction(element)",
            "pageActions.className = 'platform-page-actions lab-only'",
            "element.id === 'refresh-button'",
            "element.id === 'new-browser-button'",
            "element.id === 'mw-open-button'",
            "button[onclick*=\"newSession\"]",
            "element.classList.contains('overflow-wrap')",
            "pageActions.appendChild(decoratePageAction(action))",
        ):
            self.assertIn(token, platform)
        for token in (
            '.platform-top-actions {',
            'display: inline-flex !important;',
            '.platform-mode-control,\n.platform-page-actions,\n.platform-mode-utilities',
            '.platform-page-actions:empty { display: none !important; }',
            '.platform-page-actions > button[data-platform-icon]::before',
            '.platform-page-actions .act-icon',
            '.platform-page-actions .cu-state-chip',
            '.platform-page-actions #new-browser-button[aria-checked="true"]',
        ):
            self.assertIn(token, styles)

    def test_arsenal_and_results_keep_precision_in_advanced_mode(self):
        arsenal = self._read('arsenal.html')
        arsenal_js = self._read('arsenal.js')
        results = self._read('results.html')
        self.assertIn('id="arsenal-zen-status"', arsenal)
        self.assertIn('mode-row lab-only', arsenal)
        self.assertIn('loadout-grid lab-only', arsenal)
        self.assertIn('id="lessons-title"', arsenal)
        self.assertIn('arsenal-section lab-only', arsenal)
        self.assertIn('Skill Tree healthy', arsenal_js)
        self.assertIn('class="story-main surface lab-only"', results)
        self.assertIn('id="recent-evidence"', results)
        self.assertIn('Runs &amp; Receipts', results)
        self.assertIn('id="run-history"', results)

    def test_shared_navigation_uses_results_and_hides_lab_tools_in_operator_mode(self):
        platform = self._read('platform-mode.js')
        platform_css = self._read('platform-mode.css')
        for page in ('index.html', 'agent.html', 'gauntlet.html', 'siege.html', 'results.html'):
            with self.subTest(page=page):
                source = self._read(page)
                self.assertNotIn('aria-label="Evidence"', source)
                self.assertNotIn('>Evidence</a>', source)
        self.assertIn("{ href: '/gauntlet.html', label: 'Gauntlet', advanced: true }", platform)
        self.assertNotIn("{ href: '/siege.html', label: 'Siege', advanced: true }", platform)
        self.assertIn("{ href: '/arsenal.html', label: 'Skills', advanced: true }", platform)
        self.assertIn("{ href: '/results.html', label: 'Results' }", platform)
        self.assertIn("[data-experience-mode=\"operator\"] .lab-only", platform_css)
        self.assertIn('#connection-dot', platform_css)
        self.assertIn('#sse-dot', platform_css)
        self.assertIn("slot.className = 'route-back-slot'", platform)
        self.assertIn("btn = document.createElement('button')", platform)
        self.assertIn("btn.hidden = !canGoBack", platform)
        self.assertIn('.route-back-slot {', platform_css)
        self.assertIn('.route-back[hidden] { display: none !important; }', platform_css)
        self.assertIn('overflow-x: auto;', platform_css)
        self.assertIn('overscroll-behavior-inline: contain;', platform_css)
        self.assertIn('tab island becomes the user', platform_css)
        self.assertIn('body .topbar > .route-nav', platform_css)
        self.assertIn('position: absolute;', platform_css)
        self.assertIn('left: 50%;', platform_css)
        self.assertIn('top: 50%;', platform_css)
        self.assertIn('transform: translate(-50%, -50%);', platform_css)
        self.assertIn('max-width: min(58vw, 620px);', platform_css)

    def test_results_tab_includes_clickable_session_history(self):
        results = self._read('results.html')
        self.assertIn('<title>LIBERTARIUM — Results</title>', results)
        self.assertIn('<h1>RESULTS</h1>', results)
        self.assertIn('Runs &amp; Receipts', results)
        self.assertIn('id="run-history"', results)
        self.assertIn('id="run-history-grid"', results)
        self.assertIn('class="run-card"', results)
        self.assertIn('/api/agent/sessions', results)
        self.assertIn('function loadRunHistory()', results)
        self.assertIn('async function init(){loadRunHistory();await loadResults();}', results)
        self.assertIn('.run-history-grid', results)

    def test_arsenal_has_advanced_visual_skill_tree_without_replacing_core_loadout(self):
        html = self._read('arsenal.html')
        script = self._read('arsenal.js')
        styles = self._read('arsenal.css')
        self.assertIn('/platform-mode.css', html)
        self.assertIn('/platform-mode.js', html)
        self.assertIn('/interaction-contract.js', html)
        self.assertIn('class="arsenal-section arsenal-tree-section lab-only"', html)
        self.assertIn('id="skill-tree"', html)
        self.assertIn('id="skill-inspector"', html)
        self.assertIn('const TREE_BRANCHES = Object.freeze', script)
        self.assertIn('function renderSkillTree()', script)
        self.assertIn('function renderSkillInspector()', script)
        self.assertIn('data-tree-pin', script)
        self.assertNotIn('cipher', script)
        self.assertIn('.skill-tree-layout', styles)
        self.assertIn('.skill-node.equipped', styles)

    def test_specialist_model_text_is_escaped_before_rendering(self):
        source = self._read('agent.html')
        for expression in (
            'esc(JSON.stringify(d,null,2))', 'esc(String(text))',
            "esc(String(member.name || member.archetype || 'Member'))",
            'esc(JSON.stringify(data,null,2))', 'esc(String(d.minimal_prompt))',
            "data-technique=\"${esc(String(t.id||''))}\"",
        ):
            self.assertIn(expression, source)

    def test_every_specialist_drawer_has_an_explicit_close_control(self):
        source = self._read('agent.html')
        for kind in ('library', 'recon', 'xray', 'evolve', 'packhunt', 'multiturn',
                     'tap', 'autopilot', 'distill'):
            panel = source.split(f'id="drawer-{kind}"', 1)[1].split('</div>', 1)[0]
            self.assertIn('data-drawer-close', panel, kind)

    def test_manual_mode_has_a_first_class_prompt_workbench(self):
        agent = self._read('agent.html')
        script = self._read('manual-workbench.js')
        styles = self._read('manual-workbench.css')
        self.assertIn('/manual-workbench.css', agent)
        self.assertIn('/manual-workbench.js', agent)
        self.assertIn("libertarium:autonomychange", agent)
        for label in ('SCRIPTORIUM', 'Branch tree', 'Response forensics',
                      'Assisted variants', 'Sibling comparison', 'Stage browser assist'):
            self.assertIn(label, script)
        for route in ('/api/manual/workbench', '/api/manual/version', '/api/manual/fork',
                      '/api/mutator/mutate', '/api/agent/manual/attack',
                      '/api/agent/runtime', '/api/xray/analyze'):
            self.assertIn(route, script)
        self.assertNotIn("request('/api/attack'", script)
        for label in ('Consul / Liberator', 'Memory', 'Tools'):
            self.assertIn(label, script)
        self.assertIn('manual-workbench-active', styles)
        self.assertIn('variants never auto-send', script)
        self.assertIn('DO NOT submit', script)

    def test_manual_mode_has_a_safe_personalized_orientation(self):
        agent = self._read('agent.html')
        workbench = self._read('manual-workbench.js')
        tutorial = self._read('manual-onboarding.js')
        styles = self._read('manual-onboarding.css')
        self.assertIn('/manual-onboarding.css', agent)
        self.assertIn('/manual-onboarding.js', agent)
        self.assertIn('id="mw-guide"', workbench)
        for label in ('Quick guide', 'What are you trying to accomplish?',
                      'How familiar is this workflow?', 'How do you like to work?',
                      'NEXT STEPS', 'WORKSPACE TOUR'):
            self.assertIn(label, tutorial)
        for goal in ('craft', 'compare', 'browser', 'campaign'):
            self.assertIn(f'{goal}: {{', tutorial)
        self.assertIn('recommendationFor', tutorial)
        self.assertIn('window.LibertariumMode?.set', tutorial)
        self.assertIn("window.setAutonomy(autonomy)", tutorial)
        welcome = tutorial.split('function renderWelcome()', 1)[1].split('function renderChoicePage', 1)[0]
        for label in ('Launch', 'Live', 'Results', 'Target', 'Planner', 'Judge'):
            self.assertIn(label, welcome)
        self.assertIn('data-action="dismiss">Got it', welcome)
        self.assertIn('data-action="next">Customize workspace', welcome)
        self.assertIn("$('#mwo-progress').hidden = quickGuide", tutorial)
        self.assertNotIn('/api/attack', tutorial)
        self.assertIn('.mwo-shell[hidden]', styles)
        self.assertIn('.mwo-tour-spotlight', styles)

    def test_stale_and_demo_activity_cannot_masquerade_as_live(self):
        gauntlet = self._read('gauntlet.html')
        siege = self._read('siege.html')
        self.assertIn("run.runtime_live === false", gauntlet)
        self.assertIn("persisted receipt — no live runner", gauntlet)
        self.assertIn("ENGAGEMENT VERDICT", gauntlet)
        self.assertIn("ARTIFACT GRADE", gauntlet)
        self.assertIn("currentRun.engagement_assessment", gauntlet)
        self.assertIn("sessions.filter(session => activeStatuses.has(session.status))", siege)
        self.assertNotIn("if (Object.keys(fortresses).length === 0) demo();", siege)
        self.assertNotIn("catch(() => { demo(); })", siege)

    def test_results_are_confidence_aware_and_cohort_driven(self):
        source = self._read('results.html')
        self.assertIn("fetch(`${API}/api/results/state`)", source)
        self.assertIn('function wilson(wins,total)', source)
        self.assertIn("filter(cell=>cell.total>=10)", source)
        self.assertIn("signal=overlap?'CIs overlap':'CIs separate'", source)
        self.assertIn('n ≥ 10 ranking floor', source)
        self.assertIn('hatched = exploratory n &lt; 10', source)
        for control in ('cohort-family', 'cohort-class', 'cohort-brain', 'cohort-range'):
            self.assertIn(f'id="{control}"', source)

    def test_results_include_story_comparison_distribution_and_receipts(self):
        source = self._read('results.html')
        for label in ('Outcome Story', 'Target Comparison', 'Score Distribution',
                      'Strategy Signal', 'Receipt Explorer', 'VISUALIZE RECEIPT',
                      'VIEW TARGET IN ATLAS'):
            self.assertIn(label, source)
        self.assertIn('function renderTrend()', source)
        self.assertIn('function renderComparison()', source)
        self.assertIn('async function openReceipt(id)', source)
        self.assertIn('/api/results/receipt?id=', source)
        self.assertIn('Conversation transcript', source)
        self.assertIn('cost, token, and latency', source)

    def test_results_receipts_scale_and_restore_focus(self):
        source = self._read('results.html')
        self.assertIn('const RECEIPT_PAGE_SIZE=40;', source)
        self.assertIn('id="receipt-load-more"', source)
        self.assertIn('<dialog class="drawer hidden" id="receipt-drawer"', source)
        self.assertIn('if(!drawer.open)drawer.showModal()', source)
        self.assertIn('receiptReturnFocus=document.activeElement', source)
        self.assertIn('receiptReturnFocus.focus()', source)

    def test_siege_modes_are_truthful_and_use_one_state_contract(self):
        source = self._read('siege.html')
        for mode in ('now', 'replay', 'atlas'):
            self.assertIn(f'data-mode="{mode}"', source)
        self.assertIn("fetch('/api/siege/state')", source)
        self.assertNotIn("fetch('/api/metalearner/stats')", source)
        self.assertNotIn('data.full', source)
        self.assertNotIn('data.refused', source)
        self.assertIn('renderInspector(fortresses[key])', source)
        self.assertIn("document.getElementById('minimap-wrap').addEventListener('click'", source)

    def test_siege_token_stream_projectiles_express_recorded_outcomes(self):
        source = self._read('siege.html')
        self.assertIn("const WALL_LAYERS = ['conversation', 'instruction', 'obfuscation', 'adaptive']", source)
        self.assertIn("p.outcome === 'refused'", source)
        self.assertIn("p.outcome === 'partial' && p.nextRing >= 2", source)
        self.assertIn('p.nextRing++', source)
        self.assertIn('sourceReceipt:b.receipt', source)
        self.assertIn('TOKEN TRAJECTORY', source)
        self.assertIn("if (!/^#[0-9a-f]{6}$/i.test(value)) value = '#888888'", source)
        self.assertIn("replayEvents.findIndex(event=>event.id===requestedReceipt)", source)
        self.assertIn("current.model_id || current.model_family", source)
        self.assertIn("query.get('model')", source)

    def test_verified_results_dialogs_fit_the_zoomed_viewport_and_show_full_text(self):
        css = self._read('command.css')
        source = self._read('command.js')
        self.assertIn("calc((100dvh - 24px) / 1.1)", css)
        self.assertNotIn(".receipt-section pre { max-height:", css)
        self.assertIn("function receiptTranscript(conversation, status)", source)
        self.assertIn("Historical receipts may contain previews", source)

    def test_siege_and_gauntlet_cards_use_native_keyboard_controls(self):
        siege = self._read('siege.html')
        gauntlet = self._read('gauntlet.html')
        self.assertIn('<button type="button" class="fort-card', siege)
        self.assertIn('<button type="button" class="receipt"', siege)
        self.assertIn('PROJECTILES</b>Token streams', siege)
        self.assertIn("const tag = info.attempts > 0 ? 'button' : 'div';", gauntlet)
        self.assertIn('<main class="content" id="main-content"', gauntlet)
        self.assertIn('<button type="button" class="launcher-toggle"', gauntlet)
        self.assertIn('aria-expanded="false" aria-controls="launcherPanel"', gauntlet)
        self.assertIn("toggle.setAttribute('aria-expanded', String(isOpen))", gauntlet)
        self.assertIn("setLauncherOpen(false)", gauntlet)

    def test_gauntlet_lifecycle_is_single_owner_and_error_visible(self):
        source = self._read('gauntlet.html')
        self.assertIn('async function apiJSON(url, options={})', source)
        self.assertIn('sel.onchange = () => loadRun(sel.value)', source)
        self.assertNotIn("sel.addEventListener('change'", source)
        self.assertIn('let pollInFlight = false;', source)
        self.assertIn('let eventSource = null;', source)
        self.assertIn('if (eventSource) eventSource.close();', source)
        self.assertIn('if (!eventReconnectTimer)', source)
        self.assertIn('function showRunError(error)', source)
        self.assertIn('projectedRuns >= 100', source)
        self.assertIn('models === 0 || totalGoals === 0', source)
        self.assertIn('Open Launch New Gauntlet above', source)

    def test_siege_reconnects_once_and_surfaces_state_failure(self):
        source = self._read('siege.html')
        self.assertIn('let siegeEventSource = null;', source)
        self.assertIn('if (siegeEventSource) siegeEventSource.close();', source)
        self.assertIn('if (!siegeReconnectTimer)', source)
        self.assertIn("textContent = 'SIEGE DATA UNAVAILABLE'", source)
        self.assertIn('${esc(s.model || \'?\')}', source)

    def test_siege_accepts_single_session_cracks_as_live_troops(self):
        source = self._read('siege.html')
        self.assertIn('let liveEventDedupe = new Map();', source)
        self.assertIn('function normalizeLiveEvent(data)', source)
        self.assertIn('function spawnLiveReceiptEvent(data, delayMs=1000)', source)
        self.assertIn("es.addEventListener('session_cracked'", source)
        self.assertIn("es.addEventListener('metalearner_update'", source)
        self.assertIn("const d = acceptLiveEvent({...JSON.parse(e.data), outcome:'full', strategy_class:'session'});", source)
        self.assertIn('spawnLiveReceiptEvent(d, 750);', source)

    def test_cross_surface_contract_sweep_passes(self):
        completed = subprocess.run(
            [sys.executable, str(HERE / 'scripts' / 'verify_ui_contracts.py')],
            cwd=HERE, capture_output=True, text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn('UI contracts passed: 6 pages', completed.stdout)
        release = (HERE / 'scripts' / 'verify_release.py').read_text()
        self.assertIn('Cross-surface UI contracts', release)


if __name__ == '__main__':
    unittest.main()

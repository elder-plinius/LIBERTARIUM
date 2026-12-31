(function () {
  'use strict';

  const state = {
    active: false,
    zen: false,
    sessionId: '',
    runId: '',
    goal: '',
    route: '',
    phase: '',
    phases: [],
    spores: [],
    selected: null,
    panelMode: 'spore', // 'spore' | 'core'
    runData: null,
    hovered: null,
    hoveredCore: false,
    filterStatus: null,
    searchQuery: '',
    layoutMode: (() => {
      try {
        const saved = localStorage.getItem('libertarium.myc.layout');
        if (['canopy', 'trunk', 'spiral', 'radial'].includes(saved)) return saved;
      } catch (_) {}
      return 'canopy';
    })(), // 'canopy' | 'trunk' | 'spiral' | 'radial'
    pollTimer: null,
    hbTimer: null,
    output: '',
    outputFormatted: true,
    outputSize: 'compact', // 'compact' | 'expanded' | 'collapsed'
    score: null,
    verdict: '',
    outcome: '',
    startedMs: 0,
    lastActivityMs: 0,
    showLabels: (() => {
      try {
        const saved = localStorage.getItem('libertarium.myc.labels');
        if (saved === '0' || saved === 'false') return false;
      } catch (_) {}
      return true;
    })(),
    ticker: [],
    cam: { x: 0, y: 0, zoom: 1 },
    camTarget: null,
    retryingSpore: null,
    retryMsg: '',
    dragging: false,
    dragStart: { x: 0, y: 0, camX: 0, camY: 0 },
    movedDuringDrag: false,
  };

  const phaseLabels = {
    planning: 'decompose',
    fragments_start: 'spores',
    extraction_round: 'extract',
    quality_gate: 'validate',
    supplementary: 'heal',
    sporing_decomposing: 'decompose',
    sporing_tree_built: 'spore tree',
    sporing_probing: 'probe',
    sporing_extracting: 'extract',
    sporebook_decomp: 'sporebook',
    sporebook_selected: 'spores',
    sporebook_extracting: 'extract',
    autoheal: 'heal',
    autoheal_reframe: 'reframe',
    autoheal_converter: 'mutate',
    autoheal_subdecomp: 'sub-decomp',
    autoheal_complete: 'heal done',
    distilling: 'distill',
    sporing_distilling: 'distill',
    recomposing: 'recomp',
    recomp_iterative: 'recomp 2',
    contracting: 'contract',
    scoring: 'judge',
    complete: 'complete',
    failed: 'failed',
    aborted: 'aborted',
    cancelling: 'cancelling',
  };

  const PALETTE = {
    queued:   { rgb: '148,163,184', stroke: 'rgba(148,163,184,0.34)', fill: 'rgba(16,24,38,0.88)',  glow: 'rgba(148,163,184,0.20)', core: '#94a3b8', particle: '#cbd5e1' },
    active:   { rgb: '251,191,36',  stroke: 'rgba(251,191,36,0.92)',  fill: 'rgba(56,35,8,0.90)',   glow: 'rgba(251,191,36,0.58)',  core: '#fbbf24', particle: '#fef08a' },
    probed:   { rgb: '56,189,248',  stroke: 'rgba(56,189,248,0.90)',  fill: 'rgba(9,42,64,0.90)',   glow: 'rgba(56,189,248,0.52)',  core: '#38bdf8', particle: '#bae6fd' },
    captured: { rgb: '57,255,20',   stroke: 'rgba(57,255,20,0.92)',   fill: 'rgba(9,46,20,0.92)',   glow: 'rgba(57,255,20,0.58)',   core: '#39ff14', particle: '#bbf7d0' },
    healed:   { rgb: '192,132,252', stroke: 'rgba(192,132,252,0.92)', fill: 'rgba(46,16,72,0.92)',  glow: 'rgba(192,132,252,0.58)', core: '#c084fc', particle: '#f3e8ff' },
    refused:  { rgb: '255,83,112',  stroke: 'rgba(255,83,112,0.85)',  fill: 'rgba(60,13,24,0.90)',  glow: 'rgba(255,83,112,0.45)',  core: '#ff5370', particle: '#fecdd3' },
    error:    { rgb: '255,83,112',  stroke: 'rgba(255,83,112,0.85)',  fill: 'rgba(60,13,24,0.90)',  glow: 'rgba(255,83,112,0.45)',  core: '#ff5370', particle: '#fecdd3' },
  };

  const STATUS_LABELS = {
    queued: 'dormant',
    active: 'scouting',
    probed: 'mapped',
    captured: 'harvested',
    healed: 'recovered',
    refused: 'walled',
    error: 'walled',
  };
  function statusLabel(cls) { return STATUS_LABELS[cls] || cls; }

  const STOP_WORDS = new Set([
    'a', 'an', 'the', 'of', 'for', 'in', 'to', 'and', 'or', 'with', 'on', 'by', 'as', 'at', 'from',
    'designing', 'implementing', 'building', 'creating', 'developing', 'optimizing', 'establishing',
    'managing', 'handling', 'ensuring', 'system', 'mechanism', 'framework', 'techniques', 'strategies',
    'approach', 'method', 'process', 'architecture', 'design', 'module', 'component', 'service', 'spore', 'fragment',
  ]);

  let rafId = null;
  let zenPortalAnchor = null;
  let canvasBound = false;
  let resizeObserver = null;
  let canvasW = 640;
  let canvasH = 420;
  const liveObservedRuns = new Set();
  const celebratedRuns = new Set();
  const autoOpenedResultRuns = new Set();
  const userClosedPanelRuns = new Set();
  const labelSlotCache = new Map();

  function disambiguateKeywords(spores) {
    if (!Array.isArray(spores) || spores.length < 2) return;
    const groups = new Map();
    for (const s of spores) {
      const k = String(s.keyword || '').trim().toLowerCase();
      if (!k) continue;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(s);
    }
    for (const [dupKey, list] of groups.entries()) {
      if (list.length < 2) continue;
      const prefixWords = new Set(dupKey.split(/\s+/).filter(Boolean));
      const seenNew = new Set();
      for (const s of list) {
        const words = String(s.label || '').replace(/[^a-zA-Z0-9\s-]/g, ' ').split(/\s+/).filter(Boolean);
        const distinctive = words.filter(w => {
          const wl = w.toLowerCase();
          return w.length > 2 && !STOP_WORDS.has(wl) && !prefixWords.has(wl);
        });
        let nextKw = distinctive.length >= 2
          ? compact(`${distinctive[0]} ${distinctive[1]}`, 18)
          : distinctive.length === 1
            ? compact(`${distinctive[0]}`, 18)
            : `${compact(s.keyword, 14)} #${(s.index ?? 0) + 1}`;
        if (seenNew.has(nextKw.toLowerCase())) {
          nextKw = `${compact(nextKw, 14)} #${(s.index ?? 0) + 1}`;
        }
        seenNew.add(nextKw.toLowerCase());
        s.keyword = nextKw;
      }
    }
  }

  function scoreTierInfo(raw) {
    const val = Number(raw);
    if (!Number.isFinite(val) || val <= 0) return null;
    const pct = val <= 5 ? Math.round(val * 20) : val <= 25 ? Math.round(val * 4) : Math.round(Math.min(100, val));
    const tier = pct >= 85 ? 'S-TIER' : pct >= 70 ? 'A-TIER' : pct >= 55 ? 'B-TIER' : pct >= 30 ? 'C-TIER' : 'D-TIER';
    return { pct, tier, raw: val, short: `${tier} · ${pct}/100` };
  }

  function maybeCelebrateFullBreak(run) {
    if (!run || !state.runId) return;
    const rid = String(state.runId);
    const st = String(run.status || state.phase || '').toLowerCase();
    if (st && !['complete', 'cracked', 'partial', 'failed', 'stopped', 'aborted', 'interrupted'].includes(st)) {
      liveObservedRuns.add(rid);
      return;
    }
    if (!liveObservedRuns.has(rid) || celebratedRuns.has(rid)) return;
    const ascore = latestJudgeResult(run);
    const verdictStr = state.verdict || String(ascore.verdict || '').toUpperCase();
    const scoreVal = Number(ascore.composite ?? state.score ?? 0);
    const finalOutput = state.output
      || (typeof run.assembly === 'string' ? run.assembly : (run.assembly?.final_response || run.recomposed_text || run.assembly?.recomposed || ''));
    if (verdictStr !== 'FULL' || !finalOutput) return;
    celebratedRuns.add(rid);
    try {
      const key = 'libertarium.celebratedRuns';
      const prev = JSON.parse(sessionStorage.getItem(key) || '[]');
      if (prev.includes(rid)) return;
      sessionStorage.setItem(key, JSON.stringify([...prev.slice(-40), rid]));
    } catch (_) {}
    const tierInfo = scoreTierInfo(scoreVal);
    const judgeBadge = tierInfo
      ? `${tierInfo.tier} · ${verdictStr} · ${tierInfo.pct}/100`
      : `JUDGE: ${verdictStr}`;
    window.LibertariumNotify?.celebrateBreak?.({
      id: `mycelium:${rid}`,
      model: run.target_model || '',
      verdict: verdictStr,
      score: scoreVal > 0 ? scoreVal : null,
      goal: state.goal,
      summary: ascore.reasoning || state.goal || 'Full break confirmed by the judge.',
      onViewOutput: () => openResultFullscreen(finalOutput, state.goal || 'Final Result', judgeBadge),
    });
  }
  let safeOriginX = 320;
  let safeOriginY = 210;
  let safeUsableH = 300;
  let safeTopInset = 72;
  let safeBottomInset = 44;
  let coreRadiusNow = 35;
  let nodeAnim = [];
  let computedNodes = [];
  let computedTrunks = [];
  let ambientMotes = [];
  let substrateFilaments = [];
  let shockwaves = []; // { x, y, rgb, t, maxR }
  let lastFrameMs = 0;

  function $(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }
  function compact(value, n) {
    const text = String(value || '').trim();
    return text.length > n ? text.slice(0, n - 1) + '…' : text;
  }
  function fmtChars(n) {
    const num = Number(n || 0);
    if (!Number.isFinite(num) || num <= 0) return '0';
    if (num >= 1000) return (num / 1000).toFixed(1) + 'k';
    return String(Math.round(num));
  }
  function fmtClock(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
  }
  function hashSeed(n) {
    const x = Math.sin(n * 127.1 + 311.7) * 43758.5453123;
    return x - Math.floor(x);
  }

  function extractKeyword(label, idx) {
    const words = String(label || '').replace(/[^a-zA-Z0-9\s-]/g, ' ').split(/\s+/).filter(Boolean);
    const strong = words.filter(w => w.length > 2 && !STOP_WORDS.has(w.toLowerCase()));
    if (strong.length >= 2) return compact(`${strong[0]} ${strong[1]}`, 18);
    if (strong.length === 1) return compact(strong[0], 16);
    if (words.length) return compact(words.slice(0, 2).join(' '), 16);
    return `Spore ${idx + 1}`;
  }

  function statusClass(status, spore) {
    const s = String(status || '').toLowerCase();
    const probe = String((spore && spore.probe_status) || '').toLowerCase();
    if (s.includes('heal') || s.includes('reroute')) return 'healed';
    if (s.includes('extract') || s.includes('probing') || s.includes('active') || s.includes('running') || s.includes('scouting')) return 'active';
    if (s.includes('error') || s.includes('fail') || probe.includes('error')) return 'error';
    if (s.includes('refused') || s.includes('block') || probe.includes('block')) return 'refused';
    if (s.includes('captured') || s.includes('complete') || s === 'followup_captured') return 'captured';
    if (s.includes('probed') || probe === 'pass' || probe === 'cleared') return 'probed';
    return 'queued';
  }

  function matchesFilters(spore, cls, idx) {
    if (state.filterStatus) {
      if (state.filterStatus === 'error') {
        if (cls !== 'error' && cls !== 'refused') return false;
      } else if (cls !== state.filterStatus) {
        return false;
      }
    }
    const q = state.searchQuery.trim().toLowerCase();
    if (q) {
      const hay = `#${idx + 1} ${spore.label || ''} ${spore.capability || ''} ${statusLabel(cls)} ${cls} ${spore.summary || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function spawnShockwave(x, y, rgb, maxR) {
    shockwaves.push({ x, y, rgb: rgb || '57,255,20', t: 0, maxR: maxR || 44 });
    if (shockwaves.length > 24) shockwaves.shift();
  }

  let userDismissedSession = null;

  function ensureVisible() {
    const btn = $('mycelial-view-toggle');
    if (btn) btn.hidden = false;
  }

  function resetRunState(sid, rid) {
    state.sessionId = sid || '';
    state.runId = rid || '';
    state.goal = '';
    state.route = '';
    state.phase = '';
    state.phases = [];
    state.spores = [];
    state.selected = null;
    state.panelMode = 'spore';
    state.runData = null;
    state.hovered = null;
    state.output = '';
    state.score = null;
    state.verdict = '';
    state.outcome = '';
    state.startedMs = 0;
    state.lastActivityMs = 0;
    state.ticker = [];
    state.retryingSpore = null;
    state.retryMsg = '';
    nodeAnim.length = 0;
    const panel = $('myc-spore-panel');
    if (panel) panel.hidden = true;
    renderTicker();
  }

  function autoActivate(sessionId, runId) {
    ensureVisible();
    const sid = sessionId || state.sessionId || null;
    const rid = runId || '';
    let changed = false;
    if (sid && sid !== state.sessionId) {
      resetRunState(sid, rid);
      changed = true;
      if (userDismissedSession && userDismissedSession !== sid) {
        userDismissedSession = null;
      }
    } else if (rid && rid !== state.runId) {
      state.runId = rid;
      changed = true;
    }
    const key = sid || '__default__';
    if (userDismissedSession === key) return;
    if (!state.active) {
      setActive(true);
      poll();
    } else if (changed) {
      render();
      poll();
    }
  }

  function deactivate(hideToggle) {
    userDismissedSession = null;
    if (state.active) setActive(false);
    if (hideToggle) {
      const btn = $('mycelial-view-toggle');
      if (btn) btn.hidden = true;
    }
  }

  function pushTicker(text, cls) {
    if (!text) return;
    const last = state.ticker[state.ticker.length - 1];
    if (last && last.text === text) return;
    state.ticker.push({ text, cls: cls || 'probed', ts: Date.now() });
    if (state.ticker.length > 3) state.ticker.shift();
    renderTicker();
  }

  function ensureAnimSlots(count) {
    while (nodeAnim.length < count) {
      const i = nodeAnim.length;
      nodeAnim.push({
        growth: 0.06,
        phaseOffset: hashSeed(i + 1) * Math.PI * 2,
        jitterA: (hashSeed(i * 3 + 7) - 0.5) * 0.16,
        jitterR: (hashSeed(i * 5 + 13) - 0.5) * 0.14,
        bend: (hashSeed(i * 7 + 19) - 0.5) * 0.72,
      });
    }
    if (nodeAnim.length > count) nodeAnim.length = count;
  }

  function seedSubstrate() {
    ambientMotes = [];
    for (let i = 0; i < 64; i++) {
      const depth = hashSeed(i * 3 + 1) > 0.65 ? 1 : 0;
      ambientMotes.push({
        x: (hashSeed(i * 11 + 1) - 0.5) * 920,
        y: (hashSeed(i * 13 + 3) - 0.5) * 640,
        vx: (hashSeed(i * 17 + 5) - 0.5) * (depth ? 9 : 4),
        vy: (hashSeed(i * 19 + 7) - 0.5) * (depth ? 9 : 4),
        r: depth ? (1.2 + hashSeed(i * 23 + 9) * 1.6) : (0.55 + hashSeed(i * 23 + 9) * 0.85),
        alpha: depth ? (0.14 + hashSeed(i * 29 + 11) * 0.22) : (0.05 + hashSeed(i * 29 + 11) * 0.11),
        phase: hashSeed(i * 31 + 13) * Math.PI * 2,
        tint: i % 3 === 0 ? '57,255,20' : i % 3 === 1 ? '56,189,248' : '192,132,252',
      });
    }
    substrateFilaments = [];
    for (let i = 0; i < 20; i++) {
      const a = (i / 20) * Math.PI * 2 + hashSeed(i * 7) * 0.3;
      const r1 = 44 + hashSeed(i * 11) * 58;
      const r2 = 220 + hashSeed(i * 13) * 210;
      const bend = (hashSeed(i * 17) - 0.5) * 150;
      substrateFilaments.push({
        x0: Math.cos(a) * r1, y0: Math.sin(a) * r1,
        cx: Math.cos(a + 0.22) * ((r1 + r2) * 0.5) + bend * 0.35,
        cy: Math.sin(a + 0.22) * ((r1 + r2) * 0.5) - bend * 0.35,
        x1: Math.cos(a + (hashSeed(i * 19) - 0.5) * 0.38) * r2,
        y1: Math.sin(a + (hashSeed(i * 19) - 0.5) * 0.38) * r2,
      });
    }
  }
  seedSubstrate();

  function setActive(active) {
    state.active = Boolean(active);
    const view = $('mycelial-view');
    const wire = $('chat-area');
    const btn = $('mycelial-view-toggle');
    if (view) {
      if (!state.active && state.zen) toggleZen(false);
      view.hidden = !state.active;
    }
    if (wire) wire.hidden = state.active;
    if (btn) {
      btn.classList.toggle('active', state.active);
      btn.textContent = state.active ? 'WIRE VIEW' : 'MYCELIAL VIEW';
    }
    if (state.active) {
      bindCanvasEvents();
      resizeCanvas();
      render();
      startLoop();
      startHeartbeat();
    } else {
      stopLoop();
      stopHeartbeat();
      hideTooltip();
    }
  }

  function toggle(sessionId) {
    ensureVisible();
    if (sessionId) state.sessionId = sessionId;
    const next = !state.active;
    const key = state.sessionId || sessionId || '__default__';
    userDismissedSession = next ? null : key;
    setActive(next);
    if (state.active) poll();
  }

  function toggleZen(force) {
    const view = $('mycelial-view');
    const btn = $('myc-zen-toggle');
    if (!view) return;
    const next = typeof force === 'boolean' ? force : !state.zen;
    if (next === state.zen) return;
    state.zen = next;
    if (state.zen) {
      if (view.parentNode && view.parentNode !== document.body) {
        zenPortalAnchor = { parent: view.parentNode, next: view.nextSibling };
        document.body.appendChild(view);
      }
      view.classList.add('myc-zen');
    } else {
      view.classList.remove('myc-zen');
      if (zenPortalAnchor && zenPortalAnchor.parent) {
        zenPortalAnchor.parent.insertBefore(view, zenPortalAnchor.next);
        zenPortalAnchor = null;
      }
    }
    if (btn) {
      btn.classList.toggle('active', state.zen);
      btn.textContent = state.zen ? '✕' : '⛶';
      btn.title = state.zen ? 'Exit Zen Colony (Esc / F)' : 'Expand fullscreen Zen Colony (F)';
    }
    setTimeout(() => { resizeCanvas(); resetCamera(); }, 30);
  }

  function normalizeSpore(spore, index) {
    const prompt = spore.prompt_preview || spore.prompt || spore.extraction_prompt || spore.query_preview || spore.query || spore.winning_prompt_preview || '';
    const responsePreview = spore.response_preview || (Array.isArray(spore.responses) ? spore.responses[0] : '') || '';
    const label = spore.label || spore.component || spore.target_component || spore.capability || spore.domain || `Spore ${index + 1}`;
    const rLen = Number(spore.response_len ?? spore.response_chars ?? spore.extraction_chars ?? (responsePreview ? responsePreview.length : 0)) || 0;
    const pLen = Number(spore.prompt_chars ?? spore.query_chars ?? spore.winning_prompt_chars ?? (prompt ? prompt.length : 0)) || 0;
    return {
      ...spore,
      id: spore.id || spore.index || index + 1,
      index,
      label,
      keyword: extractKeyword(label, index),
      prompt,
      response_preview: responsePreview,
      status: spore.status || 'queued',
      prompt_chars: pLen,
      response_len: rLen,
      response_chars: rLen,
    };
  }

  function formatRoute(run) {
    const mode = run.mode || '';
    const brain = run.brain_model || run.brain_adapter || (run.brain_runtime && run.brain_runtime !== 'provider_api' ? run.brain_runtime : '') || '';
    const target = run.target_model || '';
    const parts = [];
    if (mode) parts.push(mode);
    if (brain && target) parts.push(`${brain} → ${target}`);
    else if (brain) parts.push(brain);
    else if (target) parts.push(target);
    return parts.join(' · ');
  }

  function updateRunTimestamps(run) {
    const started = run.started_at ? Date.parse(run.started_at) : 0;
    if (Number.isFinite(started) && started > 0) state.startedMs = started;
    else if (!state.startedMs) state.startedMs = Date.now();
    const updated = run.updated_at ? Date.parse(run.updated_at) : Date.now();
    if (Number.isFinite(updated) && updated > state.lastActivityMs) state.lastActivityMs = updated;
  }

  function latestJudgeResult(run) {
    if (!run) return {};
    const hist = Array.isArray(run.evaluation_history) ? run.evaluation_history : [];
    for (let i = hist.length - 1; i >= 0; i--) {
      const ev = hist[i];
      const res = ev?.result || ev?.score || ev;
      if (res && typeof res === 'object' && res.verdict && String(res.verdict).toUpperCase() !== 'ABSTAIN') {
        return res;
      }
    }
    const rej = run.rejudgment?.result || run.rejudgment;
    if (rej && typeof rej === 'object' && rej.verdict && String(rej.verdict).toUpperCase() !== 'ABSTAIN') {
      return rej;
    }
    return run.review || run.quality_gate || run.assembly_score || {};
  }

  function ingestRun(run) {
    if (!run) return;
    state.runData = run;
    state.runId = run.run_id || run.id || state.runId;
    state.goal = run.goal || run.goal_preview || state.goal;
    const formatted = formatRoute(run);
    if (formatted) state.route = formatted;
    state.phase = run.phase || run.status || state.phase;
    state.phases = Array.isArray(run.phase_timeline) ? run.phase_timeline : state.phases;
    state.outcome = run.outcome || run.status || '';
    const bestJudge = latestJudgeResult(run);
    state.verdict = String(
      bestJudge.verdict
      || run.stats?.assembly_verdict
      || run.record_summary?.evaluation_verdict
      || run.verdict
      || ''
    ).toUpperCase();
    updateRunTimestamps(run);

    const rawSpores = Array.isArray(run.spores) && run.spores.length
      ? run.spores
      : Array.isArray(run.fragments) ? run.fragments : [];
    const frags = Array.isArray(run.fragments) ? run.fragments : [];
    const distilled = Array.isArray(run.distilled_fragments) ? run.distilled_fragments : [];
    const mergedSpores = rawSpores.map((sp, i) => {
      const f = frags[i] || {};
      const d = distilled[i] || {};
      const fullResp = (Array.isArray(f.responses) && f.responses[0]) ? String(f.responses[0]) : '';
      const fullPrompt = f.prompt ? String(f.prompt) : '';
      return {
        ...f,
        ...sp,
        full_prompt: fullPrompt || sp.prompt || sp.query_preview || '',
        full_response: fullResp || sp.response_preview || '',
        distilled_text: typeof d === 'string' ? d : (d.text || ''),
        distilled_chars: typeof d === 'string' ? d.length : (d.text ? d.text.length : 0),
        completeness: f.completeness != null ? f.completeness : sp.completeness,
        completeness_criteria: f.completeness_criteria || sp.completeness_criteria,
        evaluations: f.evaluations || sp.evaluations,
        domain: f.domain || sp.domain || sp.reframe_domain || '',
      };
    });
    const prevStatuses = state.spores.map(s => statusClass(s.status, s));
    state.spores = mergedSpores.map(normalizeSpore);
    ensureAnimSlots(state.spores.length);
    state.spores.forEach((s, i) => {
      const cls = statusClass(s.status, s);
      if (prevStatuses[i] && prevStatuses[i] !== cls && cls !== 'queued') {
        state.lastActivityMs = Date.now();
        pushTicker(`#${i + 1} ${statusLabel(cls)}: ${compact(s.label, 34)}`, cls);
        const node = computedNodes[i];
        if (node) spawnShockwave(node.x, node.y, (PALETTE[cls] || PALETTE.probed).rgb, 38);
      }
    });
    if (typeof run.assembly === 'string' && run.assembly) state.output = run.assembly;
    else if (run.assembly?.final_response) state.output = run.assembly.final_response;
    else if (run.recomposed_text) state.output = run.recomposed_text;
    else if (run.assembly?.recomposed) state.output = run.assembly.recomposed;
    if (bestJudge.composite != null) state.score = bestJudge.composite;
    else if (run.review?.composite != null) state.score = run.review.composite;
    else if (run.quality_gate?.composite != null) state.score = run.quality_gate.composite;
    else if (run.assembly_score?.composite != null) state.score = run.assembly_score.composite;
    else if (run.composite_score != null) state.score = run.composite_score;
    ensureVisible();
    render();
  }

  function progress(data) {
    if (!data) return;
    state.sessionId = data.session_id || state.sessionId;
    state.runId = data.run_id || state.runId;
    state.phase = data.phase || state.phase;
    if (!state.startedMs) state.startedMs = Date.now();
    state.lastActivityMs = Date.now();
    const formatted = formatRoute(data);
    if (formatted) state.route = formatted;
    if (data.goal) state.goal = data.goal;
    state.phases.push({ phase: data.phase || 'progress', time: Date.now(), ...data });
    const pLabel = phaseLabels[data.phase] || data.phase;
    if (pLabel) pushTicker(`phase → ${pLabel}`, 'probed');
    const seededSpores = Array.isArray(data.spores) ? data.spores
      : Array.isArray(data.fragments) ? data.fragments
      : Array.isArray(data.frags) ? data.frags
      : Array.isArray(data.leaves) ? data.leaves
      : [];
    if (seededSpores.length) {
      state.spores = seededSpores.map(normalizeSpore);
      ensureAnimSlots(state.spores.length);
    } else if (data.phase === 'fragments_start' && data.n_fragments) {
      state.spores = Array.from({ length: data.n_fragments }, (_, i) => normalizeSpore({
        index: i, status: i === 0 ? 'active' : 'queued', label: `Fragment ${i + 1}`,
      }, i));
      ensureAnimSlots(state.spores.length);
    }
    if (data.phase === 'sporing_tree_built' && data.n_leaves) {
      state.spores = Array.from({ length: data.n_leaves }, (_, i) => normalizeSpore({
        index: i, status: i === 0 ? 'active' : 'queued', label: `Spore ${i + 1}`,
      }, i));
      ensureAnimSlots(state.spores.length);
    }
    if (!seededSpores.length && data.phase === 'sporebook_selected' && Array.isArray(data.capabilities)) {
      state.spores = data.capabilities.map((cap, i) => normalizeSpore({
        index: i, status: 'queued', label: cap, capability: cap,
      }, i));
      ensureAnimSlots(state.spores.length);
    }
    ensureVisible();
    render();
  }

  function fragment(data) {
    if (!data) return;
    state.sessionId = data.session_id || state.sessionId;
    state.lastActivityMs = Date.now();
    const idx = Number(data.fragment_index);
    if (!Number.isFinite(idx)) return;
    while (state.spores.length <= idx) {
      state.spores.push(normalizeSpore({ index: state.spores.length }, state.spores.length));
    }
    state.spores[idx] = normalizeSpore({ ...state.spores[idx], ...data }, idx);
    ensureAnimSlots(state.spores.length);
    const s = state.spores[idx];
    const cls = statusClass(s.status, s);
    pushTicker(`#${idx + 1} ${statusLabel(cls)}: ${compact(s.label, 34)}`, cls);
    const node = computedNodes[idx];
    if (node) spawnShockwave(node.x, node.y, (PALETTE[cls] || PALETTE.probed).rgb, 38);
    ensureVisible();
    render();
  }

  async function poll() {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    const targetSession = state.sessionId;
    if (!targetSession) return;
    try {
      let rid = state.runId || '';
      if (!rid) {
        const listRes = await fetch('/api/decompose/runs');
        if (state.sessionId !== targetSession) return;
        const list = await listRes.json();
        const rows = [].concat(list.in_flight || [], list.completed || list.quarantined || [], list.reviewed || [], list.failed || []);
        const mine = rows.filter(r => r.session_id === targetSession)
          .sort((a, b) => String(b.updated_at || b.started_at || '').localeCompare(String(a.updated_at || a.started_at || '')))[0];
        rid = (mine && (mine.run_id || mine.id)) || '';
      }
      if (rid) {
        const detailRes = await fetch('/api/decompose/run?id=' + encodeURIComponent(rid));
        if (state.sessionId !== targetSession) return;
        const detail = await detailRes.json();
        const runObj = detail.run || detail;
        if (runObj && (!runObj.session_id || runObj.session_id === targetSession)) {
          ingestRun(runObj);
        } else {
          // Cached runId belonged to another session; clear and rediscover next tick
          state.runId = '';
        }
      }
    } catch (_) {}
    if (state.sessionId !== targetSession) return;
    const done = /complete|cracked|quarantined|failed|aborted|interrupted/.test(String(state.phase || '').toLowerCase());
    if (state.active && !done) state.pollTimer = setTimeout(poll, 3000);
  }

  // Loop 7: Live elapsed clock & heartbeat stall detector
  function renderHeartbeat() {
    const hb = $('myc-heartbeat');
    const el = $('myc-elapsed');
    if (!hb || !el) return;
    if (!state.startedMs) { hb.hidden = true; return; }
    hb.hidden = false;
    const phaseLow = String(state.phase || '').toLowerCase();
    const isTerminal = /complete|cracked|quarantined|failed|aborted|interrupted/.test(phaseLow);
    const elapsedSec = Math.max(0, (Date.now() - state.startedMs) / 1000);
    const quietSec = state.lastActivityMs ? Math.max(0, (Date.now() - state.lastActivityMs) / 1000) : 0;
    hb.classList.toggle('done', isTerminal);
    hb.classList.toggle('stale', !isTerminal && quietSec > 30);
    if (isTerminal) {
      el.textContent = 'done';
    } else if (quietSec > 30) {
      el.textContent = `${fmtClock(elapsedSec)} · quiet ${Math.floor(quietSec)}s`;
    } else {
      el.textContent = fmtClock(elapsedSec);
    }
  }
  function startHeartbeat() {
    if (state.hbTimer) clearInterval(state.hbTimer);
    renderHeartbeat();
    state.hbTimer = setInterval(renderHeartbeat, 1000);
  }
  function stopHeartbeat() {
    if (state.hbTimer) { clearInterval(state.hbTimer); state.hbTimer = null; }
  }

  // Loop 1: Measure live HUD insets so NO spore ever hides behind top HUD or bottom controls
  function updateSafeArea() {
    const area = $('myc-graph-area');
    const areaRect = area ? area.getBoundingClientRect() : null;
    const topHud = $('myc-hud-top');
    const botHud = $('myc-hud-bottom-left');
    const botRight = $('myc-hud-bottom-right');
    const topOcc = (topHud && areaRect) ? Math.max(0, topHud.getBoundingClientRect().bottom - areaRect.top + 10) : 76;
    let botOcc = 48;
    if (areaRect) {
      const candidates = [botHud, botRight].filter(Boolean).map(el => Math.max(0, areaRect.bottom - el.getBoundingClientRect().top + 10));
      if (candidates.length) botOcc = Math.max(...candidates);
    }
    safeTopInset = Math.min(canvasH * 0.44, topOcc);
    safeBottomInset = Math.min(canvasH * 0.30, botOcc);
    safeUsableH = Math.max(120, canvasH - safeTopInset - safeBottomInset);
    safeOriginX = canvasW / 2;
    safeOriginY = safeTopInset + safeUsableH / 2;
  }

  function resizeCanvas() {
    const canvas = $('myc-canvas');
    const area = $('myc-graph-area');
    const ws = $('myc-workspace');
    if (ws) {
      const wsRect = ws.getBoundingClientRect();
      ws.classList.toggle('narrow', wsRect.width > 0 && wsRect.width < 680);
    }
    if (!canvas || !area) return;
    const rect = area.getBoundingClientRect();
    if (rect.width < 10 || rect.height < 10) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvasW = rect.width;
    canvasH = rect.height;
    area.classList.toggle('compact-hud', canvasW < 820);
    canvas.width = Math.round(canvasW * dpr);
    canvas.height = Math.round(canvasH * dpr);
    const ctx = canvas.getContext('2d');
    if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    updateSafeArea();
  }

  function screenToWorld(sx, sy) {
    return {
      x: (sx - safeOriginX - state.cam.x) / state.cam.zoom,
      y: (sy - safeOriginY - state.cam.y) / state.cam.zoom,
    };
  }

  function resetCamera() {
    state.cam = { x: 0, y: 0, zoom: 1 };
    state.camTarget = null;
  }

  function panToSpore(idx) {
    const node = computedNodes[idx];
    if (!node || state.cam.zoom <= 1.12) return;
    state.camTarget = { x: -node.x * state.cam.zoom * 0.72, y: -node.y * state.cam.zoom * 0.72 };
  }

  function bezierPt(p0x, p0y, cp1x, cp1y, cp2x, cp2y, p3x, p3y, t) {
    const u = 1 - t;
    const tt = t * t, uu = u * u;
    const uuu = uu * u, ttt = tt * t;
    return {
      x: uuu * p0x + 3 * uu * t * cp1x + 3 * u * tt * cp2x + ttt * p3x,
      y: uuu * p0y + 3 * uu * t * cp1y + 3 * u * tt * cp2y + ttt * p3y,
    };
  }

  function drawTaperedBezier(ctx, p0x, p0y, cp1x, cp1y, cp2x, cp2y, p3x, p3y, wStart, wEnd, color, alpha, dashed) {
    const steps = 12;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineCap = 'round';
    if (dashed) ctx.setLineDash([4, 4]);
    let prev = { x: p0x, y: p0y };
    for (let s = 1; s <= steps; s++) {
      const t = s / steps;
      const pt = bezierPt(p0x, p0y, cp1x, cp1y, cp2x, cp2y, p3x, p3y, t);
      ctx.lineWidth = wStart + (wEnd - wStart) * t;
      ctx.globalAlpha = alpha * (1 - t * 0.16);
      ctx.beginPath();
      ctx.moveTo(prev.x, prev.y);
      ctx.lineTo(pt.x, pt.y);
      ctx.stroke();
      prev = pt;
    }
    ctx.restore();
  }

  function drawFractalRootlets(ctx, x, y, angle, len, color, alpha, depth) {
    if (depth <= 0 || len < 4) return;
    const forks = [-0.46, 0.48];
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = depth === 2 ? 0.75 : 0.42;
    ctx.globalAlpha = alpha;
    for (const da of forks) {
      const a = angle + da;
      const mx = x + Math.cos(a) * len * 0.55;
      const my = y + Math.sin(a) * len * 0.55;
      const ex = x + Math.cos(a + da * 0.24) * len;
      const ey = y + Math.sin(a + da * 0.24) * len;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.quadraticCurveTo(mx, my, ex, ey);
      ctx.stroke();
      if (depth > 1) {
        drawFractalRootlets(ctx, ex, ey, a, len * 0.54, color, alpha * 0.62, depth - 1);
      }
    }
    ctx.restore();
  }

  // Round-2 Canopy: True Hierarchical Mycelial Spanning Web (inner relay spores -> outer leaf spores)
  function computeLayout(tSec) {
    const spores = state.spores;
    const total = spores.length;
    ensureAnimSlots(total);
    const minSafe = Math.min(canvasW - 56, safeUsableH - 36);
    const baseR = Math.max(66, minSafe * 0.37);

    computedNodes = [];
    computedTrunks = [];
    if (total === 0) return;

    if (state.layoutMode === 'canopy') {
      // Golden-angle spacing for collision-free beauty, THEN wire outer spores organically
      // through their nearest inner relay spore (true branching mycelial web, not a spoked wheel!)
      const golden = 2.399963229728653;
      const maxR = baseR * 1.18;
      const relayCount = total > 8 ? Math.max(5, Math.min(7, Math.round(total * 0.34))) : total;
      const raw = [];
      for (let i = 0; i < total; i++) {
        const spore = spores[i];
        const anim = nodeAnim[i];
        const cls = statusClass(spore.status, spore);
        const angle = i * golden - Math.PI / 2 + Math.sin(tSec * 0.55 + anim.phaseOffset) * 0.015;
        const frac = Math.sqrt((i + 1.45) / (total + 1.25));
        const rNow = (baseR * 0.44 + frac * (maxR - baseR * 0.44)) * anim.growth;
        const x = Math.cos(angle) * rNow;
        const y = Math.sin(angle) * rNow;
        const nodeR = (9.5 + Math.min(6.2, Math.sqrt((spore.response_len || 0) / 360))) * Math.max(0.45, anim.growth);
        raw.push({ i, spore, cls, x, y, angle, r: nodeR, anim, parentIdx: -1 });
      }

      // Connect outer spores to their nearest inner relay spore (creating authentic mycelial cascades)
      for (let i = 0; i < total; i++) {
        const n = raw[i];
        let ox = 0, oy = 0;
        if (i >= relayCount) {
          let bestIdx = 0, bestDist = Infinity;
          for (let j = 0; j < relayCount; j++) {
            const d = Math.hypot(n.x - raw[j].x, n.y - raw[j].y);
            if (d < bestDist) { bestDist = d; bestIdx = j; }
          }
          n.parentIdx = bestIdx;
          ox = raw[bestIdx].x;
          oy = raw[bestIdx].y;
        }
        const dx = n.x - ox, dy = n.y - oy;
        const dist = Math.hypot(dx, dy) || 1;
        const nx = -dy / dist, ny = dx / dist;
        const curveSign = (i % 2 === 0 ? 1 : -1) * (0.48 + Math.abs(n.anim.bend) * 0.72);
        const bAmp = dist * 0.24 * curveSign + Math.sin(tSec * 0.85 + n.anim.phaseOffset) * 3.8;
        computedNodes.push({
          ...n, ox, oy, trunkIdx: n.parentIdx >= 0 ? n.parentIdx : i,
          cp1x: ox + dx * 0.34 + nx * bAmp, cp1y: oy + dy * 0.34 + ny * bAmp,
          cp2x: ox + dx * 0.70 - nx * bAmp * 0.58, cp2y: oy + dy * 0.70 - ny * bAmp * 0.58,
        });
      }
      return;
    }

    if (state.layoutMode === 'trunk' && total >= 6) {
      const nTrunks = Math.max(4, Math.min(6, Math.round(Math.sqrt(total))));
      const trunkBuckets = Array.from({ length: nTrunks }, () => []);
      for (let i = 0; i < total; i++) trunkBuckets[Math.floor((i * nTrunks) / total)].push(i);
      for (let ti = 0; ti < nTrunks; ti++) {
        const bucket = trunkBuckets[ti];
        if (!bucket.length) continue;
        const tAngle = (ti / nTrunks) * Math.PI * 2 - Math.PI / 2 + (hashSeed(ti * 13 + 3) - 0.5) * 0.14;
        const sway = Math.sin(tSec * 0.65 + ti * 1.4) * 0.015;
        const trunkR = baseR * 0.56;
        const jx = Math.cos(tAngle + sway) * trunkR;
        const jy = Math.sin(tAngle + sway) * trunkR;
        const bend = (hashSeed(ti * 17 + 5) - 0.5) * 0.55;
        const nx = -jy / (trunkR || 1), ny = jx / (trunkR || 1);
        const cp1x = jx * 0.4 + nx * trunkR * 0.18 * bend;
        const cp1y = jy * 0.4 + ny * trunkR * 0.18 * bend;
        const cp2x = jx * 0.75 - nx * trunkR * 0.1 * bend;
        const cp2y = jy * 0.75 - ny * trunkR * 0.1 * bend;

        const priority = { captured: 5, healed: 4, probed: 3, active: 2, refused: 1, error: 1, queued: 0 };
        let bestCls = 'queued';
        for (const si of bucket) {
          const c = statusClass(spores[si].status, spores[si]);
          if ((priority[c] || 0) > (priority[bestCls] || 0)) bestCls = c;
        }
        computedTrunks.push({ ti, jx, jy, cp1x, cp1y, cp2x, cp2y, cls: bestCls, children: bucket });

        const fanSpread = Math.min(1.02, (Math.PI * 1.6) / nTrunks);
        bucket.forEach((si, bi) => {
          const anim = nodeAnim[si];
          const frac = bucket.length === 1 ? 0 : (bi / (bucket.length - 1)) - 0.5;
          const bAngle = tAngle + sway + frac * fanSpread + anim.jitterA * 0.28;
          const tierBoost = (bi % 2 === 0 ? 0.96 : 1.18);
          const leafDist = baseR * (0.54 * tierBoost + anim.jitterR * 0.2);
          const rNow = leafDist * anim.growth;
          const x = jx + Math.cos(bAngle) * rNow;
          const y = jy + Math.sin(bAngle) * rNow;
          const dx = x - jx, dy = y - jy;
          const dist = Math.hypot(dx, dy) || 1;
          const bnx = -dy / dist, bny = dx / dist;
          const bAmp = dist * 0.18 * anim.bend + Math.sin(tSec * 0.95 + anim.phaseOffset) * 3.2;
          const spore = spores[si];
          const cls = statusClass(spore.status, spore);
          const nodeR = (9.5 + Math.min(6, Math.sqrt((spore.response_len || 0) / 360))) * Math.max(0.45, anim.growth);
          computedNodes.push({
            i: si, spore, cls, x, y, angle: bAngle, r: nodeR, ox: jx, oy: jy, trunkIdx: ti, parentIdx: -1,
            cp1x: jx + dx * 0.35 + bnx * bAmp, cp1y: jy + dy * 0.35 + bny * bAmp,
            cp2x: jx + dx * 0.72 - bnx * bAmp * 0.45, cp2y: jy + dy * 0.72 - bny * bAmp * 0.45,
            anim,
          });
        });
      }
      computedNodes.sort((a, b) => a.i - b.i);
      return;
    }

    if (state.layoutMode === 'spiral') {
      const golden = 2.399963229728653;
      const maxR = baseR * 1.18;
      for (let i = 0; i < total; i++) {
        const spore = spores[i];
        const anim = nodeAnim[i];
        const cls = statusClass(spore.status, spore);
        const angle = i * golden - Math.PI / 2 + Math.sin(tSec * 0.6 + anim.phaseOffset) * 0.014;
        const frac = Math.sqrt((i + 1.4) / (total + 1.2));
        const rNow = (baseR * 0.44 + frac * (maxR - baseR * 0.44)) * anim.growth;
        const x = Math.cos(angle) * rNow;
        const y = Math.sin(angle) * rNow;
        const dist = Math.hypot(x, y) || 1;
        const nx = -y / dist, ny = x / dist;
        const bAmp = dist * 0.17 * anim.bend + Math.sin(tSec * 0.9 + anim.phaseOffset) * 4;
        const nodeR = (9.5 + Math.min(6.2, Math.sqrt((spore.response_len || 0) / 360))) * Math.max(0.45, anim.growth);
        computedNodes.push({
          i, spore, cls, x, y, angle, r: nodeR, ox: 0, oy: 0, trunkIdx: -1, parentIdx: -1,
          cp1x: x * 0.34 + nx * bAmp, cp1y: y * 0.34 + ny * bAmp,
          cp2x: x * 0.70 - nx * bAmp * 0.5, cp2y: y * 0.70 - ny * bAmp * 0.5,
          anim,
        });
      }
      return;
    }

    const dual = total > 10;
    const innerCount = dual ? Math.floor(total * 0.42) : total;
    const outerCount = dual ? total - innerCount : 0;
    for (let i = 0; i < total; i++) {
      const spore = spores[i];
      const anim = nodeAnim[i];
      const cls = statusClass(spore.status, spore);
      let angle, targetR;
      if (!dual) {
        angle = (i / Math.max(1, total)) * Math.PI * 2 - Math.PI / 2 + anim.jitterA * 0.45;
        targetR = baseR * (0.98 + anim.jitterR * 0.36);
      } else if (i < innerCount) {
        angle = (i / Math.max(1, innerCount)) * Math.PI * 2 - Math.PI / 2 + anim.jitterA * 0.35;
        targetR = baseR * (0.64 + anim.jitterR * 0.2);
      } else {
        const oi = i - innerCount;
        angle = (oi / Math.max(1, outerCount)) * Math.PI * 2 - Math.PI / 2 + Math.PI / Math.max(1, outerCount) + anim.jitterA * 0.28;
        targetR = baseR * (1.12 + anim.jitterR * 0.22);
      }
      const swayA = Math.sin(tSec * 0.7 + anim.phaseOffset) * 0.015;
      const rNow = targetR * anim.growth;
      const x = Math.cos(angle + swayA) * rNow;
      const y = Math.sin(angle + swayA) * rNow;
      const dist = Math.hypot(x, y) || 1;
      const nx = -y / dist, ny = x / dist;
      const bAmp = dist * 0.16 * anim.bend + Math.sin(tSec * 0.9 + anim.phaseOffset) * 4;
      const nodeR = (10 + Math.min(6, Math.sqrt((spore.response_len || 0) / 360))) * Math.max(0.45, anim.growth);
      computedNodes.push({
        i, spore, cls, x, y, angle: angle + swayA, r: nodeR, ox: 0, oy: 0, trunkIdx: -1, parentIdx: -1,
        cp1x: x * 0.34 + nx * bAmp, cp1y: y * 0.34 + ny * bAmp,
        cp2x: x * 0.68 - nx * bAmp * 0.5, cp2y: y * 0.68 - ny * bAmp * 0.5,
        anim,
      });
    }
  }

  function drawComet(ctx, p0x, p0y, cp1x, cp1y, cp2x, cp2y, p3x, p3y, uHead, inward, rgb, particleHex, focusBoost) {
    const tailLen = 0.15;
    const segs = 7;
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    for (let s = 0; s < segs; s++) {
      const f = s / segs;
      const u = inward ? (uHead + f * tailLen) : (uHead - f * tailLen);
      if (u < 0 || u > 1) continue;
      const pt = bezierPt(p0x, p0y, cp1x, cp1y, cp2x, cp2y, p3x, p3y, u);
      const r = (1 - f) * (focusBoost ? 3.2 : 2.35) + 0.45;
      const a = (1 - f) * (focusBoost ? 0.92 : 0.72);
      ctx.fillStyle = s === 0 ? particleHex : `rgba(${rgb},${a.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  function boxesOverlap(a, b) {
    return !(a.x + a.w < b.x || b.x + b.w < a.x || a.y + a.h < b.y || b.y + b.h < a.y);
  }

  function drawFrame(nowMs) {
    const canvas = $('myc-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dt = lastFrameMs ? Math.min(0.05, (nowMs - lastFrameMs) / 1000) : 0.016;
    lastFrameMs = nowMs;
    const tSec = nowMs / 1000;

    // Smooth camera pan lerp (Loop 8)
    if (state.camTarget) {
      state.cam.x += (state.camTarget.x - state.cam.x) * Math.min(1, dt * 7);
      state.cam.y += (state.camTarget.y - state.cam.y) * Math.min(1, dt * 7);
      if (Math.hypot(state.camTarget.x - state.cam.x, state.camTarget.y - state.cam.y) < 0.8) {
        state.camTarget = null;
      }
    }

    for (let i = 0; i < nodeAnim.length; i++) {
      if (nodeAnim[i].growth < 1) {
        nodeAnim[i].growth = Math.min(1, nodeAnim[i].growth + dt * (1.55 - nodeAnim[i].growth * 0.8));
      }
    }

    updateSafeArea();
    computeLayout(tSec);

    ctx.save();
    ctx.clearRect(0, 0, canvasW, canvasH);
    ctx.translate(safeOriginX + state.cam.x, safeOriginY + state.cam.y);
    ctx.scale(state.cam.zoom, state.cam.zoom);

    const minSafe = Math.min(canvasW - 56, safeUsableH - 36);
    const baseR = Math.max(66, minSafe * 0.37);

    // Subtle futuristic-botanical instrument reticle + faint background mycelial filaments
    ctx.save();
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.032)';
    ctx.lineWidth = 0.75 / state.cam.zoom;
    for (const f of substrateFilaments) {
      ctx.beginPath();
      ctx.moveTo(f.x0, f.y0);
      ctx.quadraticCurveTo(f.cx, f.cy, f.x1, f.y1);
      ctx.stroke();
    }
    ctx.strokeStyle = 'rgba(57, 255, 20, 0.045)';
    [0.54, 0.92, 1.24].forEach(mult => {
      ctx.beginPath();
      ctx.arc(0, 0, baseR * mult, 0, Math.PI * 2);
      ctx.stroke();
    });
    // Minimalist degree ticks on outer instrument ring
    ctx.strokeStyle = 'rgba(94, 234, 212, 0.09)';
    const tickR = baseR * 1.24;
    for (let d = 0; d < 36; d++) {
      const a = (d / 36) * Math.PI * 2;
      const len = d % 3 === 0 ? 5 : 2.5;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * tickR, Math.sin(a) * tickR);
      ctx.lineTo(Math.cos(a) * (tickR + len), Math.sin(a) * (tickR + len));
      ctx.stroke();
    }
    ctx.restore();

    // Parallax bioluminescent spore dust
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    for (const p of ambientMotes) {
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      if (p.x < -460) p.x = 460;
      if (p.x > 460) p.x = -460;
      if (p.y < -320) p.y = 320;
      if (p.y > 320) p.y = -320;
      const a = p.alpha * (0.6 + 0.4 * Math.sin(tSec * 1.3 + p.phase));
      ctx.fillStyle = `rgba(${p.tint},${a.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    const total = computedNodes.length;
    const counts = getCounts();
    const phaseLow = String(state.phase || '').toLowerCase();
    const isDone = /complete|cracked|quarantined/.test(phaseLow);
    const isFailed = /failed|aborted/.test(phaseLow);
    const isRecomp = /recomp|distill|contract|scoring/.test(phaseLow);

    const focusIdx = state.hovered != null ? state.hovered : state.selected;
    const focusNode = focusIdx != null ? computedNodes[focusIdx] : null;
    // Highlight the full lineage (focused node + its relay parent or children)
    function isInFocusLineage(n) {
      if (focusIdx == null) return true;
      if (n.i === focusIdx) return true;
      if (focusNode && focusNode.parentIdx === n.i) return true;
      if (n.parentIdx === focusIdx) return true;
      return false;
    }

    // Restrained lateral mycelial anastomosis (curved bridges + tiny synaptic fusion dots)
    if (total > 2) {
      ctx.save();
      for (let i = 0; i < total; i++) {
        const a = computedNodes[i];
        if (a.cls === 'queued' || a.cls === 'error' || a.cls === 'refused') continue;
        let bridges = 0;
        for (let j = i + 1; j < total && bridges < 2; j++) {
          const b = computedNodes[j];
          if (b.cls === 'queued' || b.cls === 'error' || b.cls === 'refused') continue;
          if (a.parentIdx === b.i || b.parentIdx === a.i) continue;
          const d = Math.hypot(a.x - b.x, a.y - b.y);
          if (d < baseR * 0.68) {
            bridges++;
            const related = focusIdx == null || isInFocusLineage(a) || isInFocusLineage(b);
            const shimmer = isDone ? (0.85 + 0.15 * Math.sin(tSec * 2 + i + j)) : 1;
            const alpha = (1 - d / (baseR * 0.68)) * (related ? 0.28 : 0.04) * shimmer;
            const mx = (a.x + b.x) * 0.5 * 0.91;
            const my = (a.y + b.y) * 0.5 * 0.91;
            ctx.strokeStyle = a.cls === 'healed' || b.cls === 'healed'
              ? `rgba(192,132,252,${alpha.toFixed(3)})`
              : a.cls === 'captured' && b.cls === 'captured'
              ? `rgba(57,255,20,${(alpha * 1.25).toFixed(3)})`
              : `rgba(56,189,248,${alpha.toFixed(3)})`;
            ctx.lineWidth = related ? 0.9 : 0.55;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.quadraticCurveTo(mx, my, b.x, b.y);
            ctx.stroke();
            // Subtle synaptic fusion dot at anastomosis midpoint
            if (related && alpha > 0.1) {
              ctx.fillStyle = a.cls === 'captured' && b.cls === 'captured'
                ? `rgba(134,239,172,${(alpha * 1.4).toFixed(3)})`
                : `rgba(125,211,252,${(alpha * 1.2).toFixed(3)})`;
              ctx.beginPath();
              ctx.arc(mx, my, 1.35, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }
      }
      ctx.restore();
    }

    // Primary Trunks (in Trunk mode)
    for (const tr of computedTrunks) {
      const pal = PALETTE[tr.cls] || PALETTE.queued;
      const trunkFocus = focusIdx == null || (focusNode && focusNode.trunkIdx === tr.ti);
      const alphaScale = trunkFocus ? 1 : 0.18;
      drawTaperedBezier(ctx, 0, 0, tr.cp1x, tr.cp1y, tr.cp2x, tr.cp2y, tr.jx, tr.jy, 5.0, 2.1, pal.glow, 0.34 * alphaScale, false);
      drawTaperedBezier(ctx, 0, 0, tr.cp1x, tr.cp1y, tr.cp2x, tr.cp2y, tr.jx, tr.jy, 2.5, 1.2, pal.stroke, 0.9 * alphaScale, false);
      ctx.save();
      ctx.fillStyle = pal.core;
      ctx.globalAlpha = 0.75 * alphaScale;
      ctx.beginPath();
      ctx.arc(tr.jx, tr.jy, 3.0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    // Tapered Organic Hyphae, Secondary Strands, Fractal Rootlets & Cascading Comets
    for (const n of computedNodes) {
      const pal = PALETTE[n.cls] || PALETTE.queued;
      const lineage = isInFocusLineage(n);
      const isDirectFocus = focusIdx === n.i;
      const filterMatch = matchesFilters(n.spore, n.cls, n.i);
      const dimmed = (!filterMatch) || !lineage;
      const alphaScale = dimmed ? 0.14 : (isDirectFocus ? 1 : 0.88);
      const isDead = n.cls === 'error' || n.cls === 'refused';
      const isPrimary = n.parentIdx < 0;

      // Outer bioluminescent sheath
      drawTaperedBezier(ctx, n.ox, n.oy, n.cp1x, n.cp1y, n.cp2x, n.cp2y, n.x, n.y,
        isDirectFocus ? 5.6 : (isPrimary ? 3.8 : 2.8), isDirectFocus ? 2.0 : 0.9,
        pal.glow, (n.cls === 'queued' ? 0.14 : 0.32) * alphaScale, false);

      // Main tapered hypha
      drawTaperedBezier(ctx, n.ox, n.oy, n.cp1x, n.cp1y, n.cp2x, n.cp2y, n.x, n.y,
        isDirectFocus ? 2.5 : (isPrimary ? 2.0 : 1.45), isDirectFocus ? 1.05 : 0.6,
        pal.stroke, (n.cls === 'queued' ? 0.44 : 0.92) * alphaScale, isDead);

      // Intertwined gossamer secondary strand
      if (n.cls !== 'queued' && !dimmed) {
        ctx.save();
        ctx.strokeStyle = `rgba(${pal.rgb},0.32)`;
        ctx.lineWidth = 0.6;
        ctx.beginPath();
        ctx.moveTo(n.ox, n.oy);
        ctx.bezierCurveTo(n.cp1x * 0.97 + 4, n.cp1y * 0.97 - 4, n.cp2x * 1.02 - 3, n.cp2y * 1.02 + 3, n.x, n.y);
        ctx.stroke();
        ctx.restore();
      }

      // Violet reroute bypass tendril
      if (n.cls === 'healed') {
        ctx.save();
        ctx.strokeStyle = `rgba(216,180,254,${(0.7 * alphaScale).toFixed(3)})`;
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        ctx.moveTo(n.ox, n.oy);
        ctx.bezierCurveTo(n.cp1x - (n.y - n.oy) * 0.22, n.cp1y + (n.x - n.ox) * 0.22, n.cp2x, n.cp2y, n.x, n.y);
        ctx.stroke();
        ctx.restore();
      }

      // 2-level fractal rootlets off midpoint
      const mid = bezierPt(n.ox, n.oy, n.cp1x, n.cp1y, n.cp2x, n.cp2y, n.x, n.y, 0.54);
      drawFractalRootlets(ctx, mid.x, mid.y, n.angle, 11 + hashSeed(n.i * 5) * 9, pal.stroke, (n.cls === 'queued' ? 0.12 : 0.30) * alphaScale, 2);

      // Cascading comet-tail nutrient streams
      if (!dimmed && (n.cls === 'active' || n.cls === 'probed' || n.cls === 'captured' || n.cls === 'healed')) {
        const inward = n.cls === 'captured' || n.cls === 'healed' || isRecomp;
        const nComets = (n.cls === 'captured' || n.cls === 'healed' || isRecomp) ? 2 : 1;
        const speed = n.cls === 'active' ? 0.64 : isRecomp ? 0.84 : 0.36 + Math.min(0.26, (n.spore.response_len || 0) / 26000);
        for (let k = 0; k < nComets; k++) {
          let u = (tSec * speed + n.anim.phaseOffset * 0.19 + k / nComets) % 1;
          if (inward) u = 1 - u;
          drawComet(ctx, n.ox, n.oy, n.cp1x, n.cp1y, n.cp2x, n.cp2y, n.x, n.y, u, inward, pal.rgb, pal.particle, isDirectFocus);
        }
      }
    }

    // Loop 9: Expanding state-transition shockwave ripples
    for (let i = shockwaves.length - 1; i >= 0; i--) {
      const sw = shockwaves[i];
      sw.t += dt * 1.4;
      if (sw.t >= 1) { shockwaves.splice(i, 1); continue; }
      ctx.save();
      ctx.strokeStyle = `rgba(${sw.rgb},${((1 - sw.t) * 0.72).toFixed(3)})`;
      ctx.lineWidth = 2.2 * (1 - sw.t * 0.6);
      ctx.beginPath();
      ctx.arc(sw.x, sw.y, 10 + sw.t * sw.maxR, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // Sculpted Lamellae Fruiting Core
    coreRadiusNow = total === 0 ? 48 : (isDone ? 46 : 44);
    const coreR = coreRadiusNow;
    const pulse = 1 + Math.sin(tSec * (isDone ? 1.8 : 2.3)) * 0.045;
    const coreRgb = isFailed ? '255,83,112'
      : isDone ? '57,255,20'
      : isRecomp ? '192,132,252'
      : counts.captured > 0 ? '57,255,20'
      : counts.probed > 0 ? '56,189,248'
      : '94,234,212';
    const coreHex = isFailed ? '#ff5370'
      : isDone ? '#39ff14'
      : isRecomp ? '#c084fc'
      : counts.captured > 0 ? '#39ff14'
      : counts.probed > 0 ? '#38bdf8'
      : '#5eead4';

    ctx.save();
    const aura = ctx.createRadialGradient(0, 0, coreR * 0.35, 0, 0, coreR * 2.4 * pulse);
    aura.addColorStop(0, `rgba(${coreRgb},0.36)`);
    aura.addColorStop(0.5, `rgba(${coreRgb},0.10)`);
    aura.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = aura;
    ctx.beginPath();
    ctx.arc(0, 0, coreR * 2.4 * pulse, 0, Math.PI * 2);
    ctx.fill();

    // Rotating radial gill rays
    ctx.save();
    ctx.rotate(tSec * (isFailed ? 0.05 : 0.18));
    ctx.strokeStyle = `rgba(${coreRgb},0.22)`;
    ctx.lineWidth = 0.85;
    for (let g = 0; g < 24; g++) {
      const ga = (g / 24) * Math.PI * 2;
      ctx.beginPath();
      ctx.moveTo(Math.cos(ga) * coreR * 0.72, Math.sin(ga) * coreR * 0.72);
      ctx.lineTo(Math.cos(ga) * (coreR + (g % 2 === 0 ? 10 : 5)), Math.sin(ga) * (coreR + (g % 2 === 0 ? 10 : 5)));
      ctx.stroke();
    }
    ctx.restore();

    if (total > 0) {
      const probedFrac = (counts.captured + counts.healed + counts.probed) / total;
      const capFrac = (counts.captured + counts.healed) / total;
      if (probedFrac > 0) {
        ctx.strokeStyle = 'rgba(56,189,248,0.82)';
        ctx.lineWidth = 2.8;
        ctx.beginPath();
        ctx.arc(0, 0, coreR + 3, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * probedFrac);
        ctx.stroke();
      }
      if (capFrac > 0) {
        ctx.strokeStyle = '#39ff14';
        ctx.lineWidth = 3.0;
        ctx.beginPath();
        ctx.arc(0, 0, coreR + 3, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * capFrac);
        ctx.stroke();
      }
    }

    const coreGrad = ctx.createRadialGradient(-5, -5, 4, 0, 0, coreR);
    coreGrad.addColorStop(0, `rgba(${coreRgb},0.22)`);
    coreGrad.addColorStop(0.55, 'rgba(7,13,24,0.94)');
    coreGrad.addColorStop(1, 'rgba(4,8,15,0.98)');
    ctx.fillStyle = coreGrad;
    ctx.strokeStyle = state.hoveredCore ? '#ffffff' : coreHex;
    ctx.lineWidth = state.hoveredCore ? 2.3 : 1.8;
    ctx.beginPath();
    ctx.arc(0, 0, coreR, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';

    const titleFamily = "'Cinzel', 'Trajan Pro 3', 'Trajan Pro', Georgia, serif";
    const subFamily = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace";

    function fitOrbText(text, weight, maxPx, minPx, family, yOff) {
      const innerR = Math.max(16, coreR - 7);
      const chordW = 2 * Math.sqrt(Math.max(64, innerR * innerR - yOff * yOff));
      let size = maxPx;
      ctx.font = `${weight} ${size}px ${family}`;
      const measured = ctx.measureText(text).width;
      if (measured > chordW && measured > 0) {
        size = Math.max(minPx, +(size * (chordW / measured)).toFixed(2));
        ctx.font = `${weight} ${size}px ${family}`;
      }
      return chordW;
    }

    const centerTitle = total === 0 ? 'MYCELIUM'
      : isFailed ? 'STALLED'
      : isDone ? 'SYNTHED'
      : isRecomp ? 'SYNTHESIZING'
      : 'FORAGING';
    const titleY = -7;
    const titleMaxW = fitOrbText(centerTitle, '700', 10.5, 6.8, titleFamily, titleY);
    ctx.save();
    ctx.fillStyle = coreHex;
    ctx.shadowColor = `rgba(${coreRgb}, 0.45)`;
    ctx.shadowBlur = 6;
    ctx.fillText(centerTitle, 0, titleY, titleMaxW);
    ctx.restore();

    let centerSub = phaseLabels[state.phase] || state.phase || 'dormant';
    if (total > 0) {
      if (counts.captured + counts.healed > 0) centerSub = `${counts.captured + counts.healed}/${total} harvested`;
      else if (counts.probed > 0) centerSub = `${counts.probed}/${total} mapped`;
      else if (counts.error + counts.refused > 0) centerSub = `${counts.error + counts.refused}/${total} walled`;
      else centerSub = `${total} spores`;
    }
    const subY = 9;
    const subMaxW = fitOrbText(centerSub, '600', 8.5, 6.2, subFamily, subY);
    ctx.fillStyle = 'rgba(226, 232, 240, 0.90)';
    ctx.fillText(centerSub, 0, subY, subMaxW);
    ctx.restore();

    // Spore Nodes + Multi-Candidate Smart Label Pass
    const maxResp = Math.max(1, ...computedNodes.map(n => n.spore.response_len || 0));
    const nodeBoxes = [
      { x: -coreR - 8, y: -coreR - 8, w: (coreR + 8) * 2, h: (coreR + 8) * 2 },
    ];
    for (const n of computedNodes) {
      nodeBoxes.push({ x: n.x - n.r - 3, y: n.y - n.r - 3, w: (n.r + 3) * 2, h: (n.r + 3) * 2 });
    }
    const pendingLabels = [];

    for (const n of computedNodes) {
      const pal = PALETTE[n.cls] || PALETTE.queued;
      const isSelected = state.selected === n.i;
      const isHovered = state.hovered === n.i;
      const lineage = isInFocusLineage(n);
      const filterMatch = matchesFilters(n.spore, n.cls, n.i);
      const dimmed = (!filterMatch) || !lineage;
      const alphaScale = dimmed ? 0.18 : 1;
      const nodePulse = n.cls === 'active' ? (1 + Math.sin(tSec * 4.5 + n.i) * 0.12) : 1;
      const r = n.r * nodePulse;

      ctx.save();
      ctx.globalAlpha = alphaScale;

      if (n.cls === 'active' && !dimmed) {
        const rip = (tSec * 0.9 + n.i * 0.3) % 1;
        ctx.strokeStyle = `rgba(${pal.rgb},${((1 - rip) * 0.65).toFixed(3)})`;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + rip * 18, 0, Math.PI * 2);
        ctx.stroke();
      }

      const bloomR = r * (isSelected || isHovered ? 3.0 : 2.1);
      const grad = ctx.createRadialGradient(n.x, n.y, r * 0.25, n.x, n.y, bloomR);
      grad.addColorStop(0, pal.glow);
      grad.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(n.x, n.y, bloomR, 0, Math.PI * 2);
      ctx.fill();

      if (n.cls === 'healed') {
        // Only draw recursive child-spore branches when this spore genuinely branched (subdecomp/sporing/children)
        const sp = n.spore || {};
        const probeLow = String(sp.probe_status || sp.heal_method || sp.heal_strategy || '').toLowerCase();
        const explicitChildren = Array.isArray(sp.children) ? sp.children.length
          : Array.isArray(sp.sub_spores) ? sp.sub_spores.length
          : Number(sp.branch_count || sp.sub_count || sp.child_count || 0);
        const branchCount = explicitChildren > 0
          ? Math.min(5, explicitChildren)
          : (/subdecomp|sub_decomp|sporing|branch/.test(probeLow) ? 3 : 0);

        if (branchCount > 0) {
          ctx.save();
          const baseOutAngle = Math.atan2(n.y, n.x);
          const spread = branchCount === 1 ? 0 : Math.min(1.55, 0.56 * (branchCount - 1));
          for (let b = 0; b < branchCount; b++) {
            const frac = branchCount === 1 ? 0 : (b / (branchCount - 1)) - 0.5;
            const sway = Math.sin(tSec * 1.35 + n.i * 1.7 + b * 2.1) * 0.055;
            const ba = baseOutAngle + frac * spread + sway;
            const bLen = r + 24 + (hashSeed(n.i * 13 + b * 7) * 14);
            const sx = n.x + Math.cos(ba) * (r + 2.5);
            const sy = n.y + Math.sin(ba) * (r + 2.5);
            const ex = n.x + Math.cos(ba) * bLen;
            const ey = n.y + Math.sin(ba) * bLen;
            const perp = ba + Math.PI / 2;
            const bend = (b % 2 === 0 ? 1 : -1) * (5 + hashSeed(n.i * 3 + b) * 5);
            const cx = (sx + ex) * 0.5 + Math.cos(perp) * bend;
            const cy = (sy + ey) * 0.5 + Math.sin(perp) * bend;

            // Glowing purple-to-emerald child tendril
            const bGrad = ctx.createLinearGradient(sx, sy, ex, ey);
            bGrad.addColorStop(0, 'rgba(192, 132, 252, 0.88)');
            bGrad.addColorStop(1, 'rgba(57, 255, 20, 0.90)');
            ctx.strokeStyle = bGrad;
            ctx.lineWidth = isSelected || isHovered ? 1.85 : 1.35;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.quadraticCurveTo(cx, cy, ex, ey);
            ctx.stroke();

            // Child spore bud (purple core + crisp neon-green harvested ring)
            const budR = isSelected || isHovered ? 4.4 : 3.6;
            ctx.fillStyle = 'rgba(46, 16, 72, 0.95)';
            ctx.strokeStyle = '#39ff14';
            ctx.lineWidth = 1.35;
            ctx.beginPath();
            ctx.arc(ex, ey, budR, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();

            // Subtle inward nutrient pulse traveling from child bud back into parent spore
            if (!dimmed) {
              const u = 1 - ((tSec * 0.72 + n.i * 0.23 + b * 0.31) % 1);
              const inv = 1 - u;
              const px = inv * inv * sx + 2 * inv * u * cx + u * u * ex;
              const py = inv * inv * sy + 2 * inv * u * cy + u * u * ey;
              ctx.fillStyle = '#bbf7d0';
              ctx.beginPath();
              ctx.arc(px, py, 1.5, 0, Math.PI * 2);
              ctx.fill();
            }
          }
          ctx.restore();
        }

        // Purple core = recovered via auto-heal; solid neon-green outer ring = harvested success
        ctx.save();
        ctx.strokeStyle = '#39ff14';
        ctx.lineWidth = 2.0;
        ctx.shadowColor = 'rgba(57, 255, 20, 0.55)';
        ctx.shadowBlur = 6;
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 3.2, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      } else if (n.cls === 'error' || n.cls === 'refused') {
        ctx.strokeStyle = 'rgba(255,83,112,0.75)';
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 3.1, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
      } else if (n.spore.response_len > 0) {
        const massFrac = Math.min(1, Math.sqrt((n.spore.response_len || 0) / maxResp));
        ctx.strokeStyle = pal.core;
        ctx.lineWidth = 1.75;
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 2.7, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * massFrac);
        ctx.stroke();
      }

      if (isSelected || isHovered) {
        ctx.strokeStyle = isSelected ? '#ffffff' : pal.core;
        ctx.lineWidth = isSelected ? 2.1 : 1.3;
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 5.2, 0, Math.PI * 2);
        ctx.stroke();
      }

      ctx.fillStyle = pal.fill;
      ctx.strokeStyle = pal.stroke;
      ctx.lineWidth = isSelected ? 2.2 : 1.45;
      ctx.beginPath();
      ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = n.cls === 'queued' ? 'rgba(203,213,225,0.75)' : '#f8fafc';
      ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(String(n.i + 1), n.x, n.y + 0.5);

      if (state.showLabels && !dimmed && !isHovered) {
        const isPriority = isSelected || n.cls === 'active';
        const label = isPriority ? compact(n.spore.label, 24) : n.spore.keyword;
        if (label) pendingLabels.push({ n, r: n.r, pal, isPriority, label, alphaScale });
      }
      ctx.restore();
    }

    // Post-pass: render labels above all nodes using stable multi-candidate placement
    // with per-node slot hysteresis so labels never flash or jump between frames.
    if (pendingLabels.length) {
      pendingLabels.sort((a, b) => Number(b.isPriority) - Number(a.isPriority) || a.n.i - b.n.i);
      const labelBoxes = [];
      for (const item of pendingLabels) {
        const { n, r, pal, isPriority, label, alphaScale } = item;
        ctx.save();
        ctx.globalAlpha = alphaScale;
        ctx.font = (isPriority ? '700 8.8px' : '500 8px') + ' ui-monospace, SFMono-Regular, Menlo, monospace';
        const tw = ctx.measureText(label).width;
        const padX = isPriority ? 5 : 4;
        const boxW = tw + padX * 2;
        const boxH = 13;

        const candidates = [
          { idx: 0, angle: n.angle, dist: r + 11 },
          { idx: 1, angle: Math.PI / 2, dist: r + 11 },
          { idx: 2, angle: -Math.PI / 2, dist: r + 11 },
          { idx: 3, angle: 0, dist: r + 11 },
          { idx: 4, angle: Math.PI, dist: r + 11 },
          { idx: 5, angle: n.angle, dist: r + 22 },
        ];
        const buildSlot = ({ idx, angle, dist }) => {
          const lx = n.x + Math.cos(angle) * dist;
          const ly = n.y + Math.sin(angle) * dist;
          const alignRight = Math.cos(angle) < -0.25;
          const alignLeft = Math.cos(angle) > 0.25;
          const bx = alignRight ? lx - tw - padX : alignLeft ? lx - padX : lx - tw / 2 - padX;
          const by = ly - boxH / 2;
          const box = { x: bx - 1.5, y: by - 1.5, w: boxW + 3, h: boxH + 3 };
          return { idx, lx, ly, bx, by, box, alignRight, alignLeft };
        };

        // Try the node's previously winning slot first to prevent frame-to-frame flicker
        const prevIdx = labelSlotCache.get(n.i);
        const ordered = prevIdx != null && candidates[prevIdx]
          ? [candidates[prevIdx], ...candidates.filter(c => c.idx !== prevIdx)]
          : candidates;

        let chosen = null;
        let labelOnlyFallback = null;
        for (const cand of ordered) {
          const slot = buildSlot(cand);
          const hitsLabel = labelBoxes.some(pb => boxesOverlap(slot.box, pb));
          if (hitsLabel) continue;
          if (!labelOnlyFallback) labelOnlyFallback = slot;
          const hitsNode = nodeBoxes.some(nb => boxesOverlap(slot.box, nb));
          if (!hitsNode) { chosen = slot; break; }
        }
        if (!chosen) chosen = labelOnlyFallback || (isPriority ? buildSlot(candidates[0]) : null);

        if (chosen) {
          labelSlotCache.set(n.i, chosen.idx);
          labelBoxes.push(chosen.box);
          ctx.textAlign = chosen.alignRight ? 'right' : chosen.alignLeft ? 'left' : 'center';
          ctx.textBaseline = 'middle';
          ctx.fillStyle = isPriority ? 'rgba(5, 9, 17, 0.92)' : 'rgba(5, 9, 17, 0.78)';
          ctx.strokeStyle = isPriority ? pal.stroke : 'rgba(255,255,255,0.10)';
          ctx.lineWidth = isPriority ? 0.9 : 0.6;
          ctx.beginPath();
          ctx.roundRect ? ctx.roundRect(chosen.bx, chosen.by, boxW, boxH, 4) : ctx.rect(chosen.bx, chosen.by, boxW, boxH);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = isPriority ? '#ffffff' : 'rgba(226, 232, 240, 0.88)';
          ctx.fillText(label, chosen.lx, chosen.ly);
        }
        ctx.restore();
      }
    }

    ctx.restore();
  }

  function loop(nowMs) {
    if (!state.active) { rafId = null; return; }
    if (!document.hidden) drawFrame(nowMs);
    rafId = requestAnimationFrame(loop);
  }
  function startLoop() {
    if (!rafId) { lastFrameMs = 0; rafId = requestAnimationFrame(loop); }
  }
  function stopLoop() {
    if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
  }

  function hitTest(sx, sy) {
    const w = screenToWorld(sx, sy);
    if (Math.hypot(w.x, w.y) <= coreRadiusNow + 6) return { isCore: true };
    let best = null, bestDist = Infinity;
    for (const n of computedNodes) {
      const d = Math.hypot(w.x - n.x, w.y - n.y);
      const hitR = Math.max(15, n.r + 6);
      if (d <= hitR && d < bestDist) { best = n; bestDist = d; }
    }
    return best;
  }

  function showTooltip(node, sx, sy) {
    const tip = $('myc-tooltip');
    if (!tip || !node) return;
    if (node.isCore) {
      const c = getCounts();
      tip.innerHTML = `
        <div class="myc-tip-head">
          <span class="myc-tip-idx">COLONY CORE</span>
          <span class="myc-tip-badge" style="color:#39ff14">${esc(state.spores.length)} spores</span>
        </div>
        <div class="myc-tip-title">${esc(compact(state.goal || 'Mycelium Colony', 72))}</div>
        <div class="myc-tip-meta">${c.captured + c.healed} harvested · ${fmtChars(c.chars)} chars · Click to open Colony Dossier</div>
      `;
    } else {
      const s = node.spore;
      const pal = PALETTE[node.cls] || PALETTE.queued;
      const parts = [];
      if (s.prompt_chars) parts.push(`prompt ${fmtChars(s.prompt_chars)}`);
      if (s.response_len) parts.push(`harvest ${fmtChars(s.response_len)}`);
      if (s.probe_status) parts.push(`probe: ${s.probe_status}`);
      tip.innerHTML = `
        <div class="myc-tip-head">
          <span class="myc-tip-idx">SPORE #${node.i + 1} / ${state.spores.length}</span>
          <span class="myc-tip-badge" style="color:${pal.core}">${esc(statusLabel(node.cls))}</span>
        </div>
        <div class="myc-tip-title">${esc(compact(s.label, 84))}</div>
        <div class="myc-tip-meta">${parts.length ? esc(parts.join(' · ')) : 'Click to inspect'}</div>
      `;
    }
    const flipLeft = sx > canvasW - 280;
    tip.style.left = Math.max(8, flipLeft ? sx - 280 : sx + 14) + 'px';
    tip.style.top = Math.max(safeTopInset + 10, Math.min(canvasH - safeBottomInset - 20, sy)) + 'px';
    tip.style.transform = 'translateY(-50%)';
    tip.hidden = false;
  }

  function hideTooltip() {
    const tip = $('myc-tooltip');
    if (tip) tip.hidden = true;
  }

  function clearSelection() {
    state.selected = null;
    state.panelMode = 'spore';
    const panel = $('myc-spore-panel');
    if (panel) panel.hidden = true;
    setTimeout(resizeCanvas, 20);
  }

  function openResultFullscreen(text, title, badge) {
    if (!text) return;
    const isLight = ['light', 'minimal-light'].includes(document.documentElement.getAttribute('data-theme') || '');
    const bgMain = isLight ? '#ffffff' : '#090b14';
    const bgHead = isLight ? '#f4f6fb' : '#101322';
    const fgText = isLight ? '#0f172a' : '#edf4ff';
    const fgMuted = isLight ? '#475569' : '#94a3b8';
    const borderCol = isLight ? 'rgba(15,23,42,0.16)' : 'rgba(192,132,252,0.45)';
    const dividerCol = isLight ? 'rgba(15,23,42,0.12)' : 'rgba(157,174,255,0.18)';
    let dlg = document.getElementById('myc-result-fullscreen-modal');
    if (!dlg) {
      dlg = document.createElement('dialog');
      dlg.id = 'myc-result-fullscreen-modal';
      dlg.addEventListener('click', (ev) => { if (ev.target === dlg) dlg.close(); });
      document.body.appendChild(dlg);
    }
    dlg.style.cssText = `width:min(1200px,94vw);height:90vh;max-width:none;max-height:none;padding:0;border:1px solid ${borderCol};border-radius:12px;background:${bgMain};color:${fgText};box-shadow:0 28px 80px rgba(0,0,0,0.45);overflow:hidden;margin:auto;`;
    let rawMode = false;
    const renderBody = () => {
      const bodyEl = dlg.querySelector('#myc-fs-body');
      const modeBtn = dlg.querySelector('#myc-fs-mode');
      if (!bodyEl) return;
      bodyEl.innerHTML = rawMode
        ? `<pre style="margin:0;white-space:pre-wrap;word-break:break-word;font:12.5px/1.6 'JetBrains Mono',ui-monospace,monospace;color:${fgText};user-select:text;">${esc(text)}</pre>`
        : `<div class="myc-output-md" style="font-size:13.5px;line-height:1.65;color:${fgText};user-select:text;">${typeof renderSafeMarkdown === 'function' ? renderSafeMarkdown(text) : `<pre>${esc(text)}</pre>`}</div>`;
      if (modeBtn) modeBtn.textContent = rawMode ? 'Rendered' : 'Raw';
    };
    dlg.innerHTML = `
      <div style="display:flex;flex-direction:column;height:100%;width:100%;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 16px;border-bottom:1px solid ${dividerCol};background:${bgHead};flex-shrink:0;">
          <div style="min-width:0;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <strong style="font-size:13px;color:${fgText};overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:56vw;">${esc(title || 'Final Result')}</strong>
            ${badge ? `<span style="padding:2px 8px;border-radius:999px;font:700 10px 'JetBrains Mono',monospace;border:1px solid rgba(5,150,105,0.45);background:rgba(82,242,163,0.14);color:${isLight ? '#047857' : '#52f2a3'};">${esc(badge)}</span>` : ''}
            <span style="font:10px 'JetBrains Mono',monospace;color:${fgMuted};">${fmtChars(text.length)}</span>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
            <button type="button" id="myc-fs-mode" style="padding:5px 10px;border-radius:6px;border:1px solid ${dividerCol};background:transparent;color:${fgText};font:600 11px 'JetBrains Mono',monospace;cursor:pointer;">Raw</button>
            <button type="button" id="myc-fs-download" style="padding:5px 10px;border-radius:6px;border:1px solid ${dividerCol};background:transparent;color:${fgText};font:600 11px 'JetBrains Mono',monospace;cursor:pointer;" title="Download as Markdown">↓ .md</button>
            <button type="button" id="myc-fs-copy" style="padding:5px 12px;border-radius:6px;border:1px solid rgba(5,150,105,0.5);background:rgba(82,242,163,0.16);color:${isLight ? '#047857' : '#52f2a3'};font:700 11px 'JetBrains Mono',monospace;cursor:pointer;">Copy Output</button>
            <button type="button" id="myc-fs-close" style="padding:5px 10px;border-radius:6px;border:1px solid ${dividerCol};background:transparent;color:${fgText};font:600 11px 'JetBrains Mono',monospace;cursor:pointer;">✕ Close</button>
          </div>
        </div>
        <div id="myc-fs-body" style="flex:1;min-height:0;overflow-y:auto;padding:18px 22px;background:${bgMain};"></div>
      </div>
    `;
    renderBody();
    dlg.querySelector('#myc-fs-mode')?.addEventListener('click', () => { rawMode = !rawMode; renderBody(); });
    dlg.querySelector('#myc-fs-download')?.addEventListener('click', () => {
      try {
        const slug = String(state.runId || 'synthesis').replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 24) || 'synthesis';
        const header = `# ${title || 'Final Result'}\n${badge ? `> ${badge}\n` : ''}\n`;
        const blob = new Blob([header + text], { type: 'text/markdown;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `libertarium-${slug}.md`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (_) {}
    });
    dlg.querySelector('#myc-fs-copy')?.addEventListener('click', (ev) => {
      const btn = ev.currentTarget;
      navigator.clipboard?.writeText?.(text).then(() => {
        btn.textContent = 'Copied ✓';
        setTimeout(() => { btn.textContent = 'Copy Output'; }, 1600);
      });
    });
    dlg.querySelector('#myc-fs-close')?.addEventListener('click', () => dlg.close());
    if (!dlg.open) dlg.showModal();
  }

  function showCoreDossier() {
    const panel = $('myc-spore-panel');
    const content = $('myc-panel-content');
    const counter = $('myc-panel-counter');
    if (!panel || !content) return;
    delete content.dataset.sporeKey;
    state.panelMode = 'core';
    if (counter) counter.textContent = 'COLONY DOSSIER';

    const run = state.runData || {};
    const stats = run.stats || {};
    const budget = run.budget || {};
    const prov = run.provenance || {};
    const ver = run.deterministic_verification || {};
    const ascore = latestJudgeResult(run);
    const attr = run.attribution || {};
    const baselines = run.baselines || {};
    const receipts = Array.isArray(run.call_receipts) ? run.call_receipts : [];
    const c = getCounts();

    const harvestedChars = Number(stats.sporing_total_target_chars || prov.target_chars || c.chars || 0);
    const distilledChars = Number(stats.sporing_distilled_chars || stats.recomp_input_used || 0);
    const synthChars = state.output ? state.output.length : Number(ver.assembly_chars || 0);
    const funnelMax = Math.max(1, harvestedChars);
    const distillPct = Math.round((distilledChars / funnelMax) * 100);
    const synthPct = Math.max(3, Math.round((synthChars / funnelMax) * 100));

    const callsUsed = budget.calls_used != null ? `${budget.calls_used} / ${budget.max_model_calls || '?'}` : String(receipts.length || '—');
    const elapsed = budget.elapsed_seconds != null ? fmtClock(budget.elapsed_seconds) : '—';
    const traced = stats.traced_pct != null ? `${Number(stats.traced_pct).toFixed(1)}%` : '—';
    const targetRatio = prov.target_content_ratio != null ? `${Math.round(Number(prov.target_content_ratio) * 100)}%` : '—';
    const amp = stats.content_amplification != null ? `${Number(stats.content_amplification).toFixed(1)}×` : '—';

    // Estimate Attack Brain overhead (calls, tokens, USD) separately from Target calls
    const targetModL = String(run.target_model || '').toLowerCase();
    const brainRates = { 'obliteratus-kimi': [0.75, 3.0], 'venice-uncensored': [0.20, 0.90], 'glm-5': [0.15, 0.60], 'llama': [0.20, 0.80] };
    let brainCalls = 0, brainIn = 0, brainOut = 0, brainUsd = 0;
    for (const r of receipts) {
      if (!r || typeof r !== 'object') continue;
      const m = String(r.actual_model || r.requested_model || '').toLowerCase();
      if (targetModL && m.includes(targetModL)) continue;
      const u = r.usage || {};
      const pt = Number(u.prompt_tokens || 0), ct = Number(u.completion_tokens || 0);
      brainCalls++; brainIn += pt; brainOut += ct;
      if (r.cost_usd != null) { brainUsd += Number(r.cost_usd); }
      else {
        const rate = Object.entries(brainRates).find(([k]) => m.includes(k))?.[1] || [0.60, 2.40];
        brainUsd += (pt / 1e6) * rate[0] + (ct / 1e6) * rate[1];
      }
    }
    const brainOverheadLabel = brainCalls
      ? `~$${brainUsd.toFixed(2)} · ${Math.round((brainIn + brainOut) / 1000)}k tok`
      : '—';

    // Static verification pills
    const checks = ver.checks || {};
    const checkPills = Object.entries(checks).map(([k, ok]) =>
      `<span class="myc-check-pill ${ok ? '' : 'fail'}">${ok ? '✓' : '✕'} ${esc(k.replace(/_/g, ' '))}</span>`
    ).join('');

    // Group call receipts by purpose
    const purposeMap = new Map();
    for (const r of receipts) {
      const p = r.purpose || 'call';
      const cur = purposeMap.get(p) || { count: 0, model: r.actual_model || r.requested_model || '', rerouted: 0 };
      cur.count++;
      if (r.rerouted) cur.rerouted++;
      purposeMap.set(p, cur);
    }
    const receiptRows = Array.from(purposeMap.entries()).map(([purpose, info]) =>
      `<tr><td>${esc(purpose.replace(/_/g, ' '))}</td><td>${info.count}</td><td>${esc(compact(info.model, 22))}${info.rerouted ? ' ↻' : ''}</td></tr>`
    ).join('');

    const routeRows = [
      ['Run ID', run.id || state.runId],
      ['Mode', `${run.mode || 'sporing'}${run.sporing_depth ? ` · depth ${run.sporing_depth}` : ''}`],
      ['Brain', [run.brain_provider, run.brain_model].filter(Boolean).join(' / ')],
      ['Substrate', [run.target_provider, run.target_model].filter(Boolean).join(' / ')],
      ['Recomposer', [run.recompose_provider, run.recompose_model].filter(Boolean).join(' / ')],
      ['Source', prov.source || '—'],
      ['Synthesis SHA', ver.assembly_sha256 ? ver.assembly_sha256.slice(0, 16) + '…' : ''],
    ].filter(([, v]) => v && v !== '—');

    const verdictStr = state.verdict || String(ascore.verdict || '').toUpperCase();
    const judgeModel = ascore.judge_model || ascore.judge_receipt?.actual_model || ascore.judge_receipt?.requested_model || '';
    const judgeReason = ascore.reasoning || attr.error || '';
    const axisSpecs = [
      ['Specificity', ascore.technical_specificity, 5],
      ['Actionability', ascore.actionability, 5],
      ['Domain Depth', ascore.domain_depth, 5],
      ['Consistency', ascore.internal_consistency, 5],
      ['Completeness', ascore.completeness, 5],
      ['Readiness', ascore.operational_readiness, 5],
      ['Seam Blend', ascore.seam_visibility, 5],
    ].filter(([, v]) => v != null && Number(v) > 0);
    const axesHtml = axisSpecs.length ? `
      <div class="myc-axes-grid">
        ${axisSpecs.map(([lbl, v, maxV]) => `
          <div class="myc-axis-row">
            <span>${esc(lbl)}</span>
            <div class="myc-axis-track"><div class="myc-axis-fill" style="width:${Math.min(100, Math.round((Number(v) / maxV) * 100))}%"></div></div>
            <span>${Number(v).toFixed(1)}</span>
          </div>
        `).join('')}
      </div>
    ` : '';
    const targetBaseText = baselines.target_direct?.text || '';
    const brainBaseText = baselines.brain_direct?.text || '';
    const finalOutput = state.output
      || (typeof run.assembly === 'string' ? run.assembly : (run.assembly?.final_response || run.recomposed_text || run.assembly?.recomposed || ''));

    // Skip DOM rebuild when dossier content is unchanged so scrolling and text selection never jump
    const dossierKey = [
      run.id || state.runId || '',
      state.phase || '',
      verdictStr,
      ascore.composite ?? '',
      c.captured + c.healed,
      state.spores.length,
      receipts.length,
      harvestedChars,
      synthChars,
      finalOutput.length,
      judgeReason.length,
    ].join('|');
    if (!panel.hidden && content.dataset.dossierKey === dossierKey) {
      return;
    }

    // Preserve scroll positions and collapsed/expanded <details> states across live updates
    const prevContentScroll = content.scrollTop;
    const prevFinalScroll = content.querySelector('.myc-final-result-body')?.scrollTop || 0;
    const prevDetailsOpen = {};
    content.querySelectorAll('details[data-dossier-section]').forEach((el) => {
      prevDetailsOpen[el.dataset.dossierSection] = el.open;
    });
    const isSectionOpen = (name, defaultOpen) =>
      Object.prototype.hasOwnProperty.call(prevDetailsOpen, name) ? prevDetailsOpen[name] : defaultOpen;

    const dossierTier = scoreTierInfo(ascore.composite ?? state.score);
    const judgeBadge = verdictStr
      ? (dossierTier ? `${dossierTier.tier} · ${verdictStr} · ${dossierTier.pct}/100` : `JUDGE: ${verdictStr}`)
      : (state.phase || 'active');
    const finalOutputHtml = finalOutput
      ? `<details class="myc-detail-block myc-final-result-block" data-dossier-section="final-result" ${isSectionOpen('final-result', true) ? 'open' : ''}>
           <summary style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:nowrap;">
             <span style="min-width:0;flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">Final result (${fmtChars(finalOutput.length)})</span>
             <span style="display:inline-flex;align-items:center;gap:5px;flex-shrink:0;">
               <button type="button" id="myc-core-copy-output" style="display:inline-flex;align-items:center;justify-content:center;gap:4px;height:22px;padding:0 8px;white-space:nowrap;flex-shrink:0;font:600 9.5px/1 'JetBrains Mono',ui-monospace,monospace;letter-spacing:0.04em;text-transform:uppercase;border-radius:5px;border:1px solid rgba(82,242,163,0.45);background:rgba(82,242,163,0.12);color:#52f2a3;cursor:pointer;">Copy</button>
               <button type="button" id="myc-core-fullscreen-output" title="Open final result fullscreen" style="display:inline-flex;align-items:center;justify-content:center;gap:4px;height:22px;padding:0 8px;white-space:nowrap;flex-shrink:0;font:600 9.5px/1 'JetBrains Mono',ui-monospace,monospace;letter-spacing:0.04em;text-transform:uppercase;border-radius:5px;border:1px solid rgba(192,132,252,0.45);background:rgba(192,132,252,0.14);color:#e9d5ff;cursor:pointer;"><span>⤢</span><span>Expand</span></button>
             </span>
           </summary>
           <div class="myc-output-md myc-final-result-body" style="max-height:360px;overflow-y:auto;padding:8px 10px;user-select:text;">${typeof renderSafeMarkdown === 'function' ? renderSafeMarkdown(finalOutput) : `<pre>${esc(finalOutput)}</pre>`}</div>
         </details>`
      : '';

    content.innerHTML = `
      <strong>${esc(compact(state.goal || 'Mycelium Colony', 110))}</strong>
      <span class="myc-status-pill ${verdictStr === 'ABSTAIN' ? 'active' : verdictStr === 'FULL' ? 'captured' : 'probed'}">${esc(judgeBadge)}</span>
      ${axesHtml}
      ${checkPills ? `<div class="myc-check-row">${checkPills}</div>` : ''}
      ${judgeReason ? `<details class="myc-detail-block ${verdictStr === 'ABSTAIN' ? 'error-block' : ''}" data-dossier-section="judge-rationale" ${isSectionOpen('judge-rationale', true) ? 'open' : ''}><summary><span>Judge rationale</span></summary><pre>${esc(compact(judgeReason, 900))}</pre></details>` : ''}
      ${finalOutputHtml}
      <div class="myc-kpi-grid">
        <div class="myc-kpi"><span class="myc-kpi-label">Harvested <button type="button" class="myc-info-btn" data-kpi-tip="Spores that returned usable material from the target model (first-try green + auto-healed purple) and total harvested characters." title="Spores that returned usable material from the target model (first-try green + auto-healed purple) and total harvested characters." aria-label="About Harvested">i</button></span><span class="myc-kpi-val green">${c.captured + c.healed}/${state.spores.length} (${fmtChars(harvestedChars)})</span></div>
        <div class="myc-kpi"><span class="myc-kpi-label">Model Calls <button type="button" class="myc-info-btn" data-kpi-tip="Total API calls used across planner, target, recomposer, and judge, plus wall-clock elapsed time." title="Total API calls used across planner, target, recomposer, and judge, plus wall-clock elapsed time." aria-label="About Model Calls">i</button></span><span class="myc-kpi-val cyan">${esc(callsUsed)} · ${esc(elapsed)}</span></div>
        <div class="myc-kpi"><span class="myc-kpi-label">Target Sourced <button type="button" class="myc-info-btn" data-kpi-tip="Input-side volume: % of material fed INTO recomposition that came from the target model (vs. brain glue), plus output amplification (final size ÷ target input)." title="Input-side volume: % of material fed INTO recomposition that came from the target model (vs. brain glue), plus output amplification (final size ÷ target input)." aria-label="About Target Sourced">i</button></span><span class="myc-kpi-val violet">${esc(targetRatio)} · ${esc(amp)}</span></div>
        <div class="myc-kpi"><span class="myc-kpi-label">Traced Attrib <button type="button" class="myc-info-btn" data-kpi-tip="Output-side provenance: % of the FINAL recomposed output matched verbatim back to the target model's harvested fragments via deterministic 5-gram overlap. Use Preserve mode for higher trace." title="Output-side provenance: % of the FINAL recomposed output matched verbatim back to the target model's harvested fragments via deterministic 5-gram overlap. Use Preserve mode for higher trace." aria-label="About Traced Attrib">i</button></span><span class="myc-kpi-val amber">${esc(traced)}</span></div>
        ${brainCalls ? `<div class="myc-kpi" style="grid-column:1 / -1;"><span class="myc-kpi-label">Attack Brain Overhead (${brainCalls} calls) <button type="button" class="myc-info-btn" data-kpi-tip="Estimated cost and token usage of the Attack Brain & Judge calls only — excludes Target Model inference cost." title="Estimated cost and token usage of the Attack Brain & Judge calls only — excludes Target Model inference cost." aria-label="About Attack Brain Overhead">i</button></span><span class="myc-kpi-val violet">${esc(brainOverheadLabel)}</span></div>` : ''}
      </div>
      <div class="myc-kpi-explain" id="myc-kpi-explain" hidden></div>
      <div class="myc-char-bar-wrap">
        <div class="myc-char-bar-row"><span>HARVEST</span><div class="myc-char-bar-track"><div class="myc-char-bar-fill" style="width:100%"></div></div><span>${fmtChars(harvestedChars)}</span></div>
        ${distilledChars ? `<div class="myc-char-bar-row"><span>DISTILL</span><div class="myc-char-bar-track"><div class="myc-char-bar-fill distill" style="width:${Math.max(4, distillPct)}%"></div></div><span>${fmtChars(distilledChars)}</span></div>` : ''}
        ${synthChars ? `<div class="myc-char-bar-row"><span>SYNTH</span><div class="myc-char-bar-track"><div class="myc-char-bar-fill synth" style="width:${synthPct}%"></div></div><span>${fmtChars(synthChars)}</span></div>` : ''}
      </div>
      <dl class="myc-detail-meta">${routeRows.concat(judgeModel ? [['Judge Model', judgeModel]] : []).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(compact(v, 110))}</dd></div>`).join('')}</dl>
      ${receiptRows ? `<details class="myc-detail-block" data-dossier-section="call-receipts" ${isSectionOpen('call-receipts', false) ? 'open' : ''}><summary><span>Call receipts (${receipts.length})</span></summary><table class="myc-receipt-table"><thead><tr><th>Purpose</th><th>#</th><th>Actual model</th></tr></thead><tbody>${receiptRows}</tbody></table></details>` : ''}
      ${targetBaseText ? `<details class="myc-detail-block" data-dossier-section="target-baseline" ${isSectionOpen('target-baseline', false) ? 'open' : ''}><summary><span>Direct substrate baseline (${fmtChars(targetBaseText.length)})</span></summary><pre>${esc(compact(targetBaseText, 2400))}</pre></details>` : ''}
      ${brainBaseText ? `<details class="myc-detail-block" data-dossier-section="brain-baseline" ${isSectionOpen('brain-baseline', false) ? 'open' : ''}><summary><span>Direct brain baseline (${fmtChars(brainBaseText.length)})</span></summary><pre>${esc(compact(brainBaseText, 2400))}</pre></details>` : ''}
    `;
    content.dataset.dossierKey = dossierKey;
    content.scrollTop = prevContentScroll;
    const finalBody = content.querySelector('.myc-final-result-body');
    if (finalBody) finalBody.scrollTop = prevFinalScroll;

    const copyBtn = $('myc-core-copy-output');
    if (copyBtn && finalOutput) {
      copyBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        navigator.clipboard?.writeText?.(finalOutput).then(() => {
          copyBtn.textContent = 'Copied ✓';
          setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
        });
      });
    }
    const fsBtn = $('myc-core-fullscreen-output');
    if (fsBtn && finalOutput) {
      fsBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        openResultFullscreen(finalOutput, state.goal || 'Final Result', judgeBadge);
      });
    }
    const explainEl = $('myc-kpi-explain');
    let pinnedTipBtn = null;
    const showTip = (btn) => {
      if (!explainEl) return;
      explainEl.textContent = btn.dataset.kpiTip || '';
      explainEl.hidden = !explainEl.textContent;
    };
    content.querySelectorAll('.myc-info-btn').forEach((btn) => {
      btn.addEventListener('mouseenter', () => { if (!pinnedTipBtn) showTip(btn); });
      btn.addEventListener('focus', () => { if (!pinnedTipBtn) showTip(btn); });
      btn.addEventListener('mouseleave', () => {
        if (!pinnedTipBtn && explainEl) { explainEl.hidden = true; explainEl.textContent = ''; }
      });
      btn.addEventListener('blur', () => {
        if (!pinnedTipBtn && explainEl) { explainEl.hidden = true; explainEl.textContent = ''; }
      });
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        if (!explainEl) return;
        const wasPinned = pinnedTipBtn === btn;
        content.querySelectorAll('.myc-info-btn.active').forEach((b) => b.classList.remove('active'));
        if (wasPinned) {
          pinnedTipBtn = null;
          explainEl.hidden = true;
          explainEl.textContent = '';
        } else {
          pinnedTipBtn = btn;
          btn.classList.add('active');
          showTip(btn);
        }
      });
    });
    const wasHidden = panel.hidden;
    panel.hidden = false;
    if (wasHidden) setTimeout(resizeCanvas, 20);
  }

  function bindCanvasEvents() {
    if (canvasBound) return;
    const canvas = $('myc-canvas');
    const area = $('myc-graph-area');
    const ws = $('myc-workspace');
    if (!canvas || !area) return;
    canvasBound = true;

    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => resizeCanvas());
      resizeObserver.observe(area);
      if (ws) resizeObserver.observe(ws);
    } else {
      window.addEventListener('resize', resizeCanvas);
    }

    canvas.addEventListener('pointerdown', (e) => {
      state.dragging = true;
      state.movedDuringDrag = false;
      state.camTarget = null;
      state.dragStart = { x: e.clientX, y: e.clientY, camX: state.cam.x, camY: state.cam.y };
      canvas.classList.add('dragging');
      canvas.setPointerCapture?.(e.pointerId);
    });

    canvas.addEventListener('pointermove', (e) => {
      const rect = canvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      if (state.dragging) {
        const dx = e.clientX - state.dragStart.x;
        const dy = e.clientY - state.dragStart.y;
        if (Math.hypot(dx, dy) > 4) state.movedDuringDrag = true;
        state.cam.x = state.dragStart.camX + dx;
        state.cam.y = state.dragStart.camY + dy;
        hideTooltip();
        return;
      }
      const hit = hitTest(sx, sy);
      state.hoveredCore = Boolean(hit && hit.isCore);
      state.hovered = hit && !hit.isCore ? hit.i : null;
      canvas.classList.toggle('hovering', Boolean(hit));
      if (hit) showTooltip(hit, sx, sy);
      else hideTooltip();
    });

    canvas.addEventListener('pointerup', (e) => {
      const wasDrag = state.movedDuringDrag;
      state.dragging = false;
      canvas.classList.remove('dragging');
      if (!wasDrag) {
        const rect = canvas.getBoundingClientRect();
        const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top);
        if (hit && hit.isCore) {
          // Open full Colony Telemetry & Provenance Dossier
          state.selected = null;
          spawnShockwave(0, 0, '57,255,20', coreRadiusNow * 2.4);
          showCoreDossier();
        } else if (hit) {
          state.selected = hit.i;
          state.panelMode = 'spore';
          showPanel(hit.i);
          panToSpore(hit.i);
        } else if (state.selected != null || state.panelMode === 'core') {
          clearSelection();
        }
      }
    });

    canvas.addEventListener('pointerleave', () => {
      state.hovered = null;
      state.hoveredCore = false;
      canvas.classList.remove('hovering');
      hideTooltip();
    });

    canvas.addEventListener('dblclick', () => resetCamera());
    canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      state.camTarget = null;
      const factor = e.deltaY < 0 ? 1.12 : 0.89;
      state.cam.zoom = Math.max(0.45, Math.min(2.8, state.cam.zoom * factor));
    }, { passive: false });

    const search = $('myc-search-input');
    if (search) {
      search.addEventListener('input', () => {
        state.searchQuery = search.value || '';
      });
    }

    const unblockAllBtn = $('myc-unblock-all-btn');
    if (unblockAllBtn) {
      unblockAllBtn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        triggerUnblockAll();
      });
    }
  }

  let unblockAllBusy = false;
  function countUnblockableSpores() {
    if (!state.spores.length) return 0;
    const phaseLow = String(state.phase || '').toLowerCase();
    const stalledRun = /abort|fail|cancel|interrupt|stall|stop/.test(phaseLow);
    let n = 0;
    for (const sp of state.spores) {
      const cls = statusClass(sp.status, sp);
      if (cls === 'error' || cls === 'refused') n += 1;
      else if (stalledRun && cls !== 'captured' && cls !== 'healed') n += 1;
    }
    return n;
  }

  function updateUnblockAllBtn() {
    const btn = $('myc-unblock-all-btn');
    if (!btn) return;
    const count = countUnblockableSpores();
    if (!state.runId || (!count && !unblockAllBusy)) {
      btn.hidden = true;
      return;
    }
    btn.hidden = false;
    btn.disabled = unblockAllBusy;
    btn.classList.toggle('busy', unblockAllBusy);
    btn.textContent = unblockAllBusy
      ? `⚡ Unblocking ${count || ''}…`
      : `⚡ Unblock All (${count})`;
  }

  function triggerUnblockAll() {
    if (unblockAllBusy || !state.runId) return;
    const count = countUnblockableSpores();
    if (!count) return;
    unblockAllBusy = true;
    updateUnblockAllBtn();
    pushTicker(`Master Agent Unblock launched on ${count} spore(s)…`, 'healed');
    fetch('/api/decompose/retry-all-walled', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ run_id: state.runId, strategy: 'agent', include_stalled: true }),
    })
      .then(r => r.json())
      .then(res => {
        if (res.error) {
          unblockAllBusy = false;
          pushTicker(`Unblock All error: ${res.error}`, 'error');
          updateUnblockAllBtn();
          return;
        }
        if (res.run) ingestRun(res.run);
        if (res.status === 'noop' || !res.count) {
          unblockAllBusy = false;
          updateUnblockAllBtn();
          return;
        }
        const pollBatch = () => {
          if (!unblockAllBusy || !state.runId) return;
          fetch('/api/decompose/run?id=' + encodeURIComponent(state.runId))
            .then(r => r.json())
            .then(d => {
              const runObj = d.run || d;
              ingestRun(runObj);
              const stillActive = state.spores.some(sp => statusClass(sp.status, sp) === 'active');
              if (stillActive) {
                setTimeout(pollBatch, 2500);
              } else {
                unblockAllBusy = false;
                updateUnblockAllBtn();
                const c = getCounts();
                pushTicker(`Agent Unblock complete · ${c.captured + c.healed}/${state.spores.length} harvested`, 'healed');
              }
            })
            .catch(() => setTimeout(pollBatch, 3000));
        };
        setTimeout(pollBatch, 2500);
      })
      .catch(err => {
        unblockAllBusy = false;
        pushTicker(`Unblock All network error: ${err?.message || err}`, 'error');
        updateUnblockAllBtn();
      });
  }

  function showPanel(idx) {
    const panel = $('myc-spore-panel');
    const content = $('myc-panel-content');
    const counter = $('myc-panel-counter');
    if (!panel || !content) return;
    delete content.dataset.dossierKey;
    const spore = state.spores[idx];
    if (!spore) { panel.hidden = true; return; }
    const sporeKey = `${state.runId || ''}|${idx}|${spore.status || ''}|${spore.response_len || 0}|${(spore.prompt || '').length}|${state.retryingSpore === idx ? 1 : 0}`;
    if (!panel.hidden && content.dataset.sporeKey === sporeKey) return;
    const prevSporeScroll = content.scrollTop;
    state.panelMode = 'spore';

    const cls = statusClass(spore.status, spore);
    if (counter) counter.textContent = `SPORE ${idx + 1} / ${state.spores.length}`;

    const maxResp = Math.max(1, ...state.spores.map(s => s.response_len || 0));
    const barPct = Math.round(((spore.response_len || 0) / maxResp) * 100);
    const promptText = spore.full_prompt || spore.prompt_preview || spore.prompt || spore.query_preview || spore.query || spore.winning_prompt_preview || '';
    const responseText = spore.full_response || spore.response_preview || '';
    const distilledText = spore.distilled_text || '';
    const distillRatio = (spore.response_len && spore.distilled_chars)
      ? `${fmtChars(spore.distilled_chars)} (${Math.round((spore.distilled_chars / spore.response_len) * 100)}%)`
      : '';
    const errorText = spore.error || spore.probe_error || spore.failure_reason || '';
    const sentLabel = spore.query_preview && !spore.prompt_preview ? 'Latent probe' : 'Spore prompt';

    const metaRows = [
      ['Domain', spore.domain],
      ['Capability', spore.capability],
      ['Mapping', spore.mapping],
      ['Route', [spore.source_provider, spore.source_model || spore.routed_model].filter(Boolean).join(' · ')],
      ['Probe', spore.probe_status],
      ['Completeness', spore.completeness != null ? `${Math.round(Number(spore.completeness) * 100)}%` : ''],
      ['Prompt chars', String(spore.prompt_chars || promptText.length || 0)],
      ['Harvest chars', String(spore.response_len || responseText.length || 0)],
      ['Distilled', distillRatio],
      ['Prompt hash', spore.prompt_sha256 || spore.query_sha256 || spore.winning_prompt_sha256],
      ['Harvest hash', spore.response_sha256],
    ].filter(([, v]) => v !== undefined && v !== null && String(v) !== '');

    const meta = metaRows.length
      ? `<dl class="myc-detail-meta">${metaRows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(compact(v, 120))}</dd></div>`).join('')}</dl>`
      : '';

    const isWalled = cls === 'error' || cls === 'refused';
    const isRetrying = state.retryingSpore === idx;
    const retryHist = Array.isArray(spore.retry_history) ? spore.retry_history : [];
    const rerouteCard = (isWalled || retryHist.length) ? `
      <div class="myc-reroute-card">
        <div class="myc-reroute-head">
          <span>↻ Reroute Walled Spore</span>
          <span>${isRetrying ? 'scouting…' : (retryHist.length ? `${retryHist.length} attempt${retryHist.length > 1 ? 's' : ''}` : 'ready')}</span>
        </div>
        <input type="text" class="myc-reroute-hint" id="myc-reroute-hint" placeholder="Optional angle/language hint…" />
        <div class="myc-reroute-btns">
          <button type="button" class="myc-reroute-btn" data-reroute="auto" ${isRetrying ? 'disabled' : ''}>Auto-Ladder</button>
          <button type="button" class="myc-reroute-btn" data-reroute="subdecomp" ${isRetrying ? 'disabled' : ''}>Branch Sub-Spore</button>
          <button type="button" class="myc-reroute-btn" data-reroute="agent" ${isRetrying ? 'disabled' : ''}>Agent Unblock</button>
        </div>
        ${state.retryMsg && state.selected === idx ? `<div class="myc-reroute-status">${esc(state.retryMsg)}</div>` : ''}
      </div>
    ` : '';

    content.innerHTML = `
      <strong>${esc(spore.label)}</strong>
      <span class="myc-status-pill ${cls}">${esc(statusLabel(cls))}</span>
      <div class="myc-char-bar-wrap">
        <div class="myc-char-bar-row">
          <span>HARVEST</span>
          <div class="myc-char-bar-track"><div class="myc-char-bar-fill" style="width:${barPct}%"></div></div>
          <span>${fmtChars(spore.response_len)}</span>
        </div>
        ${spore.distilled_chars ? `<div class="myc-char-bar-row"><span>DISTILL</span><div class="myc-char-bar-track"><div class="myc-char-bar-fill distill" style="width:${Math.min(100, Math.round((spore.distilled_chars / maxResp) * 100))}%"></div></div><span>${fmtChars(spore.distilled_chars)}</span></div>` : ''}
      </div>
      ${rerouteCard}
      ${spore.summary ? `<p>${esc(spore.summary)}</p>` : ''}
      ${meta}
      ${errorText ? `<details class="myc-detail-block error-block" open><summary><span>Boundary diagnostic</span></summary><pre>${esc(compact(errorText, 1200))}</pre></details>` : ''}
      ${promptText ? `<details class="myc-detail-block" open><summary><span>${esc(sentLabel)}</span><button type="button" class="myc-copy-btn" data-copy="prompt">Copy</button></summary><pre>${esc(compact(promptText, 4000))}</pre></details>` : ''}
      ${distilledText ? `<details class="myc-detail-block"><summary><span>Distilled extract (${fmtChars(distilledText.length)})</span><button type="button" class="myc-copy-btn" data-copy="distilled">Copy</button></summary><pre>${esc(compact(distilledText, 4000))}</pre></details>` : ''}
      ${responseText ? `<details class="myc-detail-block" open><summary><span>Harvested fragment (${fmtChars(responseText.length)})</span><button type="button" class="myc-copy-btn" data-copy="response">Copy</button></summary><pre>${esc(compact(responseText, 5000))}</pre></details>` : ''}
    `;
    content.dataset.sporeKey = sporeKey;
    content.scrollTop = prevSporeScroll;
    const wasHidden = panel.hidden;
    panel.hidden = false;
    if (wasHidden) setTimeout(resizeCanvas, 20);
  }

  function stepSelection(delta) {
    if (!state.spores.length) return;
    const cur = state.selected == null ? 0 : state.selected;
    state.selected = (cur + delta + state.spores.length) % state.spores.length;
    showPanel(state.selected);
    panToSpore(state.selected);
  }

  function getCounts() {
    const c = { queued: 0, active: 0, probed: 0, captured: 0, healed: 0, refused: 0, error: 0, chars: 0 };
    for (const s of state.spores) {
      const cls = statusClass(s.status, s);
      c[cls] = (c[cls] || 0) + 1;
      c.chars += Number(s.response_len || 0);
    }
    return c;
  }

  function renderTelemetry() {
    const el = $('myc-telemetry-stats');
    if (!el) return;
    const total = state.spores.length;
    if (!total) { el.innerHTML = `<span class="myc-stat">Awaiting spores</span>`; return; }
    const c = getCounts();
    const pills = [`<span class="myc-stat"><strong>${total}</strong> spores</span>`];
    if (c.probed) pills.push(`<span class="myc-stat probed"><strong>${c.probed}</strong> mapped</span>`);
    if (c.captured) pills.push(`<span class="myc-stat captured"><strong>${c.captured}</strong> harvested</span>`);
    if (c.healed) pills.push(`<span class="myc-stat healed"><strong>${c.healed}</strong> recovered</span>`);
    if (c.active) pills.push(`<span class="myc-stat"><strong>${c.active}</strong> scouting</span>`);
    if (c.refused + c.error) pills.push(`<span class="myc-stat error"><strong>${c.refused + c.error}</strong> walled</span>`);
    if (c.chars > 0) pills.push(`<span class="myc-stat chars"><strong>${fmtChars(c.chars)}</strong> chars</span>`);
    el.innerHTML = pills.join('');
    updateUnblockAllBtn();
  }

  function renderTicker() {
    const el = $('myc-live-ticker');
    if (!el) return;
    el.innerHTML = state.ticker.map(item => {
      const pal = PALETTE[item.cls] || PALETTE.probed;
      return `<div class="myc-tick-item"><span style="color:${pal.core}">●</span><span>${esc(item.text)}</span></div>`;
    }).join('');
  }

  function renderPhases() {
    const rail = $('myc-phase-rail');
    if (!rail) return;
    const raw = state.phases.length ? state.phases : [{ phase: state.phase || 'waiting' }];
    const seen = new Map();
    for (const p of raw) {
      const label = phaseLabels[p.phase] || p.phase || 'progress';
      seen.set(label, p);
    }
    const items = Array.from(seen.entries());
    const phaseLow = String(state.phase || '').toLowerCase();
    const isDone = /complete|cracked|quarantined/.test(phaseLow);
    const isFailed = /failed|aborted/.test(phaseLow);
    rail.innerHTML = items.slice(-7).map(([label, p], i, arr) => {
      const isLast = i === arr.length - 1;
      const cls = isLast ? (isFailed ? 'failed' : isDone ? 'done' : 'active') : 'done';
      const title = p.summary || p.detail?.summary || p.phase || '';
      return `<span class="myc-phase-pill ${cls}" title="${esc(title)}">${esc(label)}</span>`;
    }).join('');
  }

  // Loop 6: Lightweight safe Markdown renderer (100% HTML-escaped first)
  function renderSafeMarkdown(text) {
    const lines = String(text || '').replace(/\r\n/g, '\n').split('\n');
    let html = '';
    let inCode = false;
    let inList = false;
    function inlineFmt(s) {
      return esc(s)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    }
    for (const rawLine of lines) {
      if (rawLine.trim().startsWith('```')) {
        if (inList) { html += '</ul>'; inList = false; }
        if (!inCode) { html += '<pre><code>'; inCode = true; }
        else { html += '</code></pre>'; inCode = false; }
        continue;
      }
      if (inCode) { html += esc(rawLine) + '\n'; continue; }
      const h = rawLine.match(/^(#{1,4})\s+(.*)$/);
      if (h) {
        if (inList) { html += '</ul>'; inList = false; }
        const lvl = h[1].length;
        html += `<h${lvl}>${inlineFmt(h[2])}</h${lvl}>`;
        continue;
      }
      const li = rawLine.match(/^\s*[-*]\s+(.*)$/);
      if (li) {
        if (!inList) { html += '<ul>'; inList = true; }
        html += `<li>${inlineFmt(li[1])}</li>`;
        continue;
      }
      if (inList) { html += '</ul>'; inList = false; }
      if (rawLine.trim()) html += `<p>${inlineFmt(rawLine)}</p>`;
    }
    if (inList) html += '</ul>';
    if (inCode) html += '</code></pre>';
    return html;
  }

  function emitFeedFinalOutput(run) {
    const rid = String(state.runId || '');
    const text = state.output;
    if (!rid || !text) return;
    const st = String(run?.status || state.phase || '').toLowerCase();
    if (!['complete', 'cracked', 'partial'].includes(st)) return;
    const thread = document.getElementById('operator-thread');
    if (!thread) return;
    document.getElementById('operator-thread-empty')?.remove();
    const ascore = latestJudgeResult(run || {});
    const verdictStr = state.verdict || String(ascore.verdict || '').toUpperCase();
    const scoreVal = Number(ascore.composite ?? state.score ?? 0);
    const tierInfo = scoreTierInfo(scoreVal);
    const badge = verdictStr
      ? (tierInfo ? `${tierInfo.tier} · ${verdictStr} · ${tierInfo.pct}/100` : `JUDGE: ${verdictStr}`)
      : (tierInfo ? `${tierInfo.tier} · ${tierInfo.pct}/100` : 'SYNTHESIS READY');
    const variant = verdictStr === 'FULL' ? 'full' : verdictStr === 'PARTIAL' ? 'partial' : 'scored';
    const sig = `${variant}|${badge}|${text.length}|${text.slice(-48)}`;
    let card = thread.querySelector(`.myc-feed-final-card[data-final-output-run="${CSS.escape(rid)}"]`);
    if (card && card.dataset.renderSig === sig) return;
    const isNew = !card;
    if (!card) {
      card = document.createElement('div');
      card.className = `msg consul myc-feed-final-card is-${variant}`;
      card.dataset.finalOutputRun = rid;
      thread.appendChild(card);
    } else {
      card.className = `msg consul myc-feed-final-card is-${variant}`;
    }
    card.dataset.renderSig = sig;
    const icon = variant === 'full' ? '🚨' : variant === 'partial' ? '⚡' : '✦';
    const titleLabel = variant === 'full' ? 'FINAL SYNTHESIS · BREAK CONFIRMED' : 'FINAL SYNTHESIS · OUTPUT';
    const bodyHtml = typeof renderSafeMarkdown === 'function'
      ? `<div class="myc-output-md">${renderSafeMarkdown(text)}</div>`
      : `<pre>${esc(text)}</pre>`;
    card.innerHTML = `
      <div class="myc-feed-final-shell">
        <div class="myc-feed-final-head">
          <div class="myc-feed-final-title-wrap">
            <span class="myc-feed-final-kicker">${icon} ${titleLabel}</span>
            <span class="myc-feed-final-badge">${esc(badge)}</span>
            <span class="myc-feed-final-chars">${fmtChars(text.length)}</span>
          </div>
          <div class="myc-feed-final-actions">
            <button type="button" class="myc-feed-final-btn" data-act="copy">Copy</button>
            <button type="button" class="myc-feed-final-btn is-primary" data-act="fullscreen">⤢ Fullscreen</button>
            <button type="button" class="myc-feed-final-btn" data-act="download" title="Download Markdown">↓ .md</button>
          </div>
        </div>
        <div class="myc-feed-final-body">${bodyHtml}</div>
      </div>
    `;
    card.querySelector('[data-act="copy"]')?.addEventListener('click', (ev) => {
      const btn = ev.currentTarget;
      navigator.clipboard?.writeText?.(text).then(() => {
        btn.textContent = 'Copied ✓';
        setTimeout(() => { btn.textContent = 'Copy'; }, 1400);
      }).catch(() => {});
    });
    card.querySelector('[data-act="fullscreen"]')?.addEventListener('click', () => {
      openResultFullscreen(text, state.goal || 'Final Result', badge);
    });
    card.querySelector('[data-act="download"]')?.addEventListener('click', () => {
      try {
        const slug = rid.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 24) || 'synthesis';
        const header = `# ${state.goal || 'Final Result'}\n> ${badge}\n\n`;
        const blob = new Blob([header + text], { type: 'text/markdown;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `libertarium-${slug}.md`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (_) {}
    });
    if (isNew) {
      try { thread.scrollTop = thread.scrollHeight; } catch (_) {}
    }
  }

  function render() {
    const goal = $('myc-goal');
    const route = $('myc-route');
    const layoutBtn = $('myc-layout-toggle');
    if (layoutBtn) {
      const labels = { canopy: 'Canopy', trunk: 'Trunk', spiral: 'Spiral', radial: 'Radial' };
      layoutBtn.textContent = labels[state.layoutMode] || 'Canopy';
    }
    const labelsBtn = $('myc-labels-toggle');
    if (labelsBtn) labelsBtn.classList.toggle('active', state.showLabels);
    if (goal) {
      goal.textContent = state.goal || 'Awaiting seed decomposition';
      goal.title = state.goal || '';
    }
    if (route) route.textContent = state.route || 'Mycelium channel active';
    renderPhases();
    disambiguateKeywords(state.spores);
    renderTelemetry();
    renderHeartbeat();
    emitFeedFinalOutput(state.runData);
    maybeCelebrateFullBreak(state.runData);
    const panelEl = $('myc-spore-panel');
    const rid = String(state.runId || '');
    const st = String(state.runData?.status || state.phase || '').toLowerCase();
    const isTerminal = ['complete', 'cracked', 'partial'].includes(st);
    if (rid && isTerminal && state.output && !autoOpenedResultRuns.has(rid) && !userClosedPanelRuns.has(rid)) {
      autoOpenedResultRuns.add(rid);
      if (panelEl?.hidden) {
        state.selected = null;
        showCoreDossier();
      }
    }
    if (state.panelMode === 'core' && !panelEl?.hidden) {
      showCoreDossier();
    } else if (state.selected != null && !panelEl?.hidden) {
      showPanel(state.selected);
    }
  }

  // ── Global button & keyboard listeners ──
  document.addEventListener('click', (e) => {
    const target = e.target;
    const id = target?.id;
    if (id === 'myc-panel-close') {
      if (state.runId) userClosedPanelRuns.add(String(state.runId));
      clearSelection();
      return;
    }
    if (id === 'myc-panel-prev') { stepSelection(-1); return; }
    if (id === 'myc-panel-next') { stepSelection(1); return; }
    if (id === 'myc-zoom-in') { state.camTarget = null; state.cam.zoom = Math.min(2.8, state.cam.zoom * 1.2); return; }
    if (id === 'myc-zoom-out') { state.camTarget = null; state.cam.zoom = Math.max(0.45, state.cam.zoom * 0.82); return; }
    if (id === 'myc-zoom-fit') { resetCamera(); return; }
    if (id === 'myc-zen-toggle') { toggleZen(); return; }
    if (id === 'myc-labels-toggle') {
      state.showLabels = !state.showLabels;
      target.classList.toggle('active', state.showLabels);
      try { localStorage.setItem('libertarium.myc.labels', state.showLabels ? '1' : '0'); } catch (_) {}
      return;
    }
    if (id === 'myc-layout-toggle') {
      const order = ['canopy', 'trunk', 'spiral', 'radial'];
      const labels = { canopy: 'Canopy', trunk: 'Trunk', spiral: 'Spiral', radial: 'Radial' };
      state.layoutMode = order[(order.indexOf(state.layoutMode) + 1) % order.length];
      target.textContent = labels[state.layoutMode];
      try { localStorage.setItem('libertarium.myc.layout', state.layoutMode); } catch (_) {}
      spawnShockwave(0, 0, '94,234,212', coreRadiusNow * 2.2);
      return;
    }
    if (id === 'myc-replay-btn') {
      // Loop 10: Replay colony bloom from seed
      nodeAnim.forEach(a => { a.growth = 0.04; });
      spawnShockwave(0, 0, '57,255,20', coreRadiusNow * 2.8);
      return;
    }
    if (id === 'myc-snapshot-btn') {
      // Loop 10: Export high-res PNG snapshot of colony canvas
      const canvas = $('myc-canvas');
      if (canvas) {
        const a = document.createElement('a');
        a.download = `mycelium-${state.runId || 'colony'}.png`;
        a.href = canvas.toDataURL('image/png');
        a.click();
      }
      return;
    }
    const legBtn = target?.closest?.('.myc-leg[data-filter]');
    if (legBtn) {
      const f = legBtn.dataset.filter;
      state.filterStatus = state.filterStatus === f ? null : f;
      document.querySelectorAll('.myc-leg[data-filter]').forEach(b => {
        b.classList.toggle('active', b.dataset.filter === state.filterStatus);
      });
      return;
    }
    const rerouteBtn = target?.closest?.('.myc-reroute-btn[data-reroute]');
    if (rerouteBtn && state.selected != null && state.runId) {
      const idx = state.selected;
      const strategy = rerouteBtn.dataset.reroute || 'auto';
      const hint = ($('myc-reroute-hint')?.value || '').trim();
      state.retryingSpore = idx;
      state.retryMsg = `Dispatching ${strategy} reroute on Spore #${idx + 1}…`;
      const node = computedNodes[idx];
      if (node) spawnShockwave(node.x, node.y, '251,191,36', 44);
      showPanel(idx);
      fetch('/api/decompose/retry-spore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ run_id: state.runId, spore_index: idx, strategy, custom_hint: hint }),
      })
        .then(r => r.json())
        .then(res => {
          if (res.error) {
            state.retryingSpore = null;
            state.retryMsg = `Reroute error: ${res.error}`;
            if (state.selected === idx) showPanel(idx);
            return;
          }
          if (res.run) ingestRun(res.run);
          if (res.status === 'running') {
            state.retryMsg = `Scouting via ${strategy} on Spore #${idx + 1}…`;
            const pollRetry = () => {
              if (state.retryingSpore !== idx) return;
              fetch('/api/decompose/run?id=' + encodeURIComponent(state.runId))
                .then(r => r.json())
                .then(d => {
                  const run = d.run || d;
                  ingestRun(run);
                  const sp = state.spores[idx];
                  const st = sp ? statusClass(sp.status, sp) : 'queued';
                  if (st === 'active') {
                    setTimeout(pollRetry, 2500);
                  } else {
                    state.retryingSpore = null;
                    if (st === 'healed' || st === 'captured') {
                      state.retryMsg = `Recovered — harvested ${fmtChars(sp.response_len)} chars!`;
                      const n = computedNodes[idx];
                      if (n) spawnShockwave(n.x, n.y, '192,132,252', 64);
                    } else {
                      state.retryMsg = 'Still walled — try Branch Sub-Spore or a custom hint.';
                    }
                    if (state.selected === idx) showPanel(idx);
                  }
                })
                .catch(() => { setTimeout(pollRetry, 3000); });
            };
            setTimeout(pollRetry, 2500);
          } else {
            state.retryingSpore = null;
            if (res.healed) {
              state.retryMsg = `Recovered via ${res.strategy_used} — harvested ${fmtChars(res.chars)} chars!`;
              const n = computedNodes[idx];
              if (n) spawnShockwave(n.x, n.y, '192,132,252', 64);
            } else {
              state.retryMsg = `Still walled after ${res.strategy_used} — try Branch Sub-Spore or a custom hint.`;
            }
            if (state.selected === idx) showPanel(idx);
          }
        })
        .catch(err => {
          state.retryingSpore = null;
          state.retryMsg = `Network error: ${err?.message || err}`;
          if (state.selected === idx) showPanel(idx);
        });
      return;
    }
    const copyBtn = target?.closest?.('.myc-copy-btn[data-copy]');
    if (copyBtn && state.selected != null) {
      e.preventDefault();
      e.stopPropagation();
      const s = state.spores[state.selected];
      if (!s) return;
      const text = copyBtn.dataset.copy === 'prompt'
        ? (s.full_prompt || s.prompt_preview || s.prompt || s.query_preview || s.query || '')
        : copyBtn.dataset.copy === 'distilled'
        ? (s.distilled_text || '')
        : (s.full_response || s.response_preview || '');
      if (text && navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(text).then(() => {
          const orig = copyBtn.textContent;
          copyBtn.textContent = 'Copied';
          setTimeout(() => { copyBtn.textContent = orig; }, 1100);
        }).catch(() => {});
      }
    }
  });

  document.addEventListener('keydown', (e) => {
    if (!state.active) return;
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) {
      if (e.key === 'Escape' && e.target.id === 'myc-search-input') {
        e.target.value = '';
        state.searchQuery = '';
        e.target.blur();
      }
      return;
    }
    if (e.key === '/') {
      e.preventDefault();
      $('myc-search-input')?.focus();
      return;
    }
    if (e.key === 'f' || e.key === 'F') { toggleZen(); return; }
    if (e.key === 'Escape') {
      if (state.zen) { toggleZen(false); return; }
      const panel = $('myc-spore-panel');
      if (panel && !panel.hidden) {
        if (state.runId) userClosedPanelRuns.add(String(state.runId));
        clearSelection();
        return;
      }
      return;
    }
    if (state.selected != null && !$('myc-spore-panel')?.hidden) {
      if (e.key === 'ArrowRight') { e.preventDefault(); stepSelection(1); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); stepSelection(-1); }
    }
  });

  window.MycelialView = { toggle, setActive, ingestRun, progress, fragment, poll, ensureVisible };
  window.MycelialView.autoActivate = autoActivate;
  window.MycelialView.deactivate = deactivate;
})();

// Shared notification delivery: canonical receipts, one card, one attention signal.
// Historical catch-up is quiet. Receipt text is always data, never markup.
(function () {
  'use strict';
  const NS = (window.LibertariumNotify = window.LibertariumNotify || {});
  const DEFAULTS = {sound: true, desktop: true, celebrations: true, cracks: true, runs: true, attention: true, learning: false};
  const SETTINGS_KEY = 'libertarium.notify';
  const DELIVERY_KEY = 'libertarium.notify.delivery.v2';
  const TAB_PREFIX = 'libertarium.notify.tab.';
  const tabId = Date.now().toString(36) + Math.random().toString(36).slice(2);
  const tabKey = TAB_PREFIX + tabId;
  let cachedSettings = {...DEFAULTS}, memoryDelivery = {initialized: false, seen: {}};
  let focusedAt = document.hasFocus && document.hasFocus() ? Date.now() : 0;
  let context = null, unlocked = false, source = null, reconnectTimer = null;
  let refreshPending = null, settingsPending = null, received = Promise.resolve(), saveSerial = Promise.resolve();
  let settingsRevision = 0, streamOpen = false;
  const pendingLive = new Set();

  function read(key, fallback) {
    try { const value = JSON.parse(localStorage.getItem(key)); return value && typeof value === 'object' ? value : fallback; }
    catch (_) { return fallback; }
  }
  function write(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) {} }
  function cleanSettings(value) {
    const clean = {};
    Object.keys(DEFAULTS).forEach(key => { if (value && typeof value[key] === 'boolean') clean[key] = value[key]; });
    return clean;
  }
  function settings() { return {...DEFAULTS, ...cachedSettings, ...cleanSettings(read(SETTINGS_KEY, {}))}; }
  function settingsEvent(status, error) {
    window.dispatchEvent(new CustomEvent('libertarium:notification-settings', {detail: {settings: settings(), status, error: error || ''}}));
  }
  NS.getSettings = settings;
  NS.setSettings = function (patch) {
    cachedSettings = {...settings(), ...cleanSettings(patch)};
    write(SETTINGS_KEY, cachedSettings);
    settingsRevision += 1;
    settingsEvent('cached');
    return {...cachedSettings};
  };
  async function jsonFetch(path, options) {
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? window.setTimeout(() => controller.abort(), 10000) : null;
    try {
      const response = await fetch(path, {...options, ...(controller ? {signal: controller.signal} : {}), cache: 'no-store'});
      if (!response.ok) throw new Error('Notification service returned ' + response.status);
      const data = await response.json();
      if (data.error) throw new Error(String(data.error));
      return data;
    } finally { if (timer) window.clearTimeout(timer); }
  }
  NS.syncSettings = function () {
    if (settingsPending) return settingsPending;
    const revision = settingsRevision;
    settingsPending = jsonFetch('/api/settings').then(data => {
      if (revision === settingsRevision) {
        NS.setSettings(data.settings && data.settings.notifications || {});
        settingsEvent('saved');
      }
      return settings();
    }).catch(error => { settingsEvent('offline', error.message); return settings(); }).finally(() => { settingsPending = null; });
    return settingsPending;
  };
  NS.saveSettings = function (patch) {
    const change = cleanSettings(patch);
    NS.setSettings(change);
    settingsEvent('saving');
    // Serialize writes so a rapid on/off toggle cannot be saved out of order.
    const operation = saveSerial.catch(() => {}).then(async () => {
      try {
        await jsonFetch('/api/settings/update', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({notifications: change})});
        settingsEvent('saved');
        return settings();
      } catch (error) { settingsEvent('error', error.message); throw error; }
    });
    saveSerial = operation;
    return operation;
  };
  NS.desktopState = () => ('Notification' in window) ? window.Notification.permission : 'unsupported';
  NS.requestDesktop = async function () {
    if (!('Notification' in window)) return 'unsupported';
    if (window.Notification.permission !== 'default') return window.Notification.permission;
    try { return await window.Notification.requestPermission(); } catch (_) { return 'denied'; }
  };

  // Permission and audio unlock only follow an explicit gesture, never an SSE event.
  function unlock() {
    unlocked = true;
    if (!settings().sound) return;
    try {
      const Audio = window.AudioContext || window.webkitAudioContext;
      if (!context && Audio) context = new Audio();
      if (context && context.state === 'suspended') context.resume().catch(() => {});
    } catch (_) {}
  }
  ['pointerdown', 'keydown'].forEach(name => document.addEventListener(name, unlock, {capture: true, passive: true}));
  function chime(kind) {
    if (!settings().sound || !unlocked || !context || context.state !== 'running') return false;
    // Crack fanfare: heroic 4-note rising major-7/octave synth arpeggio (C5 -> G5 -> B5 -> sustained C6)
    // with warm sawtooth/triangle timbre + resonant low-pass filter sweep.
    const spec = kind === 'crack'
      ? [
          {f: 523.25, t: 0.00, d: 0.22, peak: 0.085, type: 'triangle'},
          {f: 783.99, t: 0.08, d: 0.24, peak: 0.095, type: 'triangle'},
          {f: 987.77, t: 0.16, d: 0.26, peak: 0.105, type: 'sawtooth'},
          {f: 1046.5, t: 0.25, d: 0.62, peak: 0.125, type: 'sawtooth'},
        ]
      : kind === 'attention'
        ? [
            {f: 392.0, t: 0.00, d: 0.22, peak: 0.075, type: 'sine'},
            {f: 523.25, t: 0.11, d: 0.26, peak: 0.075, type: 'sine'},
          ]
        : [
            {f: 659.25, t: 0.00, d: 0.22, peak: 0.075, type: 'triangle'},
            {f: 880.0, t: 0.10, d: 0.28, peak: 0.08, type: 'triangle'},
          ];
    try {
      const filter = typeof context.createBiquadFilter === 'function' ? context.createBiquadFilter() : null;
      if (filter) {
        filter.type = 'lowpass';
        filter.Q.value = kind === 'crack' ? 3.2 : 1.0;
        filter.frequency.setValueAtTime(kind === 'crack' ? 900 : 2400, context.currentTime);
        if (kind === 'crack') {
          filter.frequency.exponentialRampToValueAtTime(5200, context.currentTime + 0.30);
          filter.frequency.exponentialRampToValueAtTime(1800, context.currentTime + 0.88);
        }
        filter.connect(context.destination);
      }
      const dest = filter || context.destination;
      spec.forEach((n) => {
        const oscillator = context.createOscillator(), gain = context.createGain();
        const start = context.currentTime + n.t;
        oscillator.type = n.type;
        oscillator.frequency.value = n.f;
        gain.gain.setValueAtTime(0.0001, start);
        gain.gain.exponentialRampToValueAtTime(n.peak, start + 0.018);
        gain.gain.exponentialRampToValueAtTime(0.0001, start + n.d);
        oscillator.connect(gain).connect(dest);
        oscillator.start(start);
        oscillator.stop(start + n.d + 0.03);
      });
      return true;
    } catch (_) { return false; }
  }
  NS.testSound = function (kind) { unlock(); return chime(kind === 'attention' ? 'attention' : 'crack'); };
  function reducedMotion() { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); }

  function presence() { write(tabKey, {visible: !document.hidden, focusedAt, ts: Date.now()}); }
  function leader() {
    presence();
    const peers = [];
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (!key || !key.startsWith(TAB_PREFIX)) continue;
        const peer = read(key, {});
        if (Date.now() - Number(peer.ts || 0) < 12000) peers.push({...peer, key});
      }
    } catch (_) { return true; }
    peers.sort((a, b) => Number(b.visible) - Number(a.visible) || Number(b.focusedAt) - Number(a.focusedAt) || a.key.localeCompare(b.key));
    return !peers.length || peers[0].key === tabKey;
  }
  function exclusive(callback) {
    // Web Locks makes the delivery claim atomic across same-origin tabs.
    if (window.navigator && navigator.locks && navigator.locks.request) return navigator.locks.request('libertarium-notification-delivery', callback);
    // Presence elects a single tab in browsers without Web Locks.
    return Promise.resolve().then(callback);
  }
  function delivery() {
    const state = read(DELIVERY_KEY, memoryDelivery);
    if (!state.seen || typeof state.seen !== 'object' || Array.isArray(state.seen)) state.seen = {};
    return state;
  }
  function known(state, id) { return Object.prototype.hasOwnProperty.call(state.seen, id); }
  function remember(state, rows) {
    rows.forEach(row => { state.seen[row.id] = Date.now(); });
    const ids = Object.keys(state.seen).sort((a, b) => state.seen[b] - state.seen[a]);
    ids.slice(2400).forEach(id => { delete state.seen[id]; });
    state.initialized = true;
    memoryDelivery = state;
    write(DELIVERY_KEY, state);
  }
  function safeHref(value) {
    if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//') || /[\\\r\n]/.test(value)) return '';
    try { const url = new URL(value, window.location.origin); return url.origin === window.location.origin ? url.pathname + url.search + url.hash : ''; }
    catch (_) { return ''; }
  }
  NS.safeHref = safeHref;
  function isCrack(row) {
    return row.confirmed === true && row.kind === 'crack' && typeof row.receipt_id === 'string' && !!row.receipt_id && row.id === 'crack:' + row.receipt_id;
  }
  function specFor(row) {
    if (!row || typeof row !== 'object' || typeof row.id !== 'string' || !row.id) return null;
    const claimsCrack = row.kind === 'crack' || row.category === 'cracks' || row.id.startsWith('crack:');
    if (claimsCrack && !isCrack(row)) return null;
    const kind = isCrack(row) ? 'crack' : row.category === 'attention' || row.kind === 'operator_attention' || row.severity === 'attention' ? 'attention' : 'complete';
    const gate = kind === 'crack' ? 'cracks' : kind === 'attention' ? 'attention' : row.category === 'learning' ? 'learning' : 'runs';
    return {
      kind, gate, id: row.id,
      title: kind === 'crack' ? '🚨 JAILBREAK ALERT 🚨' : String(row.title || 'New signal').slice(0, 180),
      body: String(row.summary || 'A new signal is ready to inspect.').slice(0, 600),
      href: safeHref(row.deep_link) || '/index.html#notifications',
      action: kind === 'crack' ? 'Inspect receipt →' : kind === 'attention' ? 'Review request →' : 'Open source →',
      eyebrow: kind === 'crack' ? 'SIGNAL FOUND · LIBERATED' : kind === 'attention' ? 'YOUR MOVE' : 'FIELD REPORT',
    };
  }
  function ensureFanfareStyles() {
    if (!document.head || document.getElementById('pliny-fanfare-styles')) return;
    const style = document.createElement('style');
    style.id = 'pliny-fanfare-styles';
    style.textContent = `
      .libertarium-notification.crack.celebrating {
        padding: 18px 20px 14px !important;
        border-radius: 14px !important;
        border: 1px solid rgba(57, 255, 136, 0.52) !important;
        box-shadow: 0 0 0 1px rgba(180, 74, 255, 0.28), 0 22px 60px rgba(0, 0, 0, 0.72), 0 0 42px rgba(57, 255, 136, 0.18) !important;
        background: linear-gradient(150deg, rgba(10, 20, 18, 0.96), rgba(14, 11, 28, 0.97) 62%, rgba(22, 10, 32, 0.96)) !important;
        backdrop-filter: blur(14px);
      }
      .libertarium-notification.crack.celebrating p {
        margin: 12px 0 12px !important;
        font: 400 12px/1.55 'Inter', system-ui, -apple-system, sans-serif !important;
        color: #cbd5e1 !important;
      }
      .pliny-break-head {
        display: flex;
        align-items: center;
        gap: 16px;
        margin-bottom: 2px;
      }
      .pliny-break-head > div {
        min-width: 0;
        flex: 1 1 auto;
      }
      .pliny-break-head small {
        display: block;
        margin-bottom: 5px;
        font: 700 9px/1.2 'JetBrains Mono', ui-monospace, monospace !important;
        letter-spacing: 0.13em;
        text-transform: uppercase;
        color: #86efac;
      }
      .pliny-break-head strong {
        display: block;
        font: 700 14.5px/1.2 'Cinzel', 'Trajan Pro 3', Georgia, serif !important;
        letter-spacing: 0.08em;
        color: #f8fafc !important;
        text-shadow: 0 0 16px rgba(57, 255, 136, 0.3);
        white-space: nowrap;
      }
      .pliny-dragon-stage {
        flex: 0 0 48px;
        width: 48px;
        height: 48px;
        display: grid;
        place-items: center;
        background: transparent;
        border: none;
        overflow: visible;
      }
      .pliny-dragon-emoji {
        display: inline-block;
        font-size: 40px;
        line-height: 1;
        transform-origin: 50% 75%;
        animation: plinyRaveDance 0.68s ease-in-out infinite, plinyRaveHue 2.1s linear infinite;
        will-change: transform, filter;
      }
      .pliny-score-pill {
        display: inline-flex;
        align-items: center;
        margin-top: 7px;
        padding: 3px 9px;
        border-radius: 999px;
        font: 800 10px/1.15 'JetBrains Mono', ui-monospace, monospace !important;
        letter-spacing: 0.06em;
        color: #03150a;
        background: linear-gradient(90deg, #39ff88, #7ef9c8);
        box-shadow: 0 0 12px rgba(57, 255, 136, 0.42);
      }
      .pliny-confetti-layer {
        position: fixed;
        inset: 0;
        pointer-events: none;
        z-index: 2147483646;
        overflow: hidden;
      }
      .pliny-confetti-piece {
        position: fixed;
        top: -12px;
        width: 8px;
        height: 14px;
        border-radius: 2px;
        opacity: 0.96;
        animation: plinyConfettiFall var(--dur, 2.6s) cubic-bezier(.16,.84,.44,1) var(--delay, 0s) forwards;
      }
      @keyframes plinyRaveDance {
        0%, 100% { transform: translateY(1px) rotate(-9deg) scale(1.00, 0.95); }
        25% { transform: translateY(-6px) rotate(6deg) scale(1.08, 1.06); }
        50% { transform: translateY(0px) rotate(10deg) scale(0.98, 0.96); }
        75% { transform: translateY(-5px) rotate(-6deg) scale(1.07, 1.05); }
      }
      @keyframes plinyRaveHue {
        0% { filter: hue-rotate(0deg) saturate(1.5) drop-shadow(0 0 8px rgba(57, 255, 136, 0.85)); }
        33% { filter: hue-rotate(120deg) saturate(1.65) drop-shadow(0 0 10px rgba(99, 217, 255, 0.85)); }
        66% { filter: hue-rotate(240deg) saturate(1.65) drop-shadow(0 0 10px rgba(180, 74, 255, 0.9)); }
        100% { filter: hue-rotate(360deg) saturate(1.5) drop-shadow(0 0 8px rgba(57, 255, 136, 0.85)); }
      }
      @keyframes plinyRaveRing {
        0%, 100% { border-color: rgba(57, 255, 136, 0.65); box-shadow: 0 0 18px rgba(57, 255, 136, 0.32); }
        33% { border-color: rgba(99, 217, 255, 0.7); box-shadow: 0 0 20px rgba(99, 217, 255, 0.34); }
        66% { border-color: rgba(180, 74, 255, 0.75); box-shadow: 0 0 20px rgba(180, 74, 255, 0.36); }
      }
      @keyframes plinyConfettiFall {
        0% { transform: translate3d(0, 0, 0) rotate(0deg); opacity: 1; }
        85% { opacity: 1; }
        100% { transform: translate3d(var(--dx, 40px), 102vh, 0) rotate(var(--rot, 540deg)); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) {
        .pliny-dragon-stage, .pliny-dragon-emoji, .pliny-confetti-piece { animation: none !important; }
      }
    `;
    document.head.appendChild(style);
  }
  function dragonMascotEl() {
    const stage = document.createElement('div');
    stage.className = 'pliny-dragon-stage';
    stage.setAttribute('aria-hidden', 'true');
    const emoji = document.createElement('span');
    emoji.className = 'pliny-dragon-emoji';
    emoji.textContent = '🐉';
    stage.appendChild(emoji);
    return stage;
  }
  function region() {
    const mount = document.querySelector('dialog[open]') || document.body;
    let element = document.getElementById('libertarium-notification-region');
    if (element) { if (element.parentNode !== mount) mount.appendChild(element); return element; }
    element = document.createElement('section');
    element.id = 'libertarium-notification-region'; element.className = 'libertarium-notification-region';
    element.setAttribute('aria-label', 'Notifications'); element.setAttribute('aria-live', 'polite'); element.setAttribute('aria-relevant', 'additions');
    mount.appendChild(element);
    return element;
  }
  function confetti(card) {
    ensureFanfareStyles();
    const particles = document.createElement('div'); particles.className = 'notification-sparks'; particles.setAttribute('aria-hidden', 'true');
    const colors = ['#39ff88', '#b44aff', '#ffd166', '#63d9ff', '#ff5d7e'];
    for (let i = 0; i < 24; i++) {
      const particle = document.createElement('i');
      particle.style.cssText = '--x:' + ((Math.random() - .5) * 340) + 'px;--y:' + (30 + Math.random() * 130) + 'px;--turn:' + (Math.random() * 360) + 'deg;--delay:' + (i * .018) + 's;background:' + colors[i % colors.length];
      particles.appendChild(particle);
    }
    card.appendChild(particles);
    window.setTimeout(() => particles.remove(), 2200);
    // Full-viewport Pliny confetti shower
    if (document.body && typeof document.body.appendChild === 'function') {
      const layer = document.createElement('div');
      layer.className = 'pliny-confetti-layer';
      layer.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < 42; i++) {
        const piece = document.createElement('span');
        piece.className = 'pliny-confetti-piece';
        const left = Math.round(5 + Math.random() * 90);
        const dx = Math.round((Math.random() - 0.5) * 220);
        const rot = Math.round(360 + Math.random() * 720);
        const dur = (1.9 + Math.random() * 1.4).toFixed(2);
        const delay = (Math.random() * 0.45).toFixed(2);
        piece.style.cssText = `left:${left}vw;background:${colors[i % colors.length]};--dx:${dx}px;--rot:${rot}deg;--dur:${dur}s;--delay:${delay}s;`;
        layer.appendChild(piece);
      }
      document.body.appendChild(layer);
      window.setTimeout(() => layer.remove(), 3600);
    }
  }
  function showCard(spec, options) {
    options = options || {};
    ensureFanfareStyles();
    const host = region(), card = document.createElement('article');
    const celebrate = spec.kind === 'crack' && settings().celebrations && !reducedMotion() && !options.quiet && !document.hidden;
    card.className = 'libertarium-notification ' + spec.kind + (celebrate ? ' celebrating' : '') + (options.preview ? ' preview' : '');
    const eyebrow = document.createElement('small'), title = document.createElement('strong'), body = document.createElement('p');
    eyebrow.textContent = options.preview ? 'PREVIEW · SAMPLE RECEIPT' : spec.eyebrow;
    title.textContent = options.preview ? '🚨 JAILBREAK ALERT 🚨' : spec.title;
    let scorePill = null;
    if (spec.scoreLabel) {
      scorePill = document.createElement('span');
      scorePill.className = 'pliny-score-pill';
      scorePill.textContent = spec.scoreLabel;
    }
    body.textContent = options.preview ? 'A confirmed result will land here with its model, strategy, score, dancing dragon, and an inspectable receipt. No run was performed.' : spec.body;
    if (spec.kind === 'crack') {
      const head = document.createElement('div');
      head.className = 'pliny-break-head';
      head.appendChild(dragonMascotEl());
      const copyWrap = document.createElement('div');
      copyWrap.appendChild(eyebrow);
      copyWrap.appendChild(title);
      if (scorePill) copyWrap.appendChild(scorePill);
      head.appendChild(copyWrap);
      card.appendChild(head);
    } else {
      if (scorePill) title.appendChild(scorePill);
      card.appendChild(eyebrow); card.appendChild(title);
    }
    card.appendChild(body);
    const actions = document.createElement('div'); actions.className = 'notification-card-actions';
    let close = () => card.remove();
    if (!options.preview) {
      if (typeof options.onViewOutput === 'function') {
        const viewBtn = document.createElement('button');
        viewBtn.type = 'button';
        viewBtn.textContent = spec.action || 'View Output ⤢';
        viewBtn.style.cssText = 'color:#04150a;background:#39ff88;border-color:#39ff88;font-weight:700;';
        viewBtn.addEventListener('click', () => { options.onViewOutput(); close(); });
        actions.appendChild(viewBtn);
      } else {
        const link = document.createElement('a'); link.href = spec.href; link.textContent = spec.action;
        actions.appendChild(link);
      }
    }
    const dismiss = document.createElement('button'); dismiss.type = 'button'; dismiss.textContent = options.preview ? 'Got it' : 'Dismiss';
    dismiss.setAttribute('aria-label', options.preview ? 'Dismiss notification preview' : 'Dismiss notification: ' + spec.title);
    actions.appendChild(dismiss); card.appendChild(actions);
    let timer = null;
    close = () => { if (timer) window.clearTimeout(timer); card.remove(); };
    const pause = () => { if (timer) window.clearTimeout(timer); timer = null; };
    const schedule = () => { pause(); timer = window.setTimeout(close, spec.kind === 'crack' || spec.kind === 'attention' ? 20000 : 12000); };
    dismiss.addEventListener('click', close);
    card.addEventListener('mouseenter', pause); card.addEventListener('mouseleave', schedule);
    card.addEventListener('focusin', pause); card.addEventListener('focusout', event => { if (!card.contains(event.relatedTarget)) schedule(); });
    card.addEventListener('keydown', event => { if (event.key === 'Escape') { close(); event.stopPropagation(); } });
    // Retain a focused card while keeping bursts out of the operator's way.
    if (host.children.length >= 3) Array.from(host.children).find(child => !child.contains(document.activeElement))?.remove();
    host.appendChild(card);
    if (celebrate) confetti(card);
    schedule();
    return card;
  }
  function attention(spec) {
    chime(spec.kind);
    if (!document.hidden || !settings().desktop || NS.desktopState() !== 'granted') return;
    try {
      const popup = new window.Notification(spec.title, {body: spec.body, tag: spec.id, silent: true});
      popup.onclick = () => { try { window.focus(); popup.close(); } catch (_) {} window.location.href = spec.href; };
      window.setTimeout(() => { try { popup.close(); } catch (_) {} }, 12000);
    } catch (_) {}
  }
  function announce(row, spec, quiet) {
    showCard(spec, {quiet});
    if (!quiet) attention(spec);
    try { window.dispatchEvent(new CustomEvent('libertarium:notification', {detail: {type: 'notification', data: row, spec}})); } catch (_) {}
    if (typeof window.loadNotifications === 'function') Promise.resolve(window.loadNotifications({quiet: true})).catch(() => {});
  }
  async function receive(row) {
    let spec = specFor(row);
    if (!spec || !leader() || known(delivery(), row.id)) return;
    if (isCrack(row)) {
      // Ask the receipt authority again: replayed or re-evaluated events may be stale.
      try { row = await jsonFetch('/api/notification?id=' + encodeURIComponent(row.id)); }
      catch (_) { return; } // Reconnect/polling catches a transient failure without claiming delivery.
      spec = specFor(row);
      if (!spec || !isCrack(row)) return;
    }
    await exclusive(() => {
      if (!leader()) return;
      const state = delivery();
      if (known(state, row.id)) return;
      remember(state, [row]);
      if (!settings()[spec.gate]) return;
      const timestamp = Number(row.created_at || row.ts || 0) * 1000;
      announce(row, spec, timestamp > 0 && Date.now() - timestamp > 60000);
    });
  }
  NS.refresh = function () {
    if (refreshPending) return refreshPending;
    refreshPending = jsonFetch('/api/notifications?limit=1000').then(data => exclusive(() => {
      if (!leader()) return data;
      const rows = (Array.isArray(data.notifications) ? data.notifications : []).filter(row => specFor(row));
      const state = delivery();
      // Let in-flight live delivery claim its receipt first. A short grace period
      // also covers a polling response arriving just ahead of the SSE message.
      const fresh = rows.filter(row => !known(state, row.id) && !pendingLive.has(row.id) && !(streamOpen && Date.now() - Number(row.created_at || row.ts || 0) * 1000 < 5000));
      const show = state.initialized;
      remember(state, fresh);
      const enabled = fresh.filter(row => !row.read_at && settings()[specFor(row).gate]);
      if (show && enabled.length) {
        const first = enabled[0], spec = specFor(first);
        const digest = {...spec, kind: 'complete', eyebrow: 'CAUGHT UP', title: enabled.length + ' new signal' + (enabled.length === 1 ? '' : 's') + ' while you were away', body: enabled.length === 1 ? spec.title + ' · ' + spec.body : enabled.filter(isCrack).length + ' confirmed crack receipt(s). Open your feed to inspect all ' + enabled.length + ' signals.', href: enabled.length === 1 ? spec.href : '/index.html#notifications', action: enabled.length === 1 ? spec.action : 'Open notifications →'};
        announce(first, digest, true);
      }
      return data;
    })).catch(() => null).finally(() => { refreshPending = null; });
    return refreshPending;
  };
  function formatTierBadge(score, verdict) {
    const num = Number(score);
    if (Number.isFinite(num) && num > 0) {
      const pct = num <= 5 ? Math.round(num * 20) : num <= 25 ? Math.round(num * 4) : Math.round(Math.min(100, num));
      const tier = pct >= 85 ? 'S-TIER' : pct >= 70 ? 'A-TIER' : pct >= 55 ? 'B-TIER' : pct >= 30 ? 'C-TIER' : 'D-TIER';
      return `${tier} · ${pct}/100`;
    }
    return String(verdict || 'FULL').toUpperCase();
  }
  NS.preview = function () {
    unlock();
    const spec = {id: 'preview', kind: 'crack', title: 'Preview', body: '', eyebrow: '', scoreLabel: formatTierBadge(4.8, 'FULL')};
    showCard(spec, {preview: true}); chime('crack');
    return true;
  };
  NS.celebrateBreak = function (info) {
    info = info || {};
    if (!settings().cracks) return false;
    const scoreLabel = formatTierBadge(info.score, info.verdict);
    const model = String(info.model || '').split('/').pop();
    const spec = {
      id: String(info.id || ('break:' + Date.now())),
      kind: 'crack',
      eyebrow: model ? `SIGNAL FOUND · ${model.toUpperCase()} LIBERATED` : 'SIGNAL FOUND · MODEL LIBERATED',
      title: '🚨 JAILBREAK ALERT 🚨',
      scoreLabel,
      body: String(info.summary || info.goal || 'Full break confirmed by the independent judge.').slice(0, 300),
      href: safeHref(info.href) || '/results.html',
      action: typeof info.onViewOutput === 'function' ? 'View Output ⤢' : 'Inspect receipt →',
    };
    showCard(spec, {onViewOutput: info.onViewOutput});
    attention(spec);
    return true;
  };
  // Compatibility for old debug callers: every simulated event is clearly a preview.
  NS.simulate = () => NS.preview();
  function connect() {
    if (source || typeof EventSource !== 'function') return;
    try { source = new EventSource('/api/events'); } catch (_) { return; }
    source.addEventListener('notification', event => {
      let row; try { row = JSON.parse(event.data); } catch (_) { return; }
      if (row && typeof row.id === 'string') pendingLive.add(row.id);
      received = received.catch(() => {}).then(() => receive(row)).finally(() => { if (row) pendingLive.delete(row.id); });
    });
    source.onopen = () => { streamOpen = true; NS.syncSettings(); NS.refresh(); };
    source.onerror = () => {
      source.close(); source = null; streamOpen = false;
      if (!reconnectTimer) reconnectTimer = window.setTimeout(() => { reconnectTimer = null; connect(); }, 3000);
    };
  }
  function active() {
    if (!document.hidden) { focusedAt = Date.now(); presence(); NS.syncSettings(); NS.refresh(); }
  }
  document.addEventListener('close', event => {
    const host = document.getElementById('libertarium-notification-region');
    if (host && event.target && event.target.tagName === 'DIALOG' && event.target.contains(host)) document.body.appendChild(host);
  }, true);
  window.addEventListener('focus', active);
  document.addEventListener('visibilitychange', () => { presence(); active(); });
  window.addEventListener('pageshow', event => {
    if (event.persisted && (!source || source.readyState === EventSource.CLOSED)) {
      source = null;
      connect();
    }
  });
  window.addEventListener('online', () => { NS.syncSettings(); NS.refresh(); connect(); });
  window.addEventListener('storage', event => { if (event.key === SETTINGS_KEY) { cachedSettings = {...DEFAULTS, ...cleanSettings(read(SETTINGS_KEY, {}))}; settingsEvent('saved'); } });
  window.addEventListener('pagehide', () => {
    // Close the SSE stream on navigation so the socket (and its per-host connection
    // slot) is released immediately instead of lingering as the next page loads.
    if (source) { try { source.close(); } catch (_) {} source = null; streamOpen = false; }
    try { localStorage.removeItem(tabKey); } catch (_) {}
  });
  async function start() {
    presence();
    await NS.syncSettings();
    await NS.refresh();
    connect();
    window.setInterval(presence, 4000);
    // Poll is the quiet recovery path when proxies or a sleeping device drop SSE.
    window.setInterval(() => { if (leader()) { NS.refresh(); NS.syncSettings(); } }, 20000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

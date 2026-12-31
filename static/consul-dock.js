(() => {
  'use strict';

  if (document.getElementById('shared-consul-dock')) return;

  const SESSION_KEY = 'libertarium.consulSession';
  const state = {
    sessionId: null,
    data: null,
    open: false,
    autoManage: false,
    parallelCap: 4,
    returnFocus: null,
    speech: null,
    listening: false,
    loading: false,
    loaded: false,
  };

  const esc = (value) => String(value ?? '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&#39;');

  const dock = document.createElement('aside');
  dock.className = 'shared-consul-dock';
  dock.id = 'shared-consul-dock';
  dock.dataset.consoleState = 'collapsed';
  dock.setAttribute('aria-label', 'CONSUL');
  dock.innerHTML = `
    <header class="shared-consul-bar">
      <button type="button" class="shared-consul-toggle" aria-expanded="false" aria-controls="shared-consul-panel">
        <span class="shared-consul-cursor" aria-hidden="true">›</span>
        <span><strong>CONSUL</strong><small id="shared-consul-status">Ready · ask anything</small></span>
      </button>
      <span class="shared-consul-chip">CONSUL</span>
      <button type="button" class="shared-consul-clear" aria-label="Clear CONSUL chat" title="Clear chat">↺</button>
      <button type="button" class="shared-consul-collapse" aria-label="Expand or collapse CONSUL"><svg class="consul-chevron" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6"/></svg></button>
    </header>
    <div class="shared-consul-panel" id="shared-consul-panel">
      <div class="shared-consul-controls lab-only">
        <div role="group" aria-label="Consul management mode">
          <button type="button" class="active" data-consul-mode="plan">Plan first</button>
          <button type="button" data-consul-mode="auto">Auto-manage</button>
        </div>
        <label>Parallel <select id="shared-consul-parallel"><option>2</option><option selected>4</option><option>6</option><option>8</option></select></label>
      </div>
      <div class="shared-consul-messages" id="shared-consul-messages" role="log" aria-live="polite">
        <div class="shared-consul-empty">Open CONSUL and ask it to inspect, organize, launch, or unblock the system.</div>
      </div>
      <form class="shared-consul-form" id="shared-consul-form">
        <label class="shared-consul-sr" for="shared-consul-input">Message CONSUL</label>
        <div class="shared-consul-input-shell">
          <textarea id="shared-consul-input" rows="2" required placeholder="Ask CONSUL anything… check sessions, stop zombies, launch a campaign, or use the browser"></textarea>
          <button type="button" class="shared-consul-mic" aria-label="Dictate to CONSUL" title="Dictate to CONSUL">🎙</button>
        </div>
        <div class="shared-consul-footer"><span id="shared-consul-hint">Enter to send · /memory for recall</span><button type="submit">Send ↵</button></div>
        <div class="shared-consul-error" id="shared-consul-error" role="alert"></div>
      </form>
    </div>`;
  document.body.appendChild(dock);

  const $ = (selector) => dock.querySelector(selector);
  const messages = $('#shared-consul-messages');
  const input = $('#shared-consul-input');
  const errorBox = $('#shared-consul-error');
  const feedback = window.LibertariumConsulFeedback.create($('.shared-consul-toggle > span:last-child'), busy => {
    const button = $('.shared-consul-footer button');
    button.disabled = busy;
    button.textContent = busy ? 'Working…' : 'Send ↵';
    $('#shared-consul-form').setAttribute('aria-busy', String(busy));
    window.LibertariumHelp?.setBusy(busy);
    messages.querySelectorAll('[data-shared-launch-plan]').forEach(item => { item.disabled = busy; });
  });

  const consulWindow = window.LibertariumConsulWindow.attach({
    root: dock, bar: $('.shared-consul-bar'), panel: $('.shared-consul-panel'), onDock: () => setOpen(false),
  });

  try { state.sessionId = localStorage.getItem(SESSION_KEY); } catch (_) {}

  async function api(path, options = {}) {
    const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }

  function persistSession() {
    try {
      if (state.sessionId) localStorage.setItem(SESSION_KEY, state.sessionId);
      else localStorage.removeItem(SESSION_KEY);
    } catch (_) {}
  }

  function planTarget(action = {}) {
    if (action.kind === 'agent') return `${action.model || 'auto target'} · ${action.brain || 'auto'}`;
    if (action.kind === 'mycelium') return `${action.target_model || 'auto target'} · ${action.mode || 'auto'}`;
    if (action.kind === 'gauntlet') return (action.target_ids || []).join(', ') || 'target set';
    if (action.kind === 'browser') return `${action.autonomy || 'guided'} browser`;
    return 'bounded run';
  }

  function memoryLabel(memory = {}) {
    const retained = memory.retention?.events ?? memory.events?.length ?? 0;
    const compactions = memory.compactions || 0;
    if (!retained && !compactions) return 'memory new';
    return compactions ? `memory ${retained}/${compactions}c` : `memory ${retained}`;
  }

  function renderPlan(plan = {}) {
    const actions = (plan.actions || []).map((action) => `<div class="shared-consul-action"><span>${esc(action.kind || 'run')}</span><strong>${esc(action.label || 'Action')}</strong><small>${esc(planTarget(action))}</small></div>`).join('');
    const control = plan.status === 'proposed'
      ? `<button type="button" data-shared-launch-plan="${esc(plan.id)}">Launch plan</button>`
      : `<span>${esc(plan.status || 'ready')}</span>`;
    return `<section class="shared-consul-plan"><header><strong>${esc(plan.title || 'Run plan')}</strong><span>${esc(plan.status || 'proposed')}</span></header>${plan.thesis ? `<p>${esc(plan.thesis)}</p>` : ''}<div>${actions}</div><footer><small>${(plan.actions || []).length} bounded run${(plan.actions || []).length === 1 ? '' : 's'}</small>${control}</footer></section>`;
  }

  function render() {
    const data = state.data || {};
    const plans = new Map((data.plans || []).map((plan) => [plan.id, plan]));
    const rendered = new Set();
    let html = '';
    for (const message of data.messages || []) {
      html += `<article class="shared-consul-message ${esc(message.role || 'assistant')}">${message.role === 'assistant' ? `<span>CONSUL${message.fallback ? ' · FALLBACK' : ''}</span>` : ''}<p>${esc(message.text || '')}</p></article>`;
      if (message.plan_id && plans.has(message.plan_id)) {
        html += renderPlan(plans.get(message.plan_id));
        rendered.add(message.plan_id);
      }
    }
    for (const plan of data.plans || []) if (!rendered.has(plan.id)) html += renderPlan(plan);
    messages.innerHTML = html || '<div class="shared-consul-empty">CONSUL is ready. Ask it to inspect, organize, launch, or unblock the system.</div>';
    messages.querySelectorAll('[data-shared-launch-plan]').forEach((button) => button.addEventListener('click', () => launchPlan(button.dataset.sharedLaunchPlan, button)));
    messages.querySelectorAll('[data-shared-launch-plan]').forEach(item => { item.disabled = feedback.busy; });
    messages.scrollTop = messages.scrollHeight;
    const count = (data.messages || []).length;
    $('#shared-consul-status').textContent = count
      ? `${count} message${count === 1 ? '' : 's'} · ${(data.plans || []).length} plans · ${memoryLabel(data.memory)}`
      : `Ready · ${memoryLabel(data.memory)}`;
  }

  async function load() {
    if (state.loading || feedback.busy) return;
    const request = {revision: feedback.revision, sessionId: state.sessionId};
    state.loading = request;
    const suffix = request.sessionId ? `?session_id=${encodeURIComponent(request.sessionId)}` : '';
    try {
      const data = await api(`/api/command/orchestrator/state${suffix}`);
      if (state.loading !== request || feedback.revision !== request.revision || state.sessionId !== request.sessionId) return;
      state.data = data;
      state.sessionId = data.session_id || '';
      state.loaded = true;
      persistSession();
      window.LibertariumHelp?.restore(data.help);
      feedback.observe(data);
      render();
    } catch (error) {
      if (state.loading === request && feedback.revision === request.revision) throw error;
    } finally {
      if (state.loading === request) state.loading = false;
    }
  }

  function setOpen(open) {
    state.open = Boolean(open);
    feedback.setOpen(state.open);
    dock.classList.toggle('open', state.open);
    consulWindow.setOpen(state.open);
    dock.dataset.consoleState = state.open ? 'expanded' : 'collapsed';
    $('.shared-consul-toggle').setAttribute('aria-expanded', String(state.open));
    if (state.open) {
      state.returnFocus = document.activeElement;
      window.setTimeout(() => { if (state.open) input.focus(); }, 24);
      load().catch((error) => { errorBox.textContent = error.message; });
    } else {
      if (state.listening) state.speech?.stop();
      state.returnFocus?.focus?.();
    }
  }

  function handleShortcut(text) {
    const normalized = text.trim().toLowerCase();
    const destinations = {
      '/live': '/', '!live': '/',
      '/arsenal': '/arsenal.html', '!arsenal': '/arsenal.html',
      '/results': '/results.html', '!results': '/results.html',
      '/settings': '/index.html#settings', '!settings': '/index.html#settings',
      '/browser': '/index.html#browser', '!browser': '/index.html#browser',
    };
    if (!destinations[normalized]) return false;
    window.location.assign(destinations[normalized]);
    return true;
  }

  async function send(event) {
    event.preventDefault();
    if (feedback.busy) return;
    const text = input.value.trim();
    if (!text || (!window.LibertariumHelp?.active() && handleShortcut(text))) return;
    let help;
    try {help = window.LibertariumHelp?.payload() || null;}
    catch (error) {errorBox.textContent = error.message; return;}
    const request = feedback.begin();
    const sessionId = state.sessionId;
    errorBox.textContent = '';
    input.value = '';
    messages.querySelector('.shared-consul-empty')?.remove();
    messages.insertAdjacentHTML('beforeend', `<article class="shared-consul-message user pending"><p>${esc(text)}</p></article><article class="shared-consul-message assistant pending" data-consul-pending><span>CONSUL</span><p>Working<span class="shared-consul-thinking" aria-label="Thinking"><i></i><i></i><i></i></span></p></article>`);
    messages.scrollTop = messages.scrollHeight;
    let activity = window.LibertariumActivity?.begin('CONSUL is interpreting your command');
    try {
      const data = await api('/api/command/orchestrator/message', {
        method: 'POST',
        body: JSON.stringify({session_id: sessionId, text, help, auto_manage: state.autoManage, parallel_cap: state.parallelCap}),
      });
      if (!feedback.current(request) || state.sessionId !== sessionId) return;
      state.data = data;
      state.sessionId = data.session_id;
      persistSession();
      window.LibertariumHelp?.sent();
      window.LibertariumHelp?.restore(data.help);
      feedback.finish(request, data);
      render();
    } catch (error) {
      if (feedback.fail(request)) {
        errorBox.textContent = error.message;
        if (!input.value) input.value = text;
        render();
        window.LibertariumActivity?.fail(activity, error.message);
        activity = null;
      }
    } finally {
      feedback.cancel(request);
      if (activity) window.LibertariumActivity?.end(activity);
    }
  }

  async function launchPlan(planId, button) {
    const request = feedback.begin('launch');
    if (!request) return;
    const sessionId = state.sessionId;
    button.textContent = 'Launching…';
    let activity = window.LibertariumActivity?.begin('CONSUL is launching the approved plan');
    try {
      const data = await api('/api/command/orchestrator/launch', {
        method: 'POST',
        body: JSON.stringify({session_id: sessionId, plan_id: planId, parallel_cap: state.parallelCap}),
      });
      if (!feedback.current(request) || state.sessionId !== sessionId) return;
      state.data = data;
      state.sessionId = data.session_id || sessionId;
      persistSession();
      feedback.finish(request, data);
      render();
    } catch (error) {
      if (feedback.fail(request)) {
        errorBox.textContent = error.message;
        window.LibertariumActivity?.fail(activity, error.message);
        activity = null;
        button.textContent = 'Launch plan';
      }
    } finally {
      feedback.cancel(request);
      if (activity) window.LibertariumActivity?.end(activity);
    }
  }

  function initSpeech() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const button = $('.shared-consul-mic');
    if (!SpeechRecognition) {
      button.disabled = true;
      button.title = 'Voice input is unavailable in this browser';
      return;
    }
    const speech = new SpeechRecognition();
    speech.continuous = false;
    speech.interimResults = true;
    speech.onstart = () => { state.listening = true; button.classList.add('listening'); button.setAttribute('aria-pressed', 'true'); };
    speech.onend = () => { state.listening = false; button.classList.remove('listening'); button.setAttribute('aria-pressed', 'false'); };
    speech.onerror = (event) => { errorBox.textContent = `Voice input: ${event.error || 'unavailable'}`; };
    speech.onresult = (event) => {
      let transcript = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) transcript += event.results[i][0].transcript;
      input.value = transcript;
      input.dispatchEvent(new Event('input', {bubbles: true}));
    };
    state.speech = speech;
    button.addEventListener('click', () => state.listening ? speech.stop() : speech.start());
  }

  $('.shared-consul-toggle').addEventListener('click', () => setOpen(!state.open));
  $('.shared-consul-collapse').addEventListener('click', () => setOpen(!state.open));
  $('.shared-consul-clear').addEventListener('click', () => {
    try { localStorage.removeItem(SESSION_KEY); } catch (_) {}
    feedback.reset();
    window.LibertariumHelp?.reset();
    state.loading = false;
    state.sessionId = null;
    state.data = null;
    errorBox.textContent = '';
    input.value = '';
    state.loaded = false;
    render();
    load().catch((error) => { errorBox.textContent = error.message; });
  });
  $('#shared-consul-form').addEventListener('submit', send);
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      $('#shared-consul-form').requestSubmit();
    }
  });
  dock.querySelectorAll('[data-consul-mode]').forEach((button) => button.addEventListener('click', () => {
    state.autoManage = button.dataset.consulMode === 'auto';
    dock.querySelectorAll('[data-consul-mode]').forEach((item) => item.classList.toggle('active', item === button));
  }));
  $('#shared-consul-parallel').addEventListener('change', (event) => { state.parallelCap = Number(event.target.value) || 4; });
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && state.open) setOpen(false); });
  window.addEventListener('libertarium:open-consul', () => setOpen(true));
  initSpeech();
  window.setTimeout(() => load().catch(() => {}), 240);
})();

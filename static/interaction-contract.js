(() => {
  const CLICK_TARGETS = 'div[onclick], span[onclick]';
  const FORM_CONTROLS = 'input:not([type="hidden"]), select, textarea';
  const PRESENTATIONAL = '.settings-overlay, .history-overlay, .drawer-overlay, .crack-overlay, .drawer-backdrop, .orchestrator-backdrop';
  const NAV_STACK_KEY = 'libertarium.appHistory';
  const NAV_PENDING_KEY = 'libertarium.pendingNavigation';
  const NAV_STACK_LIMIT = 40;
  const ACTIVE_SIGNALS = [
    '[aria-busy="true"]',
    '.mission-launch-status.working',
    '.agent-state.planning', '.agent-state.thinking', '.agent-state.attacking', '.agent-state.evaluating',
    '.msg.thinking-row', '.brain-card.thinking', '.cu-action-item.thinking',
    '.run-status.running', '.model-card.running', '.campaign-dot.running',
    '.status-badge.active', '[data-group="active"]', '[data-state="active"]',
  ].join(',');
  const activityTokens = new Map();
  let activityTimer = null;
  let activityErrorTimer = null;
  let activitySequence = 0;
  let activitySyncQueued = false;

  function sameOriginUrl(value) {
    try {
      const url = new URL(value || window.location.href, window.location.href);
      return url.origin === window.location.origin ? url : null;
    } catch (_) {
      return null;
    }
  }

  function appScreen(value = window.location.href) {
    const url = sameOriginUrl(value);
    return url ? `${url.pathname}${url.search}${url.hash}` : '';
  }

  function readNavStack() {
    try {
      const stack = JSON.parse(sessionStorage.getItem(NAV_STACK_KEY) || '[]');
      return Array.isArray(stack) ? stack.filter(item => typeof item === 'string' && item.startsWith('/')).slice(-NAV_STACK_LIMIT) : [];
    } catch (_) {
      return [];
    }
  }

  function writeNavStack(stack) {
    try {
      sessionStorage.setItem(NAV_STACK_KEY, JSON.stringify(stack.slice(-NAV_STACK_LIMIT)));
    } catch (_) {}
  }

  function readPendingNavigation() {
    try {
      const pending = JSON.parse(sessionStorage.getItem(NAV_PENDING_KEY) || 'null');
      if (!pending || Date.now() - Number(pending.at || 0) > 10000) return null;
      return pending;
    } catch (_) {
      return null;
    }
  }

  function clearPendingNavigation() {
    try { sessionStorage.removeItem(NAV_PENDING_KEY); } catch (_) {}
  }

  function markPendingNavigation(to) {
    const next = appScreen(to);
    if (!next) return;
    try {
      sessionStorage.setItem(NAV_PENDING_KEY, JSON.stringify({
        from: appScreen(),
        to: next,
        at: Date.now(),
      }));
    } catch (_) {}
  }

  function emitNavigationChange() {
    window.dispatchEvent(new CustomEvent('libertarium:navigationchange', {
      detail: {screen: appScreen(), canGoBack: canGoBack()},
    }));
  }

  function recordNavigation({replace = false} = {}) {
    const current = appScreen();
    if (!current) return;
    const pending = readPendingNavigation();
    let stack = readNavStack();
    if (!stack.length) {
      stack = [current];
    } else if (replace) {
      stack[stack.length - 1] = current;
    } else if (stack[stack.length - 1] === current) {
      // Already current.
    } else if (pending?.to === current && pending?.from === stack[stack.length - 1]) {
      stack.push(current);
    } else if (stack.length > 1 && stack[stack.length - 2] === current) {
      // Native browser back or forward/back cache restore: trim the departed screen.
      stack.pop();
    } else {
      stack.push(current);
    }
    writeNavStack(stack);
    clearPendingNavigation();
    emitNavigationChange();
  }

  function previousAppScreen() {
    const current = appScreen();
    let stack = readNavStack();
    while (stack.length && stack[stack.length - 1] !== current) stack.pop();
    while (stack.length > 1 && stack[stack.length - 2] === current) stack.splice(stack.length - 2, 1);
    writeNavStack(stack);
    return stack.length > 1 ? stack[stack.length - 2] : '';
  }

  function canGoBack() {
    if (previousAppScreen()) return true;
    try {
      return Boolean(document.referrer)
        && new URL(document.referrer).origin === window.location.origin
        && history.length > 1;
    } catch (_) {
      return false;
    }
  }

  function readableLabel(element) {
    return element.getAttribute('title')
      || element.getAttribute('aria-label')
      || element.textContent.trim().replace(/\s+/g, ' ').slice(0, 120);
  }

  function syncState(element) {
    if (element.matches('.settings-toggle, .sc-toggle-row')) {
      element.setAttribute('role', 'switch');
      element.setAttribute(
        'aria-checked',
        String(element.classList.contains('active') || element.classList.contains('on'))
      );
    }
  }

  function safeBack(fallback = '/') {
    const current = appScreen();
    let stack = readNavStack();
    while (stack.length && stack[stack.length - 1] !== current) stack.pop();
    while (stack.length > 1 && stack[stack.length - 2] === current) stack.splice(stack.length - 2, 1);
    const previous = stack.length > 1 ? stack[stack.length - 2] : '';
    if (previous) {
      writeNavStack(stack.slice(0, -1));
      window.location.assign(previous);
      return;
    }
    let sameAppReferrer = false;
    try {
      sameAppReferrer = Boolean(document.referrer)
        && new URL(document.referrer).origin === window.location.origin;
    } catch (_) {}
    if (history.length > 1 && sameAppReferrer) history.back();
    else window.location.assign(fallback);
  }

  function enhance(element) {
    if (!(element instanceof HTMLElement) || element.matches(PRESENTATIONAL)) return;
    if (!element.hasAttribute('role')) element.setAttribute('role', 'button');
    if (!element.hasAttribute('tabindex')) element.tabIndex = 0;
    if (!element.hasAttribute('aria-label')) {
      const label = readableLabel(element);
      if (label) element.setAttribute('aria-label', label);
    }
    syncState(element);
    if (element.dataset.keyboardContract === 'true') return;
    element.dataset.keyboardContract = 'true';
    element.addEventListener('keydown', event => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      element.click();
    });
  }

  function enhanceControl(element) {
    if (!(element instanceof HTMLElement)) return;
    if (element.hasAttribute('aria-label') || element.hasAttribute('aria-labelledby')) return;
    function caption(labelElement) {
      // Read a detached copy: option lists and textarea values are not names.
      const copy = labelElement.cloneNode(true);
      copy.querySelectorAll('input, select, textarea, button, script, style, [aria-hidden="true"]')
        .forEach(child => child.remove());
      const complete = copy.textContent.trim().replace(/\s+/g, ' ');
      copy.querySelectorAll('small').forEach(child => child.remove());
      return copy.textContent.trim().replace(/\s+/g, ' ') || complete;
    }
    let label = '';
    const wrapped = element.closest('label');
    if (wrapped) label = caption(wrapped);
    if (!label && element.id) {
      const explicit = document.querySelector(`label[for="${CSS.escape(element.id)}"]`);
      if (explicit) label = caption(explicit);
    }
    if (!label && element.parentElement) {
      const sibling = [...element.parentElement.children].find(child => child.tagName === 'LABEL');
      if (sibling) label = caption(sibling);
    }
    label = label
      || element.getAttribute('placeholder')
      || element.getAttribute('title')
      || element.getAttribute('name')
      || String(element.id || 'Form control').replace(/[-_]+/g, ' ');
    element.setAttribute('aria-label', label.slice(0, 160));
  }

  function scan(root) {
    if (root instanceof Element && root.matches(CLICK_TARGETS)) enhance(root);
    if (root instanceof Element && root.matches(FORM_CONTROLS)) enhanceControl(root);
    root.querySelectorAll?.(CLICK_TARGETS).forEach(enhance);
    root.querySelectorAll?.(FORM_CONTROLS).forEach(enhanceControl);
  }

  function ensureActivityBeacon() {
    let beacon = document.getElementById('system-activity-beacon');
    const host = document.querySelector('[data-platform-mode-host]') || document.querySelector('.top-actions');
    if (beacon) {
      if (host && beacon.parentElement !== host) host.prepend(beacon);
      return beacon;
    }
    beacon = document.createElement('div');
    beacon.id = 'system-activity-beacon';
    beacon.className = 'system-activity-beacon';
    beacon.hidden = true;
    beacon.setAttribute('role', 'status');
    beacon.setAttribute('aria-live', 'polite');
    beacon.setAttribute('aria-atomic', 'true');
    beacon.innerHTML = '<span class="system-activity-dot" aria-hidden="true"></span><span class="system-activity-copy"><span id="system-activity-label">Working</span></span><span class="system-activity-elapsed" id="system-activity-elapsed"></span>';
    if (host) host.prepend(beacon);
    else document.body.appendChild(beacon);
    return beacon;
  }

  function signalVisible(element) {
    if (!(element instanceof HTMLElement)) return false;
    if (element.closest('[hidden], .hidden, [aria-hidden="true"]')) return false;
    return element.getClientRects().length > 0;
  }

  function signalLabel(element) {
    const detail = element.querySelector?.('.agent-state-detail, .think-label');
    if (detail?.textContent.trim()) return detail.textContent.trim();
    if (element.matches('.run-status.running')) return 'Gauntlet campaign running';
    if (element.matches('.campaign-dot.running')) return 'Live campaign in progress';
    if (element.matches('.model-card.running')) return 'Target campaign working';
    if (element.matches('.status-badge.active, [data-group="active"]')) return 'Run active · awaiting next event';
    if (element.matches('[aria-busy="true"]')) return element.getAttribute('data-activity-label') || 'Loading workspace state';
    return element.textContent.trim().replace(/\s+/g, ' ').slice(0, 110) || 'Working';
  }

  function autoActivity() {
    const signals = [...document.querySelectorAll(ACTIVE_SIGNALS)].filter(signalVisible);
    const signal = signals.find(element => !element.closest('#system-activity-beacon'));
    return signal ? {label: signalLabel(signal), startedAt: Date.now()} : null;
  }

  function stopActivityClock() {
    if (!activityTimer) return;
    clearInterval(activityTimer);
    activityTimer = null;
  }

  function updateActivityElapsed(startedAt) {
    const elapsed = document.getElementById('system-activity-elapsed');
    if (!elapsed) return;
    const seconds = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
    elapsed.textContent = seconds >= 3 ? `${seconds}s` : '';
  }

  function renderActivity() {
    const beacon = ensureActivityBeacon();
    const explicit = [...activityTokens.values()].at(-1);
    const activity = explicit || autoActivity();
    if (!activity) {
      beacon.hidden = true;
      beacon.classList.remove('is-active');
      document.documentElement.classList.remove('libertarium-system-active');
      stopActivityClock();
      return;
    }
    if (activityErrorTimer) {
      clearTimeout(activityErrorTimer);
      activityErrorTimer = null;
    }
    beacon.hidden = false;
    beacon.classList.remove('is-error');
    beacon.classList.add('is-active');
    document.documentElement.classList.add('libertarium-system-active');
    document.getElementById('system-activity-label').textContent = activity.label || 'Working';
    updateActivityElapsed(activity.startedAt);
    stopActivityClock();
    activityTimer = setInterval(() => updateActivityElapsed(activity.startedAt), 1000);
  }

  function queueActivitySync() {
    if (activitySyncQueued) return;
    activitySyncQueued = true;
    queueMicrotask(() => {
      activitySyncQueued = false;
      renderActivity();
    });
  }

  function beginActivity(label = 'Working') {
    const token = `activity-${++activitySequence}`;
    activityTokens.set(token, {label, startedAt: Date.now()});
    renderActivity();
    return token;
  }

  function updateActivity(token, label) {
    const activity = activityTokens.get(token);
    if (!activity) return;
    activity.label = label || activity.label;
    renderActivity();
  }

  function endActivity(token) {
    activityTokens.delete(token);
    renderActivity();
  }

  function failActivity(token, label = 'The last operation needs attention') {
    activityTokens.delete(token);
    stopActivityClock();
    const beacon = ensureActivityBeacon();
    beacon.hidden = false;
    beacon.classList.remove('is-active');
    beacon.classList.add('is-error');
    document.documentElement.classList.remove('libertarium-system-active');
    document.getElementById('system-activity-label').textContent = label;
    document.getElementById('system-activity-elapsed').textContent = '';
    if (activityErrorTimer) clearTimeout(activityErrorTimer);
    activityErrorTimer = setTimeout(() => {
      beacon.hidden = true;
      beacon.classList.remove('is-error');
      renderActivity();
    }, 4200);
  }

  function start() {
    recordNavigation();
    scan(document);
    ensureActivityBeacon();
    new MutationObserver(records => {
      let activityRelevant = false;
      for (const record of records) {
        const mutationElement = record.target instanceof Element ? record.target : record.target.parentElement;
        const insideBeacon = mutationElement?.closest?.('#system-activity-beacon');
        if (!insideBeacon) activityRelevant = true;
        if (record.type === 'attributes') syncState(record.target);
        record.addedNodes.forEach(node => {
          if (node instanceof Element && !node.closest('#system-activity-beacon')) scan(node);
        });
      }
      if (activityRelevant) queueActivitySync();
    }).observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true, attributeFilter: ['class', 'aria-busy', 'data-state', 'data-group', 'hidden', 'aria-hidden'] });
    document.querySelectorAll('a.active').forEach(link => link.setAttribute('aria-current', 'page'));
    document.addEventListener('click', event => {
      const link = event.target?.closest?.('a[href]');
      if (!link || event.defaultPrevented || link.target || link.hasAttribute('download')) return;
      const url = sameOriginUrl(link.href);
      if (url) markPendingNavigation(url.href);
    }, true);
    renderActivity();
  }

  const nativePushState = history.pushState.bind(history);
  const nativeReplaceState = history.replaceState.bind(history);
  history.pushState = function pushStateWithLibertariumHistory(...args) {
    const result = nativePushState(...args);
    recordNavigation();
    return result;
  };
  history.replaceState = function replaceStateWithLibertariumHistory(...args) {
    const result = nativeReplaceState(...args);
    recordNavigation({replace: true});
    return result;
  };
  window.addEventListener('popstate', () => window.setTimeout(() => recordNavigation(), 0));
  window.addEventListener('hashchange', () => window.setTimeout(() => recordNavigation(), 0));
  window.addEventListener('pageshow', () => window.setTimeout(() => recordNavigation(), 0));

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
  window.LibertariumNav = Object.freeze({back: safeBack, canGoBack, current: appScreen, record: recordNavigation});
  emitNavigationChange();
  window.LibertariumActivity = Object.freeze({begin: beginActivity, update: updateActivity, end: endActivity, fail: failActivity, sync: renderActivity});
})();

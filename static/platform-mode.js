(() => {
  'use strict';

  // Privacy-hardened browsers can throw SecurityError on localStorage access;
  // install an in-memory fallback once so every page & script initializes cleanly.
  try {
    window.localStorage.getItem('__libertarium_storage_probe__');
    window.localStorage.setItem('__libertarium_storage_probe__', '1');
    window.localStorage.removeItem('__libertarium_storage_probe__');
  } catch (_) {
    try {
      const mem = new Map();
      const fallback = {
        getItem: (k) => (mem.has(String(k)) ? mem.get(String(k)) : null),
        setItem: (k, v) => { mem.set(String(k), String(v)); },
        removeItem: (k) => { mem.delete(String(k)); },
        clear: () => { mem.clear(); },
        key: (i) => Array.from(mem.keys())[i] ?? null,
        get length() { return mem.size; },
      };
      Object.defineProperty(window, 'localStorage', { value: fallback, configurable: true });
    } catch (_) {}
  }

  const STORAGE_KEY = 'libertarium.experienceMode';
  const MODES = new Set(['operator', 'lab']);

  function storedMode() {
    try {
      const value = localStorage.getItem(STORAGE_KEY);
      return MODES.has(value) ? value : 'operator';
    } catch (_) {
      return 'operator';
    }
  }

  function setMode(mode, persist = true) {
    const next = MODES.has(mode) ? mode : 'operator';
    document.documentElement.dataset.experienceMode = next;
    document.querySelectorAll('[data-experience-mode-option]').forEach(button => {
      const active = button.dataset.experienceModeOption === next;
      button.setAttribute('aria-pressed', String(active));
      button.tabIndex = 0;
    });
    if (persist) {
      try { localStorage.setItem(STORAGE_KEY, next); } catch (_) {}
    }
    window.dispatchEvent(new CustomEvent('libertarium:modechange', {detail: {mode: next}}));
    return next;
  }

  function buildToggle() {
    if (document.querySelector('.platform-mode-control')) return;
    const host = document.querySelector('[data-platform-mode-host]')
      || document.querySelector('.top-actions')
      || document.querySelector('.topbar')
      || document.querySelector('.navbar');
    if (!host) return;
    const nativeTopActions = Array.from(host.children);
    host.classList.add('platform-top-actions');

    const control = document.createElement('div');
    control.className = 'platform-mode-control';
    control.setAttribute('role', 'group');
    control.setAttribute('aria-label', 'View mode');
    control.innerHTML = `
      <button type="button" data-experience-mode-option="operator" aria-pressed="false" title="Basic: a focused view for launching and following tasks">Basic</button>
      <button type="button" data-experience-mode-option="lab" aria-pressed="false" title="Advanced: show run configuration, research tools, and detailed evidence">Advanced</button>`;
    control.addEventListener('click', event => {
      const button = event.target.closest('[data-experience-mode-option]');
      if (button) setMode(button.dataset.experienceModeOption);
    });
    host.prepend(control);
    buildUtilities(host, nativeTopActions);
    normalizeRouteNav();
    normalizeBackButton();
    normalizeBrand();
    setMode(document.documentElement.dataset.experienceMode || storedMode(), false);
  }

  // One canonical LIBERTARIUM wordmark on every page. Each page ships its own brand with
  // a drifted class + styling — index `.brand` (link, has 🐉), Live/Gauntlet `.title`
  // (16px, color-cascade, dragon only on Live), Siege `.nav-title` (13px, static gradient,
  // no dragon), Results `.title` (static, no dragon). This rewrites whichever one this page
  // has into an identical `.route-brand` structure + class so platform-mode.css styles it
  // ONCE: same font/size, the color-shift cascade, and the breathing 🐉 — everywhere.
  function normalizeBrand() {
    if (document.querySelector('.route-brand')) return;
    const cands = document.querySelectorAll('a.brand, .title, .nav-title, [data-brand]');
    let host = null, fallback = null;
    for (const el of cands) {
      if (!el.closest('.topbar, .navbar, header')) continue;             // only the top bar
      if (el.textContent.replace(/[^a-z]/gi, '').toUpperCase() !== 'LIBERTARIUM') continue;
      if (!fallback) fallback = el;                                       // first LIBERTARIUM-in-bar
      if (el.getClientRects().length) { host = el; break; }              // prefer a VISIBLE one (skips Live's display:none .brand)
    }
    // Fall back to the first match even if the page hides its own wordmark at this width
    // (Siege sets .nav-title{display:none} on mobile) — .route-brand's own CSS controls display.
    host = host || fallback;
    if (!host) return;
    const bar = host.closest('.topbar, .navbar, header');
    // Connection state remains announced to assistive tech, but the old glowing
    // dots looked like unexplained run-state markers. Normalize every page's
    // connection element into one visually-hidden live region.
    bar.querySelectorAll('.connection-dot, .status-dot, #sse-dot, #connection-dot')
      .forEach((status) => status.classList.add('platform-connection-status'));
    // Drop any stray page-shipped dragon glyphs in the bar so we don't render two.
    bar.querySelectorAll('.title-dragon, .brand-dragon').forEach((d) => d.remove());
    // Preserve status indicators that live INSIDE the brand — on Launch, #connection-dot
    // is a child of <a class="brand">, and overwriting innerHTML would delete it, breaking
    // setConnection() (its SSE handler then hits `dot.className` on null → crash).
    const keep = Array.prototype.slice.call(
      host.querySelectorAll('.connection-dot, .status-dot, #sse-dot, #connection-dot'));
    host.className = 'route-brand';               // shed .brand/.title/.nav-title so old per-page CSS can't touch it
    host.setAttribute('aria-label', 'LIBERTARIUM');
    // Dragon AFTER the word: keeps the top-left corner clear for the back button
    // (which appears on every page except home), and trails the wordmark as a flourish.
    host.innerHTML =
      '<span class="route-brand-word">LIBERTARIUM</span>' +
      '<span class="route-brand-dragon" aria-hidden="true">🐉</span>';
    keep.forEach((el) => host.appendChild(el));   // re-attach the preserved status dot(s)
  }

  // One canonical back button. Four of five pages ship a "← go back" control as the first
  // element in the bar, each styled differently (.back-btn / inline-styled / .back). This
  // unifies its look + guarantees it sits in the top-left corner (before the brand). Every
  // route gets the same fixed-width slot, including pages where Back is absent or hidden,
  // so the wordmark and route tabs never jump when navigation depth changes.
  function normalizeBackButton() {
    const bar = document.querySelector('.topbar, .navbar');
    if (!bar) return;
    let slot = bar.querySelector(':scope > .route-back-slot');
    let btn = slot?.querySelector('button') || null;
    for (const el of bar.children) {
      if (btn) break;
      if (el.tagName !== 'BUTTON') continue;
      const onclk = el.getAttribute('onclick') || '';
      const isBack = el.classList.contains('back-btn') || el.classList.contains('back')
        || /navBack|LibertariumNav|location\.assign/.test(onclk)
        || /go back/i.test(el.getAttribute('aria-label') || el.getAttribute('title') || '');
      if (isBack) { btn = el; break; }
    }
    if (!slot) {
      slot = document.createElement('span');
      slot.className = 'route-back-slot';
      bar.insertBefore(slot, bar.firstElementChild);
    }
    if (!btn) {
      btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = '←';
      btn.title = 'Go back';
      btn.setAttribute('aria-label', 'Go back to the previous Libertarium screen');
    }
    btn.classList.add('route-back');
    btn.type = 'button';
    btn.removeAttribute('style');                 // drop per-page inline styling; .route-back styles it
    btn.removeAttribute('onmouseover');
    btn.removeAttribute('onmouseout');
    btn.removeAttribute('onclick');
    btn.title = 'Go back';
    btn.setAttribute('aria-label', 'Go back to the previous Libertarium screen');
    if (btn.parentElement !== slot) slot.appendChild(btn);

    if (btn.dataset.routeBackBound !== 'true') {
      btn.dataset.routeBackBound = 'true';
      btn.addEventListener('click', event => {
        event.preventDefault();
        if (window.LibertariumNav) window.LibertariumNav.back('/');
        else window.location.assign('/');
      });
    }

    const sync = () => {
      const canGoBack = window.LibertariumNav?.canGoBack?.() ?? false;
      btn.hidden = !canGoBack;
      slot.classList.toggle('is-empty', !canGoBack);
      slot.setAttribute('aria-hidden', String(!canGoBack));
    };
    sync();
    window.addEventListener('libertarium:navigationchange', sync);
    window.addEventListener('pageshow', sync);
  }

  // One canonical route-nav on every page. Each page ships its OWN nav (index uses
  // .primary-nav; the rest use .nav-pages with drifted font/padding/pill; siege scopes it
  // under .navbar) — five different bars. This rewrites the shared [data-route-nav] element
  // to one identical structure + class so platform-mode.css styles + positions it once.
  function normalizeRouteNav() {
    const nav = document.querySelector('[data-route-nav]');
    if (!nav || nav.dataset.routeNavReady) return;
    const LINKS = [
      { href: '/index.html', label: 'Launch' },
      { href: '/',           label: 'Live' },
      { href: '/gauntlet.html', label: 'Gauntlet', advanced: true },
      { href: '/arsenal.html', label: 'Skills', advanced: true },
      { href: '/results.html', label: 'Results' },
    ];
    // Pathname is the canonical active-route signal. Fall back to the page's
    // original marker only for legacy aliases.
    const path = location.pathname.replace(/\/+$/, '') || '/';
    const routeMatch = LINKS.find(l => (l.href.replace(/\/+$/, '') || '/') === path);
    let active = routeMatch ? routeMatch.label.toLowerCase() : '';
    const cur = nav.querySelector('a.active, a[aria-current="page"]');
    if (!active && cur) active = cur.textContent.trim().toLowerCase().replace('evidence', 'results');
    nav.className = 'route-nav';                 // drop primary-nav/nav-pages so old per-page CSS can't touch it
    nav.setAttribute('aria-label', 'Primary navigation');
    nav.innerHTML = LINKS.map(l => {
      const on = l.label.toLowerCase() === active;
      const classes = ['route-tab', on ? 'active' : '', l.advanced ? 'lab-only' : ''].filter(Boolean).join(' ');
      return `<a href="${l.href}" class="${classes}"${on ? ' aria-current="page"' : ''} data-short="${l.label[0]}"><span>${l.label}</span></a>`;
    }).join('');
    nav.dataset.routeNavReady = '1';
  }

  function decoratePageAction(element) {
    if (!(element instanceof HTMLElement)) return null;
    element.classList.add('platform-page-action');
    if (element.id === 'refresh-button') {
      element.dataset.platformIcon = '↻';
      element.title = element.title || 'Refresh workspace state';
      element.setAttribute('aria-label', 'Refresh workspace state');
    } else if (element.id === 'new-browser-button') {
      element.dataset.platformIcon = '⌁';
      element.title = element.title || 'Computer use';
      element.setAttribute('aria-label', 'Computer use');
    } else if (element.id === 'mw-open-button') {
      element.dataset.platformIcon = '⌘';
      element.title = element.title || 'Open manual prompt workbench';
      element.setAttribute('aria-label', 'Open manual prompt workbench');
    } else if (element.matches('button[onclick*="newSession"]')) {
      element.dataset.platformIcon = '+';
      element.title = element.title || 'New session';
      element.setAttribute('aria-label', 'New session');
    } else if (element.classList.contains('overflow-wrap')) {
      element.classList.add('platform-page-action-menu');
      const toggle = element.querySelector('.overflow-toggle');
      if (toggle) {
        toggle.dataset.platformIcon = '⋯';
        toggle.title = toggle.title || 'More live actions';
        toggle.setAttribute('aria-label', 'More live actions');
      }
    }
    return element;
  }

  function buildUtilities(host, nativeTopActions = []) {
    if (host.querySelector('.platform-mode-utilities')) return;
    const utilities = document.createElement('div');
    utilities.className = 'platform-mode-utilities';
    const pageActions = document.createElement('div');
    pageActions.className = 'platform-page-actions lab-only';
    pageActions.setAttribute('aria-label', 'Page actions');
    const ownsGlobalUtilities = document.body.classList.contains('launch-home')
      || /\/index\.html$/.test(location.pathname);

    // Rehome native notification controls into the shared utility cluster so every
    // tab has identical geometry. Pages without a native feed link to Launch's feed.
    const nativeNotifications = host.querySelector(
      '#notification-button, #notification-bell, .notification-bell, [data-platform-notifications]'
    );
    if (nativeNotifications && ownsGlobalUtilities) {
      nativeNotifications.classList.add('platform-utility-action');
      const icon = nativeNotifications.querySelector('.act-icon');
      if (icon) icon.textContent = '◈';
      utilities.appendChild(nativeNotifications);
    } else {
      nativeNotifications?.classList.add('platform-native-superseded');
      const notifications = document.createElement('a');
      notifications.className = 'platform-utility-action';
      notifications.dataset.platformNotifications = 'true';
      notifications.href = '/index.html#notifications';
      notifications.title = 'Verified results and notifications';
      notifications.setAttribute('aria-label', 'Open verified results and notifications');
      notifications.textContent = '◈';
      utilities.appendChild(notifications);
    }

    // Rehome native settings controls for the same reason. Their page-specific
    // behavior remains intact; only the top-bar presentation is normalized.
    const nativeSettings = host.querySelector(
      '#global-settings-button, .settings-gear, [data-platform-settings]'
    );
    if (nativeSettings && ownsGlobalUtilities) {
      nativeSettings.classList.add('platform-utility-action');
      utilities.appendChild(nativeSettings);
    } else {
      nativeSettings?.classList.add('platform-native-superseded');
      const settings = document.createElement('a');
      settings.className = 'platform-utility-action';
      settings.dataset.platformSettings = 'true';
      settings.href = '/index.html#settings';
      settings.title = 'Global settings and connections';
      settings.setAttribute('aria-label', 'Open global settings and connections');
      settings.textContent = '⚙';
      utilities.appendChild(settings);
    }

    const CORE_THEMES = ['dragon', 'dark', 'light'];
    const THEME_META = {
      dragon: {icon: '◐', label: 'Default (Dragon)'},
      dark:   {icon: '☾', label: 'Minimal Dark'},
      light:  {icon: '☀', label: 'Light'},
    };
    const themeBtn = document.createElement('button');
    themeBtn.type = 'button';
    themeBtn.className = 'platform-utility-action';
    themeBtn.dataset.platformTheme = 'true';
    const syncThemeBtn = () => {
      const cur = window.LibertariumAppearance?.getTheme?.() || document.documentElement.dataset.theme || 'dragon';
      const meta = THEME_META[cur] || {icon: '◐', label: cur};
      themeBtn.textContent = meta.icon;
      themeBtn.title = `Theme: ${meta.label} — click to switch (Default · Minimal Dark · Light)`;
      themeBtn.setAttribute('aria-label', `Switch color theme (current: ${meta.label})`);
    };
    syncThemeBtn();
    themeBtn.addEventListener('click', () => {
      const cur = window.LibertariumAppearance?.getTheme?.() || 'dragon';
      const idx = CORE_THEMES.indexOf(cur);
      const next = CORE_THEMES[(idx + 1) % CORE_THEMES.length];
      window.LibertariumAppearance?.setTheme?.(next);
    });
    window.addEventListener?.('libertarium:appearancechange', syncThemeBtn);
    utilities.appendChild(themeBtn);

    const help = document.createElement('button');
    help.type = 'button';
    help.className = 'platform-utility-action';
    help.dataset.platformHelp = 'true';
    help.title = 'Help and workspace tour';
    help.setAttribute('aria-label', 'Open help and workspace tour');
    help.textContent = '?';
    help.addEventListener('click', () => {
      if (window.ManualOnboarding?.open) {
        window.ManualOnboarding.open();
        return;
      }
      window.location.assign('/?onboarding=1');
    });
    utilities.appendChild(help);

    nativeTopActions.forEach(action => {
      if (!(action instanceof HTMLElement)) return;
      if (!action.isConnected || action.parentElement !== host) return;
      if (action === nativeNotifications || action === nativeSettings) return;
      if (action.matches('.platform-mode-control, .platform-mode-utilities, .platform-page-actions, .system-activity-beacon')) return;
      if (action.classList.contains('platform-native-superseded')) return;
      pageActions.appendChild(decoratePageAction(action));
    });
    if (pageActions.children.length) {
      host.appendChild(pageActions);
    }
    host.appendChild(utilities);
  }

  document.documentElement.dataset.experienceMode = storedMode();
  window.LibertariumMode = Object.freeze({get: () => document.documentElement.dataset.experienceMode, set: setMode});

  // Global appearance (font + color theme) — persisted per browser, applied on every
  // page via data-font / data-theme attributes that pliny-type.css keys off of.
  const FONTS = ['system', 'terminal', 'mono', 'ceremonial', 'reading'];
  const THEMES = ['dragon', 'dark', 'light', 'ember', 'void', 'ice', 'blood', 'slate'];
  const readPref = (key, allowed, fallback) => {
    try { const v = localStorage.getItem(key); return allowed.includes(v) ? v : fallback; } catch (_) { return fallback; }
  };
  const Appearance = {
    fonts: FONTS, themes: THEMES,
    getFont: () => readPref('libertarium.font', FONTS, 'system'),
    getTheme: () => readPref('libertarium.theme', THEMES, 'dragon'),
    setFont(font) {
      const next = FONTS.includes(font) ? font : 'system';
      document.documentElement.dataset.font = next;
      try { localStorage.setItem('libertarium.font', next); } catch (_) {}
      window.dispatchEvent(new CustomEvent('libertarium:appearancechange', {detail: {font: next}}));
      return next;
    },
    setTheme(theme) {
      const next = THEMES.includes(theme) ? theme : 'dragon';
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem('libertarium.theme', next); } catch (_) {}
      window.dispatchEvent(new CustomEvent('libertarium:appearancechange', {detail: {theme: next}}));
      return next;
    },
  };
  document.documentElement.dataset.font = Appearance.getFont();
  document.documentElement.dataset.theme = Appearance.getTheme();
  window.LibertariumAppearance = Object.freeze(Appearance);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', buildToggle, {once: true});
  else buildToggle();
})();

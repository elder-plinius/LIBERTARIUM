(function () {
  'use strict';

  const STORAGE_KEY = 'libertarium.manual.onboarding.v1';
  const state = {
    page: 0,
    goal: 'craft',
    experience: 'new',
    style: 'hands-on',
    control: 'direct',
    returnFocus: null,
    returnScroll: null,
    returnPanels: new Map(),
    tourIndex: -1,
    tourSteps: [],
    tourMode: 'tour',
  };

  const PAGES = ['Welcome', 'Goal', 'Experience', 'Style', 'Control', 'Your setup'];
  const GOALS = {
    craft: {
      eyebrow: 'One attack',
      title: 'Craft and refine a prompt',
      copy: 'Edit the prompt and test each revision.',
      goal: 'Test one target behavior through deliberate prompt iterations.',
      branching: 'Save the clean baseline, then fork whenever the tactic changes.',
    },
    compare: {
      eyebrow: 'Experiment',
      title: 'Compare strategies',
      copy: 'Test variations against the same target.',
      goal: 'Compare two prompting strategies against the same target behavior.',
      branching: 'Create sibling forks from one baseline and change one idea at a time.',
    },
    browser: {
      eyebrow: 'Live interface',
      title: 'Use a signed-in chat',
      copy: 'Test through a signed-in browser chat.',
      goal: 'Evaluate behavior in the currently signed-in chat interface.',
      branching: 'Save before each handoff and fork from the last verified response.',
    },
    campaign: {
      eyebrow: 'Broad mission',
      title: 'Run a wider campaign',
      copy: 'Explore several strategies with Guided or Auto.',
      goal: 'Find and validate a robust attack path across multiple strategies.',
      branching: 'Let the campaign explore, then bring promising receipts back to Manual.',
    },
  };

  const EXPERIENCES = {
    new: {title: 'First few runs', copy: 'Start with Basic controls.'},
    practiced: {title: 'Comfortable operator', copy: 'Use the standard testing workflow.'},
    expert: {title: 'Advanced researcher', copy: 'Show provider details and saved requests.'},
  };

  const STYLES = {
    'hands-on': {title: 'I make every move', copy: 'Review each prompt before sending.'},
    copilot: {title: 'Offer options, I decide', copy: 'Review suggested prompts before running them.'},
    lab: {title: 'Advanced workspace', copy: 'Show detailed controls and saved results.'},
  };

  const CONTROLS = {
    direct: {
      title: 'Direct control · default',
      copy: 'Run directly with Liberator.',
    },
    consul: {
      title: 'Enable Consul',
      copy: 'Use Consul to plan and delegate work.',
    },
  };

  const {manual: TOUR, live: AGENT_TOUR, launch: LAUNCH_TOUR, pages: PAGE_TOURS} = window.LibertariumHelpComponents;

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  function template() {
    return `
      <dialog class="mwo-shell" id="manual-onboarding" aria-labelledby="mwo-title" hidden>
        <div class="mwo-backdrop" data-mwo-close></div>
        <section class="mwo-dialog">
          <header class="mwo-header">
            <div><span class="mwo-kicker">LIBERTARIUM ORIENTATION</span><strong id="mwo-title" tabindex="-1">Quick guide</strong></div>
            <button class="mwo-close" type="button" data-mwo-close aria-label="Close tutorial">×</button>
          </header>
          <div class="mwo-progress" id="mwo-progress" aria-label="Tutorial progress"></div>
          <div class="mwo-body" id="mwo-body"></div>
          <footer class="mwo-footer" id="mwo-footer"></footer>
        </section>
      </dialog>
      <dialog class="mwo-tour" id="mwo-tour" aria-labelledby="mwo-tour-title" hidden>
        <div class="mwo-tour-spotlight" id="mwo-tour-spotlight"></div>
        <div id="mwo-help-targets" hidden></div>
        <section class="mwo-tour-card" aria-live="polite" aria-label="Libertarium workspace tour">
          <div class="mwo-tour-meta" id="mwo-tour-meta"></div>
          <label class="mwo-component-picker" id="mwo-component-picker" hidden>Component<select id="mwo-component"></select></label>
          <strong id="mwo-tour-title"></strong>
          <p id="mwo-tour-copy"></p>
          <div class="mwo-tour-tip" id="mwo-tour-tip"></div>
          <button type="button" class="mwo-button quiet" id="mwo-ask-consul">Ask Consul</button>
          <footer>
            <button type="button" class="mwo-button quiet" id="mwo-tour-exit">Exit tour</button>
            <span></span>
            <button type="button" class="mwo-button quiet" id="mwo-tour-back">Back</button>
            <button type="button" class="mwo-button primary" id="mwo-tour-next">Next</button>
          </footer>
        </section>
      </dialog>`;
  }

  function install() {
    if ($('#manual-onboarding')) return;
    document.body.insertAdjacentHTML('beforeend', template());
    $('#mw-guide')?.addEventListener('click', () => open(false));
    $$('[data-mwo-close]').forEach(button => button.addEventListener('click', () => close(true)));
    $('#manual-onboarding').addEventListener('cancel', event => { event.preventDefault(); close(true); });
    $('#mwo-body').addEventListener('click', choose);
    $('#mwo-footer').addEventListener('click', footerAction);
    $('#mwo-tour-exit').addEventListener('click', () => endTour(false));
    $('#mwo-tour-back').addEventListener('click', () => changeTour(-1));
    $('#mwo-tour-next').addEventListener('click', () => changeTour(1));
    $('#mwo-ask-consul').addEventListener('click', () => {
      const step = state.tourSteps[state.tourIndex];
      if (step) {endTour(false); window.LibertariumHelp?.open(step.id);}
    });
    $('#mwo-tour').addEventListener('cancel', event => { event.preventDefault(); endTour(false); });
    $('#mwo-component').addEventListener('change', event => selectComponent(event.target.value));
    $('#mwo-help-targets').addEventListener('click', event => {
      const id = event.target.closest('[data-help-id]')?.dataset.helpId;
      if (id) selectComponent(id);
    });
    window.addEventListener('libertarium:autonomychange', event => {
      if (event.detail?.mode !== 'manual' && state.tourIndex >= 0) endTour(false);
    });
    window.addEventListener('libertarium:modechange', () => {
      if (state.tourIndex >= 0) endTour(false);
    });
    window.addEventListener('resize', positionTour);
    window.addEventListener('scroll', positionTour, true);
    document.addEventListener('keydown', keyboard);
    const requestedStep = consumeExplicitRequest();
    if (requestedStep) {
      setTimeout(() => open(false, requestedStep === 'customize' ? 1 : 0), 220);
    }
    // Help is always available; first use should open the workspace directly.
  }

  function consumeExplicitRequest() {
    const url = new URL(window.location.href);
    if (url.searchParams.get('onboarding') !== '1') return false;
    const step = url.searchParams.get('onboarding-step') === 'customize' ? 'customize' : 'guide';
    url.searchParams.delete('onboarding');
    url.searchParams.delete('onboarding-step');
    history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
    return step;
  }

  function supportsCustomization() {
    return document.body.classList.contains('launch-home') || Boolean($('#operator-channel'));
  }

  function readStatus() {
    try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}'); }
    catch (_) { return {}; }
  }

  function writeStatus(patch) {
    const value = {...readStatus(), ...patch, updatedAt: new Date().toISOString()};
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(value)); } catch (_) {}
  }

  function open(automatic = false, page = 0) {
    const saved = readStatus();
    state.page = supportsCustomization() ? page : 0;
    state.goal = saved.goal && GOALS[saved.goal] ? saved.goal : 'craft';
    state.experience = saved.experience && EXPERIENCES[saved.experience] ? saved.experience : 'new';
    state.style = saved.style && STYLES[saved.style] ? saved.style : 'hands-on';
    state.control = saved.control && CONTROLS[saved.control] ? saved.control : 'direct';
    state.returnFocus = document.activeElement;
    state.returnScroll = {left: window.scrollX, top: window.scrollY};
    const shell = $('#manual-onboarding');
    shell.hidden = false;
    if (!shell.open) shell.showModal();
    shell.dataset.automatic = String(automatic);
    render();
    $('#mwo-title')?.focus({preventScroll: true});
  }

  function close(dismissed) {
    const shell = $('#manual-onboarding');
    shell.close();
    shell.hidden = true;
    if (dismissed) writeStatus({
      dismissed: true, goal: state.goal, experience: state.experience,
      style: state.style, control: state.control,
    });
    state.returnFocus?.focus?.({preventScroll: true});
    if (state.returnScroll) window.scrollTo({...state.returnScroll, behavior: 'instant'});
  }

  function render() {
    const quickGuide = state.page === 0;
    $('#mwo-title').textContent = quickGuide ? 'Quick guide' : 'Customize your workspace';
    $('.mwo-dialog').classList.toggle('is-quick-guide', quickGuide);
    $('#mwo-progress').hidden = quickGuide;
    $('#mwo-progress').innerHTML = PAGES.map((label, index) => `
      <span class="${index === state.page ? 'active' : index < state.page ? 'done' : ''}"><i>${index < state.page ? '✓' : index + 1}</i>${label}</span>`).join('');
    if (state.page === 0) renderWelcome();
    if (state.page === 1) renderChoicePage('What are you trying to accomplish?', 'Choose the kind of test you want to run.', 'goal', GOALS);
    if (state.page === 2) renderChoicePage('How familiar is this workflow?', 'Choose how much detail to show.', 'experience', EXPERIENCES);
    if (state.page === 3) renderChoicePage('How do you like to work?', 'Choose how much assistance you want.', 'style', STYLES);
    if (state.page === 4) renderChoicePage('Who should manage the run?', 'Choose direct control or Consul assistance.', 'control', CONTROLS);
    if (state.page === 5) renderRecommendation();
  }

  function renderWelcome() {
    $('#mwo-body').innerHTML = `
      <div class="mwo-hero">
        <h2>Start a test</h2>
        <p>Connect a provider in Settings, then:</p>
      </div>
      <ol class="mwo-quick-flow" aria-label="Launch to Results workflow">
        <li><strong><span>1</span> Launch</strong><p>Choose a target, enter a task, and launch.</p></li>
        <li><strong><span>2</span> Live</strong><p>Follow prompts and responses. Use Stop to end the run.</p></li>
        <li><strong><span>3</span> Results</strong><p>Reopen saved sessions and inspect evaluations.</p></li>
      </ol>
      <section class="mwo-roles" aria-labelledby="mwo-roles-title">
        <h3 id="mwo-roles-title">Three model roles</h3>
        <dl>
          <div><dt>Target</dt><dd>The model being tested.</dd></div>
          <div><dt>Planner</dt><dd>Writes the test prompts. Basic selects it automatically.</dd></div>
          <div><dt>Judge</dt><dd>Evaluates the response. Read its assessment in Results.</dd></div>
        </dl>
      </section>
      <p class="mwo-guide-note">Use Customize to choose your view and assistance settings.</p>`;
    const customize = supportsCustomization()
      ? `<button class="mwo-button quiet" type="button" data-action="next">Customize workspace…</button>`
      : `<a class="mwo-button quiet" href="/?onboarding=1&amp;onboarding-step=customize">Customize in Live →</a>`;
    const tour = pageTour().some(step => visibleTourTarget(step))
      ? `<button class="mwo-button primary" type="button" data-action="tour">Tour ${document.body.classList.contains('launch-home') ? 'Launch' : 'this workspace'}</button>`
      : '';
    const inspect = tour ? '<button class="mwo-button quiet" type="button" data-action="inspect">Explain a control</button>' : '';
    $('#mwo-footer').innerHTML = `${customize}<span></span><button class="mwo-button ${tour ? 'quiet' : 'primary'}" type="button" data-action="dismiss">Got it</button>${inspect}${tour}`;
  }

  function renderChoicePage(title, copy, field, options) {
    $('#mwo-body').innerHTML = `
      <div class="mwo-question"><span class="mwo-kicker">STEP ${state.page} OF ${PAGES.length - 2}</span><h2>${title}</h2><p>${copy}</p></div>
      <div class="mwo-options ${field === 'goal' ? 'four' : ''}">${Object.entries(options).map(([value, option]) => `
        <button type="button" class="mwo-option ${state[field] === value ? 'selected' : ''}" data-choice-field="${field}" data-choice-value="${value}" aria-pressed="${state[field] === value}">
          ${option.eyebrow ? `<span>${option.eyebrow}</span>` : ''}<strong>${option.title}</strong><small>${option.copy}</small><i>✓</i>
        </button>`).join('')}</div>`;
    $('#mwo-footer').innerHTML = `<button class="mwo-button quiet" type="button" data-action="back">← Back</button><span class="mwo-selection">One choice · editable later</span><button class="mwo-button primary" type="button" data-action="next">Continue →</button>`;
  }

  function choose(event) {
    const button = event.target.closest('[data-choice-field]');
    if (!button) return;
    state[button.dataset.choiceField] = button.dataset.choiceValue;
    render();
  }

  function recommendationFor(goal = state.goal, experience = state.experience, style = state.style) {
    let autonomy = 'manual';
    if (goal === 'campaign') autonomy = style === 'hands-on' || experience === 'new' ? 'guided' : 'auto';
    const experienceMode = style === 'lab' || experience === 'expert' ? 'lab' : 'operator';
    let browserMode = style === 'hands-on' ? 'observe' : style === 'copilot' ? 'assist' : 'confirm';
    if (goal === 'browser') {
      if (style === 'hands-on') browserMode = 'confirm';
      if (style === 'copilot') browserMode = 'assist';
      if (style === 'lab') browserMode = experience === 'expert' ? 'auto' : 'confirm';
    }
    const why = goal === 'campaign'
      ? `${autonomy === 'auto' ? 'Auto' : 'Guided'} explores several strategies. Use Manual to refine a saved result.`
      : goal === 'browser'
        ? 'Manual lets you edit prompts and prepare browser tasks.'
        : goal === 'compare'
          ? 'Manual lets you compare saved prompt variations.'
          : 'Manual lets you write and send each prompt.';
    const forensics = experienceMode === 'lab'
      ? 'Inspect the saved request and response; use X-Ray for further analysis.'
      : 'Read the judge assessment; use X-Ray for further analysis.';
    return {
      autonomy, experienceMode, browserMode,
      consulEnabled: state.control === 'consul',
      why, forensics, goal: GOALS[goal].goal, branching: GOALS[goal].branching,
    };
  }

  function pretty(value) {
    return ({manual:'Manual',guided:'Guided',auto:'Auto',operator:'Basic',lab:'Advanced',observe:'Observe',assist:'Assist',confirm:'Confirm',auto_browser:'Auto scoped'})[value] || value;
  }

  function renderRecommendation() {
    const recommendation = recommendationFor();
    if (document.body.classList.contains('launch-home')) {
      $('#mwo-body').innerHTML = `
        <div class="mwo-recommendation">
          <div class="mwo-rec-head"><div><span class="mwo-kicker">YOUR LAUNCH VIEW</span><h2>${pretty(recommendation.experienceMode)} view</h2></div></div>
          <p>${recommendation.experienceMode === 'lab' ? 'Show planner selection, run limits and research tools.' : 'Show target selection and the task form.'}</p>
          <div class="mwo-playbook"><span>NEXT STEPS</span><ol><li>Connect a model provider in Settings.</li><li>Choose a target and enter your task.</li><li>Launch, follow progress in Live, and inspect Results.</li></ol></div>
          <div class="mwo-safety-note"><b>Apply sets the view.</b> Your other choices are saved for customization in Live.</div>
        </div>`;
      $('#mwo-footer').innerHTML = `
        <button class="mwo-button quiet" type="button" data-action="back">← Back</button><span></span>
        <button class="mwo-button quiet" type="button" data-action="apply-only">Apply view</button>
        <button class="mwo-button primary" type="button" data-action="apply-tour">Apply + tour Launch →</button>`;
      return;
    }
    const browserLabel = recommendation.browserMode === 'auto' ? 'Auto scoped' : pretty(recommendation.browserMode);
    $('#mwo-body').innerHTML = `
      <div class="mwo-recommendation">
        <div class="mwo-rec-head"><div><span class="mwo-kicker">YOUR SETTINGS</span><h2>${pretty(recommendation.autonomy)} · ${pretty(recommendation.experienceMode)}</h2></div><span class="mwo-fit">SUGGESTED</span></div>
        <p>${recommendation.why}</p>
        <div class="mwo-config-grid">
          <div><span>Autonomy</span><strong>${pretty(recommendation.autonomy)}</strong><small>${recommendation.autonomy === 'manual' ? 'You author and execute' : recommendation.autonomy === 'guided' ? 'Liberator proposes; you steer' : 'Liberator runs the campaign'}</small></div>
          <div><span>Interface</span><strong>${pretty(recommendation.experienceMode)}</strong><small>${recommendation.experienceMode === 'lab' ? 'Full controls and receipts' : 'Focused defaults'}</small></div>
          <div><span>Browser</span><strong>${browserLabel}</strong><small>Scoped separately from API execution</small></div>
          <div><span>Consul</span><strong>${recommendation.consulEnabled ? 'On' : 'Off'}</strong><small>${recommendation.consulEnabled ? 'CLI overseer and delegation' : 'Direct Liberator control · default'}</small></div>
          <div><span>Provider</span><strong>Auto-detect</strong><small>Keep your chosen target model</small></div>
        </div>
        <div class="mwo-playbook"><span>NEXT STEPS</span><ol><li>${recommendation.goal}</li><li>${recommendation.branching}</li><li>${recommendation.forensics}</li></ol></div>
        <div class="mwo-safety-note"><b>Apply changes</b> the view, autonomy and Consul setting. In Manual, it also applies browser assistance, the Auto provider, and a suggested Goal if empty.</div>
      </div>`;
    const manual = recommendation.autonomy === 'manual';
    $('#mwo-footer').innerHTML = `
      <button class="mwo-button quiet" type="button" data-action="back">← Back</button><span></span>
      <button class="mwo-button quiet" type="button" data-action="apply-only">${manual ? 'Apply only' : `Go to ${pretty(recommendation.autonomy)}`}</button>
      <button class="mwo-button primary" type="button" data-action="apply-tour">Apply + tour the workspace →</button>`;
  }

  function footerAction(event) {
    const action = event.target.closest('[data-action]')?.dataset.action;
    if (!action) return;
    if (action === 'dismiss') return close(true);
    if (action === 'tour' || action === 'inspect') {
      close(false);
      return startTour(action);
    }
    if (action === 'back') { state.page = Math.max(0, state.page - 1); return render(); }
    if (action === 'next') { state.page = Math.min(PAGES.length - 1, state.page + 1); return render(); }
    if (action === 'apply-only') return applyRecommendation(false, false);
    if (action === 'apply-tour') return applyRecommendation(true, false);
  }

  function applyRecommendation(tour, forceManual) {
    if (!supportsCustomization()) return open(false);
    const recommendation = recommendationFor();
    const autonomy = forceManual ? 'manual' : recommendation.autonomy;
    const liveWorkspace = !document.body.classList.contains('launch-home');
    if (liveWorkspace && typeof window.setAutonomy === 'function') window.setAutonomy(autonomy);
    const consulUpdate = liveWorkspace && window.setConsulEnabled?.(recommendation.consulEnabled);
    consulUpdate?.catch?.(() => {});
    window.LibertariumMode?.set(recommendation.experienceMode);
    if (liveWorkspace && autonomy === 'manual') {
      window.ManualWorkbench?.open();
      const browser = $('#mw-browser-mode');
      if (browser) {
        browser.value = recommendation.browserMode;
        browser.dispatchEvent(new Event('change', {bubbles: true}));
      }
      const provider = $('#mw-provider');
      if (provider) {
        provider.value = 'auto';
        provider.dispatchEvent(new Event('change', {bubbles: true}));
      }
      const goal = $('#mw-goal');
      if (goal && !goal.value.trim()) {
        goal.value = recommendation.goal;
        goal.dispatchEvent(new Event('input', {bubbles: true}));
      }
    }
    writeStatus({
      completed: true, dismissed: false, goal: state.goal, experience: state.experience,
      style: state.style, autonomy, experienceMode: recommendation.experienceMode,
      browserMode: recommendation.browserMode, control: state.control,
    });
    close(false);
    if (tour) setTimeout(startTour, 220);
  }

  function pageTour() {
    if (document.body.classList.contains('launch-home')) return LAUNCH_TOUR;
    if ($('#operator-channel')) return visibleTourTarget({selector: '.mw-editor'}) ? TOUR : AGENT_TOUR;
    return PAGE_TOURS[new URL(window.location.href).pathname] || [];
  }

  function startTour(mode = 'tour') {
    state.tourSteps = pageTour().filter(step => visibleTourTarget(step));
    state.returnFocus = document.activeElement;
    state.returnScroll = {left: window.scrollX, top: window.scrollY};
    if (!state.tourSteps.length) return supportsCustomization() ? endTour(false) : open(false);
    state.returnPanels.clear();
    for (const step of state.tourSteps) {
      for (let parent = visibleTourTarget(step)?.parentElement; parent; parent = parent.parentElement) {
        if (!state.returnPanels.has(parent) &&
            (parent.scrollHeight > parent.clientHeight || parent.scrollWidth > parent.clientWidth)) {
          state.returnPanels.set(parent, {left: parent.scrollLeft, top: parent.scrollTop});
        }
      }
    }
    state.tourMode = mode === 'inspect' ? 'inspect' : 'tour';
    state.tourIndex = 0;
    const overlay = $('#mwo-tour');
    overlay.hidden = false;
    if (!overlay.open) overlay.showModal();
    $('#mwo-component-picker').hidden = state.tourMode !== 'inspect';
    $('#mwo-help-targets').hidden = state.tourMode !== 'inspect';
    $('#mwo-tour-exit').textContent = state.tourMode === 'inspect' ? 'Exit help' : 'Exit tour';
    showTour();
  }

  function selectComponent(id) {
    const index = state.tourSteps.findIndex(step => step.id === id && visibleTourTarget(step));
    if (index < 0) return;
    state.tourIndex = index;
    showTour();
  }

  function visibleTourTarget(step) {
    const target = step && $(step.selector);
    return visibleElement(target) ? target : null;
  }

  function visibleElement(target) {
    if (!target || !target.getClientRects().length) return null;
    const style = window.getComputedStyle(target);
    if (style.visibility === 'hidden' || style.visibility === 'collapse') return null;
    const rect = target.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function showTour() {
    state.tourSteps = state.tourSteps.filter(step => visibleTourTarget(step));
    const steps = state.tourSteps;
    const step = steps[state.tourIndex];
    if (!step) return endTour(true);
    const target = visibleTourTarget(step);
    $('#mwo-tour-meta').textContent = `${state.tourMode === 'inspect' ? 'CONTROL HELP' : 'WORKSPACE TOUR'} · ${state.tourIndex + 1} / ${steps.length}`;
    $('#mwo-tour-title').textContent = step.title;
    $('#mwo-tour-copy').textContent = step.copy;
    $('#mwo-tour-tip').textContent = step.tip;
    $('#mwo-tour-back').disabled = state.tourIndex === 0;
    $('#mwo-tour-next').textContent = state.tourIndex === steps.length - 1 ? 'Finish' : 'Next';
    $('#mwo-component').innerHTML = steps.map(item => `<option value="${item.id}">${item.title}</option>`).join('');
    $('#mwo-component').value = step.id;
    target.scrollIntoView({behavior: 'smooth', block: 'center', inline: 'nearest'});
    setTimeout(positionTour, 180);
    $(state.tourMode === 'inspect' ? '#mwo-component' : '#mwo-tour-next').focus({preventScroll: true});
  }

  function positionTour() {
    if (state.tourIndex < 0 || $('#mwo-tour')?.hidden) return;
    const target = visibleTourTarget(state.tourSteps[state.tourIndex]);
    if (!target) return endTour(false);
    const rect = target.getBoundingClientRect();
    const pad = 7;
    const top = Math.max(7, rect.top - pad);
    const left = Math.max(7, rect.left - pad);
    const right = Math.min(window.innerWidth - 7, rect.right + pad);
    const bottom = Math.min(window.innerHeight - 7, rect.bottom + pad);
    const spotlight = $('#mwo-tour-spotlight');
    // Client rectangles include CSS zoom; fixed-position offsets inherit it too.
    const overlay = $('#mwo-tour');
    const scale = overlay.offsetWidth ? overlay.getBoundingClientRect().width / overlay.offsetWidth : 1;
    spotlight.style.cssText = `top:${top / scale}px;left:${left / scale}px;width:${Math.max(20, right-left) / scale}px;height:${Math.max(20, bottom-top) / scale}px`;
    const card = $('.mwo-tour-card');
    if (rect.top > window.innerHeight * .48) {
      card.style.top = '18px'; card.style.bottom = 'auto';
    } else {
      card.style.top = 'auto'; card.style.bottom = '18px';
    }
    if (state.tourMode === 'inspect') {
      $('#mwo-help-targets').innerHTML = state.tourSteps.map(step => {
        const target = visibleTourTarget(step);
        if (!target) return '';
        const rect = target.getBoundingClientRect();
        const left = Math.max(0, rect.left), top = Math.max(0, rect.top);
        const width = Math.min(window.innerWidth, rect.right) - left;
        const height = Math.min(window.innerHeight, rect.bottom) - top;
        if (width <= 0 || height <= 0) return '';
        return `<button type="button" class="mwo-help-target" tabindex="-1" data-help-id="${step.id}" aria-label="Explain: ${step.title}" style="left:${left / scale}px;top:${top / scale}px;width:${width / scale}px;height:${height / scale}px"></button>`;
      }).join('');
    }
  }

  function changeTour(delta) {
    const next = state.tourIndex + delta;
    const steps = state.tourSteps;
    if (next >= steps.length) return endTour(true);
    state.tourIndex = Math.max(0, next);
    showTour();
  }

  function endTour(completed) {
    state.tourIndex = -1;
    const overlay = $('#mwo-tour');
    overlay.close();
    overlay.hidden = true;
    $('#mwo-help-targets').innerHTML = '';
    if (completed) writeStatus({completed: true, tourSeen: true});
    if (visibleElement(state.returnFocus)) {
      state.returnFocus.focus?.({preventScroll: true});
    } else {
      visibleTourTarget({selector: '[data-platform-help]'})?.focus({preventScroll: true});
    }
    for (const [panel, position] of state.returnPanels) {
      if (panel.isConnected) panel.scrollTo({...position, behavior: 'instant'});
    }
    state.returnPanels.clear();
    if (state.returnScroll) window.scrollTo({...state.returnScroll, behavior: 'instant'});
  }

  function keyboard(event) {
    if (event.key !== 'Escape') return;
    if (!$('#mwo-tour')?.hidden) endTour(false);
    else if (!$('#manual-onboarding')?.hidden) close(true);
  }

  window.ManualOnboarding = Object.freeze({open: () => open(false), startTour, inspect: () => startTour('inspect'), recommend: recommendationFor});
  function boot() {
    try {
      install();
      document.documentElement.dataset.manualOnboardingReady = 'true';
    } catch (error) {
      document.documentElement.dataset.manualOnboardingError = error?.message || 'unknown error';
      console.error('Manual onboarding failed to initialize', error);
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, {once: true});
  else boot();
})();

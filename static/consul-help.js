(() => {
  'use strict';
  const DRAFT_KEY = 'libertarium.consulHelp';
  const STEPS_KEY = 'libertarium.recentHelpSteps';
  const catalog = window.LibertariumHelpComponents;
  const pages = {'/agent.html': [...catalog.manual, ...catalog.live], '/index.html': catalog.launch, ...catalog.pages};
  const currentPage = location.pathname === '/' ? '/agent.html' : location.pathname;
  function recentSteps() {
    try {
      const raw = sessionStorage.getItem(STEPS_KEY) || '[]';
      if (raw.length > 8192) return [];
      const rows = JSON.parse(raw);
      return Array.isArray(rows) ? rows.filter(row => row && Number.isSafeInteger(row.at) &&
        row.at >= Date.now() - 3600000 && row.at <= Date.now() && pages[row.page] &&
        ['visit','activate','change'].includes(row.action) && typeof row.component === 'string' &&
        (row.action === 'visit' ? !row.component : pages[row.page].some(item => item.id === row.component)))
        .slice(-12).map(({page, component, action, at}) => ({page, component, action, at})) : [];
    } catch (_) { return []; }
  }
  function rememberStep(action, component = '') {
    if (!pages[currentPage]) return;
    const rows = recentSteps(), last = rows[rows.length - 1];
    if (last?.page === currentPage && last.component === component && last.action === action && Date.now() - last.at < 1000) return;
    rows.push({page: currentPage, component, action, at: Date.now()});
    try { sessionStorage.setItem(STEPS_KEY, JSON.stringify(rows.slice(-12))); } catch (_) {}
  }
  function recordControl(event) {
    if (!event.isTrusted || !(event.target instanceof Element) || event.target.closest('.consul-help-context')) return;
    if (event.type === 'click' ? !event.target.closest('button,a,[role=button]') :
        !event.target.matches('select,input[type=checkbox],input[type=radio]')) return;
    let selected;
    for (const item of pages[currentPage] || []) {
      const element = event.target.closest(item.selector);
      if (element && (!selected || selected.element.contains(element))) selected = {item, element};
    }
    if (selected) rememberStep(event.type === 'click' ? 'activate' : 'change', selected.item.id);
  }
  document.addEventListener('click', recordControl, true);
  document.addEventListener('change', recordControl, true);
  window.addEventListener('pageshow', () => rememberStep('visit'));
  if (document.readyState === 'complete') rememberStep('visit');
  let panel, input, form, selection = null, resolved = null, controller, revision = 0, edited = false;
  let screenshot = null, imageRevision = 0, imagePending = false, imageError = '';
  const node = name => panel.querySelector('[data-help-' + name + ']');
  function remember() {
    try {
      sessionStorage.setItem(DRAFT_KEY, JSON.stringify({session: localStorage.getItem('libertarium.consulSession') || '', selection}));
    } catch (_) {}
  }
  function install() {
    if (panel) return true;
    form = document.querySelector('#orchestrator-form, #shared-consul-form');
    input = document.querySelector('#orchestrator-input, #shared-consul-input');
    if (!form || !input) return false;
    panel = document.createElement('section');
    panel.className = 'consul-help-context'; panel.hidden = true;
    panel.setAttribute('aria-label', 'Consul help context');
    panel.innerHTML = `<fieldset><legend>Help · replies only</legend>
      <div class="consul-help-heading"><strong data-help-title></strong><button type="button" data-help-finish>Finish help</button></div>
      <details><summary>Attached context</summary><p>Includes this conversation, memory and run status.</p><p data-help-copy></p><p data-help-state></p>
        <div data-help-docs></div><pre data-help-setup hidden></pre>
        <label><input type="checkbox" data-help-source> Include relevant application code</label>
        <div data-help-source-preview hidden></div>
        <label>Screenshot (optional)<input type="file" accept="image/png,image/jpeg" data-help-image></label>
        <p>Review before sending. The image goes to your Consul route for this question. This app saves only its dimensions and hash.</p>
        <img data-help-image-preview hidden src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" alt="Screenshot to send to Consul">
        <button type="button" data-help-image-remove hidden>Remove screenshot</button>
        <p data-help-image-status role="status"></p>
        <label data-help-field-label hidden>Include saved text<select data-help-field></select></label>
        <pre data-help-quote hidden></pre>
        <label><input type="checkbox" data-help-steps> Include recent page and control use</label>
        <div data-help-step-preview hidden><p>Last 12 steps in this tab, within one hour. No typed text or screenshots.</p><ol data-help-step-list></ol>
          <button type="button" data-help-step-refresh>Update steps</button><button type="button" data-help-step-clear>Clear steps</button></div>
      </details><div data-help-questions><button type="button">What does this do?</button> <button type="button">What should I do next?</button></div><p data-help-status role="status"></p>
      <button type="button" data-help-retry hidden>Retry loading context</button>
    </fieldset>`;
    form.prepend(panel);
    node('finish').addEventListener('click', () => {reset(); input.focus();});
    node('questions').addEventListener('click', event => {
      if (event.target.tagName !== 'BUTTON') return;
      if (!input.value.trim() || ['What does this control do?', 'What does this entry tell us?', 'What does this do?', 'What should I do next?'].includes(input.value)) {
        input.value = event.target.textContent;
      }
      input.focus();
    });
    node('retry').addEventListener('click', () => load(selection));
    node('source').addEventListener('change', () => load({...selection, include_source: node('source').checked}));
    node('image').addEventListener('change', () => prepareImage(node('image').files[0]));
    node('image-remove').addEventListener('click', clearImage);
    node('field').addEventListener('change', () => {
      if (selection?.evidence) load({...selection, evidence: {...selection.evidence, field: node('field').value}});
    });
    node('steps').addEventListener('change', () => {
      const next = {...selection};
      if (node('steps').checked) next.recent_ui = recentSteps();
      else delete next.recent_ui;
      load(next);
    });
    node('step-refresh').addEventListener('click', () => load({...selection, recent_ui: recentSteps()}));
    node('step-clear').addEventListener('click', () => {
      try { sessionStorage.removeItem(STEPS_KEY); } catch (_) {}
      load({...selection, recent_ui: []});
    });
    return true;
  }
  function clearImage() {
    ++imageRevision; screenshot = null; imagePending = false; imageError = '';
    if (!panel) return;
    node('image').value = ''; node('image-preview').removeAttribute('src');
    node('image-preview').hidden = true; node('image-remove').hidden = true;
    node('image-status').textContent = '';
  }
  async function prepareImage(file) {
    clearImage();
    if (!file) return;
    const ticket = imageRevision;
    imagePending = true; node('image-status').textContent = 'Preparing screenshot…';
    node('image-remove').hidden = false;
    let bitmap;
    try {
      if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 8 * 1024 * 1024) {
        throw new Error('Select a PNG or JPEG under 8 MiB.');
      }
      bitmap = await createImageBitmap(file);
      if (!bitmap.width || !bitmap.height || bitmap.width * bitmap.height > 40000000) {
        throw new Error('Screenshot dimensions are too large. Crop it before attaching.');
      }
      if (ticket !== imageRevision) return;
      const canvas = document.createElement('canvas');
      let scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height)), value;
      for (let attempt = 0; attempt < 6; attempt++) {
        canvas.width = Math.max(1, Math.floor(bitmap.width * scale));
        canvas.height = Math.max(1, Math.floor(bitmap.height * scale));
        canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        value = canvas.toDataURL('image/png');
        if (value.length <= 1048598) break;
        scale *= .75;
      }
      if (!value.startsWith('data:image/png;base64,') || value.length > 1048598) {
        throw new Error('Screenshot is too large. Crop it before attaching.');
      }
      screenshot = value; node('image-preview').src = value; node('image-preview').hidden = false;
      node('image-status').textContent = `${canvas.width} × ${canvas.height} · ready to send`;
    } catch (error) {
      if (ticket === imageRevision) {imageError = error.message; node('image-status').textContent = imageError;}
    } finally {
      bitmap?.close();
      if (ticket === imageRevision) imagePending = false;
    }
  }
  function render() {
    panel.hidden = !selection;
    if (!selection) return;
    const control = resolved?.context?.control;
    const activity = resolved?.context?.activity;
    node('source').checked = selection.include_source === true;
    node('source-preview').hidden = !node('source').checked;
    node('source-preview').replaceChildren();
    for (const row of resolved?.context?.source || []) {
      const details = document.createElement('details'), heading = document.createElement('summary'), excerpt = document.createElement('pre');
      heading.textContent = `${row.file}:${row.start_line}–${row.end_line} (excerpt)`;
      excerpt.textContent = row.text;
      details.append(heading, excerpt); node('source-preview').append(details);
    }
    if (resolved && node('source').checked && !resolved.context.source?.length) {
      node('source-preview').textContent = 'No source excerpt available in this installation.';
    }
    node('docs').replaceChildren();
    for (const row of resolved?.context?.documentation || []) {
      const details = document.createElement('details'), heading = document.createElement('summary'), excerpt = document.createElement('pre');
      heading.textContent = `${row.document} · ${row.heading}${row.clipped ? ' (excerpt)' : ''}`;
      excerpt.textContent = row.text;
      details.append(heading, excerpt); node('docs').append(details);
    }
    const setup = resolved?.context?.setup;
    node('setup').hidden = !setup;
    if (setup) {
      const observed = setup.observations;
      const lines = [`Server: ${observed.environment}`];
      if (setup.selected_step) lines.push(`Selected step: ${setup.selected_step} · ${setup.steps[setup.selected_step - 1].title}`);
      if ('installed' in observed) lines.push(`${setup.label}: ${observed.installed ? 'Detected' : 'Not detected'}`);
      for (const [name, found] of Object.entries(observed.requirements || {})) lines.push(`${name.replaceAll('_', ' ')}: ${found ? 'Detected' : 'Missing'}`);
      const check = observed.last_credential_check;
      if (check) lines.push(`Credential check: ${check.status.replaceAll('_', ' ')} at ${new Date(check.checked_at * 1000).toLocaleTimeString()}${check.stale ? ' (stale)' : ''}. Model access not checked.`);
      lines.push(...setup.steps.map((item, index) => `${index + 1}. ${item.title}\n${item.text}${item.command ? '\n' + item.command : ''}`));
      node('setup').textContent = lines.join('\n\n');
    } else node('setup').textContent = '';
    node('steps').checked = Array.isArray(selection.recent_ui);
    node('step-preview').hidden = !node('steps').checked;
    node('step-list').replaceChildren();
    for (const row of resolved?.context?.recent_ui || []) {
      const li = document.createElement('li');
      li.textContent = `${new Date(row.at).toLocaleTimeString()} · ${row.page} · ${row.action} · ${row.title}`;
      node('step-list').append(li);
    }
    if (node('steps').checked && !selection.recent_ui.length) node('step-list').textContent = 'No recent steps selected.';
    node('title').textContent = control?.title || 'Loading context…';
    node('copy').textContent = control ? `${control.copy} ${control.tip}` : '';
    node('state').textContent = activity ? [
      `Entry: ${activity.kind} · ${activity.state}.`,
      `Session: ${activity.session.status}.`,
      `Evaluation: ${activity.evaluation_status || 'not recorded in this entry'}.`,
      activity.metadata?.review_required ? 'Review required.' : '',
    ].join(' ') : '';
    node('field-label').hidden = !activity;
    node('field').replaceChildren();
    for (const [value, label] of [['', 'Metadata only'], ...(resolved?.fields || []).map(field =>
      [field.name, `${field.name.replaceAll('_', ' ')} · ${field.retained_chars} characters`])]) {
      const option = document.createElement('option'); option.value = value; option.textContent = label;
      node('field').append(option);
    }
    node('field').value = selection.evidence?.field || '';
    const quoted = activity?.retained_text;
    node('quote').hidden = !quoted;
    node('quote').textContent = quoted ? `${quoted.origin}${quoted.clipped ? ' · first 2,000 characters' : ''}\n${quoted.text}` : '';
  }
  async function load(value) {
    if (!install()) return;
    const ticket = ++revision;
    controller?.abort(); controller = new AbortController();
    selection = JSON.parse(JSON.stringify(value)); resolved = null; edited = true; remember();
    render(); node('status').textContent = 'Loading attached context…'; node('retry').hidden = true;
    try {
      const response = await fetch('/api/help/context', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(selection), signal: controller.signal});
      const data = await response.json();
      if (ticket !== revision) return;
      if (!response.ok || data.error) throw new Error(data.error || `HTTP ${response.status}`);
      resolved = data; selection = data.selection; render(); node('status').textContent = '';
    } catch (error) {
      if (ticket === revision) {node('status').textContent = error.message; node('retry').hidden = false;}
    } finally {
      if (ticket === revision) controller = null;
    }
  }
  function reset() {
    clearImage();
    ++revision; controller?.abort(); controller = null;
    selection = null; resolved = null; edited = true;
    remember();
    if (panel) {panel.hidden = true; node('quote').textContent = ''; node('status').textContent = '';}
  }
  function restore(value) {
    if (edited) {remember(); return;}
    if (!install()) return;
    try {
      const saved = JSON.parse(sessionStorage.getItem(DRAFT_KEY));
      if (saved && saved.session === (localStorage.getItem('libertarium.consulSession') || '')) {
        if (saved.selection) load(saved.selection);
        else reset();
        return;
      }
    } catch (_) {}
    if (value) {resolved = value; selection = value.selection; render();}
  }
  function payload() {
    if (!selection) return null;
    if (!resolved || controller) throw new Error('Load the help context before sending.');
    if (imagePending) throw new Error('Wait for the screenshot preview before sending.');
    if (imageError) throw new Error('Replace or remove the screenshot before sending.');
    return {...JSON.parse(JSON.stringify(selection)), ...(screenshot ? {screenshot} : {})};
  }
  function setBusy(busy) {
    if (panel) panel.querySelector('fieldset').disabled = busy;
  }
  function open(component, evidence = null, setupStep = null) {
    if (!install()) return;
    window.dispatchEvent(new CustomEvent('libertarium:open-consul'));
    if (form.getAttribute('aria-busy') === 'true') return;
    clearImage();
    load({component, ...(evidence ? {evidence} : {}), ...(setupStep === null ? {} : {setup_step: setupStep})});
    if (!input.value.trim()) input.value = evidence ? 'What does this entry tell us?' : 'What does this control do?';
    input.focus();
  }
  window.LibertariumHelp = Object.freeze({open, payload, restore, reset, setBusy, sent: clearImage, active: () => !!selection});
})();

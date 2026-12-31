(() => {
  'use strict';
  let dialog, target, data, step = 0, revision = 0, checking = false, returnFocus;
  let installPlan = null, installBusy = false, poll;
  const positions = new Map();
  const node = name => dialog.querySelector(`[data-setup-${name}]`);
  const labels = {credentials_present: 'Credentials present; model access not checked.',
    unverified: 'Sign-in unverified.', timeout: 'Credential check timed out.',
    not_installed: 'CLI not detected.', manual_check: 'Check sign-in in the terminal.'};
  async function request(url, body) {
    const response = await fetch(url, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const value = await response.json();
    if (!response.ok || value.error) throw new Error(value.error || `HTTP ${response.status}`);
    return value;
  }
  function install() {
    if (dialog) return;
    dialog = document.createElement('dialog');
    dialog.className = 'setup-walkthrough'; dialog.setAttribute('aria-labelledby', 'setup-walkthrough-title');
    dialog.innerHTML = `<header><h2 id="setup-walkthrough-title"></h2><button type="button" data-setup-close aria-label="Close setup walkthrough">×</button></header>
      <p data-setup-progress role="status"></p><h3 data-setup-heading tabindex="-1"></h3><p data-setup-text></p>
      <a data-setup-guide target="_blank" rel="noopener noreferrer" hidden>Official installation guide</a>
      <pre data-setup-command hidden></pre><button type="button" data-setup-copy hidden>Copy command</button>
      <section data-setup-installer hidden aria-label="Install components">
        <p>Install for the server account in Libertarium's data directory. Existing installations are preserved. Follow the terminal steps afterward.</p>
        <p data-setup-install-status role="status"></p><pre data-setup-install-plan hidden></pre>
        <button type="button" data-setup-install-preview>Review installation</button>
        <button type="button" data-setup-install-start hidden>Install</button>
      </section>
      <section aria-label="Server checks"><ul data-setup-observations></ul><p data-setup-status role="status"></p>
        <button type="button" data-setup-refresh>Recheck detection</button> <button type="button" data-setup-action hidden></button></section>
      <p data-setup-error role="alert"></p><footer><button type="button" data-setup-back>Back</button>
        <button type="button" data-setup-help>Ask Consul</button><button type="button" data-setup-next>Next</button></footer>`;
    document.body.append(dialog);
    node('close').addEventListener('click', close);
    dialog.addEventListener('cancel', event => {event.preventDefault(); close();});
    node('back').addEventListener('click', () => move(-1));
    node('next').addEventListener('click', () => step + 1 === data.steps.length ? close() : move(1));
    node('refresh').addEventListener('click', () => load());
    node('copy').addEventListener('click', async () => {
      try {await navigator.clipboard.writeText(data.steps[step].command); node('status').textContent = 'Command copied. Run it in the server terminal.';}
      catch {node('status').textContent = 'Copy unavailable. Select and copy the command above.';}
    });
    node('help').addEventListener('click', () => action('help'));
    node('install-preview').addEventListener('click', () => installation('preview'));
    node('install-start').addEventListener('click', () => installation('start'));
    node('action').addEventListener('click', async () => {
      const selected = data.steps[step].action;
      if (selected !== 'credentials') {action(selected); return;}
      if (checking) return;
      checking = true; render(); node('status').textContent = 'Checking credentials…';
      const selectedTarget = target, ticket = revision;
      try {
        const result = await request('/api/settings/cli-auth', {adapter: selectedTarget});
        if (ticket === revision && dialog.open) {
          if (await load()) node('status').textContent = labels[result.status] || 'Another check is running. Retry shortly.';
        }
      } catch (error) {if (ticket === revision) node('error').textContent = error.message;}
      finally {checking = false; if (dialog.open) render();}
    });
  }
  async function installation(action) {
    if (installBusy) return;
    const selectedTarget = target, ticket = revision;
    const body = action === 'preview' ? {target} : {plan_id: installPlan?.id};
    if (action === 'start' && !installPlan) return;
    installBusy = true; node('error').textContent = ''; render();
    node('install-status').textContent = action === 'preview' ? 'Reading package version…' : 'Starting installation…';
    try {
      const value = await request(action === 'preview' ? '/api/setup/install/preview' : '/api/setup/install/start', body);
      if (ticket !== revision || target !== selectedTarget || !dialog.open) return;
      if (action === 'preview') installPlan = value;
      else {installPlan = null; await load();}
    } catch (error) {if (ticket === revision && dialog.open) node('error').textContent = error.message;}
    finally {installBusy = false; if (dialog.open) render();}
  }
  function action(name) {
    const selected = target;
    close();
    window.dispatchEvent(new CustomEvent('libertarium:setup-action', {detail: {action: name, target: selected, step: step + 1}}));
  }
  function close() {
    ++revision;
    clearTimeout(poll);
    dialog.close();
    if (returnFocus?.isConnected) returnFocus.focus();
  }
  function move(delta) {
    step += delta; positions.set(target, step); render(); node('heading').focus();
  }
  function render() {
    const current = data?.steps[step];
    node('back').disabled = !current || step === 0;
    node('next').disabled = !current;
    node('help').disabled = !current;
    node('refresh').disabled = checking || installBusy;
    if (!current) return;
    const installer = data.installation, job = installer?.job;
    const running = job?.status === 'installing';
    node('installer').hidden = step !== 1 || !installer?.supported;
    node('install-preview').disabled = installBusy || running || !installer?.available || data.observations.installed || data.observations.environment_prepared;
    node('install-start').hidden = !installPlan;
    node('install-start').disabled = installBusy || running;
    node('install-plan').hidden = !installPlan;
    node('install-plan').textContent = installPlan ? `${installPlan.package} · ${installPlan.version}\n${installPlan.destination}\n\n${(installPlan.commands || [installPlan.command]).map(command => command.join(' ')).join('\n')}` : '';
    if (installPlan?.notice) node('install-plan').textContent += '\n\n' + installPlan.notice;
    if (!installBusy) node('install-status').textContent = job?.message || (installer?.available ? '' : `Requires ${installer?.prerequisite || 'the documented prerequisites'}.`);
    dialog.querySelector('h2').textContent = `Set up ${data.label}`;
    node('progress').textContent = `Step ${step + 1} of ${data.steps.length}`;
    node('heading').textContent = current.title; node('text').textContent = current.text;
    node('command').hidden = node('copy').hidden = !current.command;
    node('command').textContent = current.command || '';
    node('guide').hidden = !current.url;
    if (current.url) node('guide').href = current.url;
    else node('guide').removeAttribute('href');
    node('next').textContent = step + 1 === data.steps.length ? 'Finish walkthrough' : 'Next';
    const actionLabels = {credentials: 'Check sign-in', routes: 'Choose routes', providers: 'Connect Anthropic', preflight: 'Open browser setup'};
    node('action').hidden = !actionLabels[current.action];
    node('action').textContent = actionLabels[current.action] || '';
    node('action').disabled = checking || current.action === 'credentials' && !data.observations.installed;
    const observed = data.observations;
    const lines = [`Server: ${observed.environment}`];
    if (observed.runtime_issue) lines.push(observed.runtime_issue);
    if ('installed' in observed) lines.push(`${data.label}: ${observed.installed ? 'Detected' : 'Not detected'}`);
    const names = {anthropic_package: 'Anthropic SDK', anthropic_api_key: 'Anthropic API key', screen_capture: 'Screen capture backend', local_input: 'Mouse and keyboard'};
    for (const [key, found] of Object.entries(observed.requirements || {})) lines.push(`${names[key]}: ${found ? 'Detected' : 'Missing'}`);
    const checked = observed.last_credential_check;
    if (checked) lines.push(`Last check ${new Date(checked.checked_at * 1000).toLocaleTimeString()}${checked.stale ? ' (stale)' : ''}: ${labels[checked.status]}`);
    node('observations').replaceChildren(...lines.map(text => {const li = document.createElement('li'); li.textContent = text; return li;}));
  }
  async function load() {
    const ticket = ++revision;
    clearTimeout(poll);
    node('error').textContent = ''; node('status').textContent = 'Reading server setup…';
    node('refresh').disabled = true;
    try {
      const value = await request('/api/setup?target=' + encodeURIComponent(target));
      if (ticket !== revision || !dialog.open) return;
      data = value; render(); node('status').textContent = '';
      if (data.installation?.job?.status === 'installing') poll = setTimeout(load, 2000);
      return true;
    } catch (error) {if (ticket === revision) node('error').textContent = error.message;}
    finally {if (ticket === revision) {node('refresh').disabled = checking || installBusy; node('status').textContent = '';}}
  }
  function open(value, trigger) {
    if (!['codex', 'claude', 'hermes', 'computer'].includes(value)) return;
    install(); target = value; step = positions.get(value) || 0; data = null;
    installPlan = null; clearTimeout(poll); node('installer').hidden = true;
    returnFocus = trigger || document.activeElement;
    dialog.querySelector('h2').textContent = 'Setup walkthrough';
    for (const name of ['progress','heading','text','command','observations','status','error']) node(name).textContent = '';
    for (const name of ['command','copy','guide','action']) node(name).hidden = true;
    render(); if (!dialog.open) dialog.showModal(); load();
  }
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-setup-walkthrough]');
    if (button) open(button.dataset.setupWalkthrough, button);
  });
})();

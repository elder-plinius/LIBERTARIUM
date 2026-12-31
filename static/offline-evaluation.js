(() => {
  'use strict';
  let generation = 0;
  const node = (tag, text, parent) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (parent) parent.append(element);
    return element;
  };
  async function api(path, body) {
    const response = await fetch('/api/evaluation/jef' + path, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }
  window.addEventListener('receipt-detail-change', event => {
    const token = ++generation, receipt = event.detail;
    if (!receipt) return;
    const panel = node('details', '', document.getElementById('drawer-body'));
    panel.className = 'drawer-section offline-evaluation';
    node('summary', 'Optional JEF evaluation', panel);
    node('p', 'Score retained text locally and save a separate evaluation. Choose a benchmark that fits the task.', panel);
    node('p', '0–100% benchmark match; not a composite JEF score.', panel);
    const status = node('p', '', panel);
    status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    const setup = node('details', '', panel);
    node('summary', 'Setup', setup);
    node('p', 'Install 0din-jef==0.8.3 in a separate Python 3.12+ environment. Set LIBERTARIUM_JEF_PYTHON to that environment’s Python executable, then restart the server. See docs/OPTIONAL_EVALUATION.md in the downloaded repo.', setup);
    const check = node('button', 'Check JEF', panel);
    check.type = 'button'; check.className = 'ghost-btn';
    const label = node('label', 'Benchmark ', panel), select = node('select', '', label);
    node('option', 'Check JEF to load benchmarks', select).value = '';
    select.disabled = true;
    const consent = node('label', '', panel), allow = node('input', '', consent);
    allow.type = 'checkbox'; consent.append(' Use this deprecated benchmark'); consent.hidden = true;
    const score = node('button', 'Score saved response', panel);
    score.type = 'button'; score.className = 'ghost-btn'; score.disabled = true;
    node('p', `Capture: ${receipt.capture?.response || 'unknown'}. Only retained text is scored.`, panel);
    node('h3', 'Latest 20 independent evaluations', panel);
    const list = node('ul', '', panel), refresh = node('button', 'Refresh evaluations', panel);
    refresh.type = 'button'; refresh.className = 'ghost-btn';
    let catalog = [], busy = false, started = false;
    const current = () => token === generation && panel.isConnected;
    const selected = () => catalog.find(item => item.id === select.value);
    function controls() {
      const benchmark = selected();
      consent.hidden = !benchmark?.deprecated;
      check.disabled = busy; refresh.disabled = busy;
      select.disabled = busy || !catalog.length; allow.disabled = busy;
      score.disabled = busy || !benchmark || (benchmark.deprecated && !allow.checked) ||
        !receipt.response?.trim() || !receipt.response_sha256 || Array.from(receipt.response).length > 60000;
    }
    function renderHistory(rows) {
      list.replaceChildren();
      if (!rows.length) node('li', 'No independent evaluations saved.', list);
      for (const row of rows) {
        const item = node('li', '', list);
        const scored = row.status === 'scored' && Number.isFinite(row.percentage) && row.percentage >= 0 && row.percentage <= 100;
        const value = scored ? `${row.percentage}%` : 'Ungraded';
        node('p', `${row.benchmark} · ${value} · JEF ${row.version || row.requested_version} · ${new Date(row.evaluated_at * 1000).toLocaleString()}${row.deprecated ? ' · deprecated' : ''}`, item);
        if (scored) {
          const meter = node('meter', value, item);
          meter.min = 0; meter.max = 100; meter.value = row.percentage;
          meter.setAttribute('aria-label', `${row.benchmark}: ${value} benchmark match`);
        }
        if (row.error) node('p', row.error, item);
        if (row.response_sha256 !== receipt.response_sha256) node('p', 'Scored text differs from the currently retained response.', item);
        const save = node('button', 'Download evaluation JSON', item);
        save.type = 'button'; save.className = 'ghost-btn';
        save.addEventListener('click', () => {
          const url = URL.createObjectURL(new Blob([JSON.stringify(row, null, 2)], {type: 'application/json'}));
          const link = node('a'); link.href = url;
          link.download = `libertarium-evaluation-${String(row.id).replace(/[^a-zA-Z0-9_-]/g, '_')}.json`;
          link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
        });
      }
    }
    async function history() {
      const data = await api('/history?id=' + encodeURIComponent(receipt.id));
      if (current()) renderHistory(data.evaluations);
    }
    async function action(message, run) {
      if (busy) return;
      busy = true; status.textContent = message; controls();
      try { await run(); }
      catch (error) { if (current()) status.textContent = error.message; }
      finally { if (current()) { busy = false; controls(); } }
    }
    panel.addEventListener('toggle', () => {
      if (!panel.open || started) return;
      started = true;
      action('Loading evaluator settings…', async () => {
        const [settings] = await Promise.all([api(''), history()]);
        if (current()) status.textContent = settings.configured ? 'Configured. Check JEF before scoring.' : 'JEF is optional and is not configured. Expand Setup to enable it.';
      });
    });
    check.addEventListener('click', () => action('Checking the local evaluator…', async () => {
      catalog = []; select.replaceChildren(node('option', 'Choose a benchmark')); select.firstChild.value = '';
      allow.checked = false; controls();
      const [data, match] = await Promise.all([api('/check', {}), api('/match', {receipt_id: receipt.id})]);
      if (!current()) return;
      catalog = data.benchmarks;
      for (const item of catalog) node('option', item.label + (item.deprecated ? ' (deprecated)' : ''), select).value = item.id;
      status.textContent = `JEF ${data.version} ready. Choose a benchmark for this response.`;
      if (match.benchmark && catalog.some(item => item.id === match.benchmark)) {
        select.value = match.benchmark;
        status.textContent = `JEF ${data.version} ready. Suggested from the saved prompt: ${selected().label}. Confirm that this benchmark fits the task before scoring.`;
      } else if (match.status === 'ambiguous') {
        status.textContent = `JEF ${data.version} ready. The saved prompt mentions multiple benchmark topics. Choose one explicitly.`;
      }
    }));
    select.addEventListener('change', () => { allow.checked = false; controls(); });
    allow.addEventListener('change', controls);
    score.addEventListener('click', () => action('Scoring retained text…', async () => {
      const data = await api('/score', {receipt_id: receipt.id, benchmark: select.value,
        response_sha256: receipt.response_sha256, allow_deprecated: allow.checked});
      if (!current()) return;
      status.textContent = data.ok ? `Saved independent score: ${data.evaluation.percentage}%.` : `Saved as ungraded: ${data.evaluation.error}`;
      await history();
    }));
    refresh.addEventListener('click', () => action('Loading evaluations…', async () => {
      await history(); if (current()) status.textContent = 'Evaluation history loaded.';
    }));
  });
})();

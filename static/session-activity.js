(() => {
  'use strict';
  const dialog = document.getElementById('session-activity');
  if (!dialog) return;
  const node = name => document.getElementById('activity-' + name);
  const filters = ['kind', 'state', 'model', 'provider', 'attempt_id', 'after', 'before'];
  let sessionId = '', snapshot = '', nextOffset = null, version = 0, returnFocus = null;
  function element(tag, text, className) {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (className) item.className = className;
    return item;
  }
  function active(ticket) { return ticket === version && dialog.open; }
  async function request(params) {
    const response = await fetch('/api/agent/session/activity?' + new URLSearchParams({id: sessionId, ...params}));
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }
  function parameters() {
    const params = {};
    for (const name of filters) {
      const value = node(name).value.trim();
      if (value) params[name] = ['after', 'before'].includes(name) ? String(new Date(value).getTime() / 1000) : value;
    }
    return params;
  }
  function showDetail(parent, detail) {
    const meta = element('dl', null, 'activity-metadata');
    for (const [name, value] of Object.entries(detail.metadata || {})) {
      meta.append(element('dt', name.replaceAll('_', ' ')), element('dd', String(value)));
    }
    meta.append(element('dt', 'source'), element('dd', detail.source));
    if (detail.recorded_id) meta.append(element('dt', 'recorded ID'), element('dd', detail.recorded_id));
    parent.append(meta);
    const fields = Object.entries(detail.fields || {});
    if (!fields.length) parent.append(element('p', 'No displayable text was retained for this entry.'));
    for (const [name, field] of fields) {
      parent.append(element('h4', name.replaceAll('_', ' ')));
      if (field.clipped) parent.append(element('p', `Showing ${Array.from(field.text).length} of ${field.retained_chars} retained characters.`));
      parent.append(element('pre', field.text));
    }
  }
  function row(entry, ticket) {
    const item = element('li'), disclosure = element('details');
    item.className = 'activity-event';
    item.dataset.kind = entry.kind;
    const time = entry.timestamp == null ? 'Time unavailable' : new Date(entry.timestamp * 1000).toLocaleString();
    const title = element('summary', `${time} · ${entry.kind} · ${entry.state}`);
    const content = element('div', null, 'activity-detail');
    const route = [entry.metadata?.provider, entry.metadata?.model].filter(Boolean).join(' / ');
    if (route) title.append(element('small', route));
    const attempt = entry.metadata?.attempt_id;
    if (attempt) {
      const button = element('button', 'Show this attempt', 'ghost-btn');
      button.type = 'button';
      button.addEventListener('click', () => {node('attempt_id').value = attempt; load(false, false);});
      content.append(element('p', 'Recorded attempt: ' + attempt), button);
    }
    const body = element('div');
    content.append(body);
    disclosure.append(title, content);
    let loaded = false, loading = false;
    async function loadDetail() {
      if (loaded || loading || !active(ticket)) return;
      loading = true;
      body.replaceChildren(element('p', 'Loading retained text…'));
      try {
        const data = await request({entry: entry.id, snapshot});
        if (!active(ticket)) return;
        if (data.snapshot !== snapshot || data.entry?.id !== entry.id) throw new Error('Activity entry changed. Refresh the view.');
        body.replaceChildren();
        showDetail(body, data.entry);
        const help = element('button', 'Ask Consul about this entry', 'ghost-btn');
        help.type = 'button';
        help.addEventListener('click', () => {
          const selection = {session_id: sessionId, snapshot: data.snapshot, entry: data.entry.id, field: ''};
          close();
          window.LibertariumHelp?.open('results-runs', selection);
        });
        body.append(help);
        loaded = true;
      } catch (error) {
        if (!active(ticket)) return;
        const retry = element('button', 'Retry', 'ghost-btn'); retry.type = 'button';
        retry.addEventListener('click', loadDetail);
        body.replaceChildren(element('p', error.message), retry);
      } finally { loading = false; }
    }
    disclosure.addEventListener('toggle', () => {if (disclosure.open) loadDetail();});
    item.append(disclosure);
    return item;
  }
  function attemptRow(group) {
    const item = element('li'), button = element('button', group.attempt_id, 'ghost-btn');
    button.type = 'button';
    const counts = Object.entries(group.kinds).map(([kind, count]) => `${kind}: ${count}`).join(' · ');
    item.append(button, element('p', `${group.entries} linked entries · ${counts}`));
    button.addEventListener('click', () => {
      node('attempt_id').value = group.attempt_id;
      node('view').value = 'entries'; load();
    });
    return item;
  }
  async function load(append = false, refresh = false, selection = null) {
    if (append && nextOffset == null) return;
    const ticket = append ? version : ++version;
    if (refresh) snapshot = '';
    if (!append) {node('entries').replaceChildren(); nextOffset = null;}
    node('more').disabled = true;
    node('status').textContent = 'Loading activity…';
    node('entries').setAttribute('aria-busy', 'true');
    try {
      const params = parameters();
      const grouped = !selection && node('view').value === 'attempts';
      node('entries').setAttribute('aria-label', grouped ? 'Recorded attempt index' : 'Retained session timeline');
      node('all-attempts').hidden = !params.attempt_id;
      const count = Object.keys(params).length;
      if (grouped) params.view = 'attempts';
      node('filter-count').textContent = count ? `Filter activity (${count} active)` : 'Filter activity';
      if (snapshot) params.snapshot = snapshot;
      if (append) params.offset = String(nextOffset);
      if (selection) Object.assign(params, {snapshot: selection.snapshot, entry: selection.entry});
      const data = await request(params);
      if (!active(ticket)) return;
      if (selection && data.entry) {
        if (data.session?.id !== sessionId || data.snapshot !== selection.snapshot || data.entry.id !== selection.entry)
          throw new Error('Activity entry changed. Refresh the view.');
        snapshot = data.snapshot;
        const item = row(data.entry, ticket);
        node('entries').append(item);
        item.querySelector('details').open = true;
        node('notice').textContent = data.notice;
        node('status').textContent = 'Selected entry. Refresh activity to browse the current session.';
        node('more').hidden = true;
        return;
      }
      if (data.session?.id !== sessionId || !Array.isArray(grouped ? data.attempts : data.entries) || !data.snapshot) throw new Error('Invalid activity response');
      snapshot = data.snapshot;
      nextOffset = data.next_offset;
      node('entries').append(...(grouped ? data.attempts.map(attemptRow) : data.entries.map(entry => row(entry, ticket))));
      node('notice').textContent = data.notice;
      const counts = Object.entries(data.retention || {}).map(([name, value]) =>
        `${name.replaceAll('_', ' ')}: ${value.unavailable ? 'unavailable' : `${value.included} included of ${value.retained} retained${value.omitted ? ` (${value.omitted} omitted)` : ''}`}`);
      node('counts').textContent = counts.join(' · ');
      node('status').textContent = (data.total ? `${node('entries').children.length} of ${data.total} matching ${grouped ? 'attempts' : 'entries'}.` : 'No retained entries match these filters.') +
        (grouped ? ` ${data.unlinked_entries} entries have no attempt ID; use Timeline to inspect them.` : '');
      node('more').hidden = nextOffset == null;
    } catch (error) {
      if (!active(ticket)) return;
      node('status').textContent = error.message;
      node('more').hidden = true;
      nextOffset = null;
    } finally {
      if (active(ticket)) {node('more').disabled = false; node('entries').setAttribute('aria-busy', 'false');}
    }
  }
  function close() {
    ++version;
    dialog.close();
    node('entries').replaceChildren();
    const target = returnFocus?.isConnected ? returnFocus : document.getElementById('run-history-search');
    target?.focus({preventScroll: true});
  }
  function open(id, selection = null) {
    ++version;
    sessionId = id; snapshot = ''; nextOffset = null; returnFocus = document.activeElement;
    filters.forEach(name => {node(name).value = '';});
    node('view').value = 'entries';
    node('filter-panel').open = false;
    node('title').textContent = 'Session activity · ' + id;
    node('notice').textContent = ''; node('counts').textContent = '';
    if (!dialog.open) dialog.showModal();
    node('close').focus();
    load(false, true, selection);
  }
  node('close').addEventListener('click', close);
  dialog.addEventListener('cancel', event => {event.preventDefault(); close();});
  node('filters').addEventListener('submit', event => {event.preventDefault(); load();});
  node('clear').addEventListener('click', () => {filters.forEach(name => {node(name).value = '';}); load();});
  node('refresh').addEventListener('click', () => load(false, true));
  node('view').addEventListener('change', () => load());
  node('all-attempts').addEventListener('click', () => {node('attempt_id').value = ''; node('view').value = 'attempts'; load();});
  node('more').addEventListener('click', () => load(true));
  document.getElementById('run-history-grid').addEventListener('click', event => {
    const button = event.target.closest('[data-session-activity]');
    if (button) open(button.dataset.sessionActivity);
  });
  window.SessionActivity = {open, close};
  const selected = new URLSearchParams(window.location.search);
  if (selected.has('activity_session')) {
    const entry = selected.has('activity_entry') && selected.has('activity_snapshot')
      ? {entry: selected.get('activity_entry'), snapshot: selected.get('activity_snapshot')} : null;
    open(selected.get('activity_session'), entry);
  }
})();

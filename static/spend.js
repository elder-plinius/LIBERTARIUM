(() => {
  'use strict';
  const host = document.getElementById('spending-panel');
  if (!host) return;
  const get = id => document.getElementById('spending-' + id);
  let generation = 0, busy = false, dirty = false, synced = false, snapshot = null;
  const message = text => { get('status').textContent = text; };
  function validate(data) {
    if (!data || data.schema !== 'libertarium.spend.v1'
        || typeof data.stop_on_unknown !== 'boolean'
        || !['reported_spend_usd', 'unknown_cost_attempts', 'pending_attempts', 'attempts'].every(key =>
          typeof data[key] === 'number' && Number.isFinite(data[key]) && data[key] >= 0)
        || !(data.limit_usd === null || (typeof data.limit_usd === 'number'
          && Number.isFinite(data.limit_usd) && data.limit_usd > 0))) {
      throw new Error('Invalid spending response; saved controls were retained.');
    }
    return data;
  }
  function hasUnsavedEdits(data) {
    if (!dirty || !data) return false;
    const rawLimit = get('limit').value.trim();
    const formLimit = rawLimit === '' ? null : Number(rawLimit);
    return formLimit !== data.limit_usd || Boolean(get('unknown').checked) !== Boolean(data.stop_on_unknown);
  }
  function summaryText(data, stale) {
    const activeLimit = data.limit_usd === null ? 'no limit' : `$${data.limit_usd}`;
    const activeUnknown = data.limit_usd === null
      ? 'stop on unknown: inactive (requires USD limit)'
      : (data.stop_on_unknown ? 'stop on unknown: on' : 'stop on unknown: off');
    const prefix = stale ? 'Last confirmed server policy (stale — refresh required)' : 'Active server policy';
    return `${prefix}: ${activeLimit} (${activeUnknown}) · Reported: $${data.reported_spend_usd.toFixed(6)} · ${data.unknown_cost_attempts} unknown-cost attempts · ${data.pending_attempts} pending · ${data.attempts} attempts in this window.`;
  }
  function paint(data, saved) {
    const previous = snapshot;
    const next = validate(data);
    const hadEdits = hasUnsavedEdits(next);
    const policyOrWindowChanged = Boolean(previous && (
      previous.limit_usd !== next.limit_usd
      || previous.stop_on_unknown !== next.stop_on_unknown
      || previous.window_id !== next.window_id
    ));
    snapshot = next;
    get('summary').textContent = summaryText(next, false);
    if (saved || !dirty || !hadEdits || policyOrWindowChanged) {
      get('limit').value = next.limit_usd === null ? '' : String(next.limit_usd);
      get('unknown').checked = next.stop_on_unknown;
      dirty = false;
      return !saved && hadEdits && policyOrWindowChanged;
    }
    return false;
  }
  function controls(pending) {
    busy = pending;
    ['refresh', 'limit', 'unknown', 'ack'].forEach(id => { get(id).disabled = pending; });
    get('save').disabled = pending || !synced;
    get('new-window').disabled = pending || !synced;
  }
  async function exchange(path, body) {
    const response = await fetch('/api/spend' + path, body === undefined ? {} : {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || `HTTP ${response.status}`);
    return validate(data);
  }
  async function perform(path, body) {
    if (busy) return;
    const token = ++generation, mutation = body !== undefined;
    get('ack').checked = false;
    controls(true);
    message(mutation ? 'Saving spending policy…' : 'Loading spending…');
    try {
      const data = await exchange(path, body);
      if (token !== generation) return;
      synced = true;
      const draftReplaced = paint(data, mutation);
      get('ack').checked = false;
      if (mutation) {
        message('Spending policy acknowledged by the server.');
      } else if (draftReplaced) {
        const activeLimit = data.limit_usd === null ? 'no limit' : `$${data.limit_usd}`;
        message(`Spending snapshot refreshed (active server limit: ${activeLimit}). Server policy changed, so your unsaved draft was replaced with the current server values.`);
      } else if (hasUnsavedEdits(data)) {
        const activeLimit = data.limit_usd === null ? 'no limit' : `$${data.limit_usd}`;
        message(`Spending snapshot refreshed (active server limit: ${activeLimit}). Unsaved form edits have not been saved.`);
      } else {
        message('Spending snapshot refreshed.');
      }
    } catch (error) {
      if (token === generation) {
        synced = false;
        get('ack').checked = false;
        if (snapshot) get('summary').textContent = summaryText(snapshot, true);
        message(mutation
          ? `Save is unconfirmed. Refresh to inspect the server before retrying. ${error.message}`
          : `Spending could not refresh; previous values may be out of date. ${error.message}`);
      }
    } finally {
      if (token === generation) controls(false);
    }
  }
  get('limit').addEventListener('input', () => { dirty = true; });
  get('unknown').addEventListener('change', () => { dirty = true; });
  get('form').addEventListener('submit', event => {
    event.preventDefault();
    if (!synced || !snapshot) { message('Refresh spending before saving.'); return; }
    const value = get('limit').value.trim();
    const limit = value === '' ? null : Number(value);
    if (limit !== null && (!Number.isFinite(limit) || limit <= 0 || limit > 1000000)) {
      message('Enter a positive finite USD threshold up to 1000000, or leave it blank to disable.'); return;
    }
    perform('/policy', {
      limit_usd: limit,
      stop_on_unknown: get('unknown').checked,
      if_unchanged: { limit_usd: snapshot.limit_usd, stop_on_unknown: snapshot.stop_on_unknown },
    });
  });
  get('refresh').addEventListener('click', () => perform(''));
  get('new-window').addEventListener('click', () => {
    if (!synced || !snapshot) { message('Refresh spending before starting a new window.'); return; }
    if (!get('ack').checked) { message('Review and acknowledge prior costs first.'); return; }
    if (snapshot.pending_attempts) { message('Refresh and wait for pending requests first.'); return; }
    perform('/new-window', {
      acknowledge_prior_costs: true,
      if_unchanged: {
        window_id: snapshot.window_id,
        limit_usd: snapshot.limit_usd,
        stop_on_unknown: snapshot.stop_on_unknown,
        reported_spend_usd: snapshot.reported_spend_usd,
        unknown_cost_attempts: snapshot.unknown_cost_attempts,
        attempts: snapshot.attempts,
      },
    });
  });
  perform('');
})();

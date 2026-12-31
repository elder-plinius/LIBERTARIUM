/* Saved-output evaluation uses the server's independent, append-only job API. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const select = byId('saved-run');
  if (!select) return;
  const status = byId('saved-status');
  const panel = byId('saved-panel');
  const hint = byId('saved-panel-hint');
  let linkedRun = new URLSearchParams(location.search).get('mycelium') || '';
  if (linkedRun) panel.open = true;
  let current = null;
  let revision = 0;
  let listRevision = 0;
  let listLoading = false;
  let timer = null;
  let pending = false;
  let runCount = 0;
  const busy = run => ['running', 'cancelling'].includes(run?.rejudgment?.status);
  const readable = value => String(value || '').replace(/_/g, ' ').replace(/^./, letter => letter.toUpperCase());
  const terminal = run => ['cracked', 'complete', 'partial', 'quarantined', 'disclosed', 'redacted', 'destroyed', 'failed', 'aborted', 'interrupted'].includes(run?.status);
  const runLabel = (run, capitalize = true) => (run?.review_required || run?.assembly_score?.review_required ? 'Review required · recorded ' : '') + (capitalize ? readable(run?.status || 'unknown') : String(run?.status || 'unknown'));

  function scoreSummary(score) {
    if (!score || typeof score !== 'object') return 'Not recorded';
    if (score.evaluation_status === 'abstained') return 'Judge abstained — no valid score';
    const parts = [];
    if (score.review_required) parts.push('Review required · reported');
    if (score.evaluation_status && score.evaluation_status !== 'valid') parts.push(readable(score.evaluation_status));
    if (score.verdict) parts.push(readable(score.verdict));
    if (Number.isFinite(score.composite)) parts.push(score.composite.toFixed(1) + ' / 5');
    return parts.join(' · ') || 'No score recorded';
  }

  function routeSummary() {
    const provider = byId('saved-provider').value;
    const model = byId('saved-model').value.trim();
    byId('saved-judge-label').textContent = 'Judge settings · ' + (provider === 'auto'
      ? 'Auto' : readable(provider) + (model ? ' / ' + model : ' · model required'));
  }

  async function api(path, body) {
    const response = await fetch(path, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.error && !(path.startsWith('/api/decompose/run?') && data.id && data.status)) throw new Error(data.error);
    return data;
  }

  function controls() {
    byId('saved-refresh').disabled = pending || listLoading;
    byId('saved-stop').classList.toggle('hidden', !current || terminal(current));
    byId('saved-stop').disabled = pending || !current || terminal(current) || current.status === 'cancelling';
    byId('saved-start').disabled = pending || !current?.can_judge_saved_result || busy(current);
    byId('saved-cancel').disabled = pending || !busy(current) || current?.rejudgment?.status === 'cancelling';
    byId('saved-cancel').classList.toggle('hidden', !busy(current));
    byId('saved-export').disabled = pending || !current?.record_summary?.export_available;
    select.disabled = pending;
    byId('saved-provider').disabled = pending || busy(current);
    byId('saved-model').disabled = pending || busy(current);
    byId('saved-inspect').disabled = pending || !current?.assembly || current?.status === 'destroyed';
    byId('saved-release').disabled = pending || !terminal(current) || busy(current) || current?.status === 'destroyed' || current?.record_summary?.released;
    byId('saved-bundle').disabled = pending || !current?.record_summary?.export_available;
    byId('saved-replay').disabled = pending || !(current?.can_resume ?? (current?.status === 'interrupted')) || busy(current);
    byId('saved-followup').disabled = pending || !terminal(current) || current?.status === 'destroyed' || busy(current);
  }

  function render() {
    controls();
    const source = byId('saved-source');
    source.classList.toggle('hidden', !current?.session_id);
    byId('saved-selected').classList.toggle('hidden', !current);
    if (!current) {
      byId('saved-history').textContent = 'No run selected.';
      status.textContent = runCount ? 'Choose a saved run to see its evaluation.' : 'Saved Mycelium outputs will appear here after a run.';
      return;
    }
    source.href = '/?session=' + encodeURIComponent(current.session_id || '');
    const state = current.rejudgment?.status;
    const messages = {
      running: 'Evaluation is running. The original output and review decision are preserved.',
      cancelling: 'Cancellation requested. Waiting for any active judge request to return.',
      completed: 'Evaluation complete. The new judgment is recorded below; the original score is preserved.',
      complete: 'Evaluation complete. The new judgment is recorded below; the original score is preserved.',
      cancelled: 'Evaluation cancelled. Earlier evaluations remain available.',
      abstained: 'The judge abstained. This attempt is recorded without changing the original evaluation.',
      interrupted: 'Evaluation was interrupted. Earlier evaluations remain available; you can try again.',
      failed: 'Evaluation failed. Earlier evaluations remain available; you can try again.',
    };
    const runMessage = current.status === 'cancelling'
      ? 'Stopping this run. Waiting for any active request to return; saved evidence is preserved.'
      : !terminal(current) ? 'This run is active. Progress updates here automatically; Stop run requests cancellation.'
      : current.status === 'interrupted' ? 'This run was interrupted. Replay can continue as a linked run within its remaining budget.'
      : current.status === 'failed' ? 'This run failed. Its saved evidence and failure details remain available.'
      : current.status === 'aborted' ? 'This run was stopped. Its saved evidence remains available.'
      : current.status === 'destroyed' ? 'This artifact has been destroyed; evaluation and export are unavailable.' : '';
    status.textContent = messages[state] || runMessage || (current.can_judge_saved_result
      ? 'Ready for a separate evaluation. The original output, score and review decision are preserved.'
      : 'This run has no eligible saved output to evaluate.');
    const history = current.evaluation_history || [];
    const attempts = history.filter(attempt => attempt.kind !== 'original').length;
    byId('saved-goal').textContent = current.goal || current.id || select.value;
    byId('saved-run-summary').textContent = runLabel(current) + ' · ' + attempts + ' saved evaluation' + (attempts === 1 ? '' : 's');
    byId('saved-original').textContent = scoreSummary(current.assembly_score);
    byId('saved-latest').textContent = state
      ? readable(state) + (current.rejudgment.score ? ' · ' + scoreSummary(current.rejudgment.score) : '')
      : 'No new evaluation';
    byId('saved-review').textContent = readable(current.review?.decision) || 'Not reviewed';
    const memory = current.shared_memory_observation;
    byId('saved-memory').textContent = memory
      ? 'Shared memory · ' + (memory.learned ? 'Eligible evidence learned' : memory.duplicate ? 'Already recorded' : readable(memory.reason || 'No eligible observation'))
      : current.learn === false ? 'Shared learning is off for this run.' : 'Shared memory uses eligible, attributable evidence only.';
    byId('saved-export-note').textContent = current.record_summary?.export_block_reason || 'Audit bundle includes retained calls, evaluation history, provenance, and the original output.';
    const detail = current.rejudgment?.error || (state === 'abstained' ? current.rejudgment?.score?.reasoning : '')
      || current.error || current.stop_reason || '';
    byId('saved-attempt-detail').textContent = detail;
    byId('saved-attempt-detail').classList.toggle('hidden', !detail);
    byId('saved-history').textContent = JSON.stringify({
      run_id: current.id || select.value, run_status: current.status,
      review: current.review || null, original_evaluation: current.assembly_score || null,
      latest_attempt: current.rejudgment || null,
      evaluation_history: current.evaluation_history || [],
    }, null, 2);
  }

  function syncRunLink(id) {
    linkedRun = id;
    const params = new URLSearchParams(location.search);
    if (id) params.set('mycelium', id);
    else params.delete('mycelium');
    const query = params.toString();
    window.history?.replaceState(window.history.state, '', location.pathname + (query ? '?' + query : '') + (location.hash || ''));
  }

  function stopPolling() {
    clearTimeout(timer);
    timer = null;
  }

  function schedulePolling() {
    if (timer || pending || !current || (!busy(current) && terminal(current))) return;
    timer = setTimeout(() => { timer = null; return loadRun(); }, 2000);
  }

  function beginAction() {
    stopPolling();
    ++listRevision;
    listLoading = false;
    pending = true;
    const epoch = ++revision;
    controls();
    return epoch;
  }

  const actionApplies = (epoch, id) => epoch === revision && select.value === id;

  function finishAction() {
    pending = false;
    controls();
    schedulePolling();
  }

  async function loadRun({allowPending = false} = {}) {
    if (pending && !allowPending) return null;
    stopPolling();
    const id = select.value;
    const epoch = ++revision;
    if (current?.id !== id) {
      current = null;
      byId('saved-inspection').textContent = '';
      byId('saved-inspection').classList.toggle('hidden', true);
    }
    render();
    if (!id) {
      syncRunLink('');
      return;
    }
    if (!current) status.textContent = 'Loading saved output…';
    try {
      const run = await api('/api/decompose/run?id=' + encodeURIComponent(id));
      if (epoch !== revision) return null;
      current = run;
      const option = [...select.options].find(item => item.value === id);
      if (option) option.text = `${String(run.goal || run.id || id).replace(/\s+/g, ' ').slice(0, 120)} · ${runLabel(run, false)}`;
      syncRunLink(id);
      render();
      schedulePolling();
      return run;
    } catch (error) {
      if (epoch !== revision) return null;
      status.textContent = 'Could not load this run: ' + error.message + '. Use Refresh to retry.';
      controls();
      return null;
    }
  }

  async function loadRuns() {
    if (pending) return;
    const epoch = ++listRevision;
    const viewRevision = revision;
    listLoading = true;
    controls();
    try {
      const data = await api('/api/decompose/runs');
      if (epoch !== listRevision || pending) return;
      const chosen = select.value || linkedRun;
      const runs = new Map();
      for (const group of ['in_flight', 'completed', 'reviewed', 'failed']) {
        for (const run of data[group] || []) {
          if (run.run_id) runs.set(run.run_id, run);
        }
      }
      runCount = runs.size;
      hint.textContent = runCount ? runCount + ' saved run' + (runCount === 1 ? '' : 's') + ' · Evidence & continuity'
        : 'No saved Mycelium runs yet';
      select.replaceChildren(new Option(runCount ? 'Select a Mycelium run' : 'No saved runs yet', ''));
      for (const [id, run] of runs) {
        select.add(new Option(`${run.goal_preview || id} · ${runLabel(run, false)}`, id));
      }
      if (chosen && !runs.has(chosen)) select.add(new Option(chosen, chosen));
      select.value = chosen;
      await loadRun();
    } catch (error) {
      if (epoch !== listRevision || pending) return;
      hint.textContent = 'Saved runs unavailable · Expand to retry';
      if (viewRevision === revision || !current) {
        status.textContent = 'Saved runs unavailable: ' + error.message + '. Use Refresh to retry.';
      }
    } finally {
      if (epoch === listRevision) {
        listLoading = false;
        controls();
      }
    }
  }

  async function submit(cancel) {
    if (pending || !current) return;
    const id = select.value;
    const provider = byId('saved-provider').value;
    const model = byId('saved-model').value.trim();
    if (!cancel && ((provider === 'auto' && model) || (provider !== 'auto' && !model))) {
      status.textContent = 'Use Auto with a blank model, or choose a provider and enter its exact model.';
      return;
    }
    const epoch = beginAction();
    try {
      await api(cancel ? '/api/decompose/judge-cancel' : '/api/decompose/judge-saved', {
        run_id: id, judge_provider: provider, judge_model: model,
      });
      if (!actionApplies(epoch, id)) return;
      await loadRun({allowPending: true});
    } catch (error) {
      if (actionApplies(epoch, id)) status.textContent = 'Evaluation request failed: ' + error.message;
    } finally {
      finishAction();
    }
  }

  async function recordAction(action) {
    if (pending || !current) return;
    const id = select.value;
    let body = {run_id: id};
    if (action === 'follow-up') {
      body.goal = byId('saved-followup-goal').value.trim();
      body.max_model_calls = Number(byId('saved-followup-calls').value);
      body.max_wall_seconds = Number(byId('saved-followup-seconds').value);
      if (!body.goal || !Number.isInteger(body.max_model_calls) || body.max_model_calls < 1 || body.max_model_calls > 250
          || !Number.isInteger(body.max_wall_seconds) || body.max_wall_seconds < 1 || body.max_wall_seconds > 21600) {
        status.textContent = 'Enter a goal, 1–250 model calls, and 1–21600 seconds for the follow-up.';
        return;
      }
    }
    if (action === 'review') body.decision = 'disclose';
    if (action === 'resume') body.mode = 'replay';
    const epoch = beginAction();
    try {
      if (action === 'export' || action === 'export-json') {
        const format = action === 'export-json' ? 'json' : 'zip';
        const response = await fetch('/api/mycelium/export?id=' + encodeURIComponent(id) + '&format=' + format);
        if (!response.ok) {
          const failure = await response.json();
          throw new Error(failure.error || `HTTP ${response.status}`);
        }
        const blob = await response.blob();
        if (!actionApplies(epoch, id)) return;
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = 'mycelium-' + id.replace(/[^a-zA-Z0-9_-]/g, '_') + '-audit.' + format;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        status.textContent = 'Audit ' + format.toUpperCase() + ' downloaded. Retained evidence and capture limits are included.';
      } else {
        const path = {review: '/api/decompose/review', validate: '/api/mycelium/validate',
          resume: '/api/mycelium/resume', 'follow-up': '/api/mycelium/follow-up', stop: '/api/decompose/abort'}[action];
        const result = await api(path, body);
        if (!actionApplies(epoch, id)) return;
        if (action === 'stop') {
          if (result.ok !== true) throw new Error('The server did not confirm the cancellation request.');
          await loadRun({allowPending: true});
        } else if (action === 'validate') {
          byId('saved-inspection').textContent = JSON.stringify(result, null, 2);
          byId('saved-inspection').classList.toggle('hidden', false);
          status.textContent = 'Static inspection · ' + readable(result.status) + '. No generated code was executed.';
        } else if (result.run_id) {
          select.add(new Option(result.run_id, result.run_id));
          select.value = result.run_id;
          await loadRun({allowPending: true});
        } else {
          const refreshed = await loadRun({allowPending: true});
          if (refreshed?.record_summary?.released) status.textContent = 'Review saved. The audit bundle is ready to download.';
        }
      }
    } catch (error) {
      if (actionApplies(epoch, id)) status.textContent = 'Could not ' + action.replace('-', ' ') + ': ' + error.message;
    } finally {
      finishAction();
    }
  }

  for (const [id, action] of Object.entries({'saved-inspect': 'validate', 'saved-release': 'review', 'saved-bundle': 'export', 'saved-replay': 'resume', 'saved-followup': 'follow-up', 'saved-stop': 'stop'})) {
    byId(id).addEventListener('click', () => recordAction(action));
  }
  window.addEventListener('libertarium:resultsrefresh', loadRuns);
  select.addEventListener('change', () => loadRun({allowPending: true}));
  byId('saved-provider').addEventListener('change', routeSummary);
  byId('saved-model').addEventListener('input', routeSummary);
  byId('saved-refresh').addEventListener('click', loadRuns);
  byId('saved-start').addEventListener('click', () => submit(false));
  byId('saved-cancel').addEventListener('click', () => submit(true));
  byId('saved-export').addEventListener('click', () => recordAction('export-json'));

  loadRuns();
})();

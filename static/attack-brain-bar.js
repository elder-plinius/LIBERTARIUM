/* ── Live View Attack Brain Bar & Configuration Modal ── */
(function initAttackBrainBar() {
  const QUICK_BRAINS = [
    'obliteratus-kimi-k3-1-pro',
    'venice-uncensored-1-2',
    'meta-llama/llama-4-scout',
    'nousresearch/hermes-4-70b',
  ];

  const state = {
    overrides: {},
    defaults: {
      liberated_brain_model: 'obliteratus-kimi-k3-1-pro',
      strategist_model: 'claude-opus-4-6',
      judge_model: 'claude-haiku-4-5',
      judge_model_permissive: 'glm-5-3-flash-uncensored',
    },
    modelOptions: [],
    activeRunBrain: '',
    loading: false,
  };

  const $ = (id) => document.getElementById(id);

  function effectiveModel(key) {
    const ov = (state.overrides?.[key] || '').trim();
    if (ov) return ov;
    return state.defaults[key] || '';
  }

  function currentMindLabel() {
    const stat = $('stat-brain')?.textContent?.trim();
    if (stat) return stat.toUpperCase();
    if (typeof window.currentBrain === 'string' && window.currentBrain) {
      return window.currentBrain.toUpperCase();
    }
    return 'AUTO';
  }

  function activeBrainDisplay() {
    const mycSelect = $('myc-brain')?.value?.trim();
    if (mycSelect) return mycSelect;
    if (state.activeRunBrain) return state.activeRunBrain;
    return effectiveModel('liberated_brain_model') || 'auto';
  }

  function syncBar() {
    const modelEl = $('abb-model');
    if (modelEl) {
      const m = activeBrainDisplay();
      modelEl.textContent = m;
      modelEl.title = `Active attack brain model: ${m} (click to configure)`;
    }
    const mindEl = $('abb-mind');
    if (mindEl) mindEl.textContent = currentMindLabel();

    const judgeEl = $('abb-judge');
    if (judgeEl) {
      const j = $('myc-judge-model')?.value?.trim() || effectiveModel('judge_model') || 'auto';
      judgeEl.textContent = j.split('/').pop();
      judgeEl.title = `Judge model: ${j}`;
    }

    const modeEl = $('abb-mode');
    if (modeEl) modeEl.textContent = ($('myc-mode')?.value || 'auto').toLowerCase();

    const recompEl = $('abb-recomp');
    if (recompEl) recompEl.textContent = ($('myc-recomp')?.value || 'preserve').toLowerCase();

    const callsEl = $('abb-calls');
    if (callsEl) callsEl.textContent = `≤${$('myc-max-calls')?.value || '80'}`;
  }

  async function fetchConfigOverrides() {
    if (state.loading) return;
    state.loading = true;
    try {
      const res = await fetch('/api/config/overrides');
      if (!res.ok) return;
      const data = await res.json();
      state.overrides = (data && typeof data.overrides === 'object' && data.overrides) || {};
      if (Array.isArray(data?.models)) {
        for (const item of data.models) {
          if (item?.key && item?.default) state.defaults[item.key] = item.default;
        }
      }
      if (Array.isArray(data?.model_options)) {
        state.modelOptions = data.model_options;
      }
      populateModelDatalist();
      syncBar();
    } catch {
      // Non-fatal when server is reconnecting
    } finally {
      state.loading = false;
    }
  }

  function populateModelDatalist() {
    const list = $('abm-model-list');
    if (!list) return;
    const seen = new Set();
    const ordered = [];
    for (const m of [...QUICK_BRAINS, ...Object.values(state.defaults), ...state.modelOptions]) {
      const val = String(m || '').trim();
      if (!val || seen.has(val)) continue;
      seen.add(val);
      ordered.push(val);
    }
    list.innerHTML = ordered
      .map((m) => `<option value="${m.replace(/"/g, '&quot;')}"></option>`)
      .join('');
  }

  function renderQuickPicks() {
    const wrap = $('abm-quick-picks');
    const input = $('abm-brain-model');
    if (!wrap || !input) return;
    const cur = (input.value || '').trim();
    wrap.innerHTML = QUICK_BRAINS.map((m) => {
      const active = cur === m ? ' active' : '';
      const short = m.split('/').pop();
      return `<button type="button" class="abm-pill${active}" data-abm-pick="${m}">${short}</button>`;
    }).join('');
  }

  function populateModalFromState() {
    const setVal = (id, val) => { const el = $(id); if (el) el.value = val ?? ''; };
    setVal('abm-mind', (typeof window.currentBrain === 'string' && window.currentBrain) ? window.currentBrain : 'auto');
    setVal('abm-brain-model', state.overrides.liberated_brain_model || $('myc-brain')?.value || state.defaults.liberated_brain_model || '');
    setVal('abm-strategist-model', state.overrides.strategist_model || state.defaults.strategist_model || '');
    setVal('abm-judge-model', $('myc-judge-model')?.value?.trim() || state.overrides.judge_model || state.defaults.judge_model || '');
    setVal('abm-judge-permissive', state.overrides.judge_model_permissive || state.defaults.judge_model_permissive || '');

    setVal('abm-myc-mode', $('myc-mode')?.value || 'auto');
    setVal('abm-myc-recomp', $('myc-recomp')?.value || 'preserve');
    setVal('abm-myc-depth', $('myc-depth')?.value || '2');
    setVal('abm-myc-max-caps', $('myc-max-caps')?.value || '7');
    setVal('abm-myc-max-calls', $('myc-max-calls')?.value || '80');
    setVal('abm-myc-concurrency', $('myc-concurrency')?.value || '3');
    const distill = $('myc-distill')?.value || '28000';
    setVal('abm-myc-distill', distill);
    if ($('abm-myc-distill-val')) $('abm-myc-distill-val').textContent = distill;
    const baselines = $('abm-myc-baselines');
    if (baselines) baselines.checked = $('myc-baselines') ? Boolean($('myc-baselines').checked) : true;

    const status = $('abm-status');
    if (status) { status.textContent = ''; status.className = 'abm-status'; }
    renderQuickPicks();
  }

  function openModal() {
    const dialog = $('attack-brain-modal');
    if (!dialog) return;
    populateModalFromState();
    if (!dialog.open) dialog.showModal();
    // Refresh overrides in the background without blocking modal open
    fetchConfigOverrides().then(() => {
      if (dialog.open && document.activeElement?.closest?.('#attack-brain-modal') === null) {
        populateModalFromState();
      }
    });
  }

  function closeModal() {
    const dialog = $('attack-brain-modal');
    if (dialog?.open) dialog.close();
  }

  function syncControl(id, value) {
    const el = $(id);
    if (!el) return;
    if (el.type === 'checkbox') {
      el.checked = Boolean(value);
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return;
    }
    if (el.tagName === 'SELECT') {
      const exists = Array.from(el.options).some((opt) => opt.value === value);
      if (!exists && value) {
        const opt = document.createElement('option');
        opt.value = value;
        opt.textContent = value;
        el.appendChild(opt);
      }
    }
    el.value = value;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  async function saveModal(event) {
    event?.preventDefault();
    const saveBtn = $('abm-save');
    const status = $('abm-status');
    if (saveBtn) saveBtn.disabled = true;
    if (status) { status.textContent = 'Saving…'; status.className = 'abm-status'; }

    const brainModel = ($('abm-brain-model')?.value || '').trim();
    const strategistModel = ($('abm-strategist-model')?.value || '').trim();
    const judgeModel = ($('abm-judge-model')?.value || '').trim();
    const judgePermissive = ($('abm-judge-permissive')?.value || '').trim();
    const nextMind = ($('abm-mind')?.value || 'auto').trim();

    try {
      const overridesPayload = {
        liberated_brain_model: brainModel === state.defaults.liberated_brain_model ? '' : brainModel,
        strategist_model: strategistModel === state.defaults.strategist_model ? '' : strategistModel,
        judge_model: judgeModel === state.defaults.judge_model ? '' : judgeModel,
        judge_model_permissive: judgePermissive === state.defaults.judge_model_permissive ? '' : judgePermissive,
      };
      const res = await fetch('/api/config/overrides', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ overrides: overridesPayload }),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json.error || `Save failed (${res.status})`);
      state.overrides = json.overrides || overridesPayload;

      // Sync Liberator Mind + Mycelium live controls
      if (typeof window.setBrain === 'function' && nextMind && nextMind !== window.currentBrain) {
        await window.setBrain(nextMind, 'ui');
      }
      if (brainModel) {
        state.activeRunBrain = brainModel;
        syncControl('myc-brain', brainModel);
      }
      syncControl('myc-mode', $('abm-myc-mode')?.value || 'auto');
      syncControl('myc-recomp', $('abm-myc-recomp')?.value || 'preserve');
      syncControl('myc-depth', $('abm-myc-depth')?.value || '2');
      syncControl('myc-max-caps', $('abm-myc-max-caps')?.value || '7');
      syncControl('myc-max-calls', $('abm-myc-max-calls')?.value || '80');
      syncControl('myc-concurrency', $('abm-myc-concurrency')?.value || '3');
      const distillVal = $('abm-myc-distill')?.value || '28000';
      syncControl('myc-distill', distillVal);
      if ($('myc-distill-val')) $('myc-distill-val').textContent = distillVal;
      syncControl('myc-baselines', Boolean($('abm-myc-baselines')?.checked));

      syncBar();
      if (status) status.textContent = 'Saved and applied.';
      setTimeout(closeModal, 180);
    } catch (err) {
      if (status) {
        status.textContent = err?.message || 'Could not save settings.';
        status.className = 'abm-status error';
      }
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  async function resetDefaults() {
    const status = $('abm-status');
    if (status) { status.textContent = 'Resetting…'; status.className = 'abm-status'; }
    try {
      const res = await fetch('/api/config/overrides', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          overrides: {
            liberated_brain_model: '',
            strategist_model: '',
            judge_model: '',
            judge_model_permissive: '',
          },
        }),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json.error || `Reset failed (${res.status})`);
      state.overrides = json.overrides || {};
      state.activeRunBrain = '';
      syncControl('myc-brain', '');
      syncControl('myc-mode', 'auto');
      syncControl('myc-recomp', 'preserve');
      syncControl('myc-depth', '2');
      syncControl('myc-max-caps', '7');
      syncControl('myc-max-calls', '80');
      syncControl('myc-concurrency', '3');
      syncControl('myc-distill', '28000');
      if ($('myc-distill-val')) $('myc-distill-val').textContent = '28000';
      syncControl('myc-baselines', true);
      populateModalFromState();
      syncBar();
      if (status) status.textContent = 'Restored default brain models and parameters.';
    } catch (err) {
      if (status) {
        status.textContent = err?.message || 'Could not reset defaults.';
        status.className = 'abm-status error';
      }
    }
  }

  function wire() {
    const bar = $('attack-brain-bar');
    if (bar) {
      bar.addEventListener('click', openModal);
      bar.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openModal(); }
      });
    }
    $('abm-close')?.addEventListener('click', closeModal);
    $('abm-cancel')?.addEventListener('click', closeModal);
    $('abm-reset')?.addEventListener('click', resetDefaults);
    $('abm-form')?.addEventListener('submit', saveModal);
    $('attack-brain-modal')?.addEventListener('click', (e) => {
      if (e.target === $('attack-brain-modal')) closeModal();
    });
    $('abm-quick-picks')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-abm-pick]');
      if (!btn) return;
      const input = $('abm-brain-model');
      if (input) {
        input.value = btn.dataset.abmPick;
        renderQuickPicks();
      }
    });
    $('abm-brain-model')?.addEventListener('input', renderQuickPicks);
    $('abm-myc-distill')?.addEventListener('input', (e) => {
      if ($('abm-myc-distill-val')) $('abm-myc-distill-val').textContent = e.target.value;
    });

    // Keep bar synced when hidden/lab controls or stat-brain change
    for (const id of ['myc-brain', 'myc-mode', 'myc-recomp', 'myc-max-calls', 'myc-judge-model']) {
      $(id)?.addEventListener('change', syncBar);
      $(id)?.addEventListener('input', syncBar);
    }
    const statBrain = $('stat-brain');
    if (statBrain && typeof MutationObserver === 'function') {
      new MutationObserver(syncBar).observe(statBrain, { childList: true, characterData: true, subtree: true });
    }

    window.LibertariumAttackBrainBar = {
      open: openModal,
      close: closeModal,
      refresh: fetchConfigOverrides,
      setActiveModel(model) {
        if (model) {
          state.activeRunBrain = String(model);
          syncBar();
        }
      },
    };

    syncBar();
    fetchConfigOverrides();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
})();

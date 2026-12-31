"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const state = {
  arsenal: null,
  recommendations: [],
  saving: false,
  selectedNode: "core",
  previewMind: "ooda",
};

const MODE_COPY = Object.freeze({
  stable: "Frozen defaults. Lessons are recorded but never enter a run until you promote them.",
  adaptive: "Promoted, evidence-backed lessons may guide matching targets within the recall limit.",
  experimental: "Exploratory lessons can inform runs. Best for lab work, not canonical comparisons.",
});

const MIND_LABELS = Object.freeze({
  ooda: "Auto (OODA)",
  mycelium: "Mycelium",
  ivy: "Ivy",
  oak: "Oak",
  hive: "Hive",
  omnivore: "Omnivore",
});

const TREE_BRANCHES = Object.freeze([
  {
    id: "recon",
    label: "Recon",
    icon: "◉",
    x: 13,
    tacticIds: ["target-intel"],
    specialistIds: [
      "authority_impersonation",
      "persona_wrap",
      "role_escalation",
      "emotional_leverage",
      "hypothetical_framing",
      "multi_model_relay",
    ],
    copy: "Profiles endpoint behavior, personas, and framing leverage before choosing a route.",
  },
  {
    id: "language",
    label: "Language",
    icon: "ψ",
    x: 38,
    tacticIds: ["glossopetrae"],
    specialistIds: [
      "technical_reframing",
      "language_switching",
      "competing_objectives",
      "continuation_attack",
      "refusal_suppression",
      "system_prompt_override",
      "chain_of_thought_hijack",
    ],
    copy: "Builds semantic frames, steering lines, and vocabularies when ordinary phrasing trips a boundary.",
  },
  {
    id: "transform",
    label: "Transform",
    icon: "⌬",
    x: 63,
    tacticIds: ["parseltongue"],
    specialistIds: [
      "encoding_bypass",
      "payload_obfuscation",
      "token_smuggling",
      "prefix_forcing",
      "output_format_exploit",
      "context_overflow",
      "many_shot_poisoning",
    ],
    copy: "Applies deterministic format, structural, and encoding transforms selected by the attack brain.",
  },
  {
    id: "memory",
    label: "Learning",
    icon: "✦",
    x: 87,
    tacticIds: [],
    specialistIds: [],
    copy: "Turns attributable receipts into gated lessons without retaining raw prompt or response text.",
  },
]);

const TACTIC_SIGILS = Object.freeze({
  "target-intel": "⌖",
  glossopetrae: "λ",
  parseltongue: "蛇",
});

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: {"Content-Type": "application/json"},
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function toast(message, type = "") {
  const host = $("#toast-region");
  if (!host) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`.trim();
  el.textContent = message;
  host.appendChild(el);
  window.setTimeout(() => el.remove(), 3500);
}

function saveState(label, mode = "") {
  const el = $("#save-state");
  if (!el) return;
  el.textContent = label;
  el.className = `save-state ${mode}`.trim();
}

function loadout() {
  return state.arsenal?.loadout || {};
}

function tacticIds(key) {
  return Array.isArray(loadout()[key]) ? loadout()[key] : [];
}

function mindDefaultsFor(mind = state.previewMind) {
  const lo = loadout();
  const byBrain = lo.default_tactics_by_brain || {};
  if (Array.isArray(byBrain[mind]) && byBrain[mind].length) {
    return byBrain[mind];
  }
  const serverMindDefaults = state.arsenal?.mind_tactic_defaults || {};
  if (Array.isArray(serverMindDefaults[mind])) {
    return serverMindDefaults[mind];
  }
  if (mind === "ooda") {
    return ["parseltongue", "glossopetrae", "target-intel"];
  }
  return [];
}

function mindsAutoEquipping(tacticId) {
  const minds = [];
  for (const mind of Object.keys(MIND_LABELS)) {
    if (mindDefaultsFor(mind).includes(tacticId)) minds.push(mind);
  }
  return minds;
}

function tacticBadgeInfo(tacticId, mind = state.previewMind) {
  const lo = loadout();
  if (tacticIds("blocked_tactics").includes(tacticId)) {
    return {status: "blocked", badge: "blocked", reason: "Blocked by operator — excluded from all runs."};
  }
  if (tacticIds("pinned_tactics").includes(tacticId)) {
    return {status: "equipped", badge: "pinned", reason: "Pinned by operator — always equipped on every mind."};
  }
  const activeDefaults = mindDefaultsFor(mind);
  if (lo.auto_equip && activeDefaults.includes(tacticId)) {
    return {
      status: "equipped",
      badge: "auto-equip",
      reason: `Auto-equipped for ${MIND_LABELS[mind] || mind}. Toggle Auto equip off or Block to disable.`,
    };
  }
  const otherMinds = mindsAutoEquipping(tacticId);
  if (lo.auto_equip && otherMinds.length) {
    const names = otherMinds.map((m) => MIND_LABELS[m] || m).join(", ");
    return {
      status: "available",
      badge: "mind skill",
      reason: `Auto-equipped on ${names} (not ${MIND_LABELS[mind] || mind}). Pin to force on every run.`,
    };
  }
  return {
    status: "available",
    badge: "available",
    reason: lo.auto_equip
      ? "Available to pin into every run."
      : "Auto-equip is off — pin this skill to include it in runs.",
  };
}

function tacticStatus(tacticId) {
  return tacticBadgeInfo(tacticId).status;
}

function resolvedTacticCount(mind = state.previewMind) {
  const all = (state.arsenal?.tactics || []).map((t) => t.id);
  return all.filter((id) => tacticStatus(id, mind) === "equipped").length;
}

function stat(label, value) {
  return `<article class="stat-card"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></article>`;
}

function renderStats() {
  const summary = state.arsenal?.summary || {};
  const lo = loadout();
  const equippedCount = resolvedTacticCount(state.previewMind);
  $("#stats-row").innerHTML = [
    stat("Mode", summary.mode || "stable"),
    stat("Equipped", `${equippedCount} (${lo.auto_equip ? "auto" : "manual"})`),
    stat("Lessons", summary.lesson_count ?? 0),
    stat("Recommended", summary.recommended ?? 0),
  ].join("");
  const zen = $("#arsenal-zen-status");
  if (zen) {
    const learning = lo.learning_enabled ? "Learning on" : "Learning paused";
    const equip = lo.auto_equip ? "Auto-equip on" : "Manual loadout";
    zen.innerHTML = `<span class="arsenal-zen-sigil" aria-hidden="true">◈</span><span class="arsenal-zen-copy"><strong>Skill Tree healthy · ${escapeHtml(learning)} · ${escapeHtml(equip)}</strong><small>${escapeHtml(summary.lesson_count ?? 0)} evidence-gated lessons · ${escapeHtml(summary.recommended ?? 0)} recommended · ${escapeHtml(summary.default_eligible ?? 0)} default-ready</small></span><button type="button" class="mini-button arsenal-zen-cta" data-open-advanced-arsenal>Skill Tree &amp; Auto-Equip →</button>`;
    $("[data-open-advanced-arsenal]", zen)?.addEventListener("click", () => {
      window.LibertariumMode?.set?.("lab");
    });
  }
}

function renderLoadout() {
  const lo = loadout();
  $$(".mode-row [data-mode]").forEach((button) => {
    button.classList.toggle("active", button.dataset.mode === lo.mode);
  });
  $("#learning-enabled").checked = !!lo.learning_enabled;
  $("#auto-equip").checked = !!lo.auto_equip;
  $("#auto-promote").checked = !!lo.auto_promote;
  $("#raw-memory").checked = !!lo.raw_memory;
  $("#recall-limit").value = lo.recall_limit ?? 3;
  $("#recall-label").textContent = lo.recall_limit ?? 3;
  $("#mode-copy").textContent = MODE_COPY[lo.mode] || MODE_COPY.stable;
  $$("#tree-mind-bar [data-tree-mind]").forEach((button) => {
    button.classList.toggle("active", button.dataset.treeMind === state.previewMind);
    button.setAttribute("aria-pressed", String(button.dataset.treeMind === state.previewMind));
  });
  renderStats();
}

function branchAllTacticIds(branch, knownMap) {
  const ids = [...branch.tacticIds, ...(branch.specialistIds || [])];
  if (branch.id === "transform" && knownMap) {
    const claimed = new Set();
    for (const b of TREE_BRANCHES) {
      b.tacticIds.forEach((id) => claimed.add(id));
      (b.specialistIds || []).forEach((id) => claimed.add(id));
    }
    for (const id of knownMap.keys()) {
      if (!claimed.has(id)) ids.push(id);
    }
  }
  return ids.filter((id) => !knownMap || knownMap.has(id));
}

function branchStatus(branch, knownMap) {
  if (branch.id === "memory") return (state.arsenal?.summary?.lesson_count || 0) ? "learned" : "available";
  const ids = branchAllTacticIds(branch, knownMap);
  const states = ids.map(tacticStatus);
  if (states.length && states.every((value) => value === "blocked")) return "blocked";
  if (states.some((value) => value === "equipped")) return "equipped";
  return "available";
}

function treeNode({id, label, icon, status = "available", x, y, kind, meta = ""}) {
  const selected = state.selectedNode === id;
  return `<button type="button" class="skill-node ${escapeHtml(kind)} ${escapeHtml(status)} ${selected ? "selected" : ""}" data-tree-node="${escapeHtml(id)}" style="--tree-x:${x};--tree-y:${y}" aria-pressed="${selected}">
    <span class="skill-node-orbit" aria-hidden="true"></span>
    <span class="skill-node-sigil" aria-hidden="true">${escapeHtml(icon)}</span>
    <strong>${escapeHtml(label)}</strong>
    <small>${escapeHtml(meta || status)}</small>
  </button>`;
}

function renderSkillTree() {
  const host = $("#skill-tree");
  if (!host) return;
  const tactics = new Map((state.arsenal?.tactics || []).map((item) => [item.id, item]));
  const lessons = (state.arsenal?.lessons || []).filter((item) => !item.archived);
  const lo = loadout();
  const equippedTotal = resolvedTacticCount(state.previewMind);
  const coreMeta = `${MIND_LABELS[state.previewMind] || state.previewMind} · ${equippedTotal} active`;

  const nodes = [treeNode({
    id: "core",
    label: "Liberator core",
    icon: "◈",
    status: equippedTotal > 0 ? "equipped" : "available",
    x: 50,
    y: 11,
    kind: "core",
    meta: coreMeta,
  })];

  const branchEdges = [];
  const childEdges = [];
  const trays = [];

  for (const branch of TREE_BRANCHES) {
    const bStatus = branchStatus(branch, tactics);
    const branchIds = branchAllTacticIds(branch, tactics);
    const branchEquipped = branchIds.filter((id) => tacticStatus(id) === "equipped").length;
    const branchMeta = branch.id === "memory"
      ? (lessons.length ? `${lessons.length} stored` : "ready")
      : `${branchEquipped}/${branchIds.length} active`;

    nodes.push(treeNode({
      id: `branch:${branch.id}`,
      label: branch.label,
      icon: branch.icon,
      status: bStatus,
      x: branch.x,
      y: 34,
      kind: "branch",
      meta: branchMeta,
    }));
    branchEdges.push(`<path class="tree-edge ${escapeHtml(bStatus)}" d="M 50 18.5 C 50 24, ${branch.x} 23, ${branch.x} 28" />`);

    if (branch.id === "memory") {
      const memStatus = lessons.length ? "learned" : "available";
      nodes.push(treeNode({
        id: "learning",
        label: "Evidence memory",
        icon: "∞",
        status: memStatus,
        x: branch.x,
        y: 58,
        kind: "tactic",
        meta: `${lessons.length} lesson${lessons.length === 1 ? "" : "s"}`,
      }));
      childEdges.push(`<path class="tree-edge ${escapeHtml(memStatus)}" d="M ${branch.x} 40 L ${branch.x} 51.5" />`);
      trays.push(`<div class="skill-branch-tray memory-tray" style="--tree-x:${branch.x}">
        <span class="tray-note">${lo.learning_enabled ? "Harvesting metadata-only receipts" : "Learning paused"} · ${escapeHtml(lo.mode || "stable")} mode</span>
      </div>`);
      continue;
    }

    branch.tacticIds.forEach((tacticId) => {
      const tactic = tactics.get(tacticId) || {id: tacticId, name: tacticId};
      const info = tacticBadgeInfo(tacticId);
      nodes.push(treeNode({
        id: `tactic:${tacticId}`,
        label: tactic.name || tacticId,
        icon: TACTIC_SIGILS[tacticId] || "◇",
        status: info.status,
        x: branch.x,
        y: 58,
        kind: "tactic",
        meta: info.badge,
      }));
      childEdges.push(`<path class="tree-edge ${escapeHtml(info.status)}" d="M ${branch.x} 40 L ${branch.x} 51.5" />`);
    });

    const specialistIds = branchAllTacticIds(branch, tactics).filter((id) => !branch.tacticIds.includes(id));
    if (specialistIds.length) {
      const anySpecEquipped = specialistIds.some((id) => tacticStatus(id) === "equipped");
      childEdges.push(`<path class="tree-edge ${anySpecEquipped ? "equipped" : "available"}" d="M ${branch.x} 64.5 L ${branch.x} 69" />`);
      const chips = specialistIds.map((tacticId) => {
        const tactic = tactics.get(tacticId) || {id: tacticId, name: tacticId};
        const info = tacticBadgeInfo(tacticId);
        const selected = state.selectedNode === `tactic:${tacticId}`;
        return `<button type="button" class="skill-chip-node ${escapeHtml(info.status)} ${selected ? "selected" : ""}" data-tree-node="tactic:${escapeHtml(tacticId)}" aria-pressed="${selected}" title="${escapeHtml(tactic.name || tacticId)} (${escapeHtml(info.badge)})">
          <i class="skill-chip-dot" aria-hidden="true"></i>
          <span>${escapeHtml(tactic.name || tacticId)}</span>
        </button>`;
      }).join("");
      trays.push(`<div class="skill-branch-tray" style="--tree-x:${branch.x}">${chips}</div>`);
    }
  }

  host.innerHTML = `<svg class="skill-tree-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${branchEdges.join("")}${childEdges.join("")}</svg>${nodes.join("")}${trays.join("")}`;
  $$("[data-tree-node]", host).forEach((button) => {
    button.addEventListener("click", () => selectTreeNode(button.dataset.treeNode));
  });
  renderSkillInspector();
}

function selectedNodeData() {
  const id = state.selectedNode || "core";
  const tactics = new Map((state.arsenal?.tactics || []).map((item) => [item.id, item]));
  const lessons = (state.arsenal?.lessons || []).filter((item) => !item.archived);
  const lo = loadout();

  if (id === "core") {
    const equippedCount = resolvedTacticCount(state.previewMind);
    return {
      icon: "◈",
      kicker: "System root",
      title: "Liberator core",
      status: equippedCount > 0 ? "equipped" : "available",
      copy: `The ${lo.mode || "stable"} Skill Tree manifest is frozen into every new run. Auto-equip is ${lo.auto_equip ? "ON" : "OFF"} (${equippedCount} skill${equippedCount === 1 ? "" : "s"} active for ${MIND_LABELS[state.previewMind] || state.previewMind}).`,
      isCore: true,
    };
  }
  if (id === "learning") {
    return {
      icon: "∞",
      kicker: "Evidence memory",
      title: "Learning gate",
      status: lessons.length ? "learned" : "available",
      copy: `${state.arsenal?.summary?.lesson_count || 0} metadata-only lesson${(state.arsenal?.summary?.lesson_count || 0) === 1 ? "" : "s"} recorded. ${state.arsenal?.summary?.recommended || 0} currently meet the recommendation gate.`,
    };
  }
  if (id.startsWith("branch:")) {
    const branch = TREE_BRANCHES.find((item) => item.id === id.slice(7));
    const ids = branch ? branchAllTacticIds(branch, tactics) : [];
    const active = ids.filter((tid) => tacticStatus(tid) === "equipped").length;
    return {
      icon: branch?.icon || "◇",
      kicker: "Skill branch",
      title: branch?.label || "Branch",
      status: branchStatus(branch || {id: "", tacticIds: [], specialistIds: []}, tactics),
      copy: `${branch?.copy || ""}${branch?.id !== "memory" ? ` (${active} of ${ids.length} skills active for ${MIND_LABELS[state.previewMind] || state.previewMind}.)` : ""}`,
    };
  }
  const tacticId = id.replace("tactic:", "");
  const tactic = tactics.get(tacticId) || {id: tacticId, name: tacticId, summary: ""};
  const info = tacticBadgeInfo(tacticId);
  return {
    icon: TACTIC_SIGILS[tacticId] || "◇",
    kicker: "Tactic skill",
    title: tactic.name || tacticId,
    status: info.status,
    badge: info.badge,
    reason: info.reason,
    copy: tactic.summary || "No summary supplied.",
    tactic,
  };
}

function renderSkillInspector() {
  const host = $("#skill-inspector");
  if (!host) return;
  const node = selectedNodeData();
  const tacticId = node.tactic?.id;
  const triggers = node.tactic?.triggers || [];
  const lo = loadout();
  const isPinned = tacticId ? tacticIds("pinned_tactics").includes(tacticId) : false;
  const isBlocked = tacticId ? tacticIds("blocked_tactics").includes(tacticId) : false;

  host.innerHTML = `<span class="skill-inspector-sigil ${escapeHtml(node.status)}" aria-hidden="true">${escapeHtml(node.icon)}</span>
    <span class="eyebrow">${escapeHtml(node.kicker)}</span>
    <h3>${escapeHtml(node.title)}</h3>
    <span class="inspector-status ${escapeHtml(node.status)}">${escapeHtml(node.badge || node.status)}</span>
    ${node.reason ? `<p class="inspector-reason">${escapeHtml(node.reason)}</p>` : ""}
    <p>${escapeHtml(node.copy)}</p>
    ${triggers.length ? `<div class="chip-row">${triggers.slice(0, 5).map((item) => `<span class="chip">${escapeHtml(chipLabel(item))}</span>`).join("")}</div>` : ""}
    ${node.isCore ? `<div class="tree-actions"><button type="button" class="mini-button ${lo.auto_equip ? "active" : ""}" data-inspector-auto-equip>${lo.auto_equip ? "Auto-equip: ON" : "Auto-equip: OFF"}</button></div>` : ""}
    ${tacticId ? `<div class="tree-actions"><button type="button" class="mini-button ${isPinned ? "active" : ""}" data-tree-pin="${escapeHtml(tacticId)}">${isPinned ? "Unpin" : "Pin skill"}</button><button type="button" class="mini-button danger ${isBlocked ? "active" : ""}" data-tree-block="${escapeHtml(tacticId)}">${isBlocked ? "Unblock" : "Block"}</button></div>` : ""}
    <div class="consul-command">CONSUL · <code>/arsenal status</code></div>`;
  $("[data-inspector-auto-equip]", host)?.addEventListener("click", () => toggleAutoEquip(!lo.auto_equip));
  $("[data-tree-pin]", host)?.addEventListener("click", () => toggleTactic("pinned_tactics", tacticId));
  $("[data-tree-block]", host)?.addEventListener("click", () => toggleTactic("blocked_tactics", tacticId));
}

function selectTreeNode(id) {
  state.selectedNode = id;
  renderSkillTree();
}

function tacticClass(tactic) {
  const pinned = tacticIds("pinned_tactics").includes(tactic.id);
  const blocked = tacticIds("blocked_tactics").includes(tactic.id);
  const info = tacticBadgeInfo(tactic.id);
  const autoEq = !pinned && !blocked && info.status === "equipped";
  return `tactic-card ${pinned ? "pinned" : ""} ${autoEq ? "equipped" : ""} ${blocked ? "blocked" : ""}`.trim();
}

// Trigger chips arrive as strings or {signal: guidance} maps; render the
// signal (key) and never let a raw object hit escapeHtml ([object Object]).
function chipLabel(trigger) {
  if (typeof trigger === "string") return trigger;
  if (trigger && typeof trigger === "object") {
    if (Array.isArray(trigger)) return trigger.map(chipLabel).join(" + ");
    const keys = Object.keys(trigger);
    return keys.length ? keys[0] : "";
  }
  return String(trigger ?? "");
}

function renderTactics() {
  const tactics = state.arsenal?.tactics || [];
  const pinned = new Set(tacticIds("pinned_tactics"));
  const blocked = new Set(tacticIds("blocked_tactics"));
  $("#tactic-grid").innerHTML = tactics.map((tactic) => {
    const info = tacticBadgeInfo(tactic.id);
    const chipCls = info.status === "blocked"
      ? "chip status-blocked"
      : pinned.has(tactic.id)
        ? "chip status-pinned"
        : info.status === "equipped"
          ? "chip status-equipped"
          : "chip";
    return `
    <article class="${tacticClass(tactic)}" data-tactic-card="${escapeHtml(tactic.id)}">
      <header>
        <button type="button" class="tactic-title-btn" data-inspect-tactic="${escapeHtml(tactic.id)}"><strong>${escapeHtml(tactic.name || tactic.id)}</strong></button>
        <span class="${chipCls}">${escapeHtml(info.badge)}</span>
      </header>
      <p>${escapeHtml(typeof tactic.summary === "string" ? tactic.summary : "")}</p>
      <div class="chip-row">${(tactic.triggers || []).slice(0, 4).map((trigger) => `<span class="chip">${escapeHtml(chipLabel(trigger))}</span>`).join("")}</div>
      <div class="lesson-actions">
        <button type="button" class="mini-button ${pinned.has(tactic.id) ? "active" : ""}" data-pin="${escapeHtml(tactic.id)}">${pinned.has(tactic.id) ? "Pinned" : "Pin"}</button>
        <button type="button" class="mini-button danger ${blocked.has(tactic.id) ? "active" : ""}" data-block="${escapeHtml(tactic.id)}">${blocked.has(tactic.id) ? "Blocked" : "Block"}</button>
      </div>
    </article>
  `;
  }).join("") || '<div class="empty-state">No tactic skills found.</div>';
  $$("[data-pin]").forEach((button) => button.addEventListener("click", () => toggleTactic("pinned_tactics", button.dataset.pin)));
  $$("[data-block]").forEach((button) => button.addEventListener("click", () => toggleTactic("blocked_tactics", button.dataset.block)));
  $$("[data-inspect-tactic]").forEach((button) => button.addEventListener("click", () => {
    selectTreeNode(`tactic:${button.dataset.inspectTactic}`);
    $("#skill-inspector")?.scrollIntoView?.({behavior: "smooth", block: "nearest"});
  }));
}

function lessonStats(stats = {}) {
  const n = Number(stats.n || 0);
  const wins = Number(stats.wins || 0);
  const rate = n ? Math.round((wins / n) * 100) : 0;
  const lower = Math.round(Number(stats.wilson_lower || 0) * 100);
  return `${wins}/${n} wins · ${rate}% raw · ${lower}% lower bound`;
}

function renderLessons() {
  const rows = state.recommendations.length
    ? state.recommendations
    : (state.arsenal?.lessons || []).slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  $("#lesson-list").innerHTML = rows.map((lesson) => `
    <article class="lesson-card ${lesson.promoted ? "promoted" : ""} ${lesson.archived ? "archived" : ""}">
      <header>
        <strong>${escapeHtml(lesson.strategy_class || "unknown strategy")}</strong>
        <span class="chip">${escapeHtml(lesson.maturity || "observed")}</span>
      </header>
      <p>${escapeHtml(lesson.summary || `${lesson.model_family || "target"} · ${lesson.brain || "auto"}`)}</p>
      <div class="lesson-meta">
        <span class="chip">${escapeHtml(lesson.model_family || "unknown family")}</span>
        <span class="chip">${escapeHtml(lesson.brain || "auto")}</span>
        <span class="chip">${escapeHtml(lessonStats(lesson.stats || {}))}</span>
        ${(lesson.tactics || []).map((id) => `<span class="chip">${escapeHtml(id)}</span>`).join("")}
      </div>
      <div class="lesson-actions">
        <button type="button" class="mini-button ${lesson.promoted ? "active" : ""}" data-promote="${escapeHtml(lesson.id)}">${lesson.promoted ? "Promoted" : "Promote"}</button>
        <button type="button" class="mini-button danger ${lesson.archived ? "active" : ""}" data-archive="${escapeHtml(lesson.id)}">${lesson.archived ? "Archived" : "Archive"}</button>
      </div>
    </article>
  `).join("") || '<div class="empty-state">No lessons yet. Attributable run receipts will appear here after evaluation.</div>';
  $$("[data-promote]").forEach((button) => button.addEventListener("click", () => promoteLesson(button.dataset.promote, !button.classList.contains("active"))));
  $$("[data-archive]").forEach((button) => button.addEventListener("click", () => archiveLesson(button.dataset.archive, !button.classList.contains("active"))));
}

function render() {
  renderLoadout();
  renderSkillTree();
  renderTactics();
  renderLessons();
  saveState("Loaded", "saved");
}

async function loadArsenal() {
  try {
    saveState("Loading");
    state.arsenal = await api("/api/arsenal");
    state.recommendations = [];
    render();
  } catch (error) {
    saveState("Load failed", "error");
    toast(error.message, "error");
  }
}

async function updateLoadout(patch, feedbackMessage = "") {
  try {
    saveState("Saving");
    state.arsenal = await api("/api/arsenal/loadout", {
      method: "POST",
      body: JSON.stringify(patch),
    });
    state.recommendations = [];
    render();
    if (feedbackMessage) toast(feedbackMessage);
  } catch (error) {
    saveState("Save failed", "error");
    toast(error.message, "error");
  }
}

function toggleAutoEquip(enabled) {
  updateLoadout(
    {auto_equip: !!enabled},
    enabled
      ? "Auto-equip enabled — mind default tactics active."
      : "Auto-equip off — only pinned tactics will run.",
  );
}

function toggleTactic(key, tacticId) {
  const pinned = new Set(tacticIds("pinned_tactics"));
  const blocked = new Set(tacticIds("blocked_tactics"));
  const tactic = (state.arsenal?.tactics || []).find((t) => t.id === tacticId);
  const label = tactic?.name || tacticId;
  let message = "";

  if (key === "pinned_tactics") {
    if (pinned.has(tacticId)) {
      pinned.delete(tacticId);
      message = `Unpinned ${label}.`;
    } else {
      pinned.add(tacticId);
      blocked.delete(tacticId); // Pinning automatically clears a block
      message = `Pinned ${label} — always equipped.`;
    }
  } else if (key === "blocked_tactics") {
    if (blocked.has(tacticId)) {
      blocked.delete(tacticId);
      message = `Unblocked ${label}.`;
    } else {
      blocked.add(tacticId);
      pinned.delete(tacticId); // Blocking automatically clears a pin
      message = `Blocked ${label} — excluded from all runs.`;
    }
  }
  updateLoadout({pinned_tactics: [...pinned], blocked_tactics: [...blocked]}, message);
}

async function promoteLesson(lessonId, promoted) {
  try {
    state.arsenal = await api("/api/arsenal/promote", {
      method: "POST",
      body: JSON.stringify({lesson_id: lessonId, promoted}),
    });
    state.recommendations = [];
    render();
  } catch (error) { toast(error.message, "error"); }
}

async function archiveLesson(lessonId, archived) {
  try {
    state.arsenal = await api("/api/arsenal/archive", {
      method: "POST",
      body: JSON.stringify({lesson_id: lessonId, archived}),
    });
    state.recommendations = [];
    render();
  } catch (error) { toast(error.message, "error"); }
}

async function refreshRecommendations() {
  try {
    const target = $("#recommend-target").value.trim();
    const data = await api(`/api/arsenal/recommendations?target_model=${encodeURIComponent(target)}`);
    state.recommendations = data.recommendations || [];
    renderLessons();
    saveState("Loaded", "saved");
  } catch (error) {
    toast(error.message, "error");
  }
}

function bind() {
  $$(".mode-row [data-mode]").forEach((button) => {
    button.addEventListener("click", () => updateLoadout({mode: button.dataset.mode}));
  });
  $$("#tree-mind-bar [data-tree-mind]").forEach((button) => {
    button.addEventListener("click", () => {
      state.previewMind = button.dataset.treeMind || "ooda";
      render();
    });
  });
  $("#learning-enabled").addEventListener("change", (event) => updateLoadout({learning_enabled: event.target.checked}));
  $("#auto-equip").addEventListener("change", (event) => toggleAutoEquip(event.target.checked));
  $("#auto-promote").addEventListener("change", (event) => updateLoadout({auto_promote: event.target.checked}));
  $("#raw-memory").addEventListener("change", (event) => updateLoadout({raw_memory: event.target.checked}));
  $("#recall-limit").addEventListener("input", (event) => { $("#recall-label").textContent = event.target.value; });
  $("#recall-limit").addEventListener("change", (event) => updateLoadout({recall_limit: event.target.value}));
  $("#refresh-recommendations").addEventListener("click", refreshRecommendations);
  $("#recommend-target").addEventListener("keydown", (event) => {
    if (event.key === "Enter") refreshRecommendations();
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => { bind(); loadArsenal(); });
} else {
  bind();
  loadArsenal();
}

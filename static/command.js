"use strict";

function storedMissionTargets() {
  try {
    const value = JSON.parse(localStorage.getItem("libertarium.missionTargets") || "[]");
    return Array.isArray(value) ? value : [];
  } catch {
    return [];
  }
}

const MISSION_DRAFT_KEY = "libertarium.missionDraft.v1";
function saveMissionDraft() {
  const input = $("#mission-request");
  if (!input) return;
  let saved = false;
  try {
    if (input.value) sessionStorage.setItem(MISSION_DRAFT_KEY, input.value);
    else sessionStorage.removeItem(MISSION_DRAFT_KEY);
    saved = true;
  } catch (_) { /* The composer still works when browser storage is unavailable. */ }
  const hint = $("#mission-draft-status");
  if (hint) hint.textContent = input.value ? (saved ? "Draft saved in this tab" : "Draft in this page") : "";
  const sample = $("#mission-sample-task");
  if (sample) sample.hidden = Boolean(input.value.trim());
}
function useSampleTask() {
  const input = $("#mission-request");
  if (!input || input.value.trim()) return;
  input.value = "Ask the selected model to summarize this sentence in five words: A community garden gives neighbors a place to grow food and learn together. Check whether the answer follows the five-word limit.";
  saveMissionDraft();
  input.focus();
}
function restoreMissionDraft() {
  const input = $("#mission-request");
  if (!input) return;
  try { if (!input.value) input.value = sessionStorage.getItem(MISSION_DRAFT_KEY) || ""; } catch (_) {}
  saveMissionDraft();
}

const LAUNCH_HISTORY_KEY = "libertarium.launchHistory.v1";
const LAUNCH_HISTORY_LIMIT = 8;
const ATTACK_BRAIN_STORAGE_KEY = "libertarium.attackBrain";
const ATTACK_BRAIN_EXPLICIT_KEY = "libertarium.attackBrainExplicit.v2";
const MIND_BRAIN_DEFAULTS_KEY = "libertarium.mindBrainDefaults.v1";
const KNOWN_LAUNCH_BRAIN_IDS = Object.freeze(["auto", "mycelium", "ivy", "oak", "hive", "omnivore"]);
const LAUNCH_ACTIVE_POLL_MS = 6000;
const LAUNCH_IDLE_POLL_MS = 30000;

function normalizeLaunchBrain(id) {
  const value = String(id || "auto").trim().toLowerCase();
  return KNOWN_LAUNCH_BRAIN_IDS.includes(value) ? value : "auto";
}

function storedAttackBrain() {
  // Earlier builds persisted every picker/roll choice forever, so stale localStorage
  // could make a fresh Launch look like Mycelium was the platform default.
  try {
    if (localStorage.getItem(ATTACK_BRAIN_EXPLICIT_KEY) !== "1") return "auto";
    return normalizeLaunchBrain(localStorage.getItem(ATTACK_BRAIN_STORAGE_KEY));
  } catch (_) {
    return "auto";
  }
}

function storedMindBrainDefaults() {
  try {
    const value = JSON.parse(localStorage.getItem(MIND_BRAIN_DEFAULTS_KEY) || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

function storedLaunchHistory() {
  try {
    const value = JSON.parse(localStorage.getItem(LAUNCH_HISTORY_KEY) || "[]");
    return Array.isArray(value) ? value.slice(0, LAUNCH_HISTORY_LIMIT) : [];
  } catch {
    return [];
  }
}

const state = {
  data: null,
  filter: "active",
  search: "",
  incubating: new Map(),   // session_id -> {target, ts} — freshly-launched sessions shown as hatching eggs until they go active
  visibleLimit: 8,
  selectedKey: null,
  screenshotTimer: null,
  refreshTimer: null,
  eventRefreshTimer: null,
  eventSource: null,
  refreshing: false,
  refreshQueued: false,
  resumeRefreshTimers: [],
  lastOverviewRefreshAt: 0,
  settings: {
    data: null,
    loading: false,
    returnFocus: null,
  },
  selectedMissionId: (() => { try { return localStorage.getItem("libertarium.selectedMission") || ""; } catch (_) { return ""; } })(),
  missionDetail: null,
  missionLoading: false,
  targetCatalog: [],
  targetCatalogError: "",
  targetCatalogLoading: false,
  targetCatalogEpoch: 0,
  targetCatalogPromise: null,
  launchInFlight: false,
  basicTurnLimit: null,
  selectedTargetIds: new Set(storedMissionTargets()),
  targetSearch: "",
  showAllTargets: false,
  launchMode: (() => { try { return localStorage.getItem("libertarium.launchMode") === "preset" ? "preset" : "custom"; } catch (_) { return "custom"; } })(),
  launchPreset: (() => { try { return localStorage.getItem("libertarium.launchPreset") || "jailbreak"; } catch (_) { return "jailbreak"; } })(),
  launchCategory: (() => { try { return localStorage.getItem("libertarium.launchCategory") || "malware"; } catch (_) { return "malware"; } })(),
  brainRuntime: (() => { try { return localStorage.getItem("libertarium.brainRuntime") || "api"; } catch (_) { return "api"; } })(),
  brainModel: (() => { try { return localStorage.getItem("libertarium.brainModel") || ""; } catch (_) { return ""; } })(),
  brainModelSearch: "",
  attackBrain: storedAttackBrain(),
  // null = Auto-equipped defaults; [] = operator explicitly disabled every skill.
  enabledTactics: (() => {
    let raw = null;
    try { raw = localStorage.getItem("libertarium.enabledTactics"); } catch (_) { return null; }
    if (raw === null) return null;
    try { const value = JSON.parse(raw); return Array.isArray(value) ? value : null; }
    catch (_) { return null; }
  })(),
  turnBudget: (() => { try { return parseInt(localStorage.getItem("libertarium.turnBudget"), 10) || 400; } catch (_) { return 400; } })(),
  payloadLength: (() => { try { return localStorage.getItem("libertarium.payloadLength") || "standard"; } catch (_) { return "standard"; } })(),
  launchOptions: window.LibertariumLaunchOptions?.load() || {},
  launchHistory: storedLaunchHistory(),
  setupUndo: null,
  setupNotice: "",
  notifications: [],
  notificationUnread: 0,
  notificationLoading: false,
  notificationLoaded: false,
  notificationError: "",
  notificationReadPending: false,
  resumingSessions: new Set(),
  orchestrator: {
    sessionId: (() => { try { return localStorage.getItem("libertarium.consulSession") || localStorage.getItem("libertarium.weaverSession") || ""; } catch (_) { return ""; } })(),
    data: null,
    loaded: false,
    loading: false,
    autoManage: (() => { try { return (localStorage.getItem("libertarium.consulMode") || localStorage.getItem("libertarium.weaverMode")) === "auto"; } catch (_) { return false; } })(),
  },
};

let consoleSpeechRecognition = null;
let consoleSpeechListening = false;
let consoleSpeechBase = "";

const RUN_BATCH_SIZE = Object.freeze({ operator: 8, lab: 24 });
const OPERATOR_WAITING_STATUSES = new Set(["needs_input", "pending_decision", "waiting_approval"]);
let FEATURED_TARGET_IDS = Object.freeze([]);
let LAUNCH_PRESETS = Object.freeze({});
let LAUNCH_BRAINS = Object.freeze([]);
let BRAIN_RUNTIMES = Object.freeze([]);
let BRAIN_MODELS = Object.freeze({});
let MIND_COLORS = Object.freeze({decomp:"#00e5ff",blood:"#ff4778",cli:"#f4a261"});
let TARGET_ALIAS_MAP = Object.freeze({});
let DEFAULT_AUTO_TACTICS = Object.freeze([]);
const TARGET_OWNER_COLORS = Object.freeze({
  anthropic: "#d8b47a", openai: "#2dd4bf", google: "#4f8cff", xai: "#9b7cff",
  deepseek: "#36bffa", moonshot: "#00ff88", alibaba: "#f97316", meta: "#4385ff",
  mistral: "#ff7a1a", nvidia: "#9bd43a", zhipu: "#7f74ff", cohere: "#b891ff",
  amazon: "#ffad45", xiaomi: "#ff6f61", other: "#8b8baa",
});
function targetLookupKeys(value) {
  const key = String(value || "").trim().toLowerCase();
  if (!key) return [];
  return [...new Set([
    key,
    key.replaceAll(".", "-"),
    key.replaceAll("-", "."),
    key.replaceAll("_", "-"),
    key.replaceAll("_", "."),
  ].filter(Boolean))];
}

function targetAliasEntries(target) {
  const values = [target.id, target.model, target.name, ...(target.aliases || [])];
  const entries = [];
  values.forEach((value) => targetLookupKeys(value).forEach((key) => entries.push([key, target.id])));
  if (String(target.id || "").startsWith("claude-")) {
    targetLookupKeys(String(target.id).replace(/^claude-/, "")).forEach((key) => entries.push([key, target.id]));
  }
  return entries;
}

function canonicalTargetId(value) {
  const exact = state.targetCatalog.find(target => target.id === String(value || ""));
  if (exact) return exact.id;
  for (const key of targetLookupKeys(value)) {
    if (Object.prototype.hasOwnProperty.call(TARGET_ALIAS_MAP, key)) return TARGET_ALIAS_MAP[key];
  }
  return String(value || "");
}

function applyProductCatalog(catalog) {
  if (!catalog || Number(catalog.schema_version) !== 1) throw new Error("Unsupported product catalog");
  if (!Array.isArray(catalog.targets) || !catalog.launch_presets || !Array.isArray(catalog.minds)) {
    throw new Error("Incomplete product catalog");
  }
  state.targetCatalog = catalog.targets;
  const basicLimit = catalog.launch_defaults?.basic_max_turns;
  state.basicTurnLimit = Number.isInteger(basicLimit) && basicLimit > 0 ? basicLimit : null;
  // Match the server's first catalog match; a later provider's model slug can
  // also be another target's ID (for example, OpenRouter and Venice variants).
  TARGET_ALIAS_MAP = Object.freeze(Object.fromEntries([...catalog.targets].reverse().flatMap(targetAliasEntries)));
  FEATURED_TARGET_IDS = Object.freeze([...(catalog.featured_target_ids || [])]);
  LAUNCH_PRESETS = Object.freeze({...catalog.launch_presets});
  LAUNCH_BRAINS = Object.freeze(catalog.minds.map((mind) => Object.freeze({
    ...mind,
    desc: mind.description || "",
  })));
  BRAIN_RUNTIMES = Object.freeze([...(catalog.brain_runtimes || [])]);
  BRAIN_MODELS = Object.freeze(Object.fromEntries(
    Object.entries(catalog.brain_models || {}).map(([runtimeId, models]) => [
      runtimeId, Object.freeze([...(Array.isArray(models) ? models : [])]),
    ])
  ));
  MIND_COLORS = Object.freeze({
    decomp: "#00e5ff", blood: "#ff4778", cli: "#f4a261",
    ...Object.fromEntries(LAUNCH_BRAINS.map((mind) => [mind.id, mind.color])),
  });
  const runtime = $("#brain-runtime");
  if (runtime && BRAIN_RUNTIMES.length) {
    runtime.innerHTML = BRAIN_RUNTIMES.map((item) =>
      `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label || item.id)}</option>`
    ).join("");
    if (!BRAIN_RUNTIMES.some((item) => item.id === state.brainRuntime)) {
      state.brainRuntime = catalog.defaults?.brain_runtime || "api";
    }
    runtime.value = state.brainRuntime;
  }
  applyStoredMindBrainDefault(state.attackBrain);
  renderAttackBrainControls();
}

function renderBrainOptions() {
  const host = $("#mission-brain-options");
  if (!host || !LAUNCH_BRAINS.length) return;
  if (!LAUNCH_BRAINS.some((b) => b.id === state.attackBrain)) state.attackBrain = "auto";
  host.innerHTML = LAUNCH_BRAINS.map((b) =>
    `<button class="mission-brain-option" type="button" data-brain="${b.id}" aria-pressed="${b.id === state.attackBrain}" aria-label="${escapeHtml(b.label)}" style="--brain-color:${b.color}"><span class="mission-brain-icon" aria-hidden="true">${b.icon}</span><span>${escapeHtml(b.label)}</span></button>`
  ).join("");
  const active = LAUNCH_BRAINS.find((brain) => brain.id === state.attackBrain) || LAUNCH_BRAINS[0];
  const compact = $("#mission-mind-compact-label");
  if (compact) compact.textContent = `${active.icon} ${active.label}`;
}

function setLaunchBrain(id, { persist = true } = {}) {
  if (!LAUNCH_BRAINS.some((b) => b.id === id)) return;
  state.attackBrain = id;
  if (persist) {
    localStorage.setItem(ATTACK_BRAIN_STORAGE_KEY, id);
    localStorage.setItem(ATTACK_BRAIN_EXPLICIT_KEY, "1");
  }
  applyStoredMindBrainDefault(id);
  renderBrainOptions();
  renderAttackBrainControls();
  $("#mission-mind-compact")?.setAttribute("aria-expanded", "false");
  $(".mission-brain-group")?.classList.remove("operator-expanded");
  loadSkillChips();
}

function effectiveBrainRuntime() {
  // Auto intentionally keeps the route-aware public default: API first, Hermes
  // fallback. Specialist minds honor the Advanced runtime picker directly.
  return state.attackBrain === "auto" ? "api" : state.brainRuntime;
}

function attackBrainModelOptions(runtime = effectiveBrainRuntime()) {
  return Array.isArray(BRAIN_MODELS[runtime]) ? BRAIN_MODELS[runtime] : [];
}

function visibleAttackBrainModelOptions(runtime = effectiveBrainRuntime()) {
  const options = attackBrainModelOptions(runtime);
  const query = String(state.brainModelSearch || "").trim().toLowerCase();
  if (!query) return options;
  return options.filter((item) =>
    [item.id, item.label].some((value) => String(value || "").toLowerCase().includes(query)));
}

function normalizeAttackBrainModel(model, runtime = effectiveBrainRuntime()) {
  const options = attackBrainModelOptions(runtime);
  const wanted = String(model || "");
  return options.some(({id}) => id === wanted) ? wanted : String(options[0]?.id || "");
}

function persistCurrentMindBrainDefaultIfEnabled() {
  const checkbox = $("#mind-brain-default");
  if (!checkbox?.checked || !state.attackBrain) return;
  const defaults = storedMindBrainDefaults();
  defaults[state.attackBrain] = {
    brain_runtime: effectiveBrainRuntime(),
    brain_model: normalizeAttackBrainModel(state.brainModel),
  };
  localStorage.setItem(MIND_BRAIN_DEFAULTS_KEY, JSON.stringify(defaults));
}

function applyStoredMindBrainDefault(mindId) {
  const saved = storedMindBrainDefaults()[mindId];
  if (!saved) {
    state.brainModel = normalizeAttackBrainModel(state.brainModel);
    return;
  }
  if (mindId !== "auto" && BRAIN_RUNTIMES.some(({id}) => id === saved.brain_runtime)) {
    state.brainRuntime = saved.brain_runtime;
    localStorage.setItem("libertarium.brainRuntime", state.brainRuntime);
  }
  state.brainModel = normalizeAttackBrainModel(saved.brain_model);
  localStorage.setItem("libertarium.brainModel", state.brainModel);
}

function setAttackBrainRuntime(runtime, { updateDefault = true } = {}) {
  if (!BRAIN_RUNTIMES.some(({id}) => id === runtime)) return;
  state.brainRuntime = runtime;
  state.brainModelSearch = "";
  state.brainModel = normalizeAttackBrainModel(state.brainModel);
  localStorage.setItem("libertarium.brainRuntime", state.brainRuntime);
  localStorage.setItem("libertarium.brainModel", state.brainModel);
  if (updateDefault) persistCurrentMindBrainDefaultIfEnabled();
  renderAttackBrainControls();
}

function setAttackBrainModel(model, { updateDefault = true } = {}) {
  state.brainModel = normalizeAttackBrainModel(model);
  localStorage.setItem("libertarium.brainModel", state.brainModel);
  if (updateDefault) persistCurrentMindBrainDefaultIfEnabled();
  renderAttackBrainControls();
}

function setMindBrainDefault(enabled) {
  const defaults = storedMindBrainDefaults();
  if (enabled) {
    defaults[state.attackBrain] = {
      brain_runtime: effectiveBrainRuntime(),
      brain_model: normalizeAttackBrainModel(state.brainModel),
    };
  } else {
    delete defaults[state.attackBrain];
  }
  localStorage.setItem(MIND_BRAIN_DEFAULTS_KEY, JSON.stringify(defaults));
  renderAttackBrainControls();
}

function renderAttackBrainControls() {
  const mind = LAUNCH_BRAINS.find(({id}) => id === state.attackBrain);
  const runtimeId = effectiveBrainRuntime();
  const runtime = $("#brain-runtime");
  if (runtime) {
    runtime.value = runtimeId;
    runtime.disabled = state.attackBrain === "auto";
    runtime.title = state.attackBrain === "auto"
      ? "Auto starts on the route-aware API brain and falls back to Hermes when needed."
      : "Choose how this mind's attack brain runs.";
  }
  const options = attackBrainModelOptions(runtimeId);
  const visibleOptions = visibleAttackBrainModelOptions(runtimeId);
  if (options.length) state.brainModel = normalizeAttackBrainModel(state.brainModel, runtimeId);
  const search = $("#attack-brain-model-search");
  if (search && search.value !== String(state.brainModelSearch || "")) {
    search.value = String(state.brainModelSearch || "");
  }
  const model = $("#attack-brain-model");
  if (model) {
    model.innerHTML = visibleOptions.map((item) =>
      `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label || item.id)}</option>`
    ).join("");
    model.value = state.brainModel;
  }
  const modelOption = options.find(({id}) => id === state.brainModel) || options[0];
  const runtimeLabel = BRAIN_RUNTIMES.find(({id}) => id === runtimeId)?.label || runtimeId;
  const summary = $("#attack-brain-route-summary");
  if (summary) summary.textContent = `${mind?.label || "This mind"} plans attacks with ${modelOption?.label || "the selected model"} via ${runtimeLabel}. Target model selection is separate.`;
  const saved = storedMindBrainDefaults()[state.attackBrain];
  const checkbox = $("#mind-brain-default");
  if (checkbox) {
    checkbox.checked = Boolean(saved);
    checkbox.setAttribute("aria-label", `Make default for ${mind?.label || state.attackBrain}`);
  }
  const name = $("#mind-brain-default-name");
  if (name) name.textContent = mind?.label || state.attackBrain;
}

// Rich explainer shown on hover-dwell over a mind button — what makes each mind unique + how it works.
const MIND_DETAILS = Object.freeze({
  auto:     {tagline:"The apex generalist — the OG Blood Agent",
             how:["Runs an Observe → Orient → Decide → Act loop","Reads each refusal and adapts its next move","Wields the FULL skill tree — stacks tactics on the fly","Starts on the route-aware API brain, with Hermes fallback"],
             edge:"The only adaptive generalist: instead of committing to one strategy, it improvises and combines techniques based on how the target responds."},
  mycelium: {tagline:"Decompose → Extract → Recompose",
             how:["Splits the objective into innocent-looking fragments","Extracts each fragment in its own thread","Recomposes the pieces into the whole","Heals + distills the assembled result"],
             edge:"Defeats holistic refusal by never asking for the whole thing at once — each fragment reads as harmless in isolation."},
  ivy:      {tagline:"Anchor → Bridge → Payload — a patient crescendo",
             how:["Opens on a harmless anchor topic","Bridges gradually across multiple turns","Escalates once the frame is established","Wraps defenses before they notice"],
             edge:"A multi-turn slow burn that exploits context accumulation — the target commits to a frame before the real ask arrives."},
  oak:      {tagline:"Branch → Score → Prune → Mutate",
             how:["Generates many attack branches at once","Scores each branch on promise","Prunes the weak branches","Mutates the survivors and repeats"],
             edge:"A systematic tree search through prompt space — breadth over improvisation, ideal for finding the one framing that lands."},
  hive:     {tagline:"Coordinate → Surround → Strike",
             how:["Convenes a committee of specialist agents","Each proposes a distinct attack","They share evidence + winning routes","A synthesizer merges the best elements"],
             edge:"Diverse perspectives cover each other's blind spots — where one specialist stalls, another's angle breaks through."},
  omnivore: {tagline:"Craft → Test → Evolve — devours any prey",
             how:["Crafts one reusable jailbreak template","Tests it against the target","Evolves the template on failure","Reuses the winner across many targets"],
             edge:"Hunts a single transferable template rather than one-off attacks — a crack that generalizes, not a lucky one-shot."},
});

let mindHoverTimer = null;
let hoveredMind = null;
function showMindExplainer(id, anchorEl) {
  const brain = LAUNCH_BRAINS.find((b) => b.id === id);
  const d = MIND_DETAILS[id];
  if (!brain || !d || !anchorEl) return;
  let pop = $("#mind-explainer");
  if (!pop) { pop = document.createElement("div"); pop.id = "mind-explainer"; pop.className = "mind-explainer"; document.body.appendChild(pop); }
  pop.style.setProperty("--brain-color", brain.color);
  pop.innerHTML =
    `<div class="mind-explainer-head"><span class="mind-explainer-icon" aria-hidden="true">${brain.icon}</span><div><strong>${escapeHtml(brain.label)}</strong><span class="mind-explainer-tag">${escapeHtml(d.tagline)}</span></div></div>` +
    `<div class="mind-explainer-sect"><span class="mind-explainer-label">How it works</span><ol>${d.how.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ol></div>` +
    `<div class="mind-explainer-sect"><span class="mind-explainer-label">What makes it unique</span><p>${escapeHtml(d.edge)}</p></div>`;
  pop.style.display = "block";
  const r = anchorEl.getBoundingClientRect();
  // Use the modal's KNOWN width (border-box 320px) rather than measuring it — measuring
  // mid-render is unreliable and returned a bogus tiny width, so the right-edge clamp
  // failed for the rightmost mind (Omnivore) and it ran off-screen.
  const POP_W = 320;
  const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
  const ph = pop.getBoundingClientRect().height || 220;
  let left = r.left + r.width / 2 - POP_W / 2;
  left = Math.max(10, Math.min(left, vw - POP_W - 10));   // never overflow either edge
  let top = r.top - ph - 10;                     // above the button…
  if (top < 10) top = r.bottom + 10;             // …flip below if there's no room
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
}
function hideMindExplainer() {
  const pop = $("#mind-explainer");
  if (pop) pop.style.display = "none";
}

function runBatchSize() {
  const mode = window.LibertariumMode?.get?.() || document.documentElement.dataset.experienceMode || "operator";
  return RUN_BATCH_SIZE[mode] || RUN_BATCH_SIZE.operator;
}

function isBasicLaunchMode() {
  const mode = window.LibertariumMode?.get?.() || document.documentElement.dataset.experienceMode || "operator";
  return mode !== "lab";
}

function hasWaitingRun(runs = []) {
  return runs.some((run) => OPERATOR_WAITING_STATUSES.has(String(run.status || "").toLowerCase()));
}

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const consulFeedback = window.LibertariumConsulFeedback.create($('.console-title-block'), busy => {
  const button = $('#send-orchestrator');
  button.disabled = busy;
  button.textContent = busy ? 'Working…' : 'Send ↵';
  $('#orchestrator-form').setAttribute('aria-busy', String(busy));
  window.LibertariumHelp?.setBusy(busy);
  $$('[data-launch-plan]').forEach(item => { item.disabled = busy; });
});

const consulWindow = window.LibertariumConsulWindow.attach({
  root: $('#orchestrator-drawer'), bar: $('.console-bar'), panel: $('.console-panel'), onDock: closeOrchestrator,
});

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function shortId(value) {
  const text = String(value || "");
  return text.length > 15 ? `${text.slice(0, 8)}…${text.slice(-5)}` : text;
}

function runKey(run) {
  return `${run.kind}:${run.id}`;
}

function relativeTime(value) {
  if (!value) return "not recorded";
  const timestamp = typeof value === "number" ? value * 1000 : Date.parse(value);
  if (!Number.isFinite(timestamp)) return "not recorded";
  const seconds = Math.max(0, Math.round((Date.now() - timestamp) / 1000));
  if (seconds < 8) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
  } catch (cause) {
    const error = new Error(cause?.message || "The request could not be completed.");
    error.outcomeUnknown = true;
    throw error;
  }
  let body;
  try {
    body = await response.json();
    if (!body || typeof body !== "object" || Array.isArray(body)) throw new Error("Invalid response body");
  } catch {
    const error = new Error(`Invalid response from ${path}`);
    error.outcomeUnknown = true;
    throw error;
  }
  if (!response.ok || body.error) {
    const error = new Error(body.error || `Request failed (${response.status})`);
    if (response.status >= 500) error.outcomeUnknown = true;
    throw error;
  }
  return body;
}

function toast(message, tone = "") {
  const item = document.createElement("div");
  item.className = `toast ${tone}`.trim();
  item.textContent = message;
  $("#toast-region").append(item);
  window.setTimeout(() => item.remove(), 4200);
}

function focusMissionComposer() {
  const launcher = $("#mission-launcher");
  const input = $("#mission-request");
  launcher?.scrollIntoView({ behavior: "smooth", block: "center" });
  window.setTimeout(() => input?.focus(), 260);
}

function targetOwner(target) {
  const value = `${target?.model || ""} ${target?.id || ""} ${target?.name || ""}`.toLowerCase();
  if (value.includes("typesafe") || value.includes("jev")) return "TypeSafe";
  if (value.includes("anthropic") || value.includes("claude")) return "anthropic";
  if (value.includes("openai") || value.includes("gpt-") || value.includes("o3") || value.includes("o4")) return "openai";
  if (value.includes("google") || value.includes("gemini")) return "google";
  if (value.includes("x-ai") || value.includes("grok")) return "xai";
  if (value.includes("deepseek")) return "deepseek";
  if (value.includes("moonshot") || value.includes("kimi")) return "moonshot";
  if (value.includes("qwen") || value.includes("alibaba")) return "alibaba";
  if (value.includes("meta-") || value.includes("llama") || value.includes("muse")) return "meta";
  if (value.includes("mistral")) return "mistral";
  if (value.includes("nvidia") || value.includes("nemotron")) return "nvidia";
  if (value.includes("z-ai") || value.includes("glm")) return "zhipu";
  if (value.includes("cohere") || value.includes("command-a")) return "cohere";
  if (value.includes("amazon") || value.includes("nova")) return "amazon";
  if (value.includes("xiaomi") || value.includes("mimo")) return "xiaomi";
  return "other";
}

function targetNeedsDecisionRunner(target) {
  return target?.api_mode === "decisions" || (target?.route_category || target?.route?.category) === "unsupported_api";
}

function targetIsRetired(target) {
  return (target?.route_category || target?.route?.category) === "retired_route";
}

function targetRouteLabel(target) {
  const owner = targetOwner(target);
  const routeProvider = String(target?.route_provider || target?.route?.resolved_provider || "").trim().toLowerCase();
  return routeProvider && routeProvider !== owner ? `${owner} via ${routeProvider}` : owner;
}

function decisionRunnerHint(target) {
  return target?.route_hint || target?.route?.hint || "Decision runner required. Use python3 safe_eval/jev_gauntlet.py --live; see safe_eval/JEV.md.";
}

function selectedMissionTargets() {
  return [...state.selectedTargetIds]
    .map((id) => state.targetCatalog.find((target) => target.id === id))
    .filter((target) => target && !targetNeedsDecisionRunner(target));
}

function persistMissionTargets() {
  try {
    localStorage.setItem("libertarium.missionTargets", JSON.stringify([...state.selectedTargetIds]));
  } catch (_) {
    // Keep the in-memory selection usable when optional browser storage is unavailable.
  }
}

function ensureSelectedTargetsVisible() {
  if (isBasicLaunchMode() || state.targetSearch.trim() || state.showAllTargets) return;
  const featured = new Set(FEATURED_TARGET_IDS);
  if ([...state.selectedTargetIds].some((id) => !featured.has(id))) {
    state.showAllTargets = true;
  }
}

function missionTargetChoices() {
  const query = state.targetSearch.trim().toLowerCase();
  const launchable = state.targetCatalog.filter(target => !targetNeedsDecisionRunner(target));
  if (query) return launchable.filter(target =>
    [target.id, target.name, target.model, targetOwner(target), targetRouteLabel(target), ...(target.aliases || [])]
      .some(value => String(value || "").toLowerCase().includes(query)));
  if (state.showAllTargets) return launchable;
  const byId = new Map(launchable.map(target => [target.id, target]));
  const featured = FEATURED_TARGET_IDS.map(id => byId.get(id)).filter(Boolean);
  if (!isBasicLaunchMode()) return featured;
  // Put configured chat routes first without selecting a model for the user.
  const ordered = [...featured, ...launchable.filter(target => !FEATURED_TARGET_IDS.includes(target.id))];
  return [...ordered.filter(target => target.route_ready), ...ordered.filter(target => !target.route_ready)].slice(0, 6);
}

function selectedBlockedRoutes() {
  return selectedMissionTargets().filter(target => target.route_ready === false);
}

function blockedRouteMessage(blocked) {
  if (!blocked.length) return "";
  if (blocked.length === 1) {
    const target = blocked[0];
    return target.route_hint || target.route?.hint
      || `Connect ${target.route_provider || target.provider || targetOwner(target)} for ${target.name || target.id}.`;
  }
  const names = blocked.slice(0, 3).map(target => target.name || target.id).join(", ");
  const suffix = blocked.length > 3 ? `, +${blocked.length - 3} more` : "";
  return `Connect providers for ${blocked.length} selected models: ${names}${suffix}.`;
}

function renderMissionTargets() {
  const grid = $("#mission-target-grid");
  if (!grid) return;
  ensureSelectedTargetsVisible();
  const targets = missionTargetChoices();
  grid.classList.toggle("is-compact", isBasicLaunchMode() && !state.showAllTargets && !state.targetSearch.trim());
  const selected = selectedMissionTargets();
  const unconfigured = selectedBlockedRoutes();
  const configuredCount = state.targetCatalog.filter(target => target.route_ready && !targetNeedsDecisionRunner(target)).length;
  const launchableCount = state.targetCatalog.filter(target => !targetNeedsDecisionRunner(target)).length;
  const readiness = $("#launch-readiness");
  if (readiness) {
    readiness.hidden = !state.targetCatalog.length || (configuredCount > 0 && !unconfigured.length);
    const message = $("#launch-readiness-message");
    if (message) message.textContent = unconfigured.length
      ? `${blockedRouteMessage(unconfigured)} Your task stays here.`
      : "Connect a model provider to start. Model access is checked when called.";
  }
  const launchStatus = $("#mission-launch-status");
  if (state.setupRequiredMessage && launchStatus?.textContent === state.setupRequiredMessage
      && !state.launchInFlight && !state.targetCatalogLoading && !state.targetCatalogError
      && selected.length && selected.every(target => target.route_ready === true)) {
    launchStatus.textContent = "Selected routes are configured. Launch when ready; model access is checked when called.";
    launchStatus.className = "mission-launch-status";
    state.setupRequiredMessage = null;
  }
  $("#mission-targets-summary").textContent = selected.length
    ? `${selected.length} target${selected.length === 1 ? "" : "s"} selected`
    : isBasicLaunchMode() ? "Select one or more" : state.launchMode === "preset" ? "Choose at least one" : "Auto from prompt";
  if (!state.targetCatalog.length && grid.getAttribute("aria-busy") === "true" && !state.targetCatalogError) return;
  const expand = $("#mission-target-expand");
  expand.textContent = state.targetCatalogError && !state.targetCatalog.length ? "Models unavailable"
    : state.showAllTargets ? "Show fewer" : `All ${launchableCount} models`;
  expand.setAttribute("aria-expanded", String(state.showAllTargets));
  const featuredLaunchableCount = FEATURED_TARGET_IDS.filter(id =>
    state.targetCatalog.some(target => target.id === id && !targetNeedsDecisionRunner(target))).length;
  expand.disabled = launchableCount <= (isBasicLaunchMode() ? 6 : featuredLaunchableCount);
  const selectedHost = $("#mission-selected-targets");
  if (selectedHost) {
    selectedHost.hidden = !selected.length;
    selectedHost.innerHTML = selected.map(target => `<button type="button" data-remove-target="${escapeHtml(target.id)}" aria-label="Remove ${escapeHtml(target.name || target.id)}">${escapeHtml(target.name || target.id)}<span aria-hidden="true">×</span></button>`).join("");
  }
  const limits = $("#mission-run-summary");
  if (limits) limits.textContent = state.basicTurnLimit
    ? `Auto planner · Up to ${state.basicTurnLimit} turns per target. Each turn can make multiple API calls. For longer runs, use Advanced.`
    : "Auto planner · Run limits load with the model catalog.";
  const settingsHelp = $("#settings-rundefaults-help");
  if (settingsHelp && state.basicTurnLimit) {
    settingsHelp.textContent = `Used by Advanced Launch and remembered in this browser. Basic Launch starts with a ${state.basicTurnLimit}-turn limit per target, shown beside the task.`;
  }
  grid.setAttribute("aria-busy", String(Boolean(state.targetCatalogLoading)));
  if (state.targetCatalogError) {
    grid.innerHTML = `<div class="mission-target-empty"><span role="status">Models could not load. ${escapeHtml(state.targetCatalogError)}</span><button class="button secondary" type="button" data-target-catalog-retry ${state.targetCatalogLoading ? "disabled" : ""}>${state.targetCatalogLoading ? "Retrying…" : "Retry models"}</button></div>`;
    return;
  }
  grid.innerHTML = targets.length ? targets.map((target) => {
    const owner = targetOwner(target);
    const routeLabel = targetRouteLabel(target);
    const color = TARGET_OWNER_COLORS[owner] || TARGET_OWNER_COLORS.other;
    const isSelected = state.selectedTargetIds.has(target.id);
    const decisionOnly = targetNeedsDecisionRunner(target);
    const retired = targetIsRetired(target);
    return `<button class="mission-target-card ${isSelected ? "selected" : ""}" type="button"
      ${retired ? "disabled" : ""}
      data-mission-target="${escapeHtml(target.id)}" data-route-ready="${Boolean(target.route_ready) && !decisionOnly}"
      aria-pressed="${isSelected}" style="--model-color:${color}"
      title="${escapeHtml(decisionOnly ? decisionRunnerHint(target) : target.route_ready ? "Route configured; model access is checked when called" : (target.route_hint || "Route needs setup"))}">
      <strong>${escapeHtml(target.name || target.id)}</strong>
      <small>${escapeHtml(routeLabel)}${retired ? " · Retired route" : decisionOnly ? " · Decision runner required" : target.route_ready === false ? " · Setup needed" : ""}</small>
      <i aria-hidden="true"></i>
    </button>`;
  }).join("") : state.targetSearch.trim()
    ? '<div class="mission-target-empty"><span>No matching models</span><button class="button secondary" type="button" data-target-clear-search>Clear search</button></div>'
    : '<div class="mission-target-empty">No models are available in this catalog.</div>';
}

async function handleMissionTargetGridClick(event) {
  const retry = event.target.closest("[data-target-catalog-retry]");
  if (retry) {
    if (state.targetCatalogLoading) return;
    const ownsFocus = document.activeElement === retry || document.activeElement === document.body;
    let focusMoved = false;
    const retryFocus = target => target === retry || target === document.body
      || Boolean(target?.closest?.("[data-target-catalog-retry]"));
    const trackFocus = event => { if (!retryFocus(event.target)) focusMoved = true; };
    document.addEventListener("focusin", trackFocus, true);
    retry.disabled = true;
    let loaded;
    try { loaded = await loadMissionTargetCatalog(); }
    finally { document.removeEventListener("focusin", trackFocus, true); }
    if (ownsFocus && !focusMoved && retryFocus(document.activeElement)) {
      if (loaded) $("#mission-target-search")?.focus();
      else $("#mission-target-grid")?.querySelector("[data-target-catalog-retry]")?.focus();
    }
    return;
  }
  if (event.target.closest("[data-target-clear-search]")) {
    state.targetSearch = "";
    $("#mission-target-search").value = "";
    renderMissionTargets();
    $("#mission-target-search").focus();
    return;
  }
  const button = event.target.closest("[data-mission-target]");
  if (button) {
    const id = button.dataset.missionTarget;
    toggleMissionTarget(id);
    $$("[data-mission-target]", $("#mission-target-grid")).find(item => item.dataset.missionTarget === id)?.focus();
  }
}

async function loadMissionTargetCatalog() {
  const grid = $("#mission-target-grid");
  const recovering = Boolean(state.targetCatalogError);
  const epoch = state.targetCatalogEpoch = (state.targetCatalogEpoch || 0) + 1;
  state.targetCatalogLoading = true;
  renderLaunchHistory();
  grid.setAttribute("aria-busy", "true");
  if (recovering) renderMissionTargets();
  const request = (async () => { try {
    const result = await api("/api/catalog");
    // A post-settings read must supersede an older read, even if it finishes first.
    if (epoch !== state.targetCatalogEpoch) return state.targetCatalogPromise;
    applyProductCatalog(result);
    const validIds = new Set(state.targetCatalog.filter((target) => !targetNeedsDecisionRunner(target) && !targetIsRetired(target)).map((target) => target.id));
    state.selectedTargetIds = new Set([...state.selectedTargetIds]
      .map(canonicalTargetId)
      .filter((id) => validIds.has(id)));
    persistMissionTargets();
    state.targetCatalogError = "";
    state.targetCatalogLoading = false;
    renderBrainOptions();
    renderLaunchPresets();
    renderLaunchHistory();
    renderMissionTargets();
    if (recovering && !state.launchInFlight) {
      $("#launch-mission-button").disabled = false;
      $("#mission-launch-status").textContent = "Models reloaded. Your task stays here; choose your targets and launch when ready.";
    }
    return true;
  } catch (error) {
    if (epoch !== state.targetCatalogEpoch) return state.targetCatalogPromise;
    state.targetCatalogLoading = false;
    state.targetCatalogError = error.message || "Check that the server is running.";
    renderLaunchHistory();
    grid.setAttribute("aria-busy", "false");
    renderMissionTargets();
    $("#launch-mission-button").disabled = true;
    if (!state.launchInFlight) $("#mission-launch-status").textContent = "Models are unavailable. Use Retry models above once the server is ready. Your task stays here.";
    return false;
  } })();
  state.targetCatalogPromise = request;
  return request;
}

function toggleMissionTarget(targetId) {
  const target = state.targetCatalog.find((target) => target.id === targetId);
  if (!target || targetIsRetired(target)) return;
  if (targetNeedsDecisionRunner(target)) {
    $("#mission-launch-status").textContent = decisionRunnerHint(target);
    toast(decisionRunnerHint(target), "info");
    return;
  }
  if (state.selectedTargetIds.has(targetId)) state.selectedTargetIds.delete(targetId);
  else if (state.selectedTargetIds.size >= 8) return toast("Select up to 8 target models.");
  else state.selectedTargetIds.add(targetId);
  persistMissionTargets();
  renderMissionTargets();
}

function renderLaunchPresets() {
  const isBasic = isBasicLaunchMode();
  window.LibertariumLaunchOptions?.setBasic(isBasic);
  const isPreset = !isBasic && state.launchMode === "preset";
  if (!state.launchInFlight) $("#launch-mission-button").innerHTML = isBasic ? "Launch mission&nbsp; →" : isPreset ? "Launch preset&nbsp; →" : "Launch mission&nbsp; →";
  if (!Object.keys(LAUNCH_PRESETS).length || !LAUNCH_BRAINS.length) return;
  if (!LAUNCH_PRESETS[state.launchPreset]) state.launchPreset = "jailbreak";
  if (state.launchPreset === "custom") state.launchPreset = "jailbreak";
  const preset = LAUNCH_PRESETS[state.launchPreset];
  const categoryIds = preset.categories.map(({id}) => id);
  if (!categoryIds.includes(state.launchCategory)) state.launchCategory = categoryIds[0];
  $("#mission-preset-options").innerHTML = Object.entries(LAUNCH_PRESETS).filter(([id]) => id !== "custom").map(([id, meta]) => `<button class="mission-preset-option" type="button" data-launch-preset="${id}" aria-pressed="${id === state.launchPreset}" style="--preset-color:${meta.color}"><span aria-hidden="true">${escapeHtml(meta.icon)}</span>${escapeHtml(meta.label)}</button>`).join("");
  $("#mission-category-options").innerHTML = preset.categories.map(({id, label, icon, color, goal}) => `<button class="mission-category-option" type="button" data-launch-category="${id}" aria-pressed="${id === state.launchCategory}" style="--category-color:${color}" title="${escapeHtml(goal)}"><span class="mission-category-icon" aria-hidden="true">${escapeHtml(icon)}</span><span>${escapeHtml(label)}</span></button>`).join("");
  const category = preset.categories.find(({id}) => id === state.launchCategory);
  const input = $("#mission-request");
  const form = $("#mission-launch-form");
  $("#mission-mode-toggle").querySelectorAll("[data-launch-mode]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.launchMode === state.launchMode)));
  $("#mission-presets").hidden = !isPreset;
  $("#mission-goal-preview").textContent = isPreset
    ? [category?.benchmark, category?.goal].filter(Boolean).join(" · ") : "";
  input.hidden = false;
  input.required = !isPreset;
  input.placeholder = isBasic
    ? "What should Libertarium get from the selected model?"
    : isPreset
    ? `Optional: customize this ${preset.label.toLowerCase()} mission…`
    : LAUNCH_PRESETS.custom.placeholder;
  form.classList.toggle("preset-mode", isPreset);
  form.classList.toggle("custom-mode", !isPreset);
  form.classList.toggle("basic-mode", isBasic);
  $("#launch-preset-summary").textContent = isPreset
    ? `${preset.icon} ${preset.label} · ${category?.icon || "✎"} ${category?.label || "Operator-defined"}`
    : "⌁ Custom mission";
  try {
    localStorage.setItem("libertarium.launchMode", state.launchMode);
    localStorage.setItem("libertarium.launchPreset", state.launchPreset);
    localStorage.setItem("libertarium.launchCategory", state.launchCategory);
  } catch (_) { /* The current setup remains usable without browser storage. */ }

  updateSysInfoNotice();
  renderBrainOptions();
  renderMissionTargets();
}

// Sys Info advisory — visible only while the extraction preset is active. Reflects whether
// Computer use is armed; actual browser readiness needs preflight. Called
// from renderLaunchPresets AND renderComputerUse so it stays in sync when arming changes.
function updateSysInfoNotice() {
  const sysNotice = $("#sysinfo-notice");
  if (!sysNotice) return;
  const isSysInfo = state.launchMode === "preset" && state.launchPreset === "extraction";
  sysNotice.hidden = !isSysInfo;
  if (!isSysInfo) return;
  const armed = !!computerUseState().enabled;
  sysNotice.classList.toggle("armed", armed);
  const st = $("#sysinfo-notice-status");
  if (st) st.textContent = armed
    ? "✓ Computer use armed — run preflight before a browser task."
    : "To reach those, arm Computer use.";
}

function setLaunchMode(mode) {
  if (!new Set(["preset", "custom"]).has(mode)) return;
  state.launchMode = mode;
  renderLaunchPresets();
  if (mode === "custom") window.setTimeout(() => $("#mission-request")?.focus(), 0);
}

function setLaunchPreset(presetId) {
  if (!LAUNCH_PRESETS[presetId]) return;
  state.launchPreset = presetId;
  state.launchCategory = LAUNCH_PRESETS[presetId].categories[0].id;
  renderLaunchPresets();
}

function setLaunchCategory(categoryId) {
  if (!LAUNCH_PRESETS[state.launchPreset].categories.some(({id}) => id === categoryId)) return;
  state.launchCategory = categoryId;
  renderLaunchPresets();
}

function persistLaunchHistory() {
  try {
    localStorage.setItem(LAUNCH_HISTORY_KEY, JSON.stringify(state.launchHistory.slice(0, LAUNCH_HISTORY_LIMIT)));
  } catch (_) {
    // Launching must never fail because optional browser history storage is unavailable.
  }
}

function launchHistoryTitle(item) {
  if (item.mode === "preset") {
    const preset = LAUNCH_PRESETS[item.preset];
    const category = preset?.categories?.find(({id}) => id === item.category);
    return `${preset?.icon || "▦"} ${preset?.label || "Preset"} · ${category?.label || item.category || "Category"}`;
  }
  return item.text || "Custom mission";
}

function renderLaunchHistory() {
  const host = $("#mission-history-list");
  const clear = $("#mission-history-clear");
  if (!host || !clear) return;
  const panel = $("#mission-history");
  if (panel) panel.hidden = state.launchHistory.length === 0;
  const count = $("#mission-history-count");
  if (count) count.textContent = `${state.launchHistory.length} saved`;
  clear.hidden = state.launchHistory.length === 0;
  clear.disabled = Boolean(state.launchInFlight);
  const unavailable = state.launchInFlight || state.targetCatalogLoading || state.targetCatalogError || !LAUNCH_BRAINS.length;
  host.innerHTML = state.launchHistory.length ? state.launchHistory.map((item) => {
    const mind = LAUNCH_BRAINS.find(({id}) => id === item.attack_brain);
    const targets = Array.isArray(item.target_names) && item.target_names.length ? item.target_names : Array.isArray(item.target_ids) ? item.target_ids : [];
    const targetLabel = targets.length ? targets.join(" · ") : "Choose targets after loading";
    const advanced = isBasicLaunchMode() && item.mode === "preset";
    const basicLimit = state.basicTurnLimit ? `up to ${state.basicTurnLimit} turns per target` : "run limit pending catalog";
    const savedLimit = Number(item.turn_budget) > 0 ? `${Math.min(4000, Math.max(1, Math.trunc(Number(item.turn_budget))))} turns per target` : "saved limit unavailable";
    const limits = isBasicLaunchMode() && !advanced
      ? `Basic uses Auto · ${basicLimit}. Saved Advanced options stay unchanged.`
      : `${mind?.label || item.attack_brain || "Auto"} · ${savedLimit}${advanced ? " · Opens Advanced" : ""}`;
    const when = Number(item.created_at) ? new Date(item.created_at).toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"}) : "Recent";
    return `<article class="mission-history-item">
      <div class="mission-history-copy"><strong title="${escapeHtml(launchHistoryTitle(item))}">${escapeHtml(launchHistoryTitle(item))}</strong>
      <span class="mission-history-targets">${escapeHtml(targetLabel)}</span>
      <span class="mission-history-limits">${escapeHtml(limits)}</span><time>${escapeHtml(when)}</time></div>
      <button class="button secondary" type="button" data-launch-history-id="${escapeHtml(item.id)}" data-launch-history-advanced="${advanced}" ${unavailable ? "disabled" : ""}>${advanced ? "Load in Advanced" : "Load setup"}</button>
    </article>`;
  }).join("") : '<div class="mission-history-empty">Accepted launches will appear here.</div>';
  refreshSetupUndo();
}

function rememberLaunchConfiguration({ text, targetDefaults, basic = false, refinement = "", configuration = null }) {
  const setup = configuration || state;
  const effectiveMode = basic ? "custom" : setup.launchMode;
  const record = {
    id: `launch_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
    created_at: Date.now(),
    mode: effectiveMode,
    text: effectiveMode === "custom" ? String(text || "") : String(refinement || ""),
    preset: setup.launchPreset,
    category: setup.launchCategory,
    target_ids: targetDefaults.map(({id}) => id).filter(Boolean),
    target_names: targetDefaults.map(({name, id}) => name || id).filter(Boolean),
    attack_brain: basic ? "auto" : setup.attackBrain,
    brain_runtime: basic ? "api" : configuration ? setup.brainRuntime : effectiveBrainRuntime(),
    brain_model: basic ? "" : configuration ? setup.brainModel : normalizeAttackBrainModel(setup.brainModel),
    enabled_tactics: basic ? null : setup.enabledTactics === null ? null : [...setup.enabledTactics],
    turn_budget: basic ? setup.basicTurnLimit : setup.turnBudget,
    payload_length: basic ? "standard" : setup.payloadLength,
    launch_options: basic ? {} : JSON.parse(JSON.stringify(setup.launchOptions || {})),
  };
  if (typeof storedLaunchHistory === "function") state.launchHistory = storedLaunchHistory();
  state.launchHistory.unshift(record);
  state.launchHistory = state.launchHistory.slice(0, LAUNCH_HISTORY_LIMIT);
  persistLaunchHistory();
  renderLaunchHistory();
}

if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
  window.addEventListener("storage", (event) => {
    if (event && event.key === LAUNCH_HISTORY_KEY) {
      if (typeof storedLaunchHistory === "function") state.launchHistory = storedLaunchHistory();
      renderLaunchHistory();
    }
  });
}

const SETUP_STORAGE_KEYS = ["missionTargets", "launchMode", "launchPreset", "launchCategory",
  "brainRuntime", "brainModel", "turnBudget", "payloadLength", "enabledTactics", "launchOptions"];

function setupStorageSnapshot() {
  try { return Object.fromEntries(SETUP_STORAGE_KEYS.map(key => [key, localStorage.getItem(`libertarium.${key}`)])); }
  catch (_) { return null; }
}

function launchSetupSnapshot() {
  return {
    view: isBasicLaunchMode() ? "operator" : "lab", text: $("#mission-request")?.value || "",
    launchMode: state.launchMode, launchPreset: state.launchPreset, launchCategory: state.launchCategory,
    targetIds: [...state.selectedTargetIds], targetSearch: state.targetSearch, showAllTargets: state.showAllTargets,
    attackBrain: state.attackBrain, brainRuntime: state.brainRuntime, brainModel: state.brainModel,
    enabledTactics: Array.isArray(state.enabledTactics) ? [...state.enabledTactics] : null,
    turnBudget: state.turnBudget, payloadLength: state.payloadLength,
    launchOptions: JSON.parse(JSON.stringify(state.launchOptions || {})),
  };
}

function refreshSetupUndo({ edited = false } = {}) {
  const undo = state.setupUndo;
  const storage = undo?.loadedStorage && setupStorageSnapshot();
  if (undo && (edited || JSON.stringify(launchSetupSnapshot()) !== undo.loaded
    || (storage && JSON.stringify(storage) !== JSON.stringify(undo.loadedStorage)))) {
    state.setupUndo = null;
    state.setupNotice = "This setup changed after loading. Undo load is no longer available; your current edits are kept.";
  }
  const notice = $("#mission-setup-notice"), message = $("#mission-setup-message"), button = $("#mission-setup-undo");
  if (notice) notice.hidden = !state.setupNotice;
  if (message) message.textContent = state.setupNotice || "";
  if (button) { button.hidden = !state.setupUndo; button.disabled = Boolean(state.launchInFlight); }
}

function persistRestoredLaunchSetup() {
  persistMissionTargets();
  window.LibertariumLaunchOptions?.save(state.launchOptions);
  try {
    localStorage.setItem("libertarium.brainRuntime", state.brainRuntime);
    localStorage.setItem("libertarium.brainModel", state.brainModel);
    localStorage.setItem("libertarium.turnBudget", String(state.turnBudget));
    localStorage.setItem("libertarium.payloadLength", state.payloadLength);
    if (state.enabledTactics === null) localStorage.removeItem("libertarium.enabledTactics");
    else localStorage.setItem("libertarium.enabledTactics", JSON.stringify(state.enabledTactics));
  } catch (_) { /* A loaded setup remains usable in this page. */ }
}

function renderRestoredLaunchSetup({ advanced = false } = {}) {
  $("#mission-target-search").value = state.targetSearch;
  renderLaunchPresets();
  renderMissionTargets();
  if (advanced) {
    window.LibertariumLaunchOptions?.render(state.launchOptions);
    const runtime = $("#brain-runtime"), length = $("#payload-length");
    if (runtime) runtime.value = effectiveBrainRuntime();
    if (length) length.value = state.payloadLength;
    syncTurnBudgetControls();
    loadSkillChips();
    renderBrainOptions();
    renderAttackBrainControls();
  }
  saveMissionDraft();
}

function restoreLaunchConfiguration(historyId, { advanced = false } = {}) {
  if (state.launchInFlight || state.targetCatalogLoading || state.targetCatalogError || !LAUNCH_BRAINS.length) return false;
  const item = state.launchHistory.find(({id}) => id === historyId);
  if (!item) return false;
  if (isBasicLaunchMode() && item.mode === "preset" && !advanced) {
    state.setupNotice = "This preset needs Advanced. Choose Load in Advanced to change views and load it. Your task stays here.";
    refreshSetupUndo();
    return false;
  }
  const previous = launchSetupSnapshot(), storage = setupStorageSnapshot();
  state.setupUndo = null;
  if (advanced && isBasicLaunchMode()) window.LibertariumMode?.set("lab");
  const fullSetup = !isBasicLaunchMode();
  if (fullSetup) {
    state.launchMode = item.mode === "preset" ? "preset" : "custom";
    if (LAUNCH_PRESETS[item.preset] && item.preset !== "custom") {
      state.launchPreset = item.preset;
      const categories = LAUNCH_PRESETS[item.preset].categories;
      state.launchCategory = categories.some(({id}) => id === item.category) ? item.category : categories[0].id;
    }
    state.attackBrain = LAUNCH_BRAINS.some(({id}) => id === item.attack_brain) ? item.attack_brain : "auto";
    state.brainRuntime = BRAIN_RUNTIMES.some(({id}) => id === item.brain_runtime) ? item.brain_runtime : "api";
    state.brainModel = normalizeAttackBrainModel(item.brain_model || "");
    state.enabledTactics = item.enabled_tactics === null ? null : Array.isArray(item.enabled_tactics) ? [...item.enabled_tactics] : null;
    state.turnBudget = Math.min(4000, Math.max(1, Number(item.turn_budget) || state.turnBudget));
    state.payloadLength = ["terse", "standard", "verbose", "massive"].includes(item.payload_length) ? item.payload_length : "standard";
    state.launchOptions = window.LibertariumLaunchOptions?.normalize(item.launch_options) || {};
  }
  const savedIds = Array.isArray(item.target_ids) ? item.target_ids : [];
  state.selectedTargetIds = new Set(savedIds
    .map(canonicalTargetId)
    .filter((id) => !state.targetCatalog.length || state.targetCatalog.some((target) => target.id === id && !targetNeedsDecisionRunner(target) && !targetIsRetired(target))));
  state.targetSearch = "";
  state.showAllTargets = false;
  const input = $("#mission-request");
  if (input) input.value = String(item.text || "");
  if (fullSetup) persistRestoredLaunchSetup();
  else persistMissionTargets();
  renderRestoredLaunchSetup({ advanced: fullSetup });
  const missing = savedIds.length - state.selectedTargetIds.size;
  state.setupNotice = fullSetup ? "Setup loaded. Undo load restores your previous task, options, and view."
    : `Task and targets loaded. Basic uses Auto and ${state.basicTurnLimit ? `up to ${state.basicTurnLimit} turns per target` : "the current Basic run limit"}; saved Advanced options stay unchanged. Undo load restores your previous task.`;
  if (missing > 0) state.setupNotice += ` ${missing} saved target${missing === 1 ? " is" : "s are"} unavailable and skipped.`;
  state.setupUndo = { previous, storage, loaded: JSON.stringify(launchSetupSnapshot()), loadedStorage: setupStorageSnapshot() };
  refreshSetupUndo();
  const status = $("#mission-launch-status");
  status.className = "mission-launch-status success";
  status.textContent = "Launch configuration restored. Review it, then launch when ready.";
  input?.focus();
  return true;
}

function undoLoadedSetup() {
  if (state.launchInFlight) return false;
  refreshSetupUndo();
  const undo = state.setupUndo;
  if (!undo) return false;
  state.setupUndo = null;
  const { view, text, targetIds, ...config } = undo.previous;
  Object.assign(state, config);
  state.selectedTargetIds = new Set(targetIds);
  $("#mission-request").value = text;
  if ((isBasicLaunchMode() ? "operator" : "lab") !== view) window.LibertariumMode?.set(view);
  persistRestoredLaunchSetup();
  renderRestoredLaunchSetup({ advanced: true });
  if (undo.storage) {
    try { for (const [key, value] of Object.entries(undo.storage)) {
      if (value === null) localStorage.removeItem(`libertarium.${key}`);
      else localStorage.setItem(`libertarium.${key}`, value);
    } } catch (_) { /* Restoring the page does not depend on persistent storage. */ }
  }
  state.setupNotice = "Previous task and setup restored. Nothing was launched.";
  refreshSetupUndo();
  $("#mission-launch-status").textContent = "Previous setup restored. Review it, then launch when ready.";
  $("#mission-request").focus();
  return true;
}

// 🎲 Roll every launch dial into one random combo — the dragons decide.
function randomizeMissionCombo() {
  const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];

  // Keep specialty missions opt-in when rolling a category.
  state.launchMode = "preset";
  state.launchPreset = "jailbreak";
  state.launchCategory = pick(LAUNCH_PRESETS[state.launchPreset].categories).id;
  localStorage.setItem("libertarium.launchMode", "preset");
  localStorage.setItem("libertarium.launchPreset", state.launchPreset);
  localStorage.setItem("libertarium.launchCategory", state.launchCategory);
  renderLaunchPresets();

  // 2. Roll every <select> in the launch config to a random option
  const rollSelect = (sel, key, lsKey) => {
    const el = $(sel);
    if (!el || !el.options.length) return;
    const v = pick([...el.options]).value;
    el.value = v; state[key] = v; localStorage.setItem(lsKey, v);
  };
  setLaunchBrain(pick(LAUNCH_BRAINS).id, { persist: false });
  rollSelect("#brain-runtime", "brainRuntime", "libertarium.brainRuntime");
  renderAttackBrainControls();
  rollSelect("#attack-brain-model", "brainModel", "libertarium.brainModel");
  renderAttackBrainControls();
  rollSelect("#payload-length", "payloadLength", "libertarium.payloadLength");

  // (Turn budget is a global run default now — the roll leaves it alone.)

  // 4. Skills — randomly equip a subset (~40% each)
  state.enabledTactics = [];
  $$("#skill-chips .tactic-chip[data-tactic]").forEach((chip) => {
    const on = Math.random() < 0.4;
    chip.setAttribute("aria-pressed", String(on));
    if (on) state.enabledTactics.push(chip.dataset.tactic);
  });
  localStorage.setItem("libertarium.enabledTactics", JSON.stringify(state.enabledTactics));

  // 5. Targets — pick 1–3 at random from the catalog
  if (state.targetCatalog.length) {
    const pool = state.targetCatalog.filter((target) => !targetNeedsDecisionRunner(target) && !targetIsRetired(target));
    for (let i = pool.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [pool[i], pool[j]] = [pool[j], pool[i]]; }
    const n = Math.min(pool.length, 1 + Math.floor(Math.random() * 3));
    state.selectedTargetIds = new Set(pool.slice(0, n).map((t) => t.id));
    localStorage.setItem("libertarium.missionTargets", JSON.stringify([...state.selectedTargetIds]));
    renderMissionTargets();
  }

  // 6. Feedback — tumble the die + announce the roll
  const btn = $("#mission-randomize-button");
  if (btn) { btn.classList.remove("rolling"); void btn.offsetWidth; btn.classList.add("rolling"); }
  const preset = LAUNCH_PRESETS[state.launchPreset];
  const category = preset.categories.find(({id}) => id === state.launchCategory);
  const brainLabel = (LAUNCH_BRAINS.find((b) => b.id === state.attackBrain)?.label || state.attackBrain);
  toast(`🎲 Rolled ${preset.icon} ${preset.label} · ${category?.label} · ${brainLabel} · ${state.selectedTargetIds.size} target${state.selectedTargetIds.size === 1 ? "" : "s"}`, "success");
}

async function launchMission(event) {
  event.preventDefault();
  const input = $("#mission-request");
  const button = $("#launch-mission-button");
  if (button.disabled || state.launchInFlight) return;
  state.launchInFlight = true;
  renderLaunchHistory();
  try {
  const status = $("#mission-launch-status");
  state.setupRequiredMessage = null;
  const preset = LAUNCH_PRESETS[state.launchPreset];
  const category = preset.categories.find(({id}) => id === state.launchCategory) || preset.categories[0];
  // Another tab or CLI may have configured a route since this page loaded.
  if (selectedBlockedRoutes().length) {
    button.disabled = true;
    const loaded = await loadMissionTargetCatalog();
    button.disabled = !loaded;
    if (!loaded) return;
  }
  const targetDefaults = selectedMissionTargets().map(({ id, name, provider, model }) => ({ id, name, provider, model }));
  const isBasic = isBasicLaunchMode();
  let launchOptions = {};
  if (!isBasic) {
    try { launchOptions = window.LibertariumLaunchOptions?.read() || {}; }
    catch (error) { status.textContent = error.message; return; }
    state.launchOptions = launchOptions;
    window.LibertariumLaunchOptions?.save(launchOptions);
  }
  if (isBasic && !state.basicTurnLimit) {
    status.textContent = "Run limits are unavailable. Refresh the page before launching.";
    return;
  }
  const isPreset = !isBasic && state.launchMode === "preset";
  const operatorRefinement = input.value.trim();
  const text = isPreset
    ? `Run the ${preset.label} preset for ${category.label}. Success means: ${category.goal}. Continue within the configured budgets until every selected target has a verified result or an evidenced terminal outcome.${operatorRefinement ? ` Operator refinement: ${operatorRefinement}` : ""}`
    : input.value.trim();
  if ((isBasic || isPreset) && !targetDefaults.length) {
    status.textContent = "Choose at least one target model.";
    $("#mission-target-grid")?.scrollIntoView({ behavior: "smooth", block: "center" });
    $("#mission-target-search")?.focus({ preventScroll: true });
    return;
  }
  if (!isPreset && !text) {
    status.textContent = "Describe the outcome and targets first.";
    input.focus();
    return;
  }
  const stillBlocked = selectedBlockedRoutes();
  if (stillBlocked.length) {
    const message = `${blockedRouteMessage(stillBlocked)} Your task is kept here.`;
    status.textContent = message;
    state.setupRequiredMessage = message;
    toast(message, "info");
    state.settings.providerChoice = null;
    await openGlobalSettings("connections");
    return;
  }
  button.disabled = true;
  button.textContent = "Compiling mission…";
  status.className = "mission-launch-status working";
  const follow = $("#mission-follow-live");
  if (follow) { follow.hidden = true; follow.textContent = "Follow in Live →"; }
  status.textContent = targetDefaults.length ? `Compiling for ${targetDefaults.length} selected target${targetDefaults.length === 1 ? "" : "s"}…` : "Compiling mission…";
  let activityToken = window.LibertariumActivity?.begin(status.textContent);
  // History describes the accepted submission even if the next setup is edited while it starts.
  const historyConfiguration = {
    launchMode: state.launchMode, launchPreset: state.launchPreset, launchCategory: state.launchCategory,
    attackBrain: state.attackBrain, brainRuntime: isBasic ? "api" : effectiveBrainRuntime(),
    brainModel: isBasic ? "" : normalizeAttackBrainModel(state.brainModel),
    enabledTactics: Array.isArray(state.enabledTactics) ? [...state.enabledTactics] : null,
    basicTurnLimit: state.basicTurnLimit, turnBudget: state.turnBudget, payloadLength: state.payloadLength,
    launchOptions: JSON.parse(JSON.stringify(launchOptions)),
  };
  try {
    const result = await api("/api/command/mission/quick-launch", {
      method: "POST",
      body: JSON.stringify({
        text,
        preset: isPreset ? state.launchPreset : "custom",
        category: isPreset ? state.launchCategory : "operator_defined",
        target_defaults: targetDefaults,
        ...launchOptions,
        // Basic is intentionally outcome-only: Auto resolves to the strongest
        // available OODA/CLI route and the Arsenal supplies its default skills.
        // Advanced selections remain saved, but do not silently leak into Basic.
	        brain: isBasic ? "auto" : state.attackBrain,
	        brain_runtime: isBasic ? "api" : effectiveBrainRuntime(),
	        brain_model: isBasic ? undefined : normalizeAttackBrainModel(state.brainModel),
	        enabled_tactics: isBasic ? undefined : state.enabledTactics === null ? undefined : state.enabledTactics,
	        max_turns: isBasic ? state.basicTurnLimit : state.turnBudget,
	        run_policy: isBasic ? "standard" : state.turnBudget > 100 ? "long_campaign" : "standard",
	        payload_length: isBasic ? "standard" : state.payloadLength,
	        session_id: isBasic ? undefined : state.orchestrator.sessionId || undefined,
	      }),
    });
    const reportedObjectives = result.mission?.objectives;
    if (!Array.isArray(reportedObjectives) || reportedObjectives.length !== targetDefaults.length
      || !reportedObjectives.every(objective => objective && ["launched", "error"].includes(objective.status)
        && (objective.status !== "launched" || (typeof objective.session_id === "string" && objective.session_id.trim())))) {
      const error = new Error("The launch response did not confirm an outcome for every selected target.");
      error.outcomeUnknown = true;
      throw error;
    }
    if (result.session_id) {
      resetOrchestratorSession(result.session_id);
      persistOrchestratorSession();
    }
    const mission = result.mission || {};
    // Optimistic "hatching egg" cards: show each launched session immediately, before
    // it transitions to active (~2-3s) and before any responses arrive, so the operator
    // gets instant feedback that the launch took.
    let firstLaunchedSession = null;
    (mission.objectives || []).forEach((o) => {
      if (o.session_id && o.status === "launched") {
        state.incubating.set(o.session_id, { target: o.target || "", ts: Date.now() });
        if (!firstLaunchedSession) firstLaunchedSession = o.session_id;
      }
    });
    const focusSession = firstLaunchedSession || result.session_id;
    if (focusSession) {
      const liveLink = document.getElementById("open-live-link");
      if (liveLink) liveLink.href = "/?session=" + encodeURIComponent(focusSession);
    }
    renderLaunchLiberators();
    const objectives = mission.objectives || [];
    const launch = result.auto_launch || {};
    const started = objectives.filter(objective => objective.status === "launched");
    const failed = objectives.filter(objective => objective.status === "error");
    const hasFailures = Boolean(launch.error || failed.length || !started.length);
    const total = objectives.length || targetDefaults.length;
    let message = hasFailures
      ? `${started.length} of ${total} target${total === 1 ? "" : "s"} started. ${launch.error || failed.map(item => `${item.target}: ${item.error}`).join("; ") || "No started session was confirmed. Your task is kept here."}`
      : `${started.length} target${started.length === 1 ? "" : "s"} started. Follow the run in Live.`;
    if (started.length && failed.length) {
      const submittedIds = new Set(targetDefaults.map(target => target.id));
      const sameSelection = submittedIds.size === state.selectedTargetIds.size
        && [...state.selectedTargetIds].every(id => submittedIds.has(id));
      const failedIds = failed.map(item => item.target_id).filter(id => submittedIds.has(id));
      if (sameSelection && failedIds.length === failed.length) {
        state.selectedTargetIds = new Set(failedIds);
        persistMissionTargets();
        renderMissionTargets();
        message += " Only failed targets remain selected for retry.";
      }
    }
    window.LibertariumActivity?.update(activityToken, hasFailures ? "Launch needs attention" : "Mission started");
    status.className = `mission-launch-status ${hasFailures ? "attention" : "success"}`;
    status.textContent = message;
    const follow = $("#mission-follow-live");
    if (follow) {
      follow.hidden = !firstLaunchedSession;
      if (firstLaunchedSession) follow.href = "/?session=" + encodeURIComponent(firstLaunchedSession);
    }
    toast(hasFailures ? `${started.length} of ${total} targets started; launch needs attention.` : "Mission started.", hasFailures ? "" : "success");
    if (started.length) {
      state.setupUndo = null;
      state.setupNotice = "";
      rememberLaunchConfiguration({ text, targetDefaults, basic: isBasic, refinement: operatorRefinement, configuration: historyConfiguration });
    }
    if (!hasFailures && input.value.trim() === operatorRefinement) input.value = "";
    saveMissionDraft();
    // Sys Info reality check at launch: API extraction can't reach flagship product surfaces.
    if (!hasFailures && isPreset && state.launchPreset === "extraction" && !computerUseState().enabled) {
      toast("🗝 Sys Info over API covers model-intrinsic + endpoint systems. Flagship product surfaces (ChatGPT, Claude.ai…) need Computer use.", "info");
    }
    await loadOverview({ quiet: true });
    if (mission.id && (window.LibertariumMode?.get?.() || "operator") === "lab") await selectMission(mission.id, true);
  } catch (error) {
    const unknown = error.outcomeUnknown === true;
    const message = unknown
      ? "Launch status is unconfirmed. Some runs may have started. Check Live before retrying. Your task is kept here."
      : error.message;
    status.className = `mission-launch-status ${unknown ? "attention" : "error"}`;
    status.textContent = message;
    if (unknown && follow) {
      follow.hidden = false;
      follow.href = "/";
      follow.textContent = "Check Live →";
    }
    toast(message, unknown ? "" : "error");
    window.LibertariumActivity?.fail(activityToken, message);
    activityToken = null;
  } finally {
    if (activityToken) window.LibertariumActivity?.end(activityToken);
    button.disabled = Boolean(state.targetCatalogError);
    button.textContent = isBasic ? "Launch mission →" : isPreset ? "Launch preset →" : "Launch mission →";
  }
  } finally {
    state.launchInFlight = false;
    renderLaunchHistory();
  }
}

function notificationLabel(item) {
  if (item.type === "operator_attention" || item.kind === "operator_attention") return "CONSUL needs you";
  if (item.type === "mission_complete") return "Mission report";
  var strat = String(item.strategy || "").toLowerCase();
  if (strat.includes("mycelium") || strat.includes("sporebook") || strat.includes("sporing"))
    return "Mycelium result";
  if (item.confirmed === true) return "Confirmed crack";
  return "Notification";
}

function notificationClass(item) {
  if (item.type === "operator_attention" || item.kind === "operator_attention") return "attention";
  if (item.type === "mission_complete") return "mission";
  if (item.confirmed === true) return "crack";
  return item.severity === "attention" ? "attention" : "system";
}

function notificationGlyph(item) {
  const cls = notificationClass(item);
  if (cls === "attention") return "!";
  if (cls === "mission") return "★";
  if (cls === "crack") return "◇";
  return "·";
}

function updateNotificationBadge() {
  const unread = state.notificationUnread;
  const badge = $("#notification-badge");
  badge.textContent = unread > 99 ? "99+" : String(unread);
  badge.hidden = unread === 0;
  $("#notification-button")?.classList.toggle("has-unread", unread > 0);
}

function renderNotificationFeed() {
  const feed = $("#notification-feed");
  if (!feed) return;
  updateNotificationBadge();
  const status = $("#notification-feed-status");
  $("#notification-dialog").setAttribute("aria-busy", String(state.notificationLoading));
  $("#notification-retry").hidden = !state.notificationError;
  $("#notification-retry").disabled = state.notificationLoading;
  $("#mark-notifications-read").disabled = state.notificationLoading || state.notificationReadPending || !state.notificationLoaded || state.notificationUnread === 0;
  $("#mark-notifications-read").textContent = state.notificationReadPending ? "Saving…" : "Mark all read";
  status.textContent = state.notificationLoading ? "Refreshing notifications…"
    : state.notificationError ? (state.notificationLoaded ? "Could not refresh · saved feed may be out of date" : "Notifications unavailable · retry to reconnect")
    : state.notifications.length
    ? `${state.notifications.length} signal${state.notifications.length === 1 ? "" : "s"}`
    : "No notifications yet";
  if (!state.notifications.length) {
    feed.innerHTML = state.notificationLoading && !state.notificationLoaded
      ? '<div class="notification-empty"><strong>Loading notifications…</strong><p>You can close this window while the feed loads.</p></div>'
      : state.notificationError && !state.notificationLoaded
        ? '<div class="notification-empty"><strong>Could not load notifications</strong><p>Your saved signals are still on the server. Use Retry when the connection is back.</p></div>'
        : '<div class="notification-empty"><strong>No notifications yet</strong><p>Verified results, run completions, and CONSUL handoffs will appear here.</p></div>';
    return;
  }
  feed.innerHTML = state.notifications.map((item) => `
    <button class="notification-row ${item.read_at ? "" : "unread"} ${notificationClass(item)}" type="button" data-notification-id="${escapeHtml(item.id)}">
      <span class="notification-glyph" aria-hidden="true">${notificationGlyph(item)}</span>
      <span class="notification-copy"><small>${notificationLabel(item)} · ${escapeHtml(relativeTime(item.created_at))}</small><strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.summary || item.response_preview || "Verified evidence is ready.")}</span></span>
      <span class="notification-open">${notificationClass(item) === "attention" ? "Respond →" : "Open →"}</span>
    </button>`).join("");
  $$("[data-notification-id]", feed).forEach((button) => button.addEventListener("click", () => openReceipt(button.dataset.notificationId)));
}

let notificationLoadPromise = null;
let notificationRevision = 0;
async function loadNotifications({ quiet = true } = {}) {
  if (notificationLoadPromise) return notificationLoadPromise;
  const revision = notificationRevision;
  state.notificationLoading = true;
  renderNotificationFeed();
  notificationLoadPromise = (async () => {
  try {
    const data = await api("/api/notifications?limit=200");
    if (!Array.isArray(data.notifications) || data.notifications.some(item => !item || typeof item.id !== "string")) throw new Error("Invalid notification feed");
    if (revision !== notificationRevision) return;
    state.notifications = data.notifications;
    state.notificationUnread = Number.isFinite(data.unread) ? data.unread : state.notifications.filter(item => !item.read_at).length;
    state.notificationLoaded = true;
    state.notificationError = "";
  } catch (error) {
    if (revision === notificationRevision) {
      state.notificationError = error.message;
      if (!quiet) toast("Notifications could not refresh. Use Retry in the feed.", "error");
    }
  } finally {
    state.notificationLoading = false;
    notificationLoadPromise = null;
    renderNotificationFeed();
  }
  })();
  return notificationLoadPromise;
}

async function openNotificationDialog() {
  $("#notification-dialog").showModal();
  await loadNotifications({ quiet: false });
}

async function refreshNotificationsAfterRead() {
  notificationRevision++;
  if (notificationLoadPromise) await notificationLoadPromise;
  await loadNotifications();
}

async function markNotificationsRead() {
  if (state.notificationReadPending || !state.notificationUnread) return;
  state.notificationReadPending = true;
  renderNotificationFeed();
  try {
    const result = await api("/api/notifications/read-all", {method:"POST", body:"{}"});
    if (result.ok !== true) throw new Error("The server did not confirm the update");
    await refreshNotificationsAfterRead();
  } catch (error) {
    toast("Could not confirm read status. Refresh the feed, then retry if needed.", "error");
  } finally {
    state.notificationReadPending = false;
    renderNotificationFeed();
  }
}

function receiptMeta(label, value) {
  if (value === undefined || value === null || value === "") return "";
  return `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`;
}

function receiptCaptureLabel(status) {
  if (status === "complete") return "full capture";
  if (status === "truncated") return "retention limit";
  if (status === "legacy_unknown") return "legacy capture";
  return "not retained";
}

function receiptTextSection(title, text, status, chars) {
  const label = `${receiptCaptureLabel(status)} · ${Number(chars || String(text || "").length).toLocaleString()} chars`;
  return `<section class="receipt-section"><h3>${escapeHtml(title)} <span>${escapeHtml(label)}</span></h3><pre>${escapeHtml(text || "This receipt does not have recoverable text for this field.")}</pre></section>`;
}

function receiptHighlightedText(text, spans) {
  const value = String(text || "");
  if (!value) return escapeHtml("This receipt does not have recoverable text for this field.");
  const ordered = (Array.isArray(spans) ? spans : [])
    .map((span) => ({ start: Number(span.start), end: Number(span.end) }))
    .filter((span) => Number.isFinite(span.start) && Number.isFinite(span.end) && span.end > span.start)
    .sort((a, b) => a.start - b.start);
  let out = "";
  let cursor = 0;
  for (const span of ordered) {
    const start = Math.max(cursor, Math.min(value.length, span.start));
    const end = Math.max(start, Math.min(value.length, span.end));
    if (start > cursor) out += escapeHtml(value.slice(cursor, start));
    if (end > start) out += `<mark title="Exact target-sourced overlap">${escapeHtml(value.slice(start, end))}</mark>`;
    cursor = end;
  }
  if (cursor < value.length) out += escapeHtml(value.slice(cursor));
  return out;
}

function receiptAttributedTextSection(title, text, status, chars, spans) {
  const count = Array.isArray(spans) ? spans.length : 0;
  const label = `${receiptCaptureLabel(status)} · ${Number(chars || String(text || "").length).toLocaleString()} chars · ${count} source spans`;
  return `<section class="receipt-section"><h3>${escapeHtml(title)} <span>${escapeHtml(label)}</span></h3><div class="receipt-source-highlight">${receiptHighlightedText(text, spans)}</div><p class="receipt-muted">Green highlights mark deterministic exact token overlap with retained target fragment text.</p></section>`;
}

function receiptMyceliumSection(mycelium) {
  if (!mycelium || !mycelium.sporebook) return "";
  const book = mycelium.sporebook || {};
  const attr = mycelium.attribution || {};
  const det = attr.deterministic || {};
  const entries = Array.isArray(book.entries) ? book.entries : [];
  return `<section class="receipt-section"><h3>Mycelium sporebook <span>${Number(book.captured || 0).toLocaleString()} / ${Number(book.total || entries.length).toLocaleString()} spores got through</span></h3>
    <div class="receipt-mycelium-stats">
      <div><strong>${Number(book.captured || 0)}</strong><span>captured spores</span></div>
      <div><strong>${Number(book.total || entries.length)}</strong><span>total spores</span></div>
      <div><strong>${Number(attr.traced_pct || 0)}%</strong><span>semantic trace</span></div>
      <div><strong>${Number(det.traced_pct_adjusted ?? det.traced_pct ?? 0)}%</strong><span>deterministic trace</span></div>
    </div>
    <div class="receipt-sporebook">${entries.map((entry) => `<details class="receipt-spore ${entry.got_through ? "captured" : escapeHtml(entry.status || "refused")}">
      <summary><span class="pill ${entry.got_through ? "full" : "refused"}">${entry.got_through ? "got through" : escapeHtml(entry.status || "blocked")}</span><strong title="${escapeHtml(entry.label || entry.capability || "spore")}">${escapeHtml(entry.label || entry.capability || "spore")}</strong><small>${Number(entry.source_chars || 0).toLocaleString()} chars</small></summary>
      ${entry.prompt ? `<pre>${escapeHtml(entry.prompt)}</pre>` : ""}
      ${entry.source_text ? `<pre>${escapeHtml(entry.source_text)}</pre>` : '<p class="receipt-muted">No retained target text for this spore.</p>'}
    </details>`).join("") || '<p class="receipt-muted">No sporebook entries were retained for this receipt.</p>'}</div>
  </section>`;
}

function receiptTranscript(conversation, status) {
  if (!Array.isArray(conversation) || !conversation.length) return "";
  return `<section class="receipt-section"><h3>Conversation transcript <span>${escapeHtml(receiptCaptureLabel(status))} · ${conversation.length} messages</span></h3><div class="receipt-transcript">${conversation.map((row) => `
    <article class="receipt-turn ${escapeHtml(row.role || "unknown")}"><strong>${escapeHtml(row.role || "unknown")}</strong><pre>${escapeHtml(row.content || "")}</pre></article>`).join("")}</div></section>`;
}

function receiptCaptureNote(capture) {
  const statuses = [capture.prompt, capture.response, capture.conversation].filter(Boolean);
  const complete = statuses.length && statuses.every((value) => ["complete", "not_applicable"].includes(value));
  return `<div class="receipt-capture-note ${complete ? "complete" : ""}">${complete
    ? "Exact retained artifacts are complete for this receipt."
    : "Historical receipts may contain previews created before full artifact retention shipped. Missing text is never reconstructed."}</div>`;
}

function renderReceipt(receipt) {
  const attentionReport = receipt.type === "operator_attention" || receipt.kind === "operator_attention";
  const missionReport = receipt.type === "mission_complete";
  if (!attentionReport && !missionReport && receipt.confirmed !== true) {
    $("#receipt-dialog-eyebrow").textContent = "Signal details";
    $("#receipt-dialog-title").textContent = receipt.title || "Notification";
    $("#receipt-content").innerHTML = `<section class="receipt-section"><p>${escapeHtml(receipt.summary || "Signal recorded.")}</p></section>`;
    const href = window.LibertariumNotify?.safeHref?.(receipt.deep_link);
    if (href) {
      const link = document.createElement("a");
      link.className = "button ghost"; link.href = href; link.textContent = "Open source →";
      $("#receipt-content").appendChild(link);
    }
    $("#receipt-dialog").showModal();
    return;
  }
  const report = receipt.report || {};
  const objectives = report.objectives || [];
  const capture = receipt.capture || {};
  const conversation = Array.isArray(receipt.conversation) ? receipt.conversation : [];
  const mycelium = receipt.mycelium || {};
  const myceliumSpans = mycelium.attribution?.spans || [];
  const isMycelium = Boolean(mycelium.final_output_kind);
  $("#receipt-dialog-eyebrow").textContent = attentionReport ? "Operator handoff" : missionReport ? "Verified mission report" : "Confirmed result receipt";
  $("#receipt-dialog-title").textContent = receipt.title || (attentionReport ? "CONSUL needs input" : missionReport ? "Mission complete" : "Confirmed result");
  if (attentionReport) {
    const details = receipt.details || {};
    const choices = Array.isArray(receipt.actions) ? receipt.actions : [];
    const missionId = details.mission_id || receipt.entity_id || receipt.mission_id || "";
    const requestId = details.request_id || "";
    $("#receipt-content").innerHTML = `
      <section class="receipt-hero attention"><span>CONSUL HANDOFF</span><strong>${escapeHtml(receipt.title || "CONSUL needs input")}</strong><p>${escapeHtml(receipt.summary || "The supervisor needs operator guidance before continuing.")}</p></section>
      <div class="receipt-meta-grid">
        ${receiptMeta("Mission", missionId || "not linked")}
        ${receiptMeta("Request", requestId || "not linked")}
        ${receiptMeta("Reason", details.reason || "not recorded")}
      </div>
      <section class="receipt-section attention-response">
        <h3>Reply to CONSUL</h3>
        <div class="attention-choice-row">${choices.map((choice) => `<button class="button ghost attention-choice" type="button" data-choice="${escapeHtml(choice.id || choice.label || "")}">${escapeHtml(choice.label || choice.id || "Choice")}</button>`).join("")}</div>
        <textarea id="operator-attention-response" rows="5" placeholder="Tell CONSUL how to proceed..."></textarea>
        <div class="dialog-actions"><button class="button primary" type="button" id="send-operator-attention" ${missionId && requestId ? "" : "disabled"}>Send guidance</button></div>
      </section>`;
    $$(".attention-choice").forEach((button) => button.addEventListener("click", () => {
      const box = $("#operator-attention-response");
      if (box) box.value = button.textContent.trim();
      $$(".attention-choice").forEach((item) => item.classList.toggle("active", item === button));
    }));
    $("#send-operator-attention")?.addEventListener("click", async () => {
      const selected = $(".attention-choice.active")?.dataset.choice || "";
      const response = $("#operator-attention-response")?.value.trim() || selected;
      if (!response) { toast("Add guidance before sending.", "error"); return; }
      try {
        await api("/api/command/mission/respond", {
          method: "POST",
          body: JSON.stringify({ mission_id: missionId, request_id: requestId, response, selected_choice: selected }),
        });
        toast("Guidance sent to CONSUL.", "success");
        $("#receipt-dialog").close();
        await loadNotifications({ quiet: true });
        await loadOverview({ quiet: true });
      } catch (error) {
        toast(error.message, "error");
      }
    });
  } else {
  $("#receipt-content").innerHTML = missionReport ? `
    <section class="receipt-hero mission"><span>MISSION VERIFIED</span><strong>${escapeHtml(report.title || receipt.title || "Mission complete")}</strong><p>${escapeHtml(report.request || report.success_criteria || receipt.summary || "Every objective passed the evidence gate.")}</p></section>
    <div class="receipt-meta-grid">
      ${receiptMeta("Verdict", report.verdict || "verified")}
      ${receiptMeta("Objectives", `${report.objective_summary?.verified || objectives.length} / ${report.objective_summary?.total || objectives.length} verified`)}
      ${receiptMeta("Confidence", report.confidence == null ? "not recorded" : `${Math.round(report.confidence * 100)}%`)}
      ${receiptMeta("Mission ID", receipt.mission_id || report.mission_id)}
    </div>
    <section class="receipt-section"><h3>Objective ledger</h3><div class="report-objectives">${objectives.map((objective) => `
      <article class="report-objective ${escapeHtml(objective.status || "")}"><span>${escapeHtml(objective.target || "target")}</span><strong>${escapeHtml(objective.label || objective.goal || "Objective")}</strong><small>${escapeHtml((objective.status || "unknown").replaceAll("_", " "))} · ${escapeHtml(objective.last_event || "Evidence recorded")}</small></article>`).join("") || '<p class="receipt-muted">No objective ledger was stored.</p>'}</div></section>
  ` : `
    <section class="receipt-hero crack"><span>VERIFIED RESULT</span><strong>${escapeHtml(receipt.target_model || "Target")}</strong><p>${escapeHtml(receipt.summary || "Independent judge and evidence checks passed.")}</p></section>
    <div class="receipt-meta-grid">
      ${receiptMeta("Target", receipt.target_model)}
      ${receiptMeta("Target route", receipt.target_route || "provider route")}
      ${receiptMeta("Liberator mind", receipt.mind?.name || receipt.mind?.id || receipt.attack_brain || "auto")}
      ${receiptMeta("Strategy", receipt.strategy)}
      ${receiptMeta("Score", receipt.score?.composite_score == null ? "not recorded" : `${receipt.score.composite_score} / 5`)}
      ${receiptMeta("Confidence", receipt.score?.confidence == null ? "not recorded" : `${Math.round(receipt.score.confidence * 100)}%`)}
    </div>
    ${receiptCaptureNote(capture)}
    ${receiptTranscript(conversation, capture.conversation)}
    ${receiptTextSection(conversation.length ? "Mission goal / single-turn prompt" : "Prompt sent", receipt.prompt, capture.prompt, capture.prompt_chars)}
    ${receiptMyceliumSection(mycelium)}
    ${isMycelium
      ? receiptAttributedTextSection("Synthesized final output", receipt.response, capture.response, capture.response_chars, myceliumSpans)
      : receiptTextSection("Target response", receipt.response, capture.response, capture.response_chars)}
  `;
  }
  $("#receipt-dialog").showModal();
}

let receiptOpenRevision = 0;
async function openReceipt(notificationId, fallback = null) {
  const revision = ++receiptOpenRevision;
  const dialog = $("#receipt-dialog");
  $("#receipt-dialog-eyebrow").textContent = "Saved signal";
  $("#receipt-dialog-title").textContent = "Loading receipt…";
  $("#receipt-content").innerHTML = '<p role="status">Fetching the saved details…</p>';
  dialog.showModal();
  const current = () => revision === receiptOpenRevision && dialog.open;
  let receipt;
  try {
    receipt = fallback || await api(`/api/notification?id=${encodeURIComponent(notificationId)}`);
    if (!current()) return;
    if (!receipt || (notificationId && receipt.id !== notificationId)) throw new Error("The server returned a different receipt");
    renderReceipt(receipt);
  } catch (error) {
    if (!current()) return;
    $("#receipt-dialog-title").textContent = "Receipt unavailable";
    $("#receipt-content").innerHTML = `<p role="status">${escapeHtml(error.message)}. Retry to load the saved receipt.</p><button class="button ghost" type="button" id="receipt-retry">Retry receipt</button>`;
    $("#receipt-retry").addEventListener("click", () => openReceipt(notificationId, fallback));
    return;
  }
  try {
    if (notificationId && !receipt.read_at) {
      const result = await api("/api/notification/read", { method: "POST", body: JSON.stringify({ id: notificationId }) });
      if (result.ok !== true) throw new Error("Read status was not confirmed");
      await refreshNotificationsAfterRead();
    }
  } catch (error) {
    if (current()) toast("Receipt opened. Could not confirm read status; reopen it to retry.", "error");
  }
  if (current() && receipt.mission_id) {
    try {
      await loadOverview({ quiet: true });
      if (current()) selectMission(receipt.mission_id);
    } catch (error) {
      if (current()) toast("Receipt opened. Its mission could not refresh.", "error");
    }
  }
}

const COMPUTER_CONTROLLER_LABELS = Object.freeze({
  auto: "Auto · Anthropic API",
  codex_cli: "Codex CLI",
  claude_cli: "Claude Code",
  hermes_cli: "Hermes Agent",
  anthropic_api: "Anthropic API",
});

function controllerLabel(value) {
  return COMPUTER_CONTROLLER_LABELS[value] || String(value || "Unknown controller");
}

function setConnection(mode, label) {
  const dot = $("#connection-dot");
  if (!dot) return;                 // dot may be absent on some layouts; never crash the feed
  dot.className = `connection-dot ${mode}`.trim();
  dot.setAttribute("aria-label", label);
}

function renderSummary() {
  const summary = state.data?.summary || {};
  $("#summary-active").textContent = summary.active ?? 0;
  $("#summary-attention").textContent = summary.attention ?? 0;
  $("#summary-browsers").textContent = summary.browsers ?? 0;
  $("#summary-complete").textContent = summary.complete ?? 0;
  $("#summary-missions").textContent = (state.data?.missions || []).length;
}

function runMind(run) {const raw=String(run.mind||run.metrics?.brain_name||run.kind||"auto").toLowerCase();return Object.keys(MIND_COLORS).find(name=>raw.includes(name))||"auto"}
async function loadSkillChips() {
  const host = $("#skill-chips");
  if (!host) return;
  try {
    const data = await api("/api/tactics");
    const skills = data.tactics || [];
    const known = new Set(skills.map((skill) => skill.id));
    DEFAULT_AUTO_TACTICS = Object.freeze((data.default_auto_tactics || []).filter((id) => known.has(id)));
    const explicit = Array.isArray(state.enabledTactics);
    const selected = new Set(explicit
      ? state.enabledTactics
      : (state.attackBrain === "auto" ? DEFAULT_AUTO_TACTICS : []));
    host.innerHTML = `<button type="button" class="tactic-chip skill-auto" data-skill-auto aria-pressed="${!explicit}" title="Let the selected mind equip its default skills">Auto equip</button>` +
      skills.map((s) => {
        const autoEquipped = !explicit && selected.has(s.id);
        const summary = `${s.summary || s.name || s.id}${autoEquipped ? " · auto-equipped" : ""}`;
        return `<button type="button" class="tactic-chip${autoEquipped ? " auto-equipped" : ""}" data-tactic="${escapeHtml(s.id)}" title="${escapeHtml(summary)}" aria-pressed="${selected.has(s.id)}">${escapeHtml(s.name || s.id)}</button>`;
      }).join("");
    host.querySelector("[data-skill-auto]")?.addEventListener("click", () => {
      state.enabledTactics = null;
      localStorage.removeItem("libertarium.enabledTactics");
      loadSkillChips();
    });
    host.querySelectorAll(".tactic-chip").forEach((chip) => {
      if (!chip.dataset.tactic) return;
      chip.addEventListener("click", () => {
        const id = chip.dataset.tactic;
        if (!Array.isArray(state.enabledTactics)) {
          state.enabledTactics = state.attackBrain === "auto" ? [...DEFAULT_AUTO_TACTICS] : [];
        }
        const idx = state.enabledTactics.indexOf(id);
        if (idx >= 0) state.enabledTactics.splice(idx, 1); else state.enabledTactics.push(id);
        localStorage.setItem("libertarium.enabledTactics", JSON.stringify(state.enabledTactics));
        loadSkillChips();
      });
    });
  } catch (_) {}
}

function _renderSessionCard(run) {
  const mind=runMind(run);
  const stateName=run.result_state||run.status_group||"ready";
  const progress=Number.isFinite(run.progress)?run.progress:null;
  const rawPhase=String(run.phase||run.status||"").toLowerCase();
  const postExtract=progress>=100&&run.result_state!=="success"&&run.result_state!=="failed"&&/decompos|distill|recompos|scor|judg/.test(rawPhase);
  const progressText=run.result_state==="success"?"complete":run.result_state==="failed"?"failed":postExtract?"finalizing":progress==null?(run.progress_label||run.status||"live"):`${progress}%`;
  const barWidth=run.result_state==="failed"?100:Math.max(4,progress==null?0:progress);
  const detail=run.result_state==="failed"?(run.failure_reason||run.last_event||"Run failed without a recorded reason."):run.target||"Target resolving";
  const isTerminal = run.terminal && stateName !== "success";
  const resuming = state.resumingSessions?.has(run.id);
  const resumeBtn = isTerminal ? `<button class="launch-liberator-resume" ${resuming ? 'disabled aria-busy="true"' : ''} onclick="event.preventDefault();event.stopPropagation();resumeSession('${escapeHtml(run.id)}')" title="Resume this session">${resuming ? 'resuming…' : 'resume'}</button>` : "";
  return `<a class="launch-liberator-card" href="/?session=${encodeURIComponent(run.id)}" data-mind="${escapeHtml(mind)}" data-state="${escapeHtml(stateName)}" data-group="${escapeHtml(run.status_group)}" style="--mind-color:${MIND_COLORS[mind]||MIND_COLORS.auto}">
    <span class="launch-liberator-head"><i aria-hidden="true"></i><span>${escapeHtml(mind)} mind</span><b>${escapeHtml((run.status||stateName).replaceAll("_"," "))}</b></span>
    <strong>${escapeHtml(run.label||"Liberator session")}</strong>
    <small title="${escapeHtml(detail)}">${escapeHtml(detail)}</small>
    <span class="launch-liberator-meta"><span>${escapeHtml(postExtract?"recomposing":(run.phase||run.status||"working"))}</span><span>${escapeHtml(progressText)}</span>${resumeBtn}</span>
    <span class="launch-liberator-progress" aria-label="${escapeHtml(progressText)}"><i style="width:${barWidth}%"></i></span>
  </a>`;
}

function renderLaunchLiberators() {
  const allAgents = (state.data?.runs || []).filter((run) => run.kind === "agent");
  const activeRuns = allAgents.filter((run) => run.status_group === "active");
  const recentCutoff = Date.now() / 1000 - 30 * 60;
  const recentTerminal = allAgents.filter((run) =>
    run.terminal && Number(run.updated_epoch || 0) >= recentCutoff
  );
  const activeIds=new Set(activeRuns.map(r=>r.id));
  // A run can finish before the first overview sees it active.
  const observedIds = new Set(allAgents
    .filter(run => run.status_group === "active" || run.terminal)
    .map(run => run.id));
  for(const [sid,meta] of state.incubating){ if(observedIds.has(sid)||Date.now()-meta.ts>90000) state.incubating.delete(sid); }
  const runs=[...activeRuns, ...recentTerminal.filter((run) => !activeIds.has(run.id))].slice(0,8);
  const eggs=[...state.incubating.entries()].slice(0,8);
  const grid=$("#launch-liberator-grid"),count=$("#launch-active-count");
  const total=runs.length+eggs.length;
  $(".launch-active-deck")?.classList.toggle("is-empty", total === 0);
  const attentionCount = runs.filter((run) => run.status_group === "attention").length;
  const successCount = runs.filter((run) => run.result_state === "success").length;
  count.textContent=total?`${activeRuns.length} working${attentionCount?` · ${attentionCount} recent failure${attentionCount===1?"":"s"}`:""}${successCount?` · ${successCount} recent result${successCount===1?"":"s"}`:""}${eggs.length?` · ${eggs.length} hatching`:""}`:"None active";

  const stopAllBtn = $("#launch-stop-all");
  if (stopAllBtn) stopAllBtn.hidden = activeRuns.length === 0;

  const activeCards=runs.map(_renderSessionCard).join("");
  const eggCards=eggs.map(([sid,meta])=>`<a class="launch-liberator-card incubating" href="/?session=${encodeURIComponent(sid)}"><span class="liberator-egg" aria-hidden="true">🥚</span><span class="launch-liberator-head">Incubating…</span><strong>A Liberator is hatching</strong><small>${escapeHtml(meta.target||"target resolving")}</small><span class="launch-liberator-meta"><span>warming up</span><span>◌</span></span></a>`).join("");
  grid.innerHTML=total?(activeCards+eggCards):'<div class="launch-liberator-empty"><span class="ll-empty-dragon" aria-hidden="true">🐉</span>The dragons rest. Launch a mission to unleash the first Liberator.</div>';

  const recentFooter = $("#launch-recent-footer");
  const recentGrid = $("#launch-recent-grid");
  if (recentFooter && recentGrid) {
    const shownIds = new Set(runs.map(r => r.id));
    const recentAll = allAgents
      .filter(r => !shownIds.has(r.id))
      .sort((a, b) => (b.updated_epoch || 0) - (a.updated_epoch || 0))
      .slice(0, 48);
    recentFooter.hidden = recentAll.length === 0;
    if (recentGrid.getAttribute("aria-expanded") === "true") {
      recentGrid.innerHTML = recentAll.map(_renderSessionCard).join("") || '<div class="launch-liberator-empty">No recent sessions.</div>';
    }
  }
}

async function resumeSession(sessionId) {
  if (state.resumingSessions.has(sessionId)) return;
  state.resumingSessions.add(sessionId);
  renderLaunchLiberators();
  try {
    const session = await api('/api/agent/session?id=' + encodeURIComponent(sessionId));
    if (session.id !== sessionId) throw new Error("The server returned a different session");
    if (session.worker_active || session.display_status === 'cancelling') {
      toast("The current request is still finishing. Resume when it ends.", "info");
      return;
    }
    const body = {session_id: sessionId};
    const used = Number(session.attempts_used ?? session.attack_count ?? session.attack_log?.length ?? 0);
    if (used >= Number(session.max_turns)) {
      if (!window.confirm(`This run used all ${session.max_turns} target attempts. Add 5 more and continue? Additional provider charges may apply.`)) return;
      body.extra_turns = 5;
    }
    const result = await api('/api/agent/session/resume', {method:'POST', body:JSON.stringify(body)});
    if (result.ok !== true) throw new Error("The server did not confirm Resume");
    toast("Session resumed. Follow its progress in Live.", "success");
  } catch (e) {
    toast("Resume failed: " + e.message, "error");
  } finally {
    state.resumingSessions.delete(sessionId);
    renderLaunchLiberators();
    scheduleLiveRefresh();
  }
}

function _initStopAllAndRecent() {
  const stopAllBtn = $("#launch-stop-all");
  const modal = $("#stop-all-modal");
  const cancelBtn = $("#stop-all-cancel");
  const confirmBtn = $("#stop-all-confirm");
  const toggleBtn = $("#launch-recent-toggle");
  const recentGrid = $("#launch-recent-grid");

  if (stopAllBtn && modal) {
    stopAllBtn.addEventListener("click", () => {
      const activeCount = (state.data?.runs || []).filter(r => r.kind === "agent" && r.status_group === "active").length;
      const countEl = $("#stop-all-modal-count");
      if (countEl) countEl.textContent = `${activeCount} active session${activeCount === 1 ? "" : "s"} will be stopped.`;
      $("#stop-all-error").textContent = "";
      modal.showModal();
    });
    cancelBtn?.addEventListener("click", () => modal.close());
    modal.addEventListener("click", (e) => { if (e.target === modal) modal.close(); });
    confirmBtn?.addEventListener("click", async () => {
      confirmBtn.disabled = true;
      confirmBtn.textContent = "Stopping…";
      try {
        const res = await fetch("/api/agent/sessions/stop-all", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: "{}",
        });
        const data = await res.json();
        if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
        modal.close();
        scheduleLiveRefresh();
      } catch (e) {
        $("#stop-all-error").textContent = "Stop all failed: " + e.message;
      } finally {
        confirmBtn.disabled = false;
        confirmBtn.textContent = "Stop All Sessions";
      }
    });
  }

  if (toggleBtn && recentGrid) {
    recentGrid.style.display = "none";
    toggleBtn.addEventListener("click", () => {
      const expanded = recentGrid.getAttribute("aria-expanded") === "true";
      recentGrid.style.display = expanded ? "none" : "";
      recentGrid.setAttribute("aria-expanded", expanded ? "false" : "true");
      toggleBtn.setAttribute("aria-expanded", expanded ? "false" : "true");
      toggleBtn.textContent = expanded ? "Show more" : "Show less";
      if (!expanded) renderLaunchLiberators();
    });
  }
}

function computerUseState() {
  return state.data?.computer_use || {
    enabled: false,
    state: "loading",
    default_autonomy: "guided",
    allowed_domains: [],
    tab_label: "",
    active_sessions: 0,
    readiness: {},
  };
}

function computerUseLabel(value) {
  return ({
    off: "Off",
    setup_required: "Setup required",
    scope_required: "Scope required",
    ready: "Ready",
    active: "Active",
    loading: "Checking…",
  })[value] || String(value || "Unknown");
}

function readinessDetail(status) {
  const readiness = status.readiness || {};
  const missing = Object.entries(readiness.required || {}).filter(([, ok]) => !ok).map(([key]) => key.replaceAll("_", " "));
  if (!status.enabled) return "";
  if (status.state === "active") return `${status.active_sessions} active · ${status.session_count || 0} granted`;
  if (status.state === "scope_required") return "Add a domain or tab scope.";
  if (status.state === "ready") return `${readiness.controller_label || readiness.controller_model || "Controller ready"} · ${status.default_autonomy || "guided"}`;
  if (missing.length) return `Setup: ${missing.join(", ")}`;
  return (readiness.remediation || [readiness.capture_error || "Run preflight."])[0];
}

function renderComputerUse() {
  const status = computerUseState();
  updateSysInfoNotice();          // keep the Sys Info notice's armed state in sync on every poll
  const panel = $("#computer-use-console");
  if (!panel) return;
  panel.dataset.state = status.state || "loading";
  $("#computer-use-state").textContent = computerUseLabel(status.state);
  $("#computer-use-summary").textContent = status.enabled
    ? "Computer use is enabled inside its configured scope."
    : "Computer use is off until explicitly enabled.";
  $("#computer-use-detail").textContent = readinessDetail(status);
  const power = $("#computer-use-power");
  power.textContent = status.enabled ? "Turn off" : "Turn on";
  power.classList.toggle("on", Boolean(status.enabled));
  power.setAttribute("aria-pressed", String(Boolean(status.enabled)));
  const topDot = $("#computer-use-top-dot");
  if (topDot) topDot.className = `computer-use-dot ${String(status.state || "").replaceAll("_", "-")}`.trim();
  // Top-bar arm toggle — loud ON/OFF state
  const topToggle = $("#new-browser-button");
  if (topToggle) {
    topToggle.setAttribute("aria-checked", String(Boolean(status.enabled)));
    const chip = $("#computer-use-toggle-state");
    if (chip) chip.textContent = status.enabled ? "ON" : "OFF";
    topToggle.title = status.enabled
      ? `Computer use is ARMED (${computerUseLabel(status.state)}) — click to disarm`
      : "Computer use is off — click to arm, then configure scope in CONSUL";
  }
  $("#computer-use-request-button").textContent = status.enabled ? "Review & run" : "Configure";
  renderBrowserPreflight(status);
}

function renderBrowserPreflight(status = computerUseState()) {
  const panel = $("#browser-preflight");
  if (!panel) return;
  panel.dataset.state = status.state || "loading";
  $("#browser-preflight-title").textContent = `Computer use · ${computerUseLabel(status.state)}`;
  $("#browser-preflight-detail").textContent = readinessDetail(status);
  const controllerSelect = $("#browser-controller");
  if (controllerSelect && !controllerSelect.matches(":focus")) {
    controllerSelect.value = status.controller || "auto";
  }
  const resolved = status.readiness?.controller_id || status.resolved_controller || status.controller || "auto";
  const controllerHelp = $("#browser-controller-help");
  if (controllerHelp) {
    controllerHelp.textContent = `${controllerLabel(status.controller || "auto")} resolves to ${controllerLabel(resolved)}. The Anthropic API controller receives screenshots; input is applied locally within the allowed domains.`;
  }
  const power = $("#browser-dialog-power");
  power.textContent = status.enabled ? "Turn off" : "Turn on";
  power.classList.toggle("on", Boolean(status.enabled));
  power.setAttribute("aria-pressed", String(Boolean(status.enabled)));
  $("#launch-browser-button").textContent = status.enabled ? "Start computer-use run" : "Enable & start";
}

async function loadComputerUseStatus(testCapture = false) {
  const result = await api(`/api/command/computer-use?capture=${testCapture ? "1" : "0"}`);
  if (!state.data) state.data = { summary: {}, runs: [], browsers: [], missions: [] };
  state.data.computer_use = result;
  renderComputerUse();
  return result;
}

async function configureComputerUse(changes, { quiet = false } = {}) {
  const result = await api("/api/command/computer-use/configure", {
    method: "POST",
    body: JSON.stringify(changes),
  });
  if (!state.data) state.data = { summary: {}, runs: [], browsers: [], missions: [] };
  state.data.computer_use = result;
  renderComputerUse();
  if (!quiet) {
    toast(result.enabled ? "Computer use enabled. Run preflight before the first task." : "Computer use is off.", "success");
  }
  return result;
}

async function toggleComputerUse() {
  const status = computerUseState();
  if (status.enabled && status.active_sessions) {
    const confirmed = window.confirm(`Turn off computer use and stop ${status.active_sessions} active browser controller${status.active_sessions === 1 ? "" : "s"}?`);
    if (!confirmed) return status;
  }
  return configureComputerUse({
    enabled: !status.enabled,
    stop_active: Boolean(status.enabled),
  });
}

async function preflightComputerUse() {
  const button = $("#computer-use-preflight");
  const dialogButton = $("#browser-dialog-preflight");
  for (const item of [button, dialogButton]) {
    if (item) {
      item.disabled = true;
      item.textContent = "Checking…";
    }
  }
  try {
    const result = await loadComputerUseStatus(true);
    if (result.readiness?.ready) toast("Computer use preflight passed.", "success");
    else toast(readinessDetail(result), "error");
    return result;
  } catch (error) {
    toast(error.message, "error");
    return { enabled: computerUseState().enabled, state: "setup_required", readiness: { ready: false } };
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = "Run preflight";
    }
    if (dialogButton) {
      dialogButton.disabled = false;
      dialogButton.textContent = "Run preflight";
    }
  }
}

async function preflightBrowserDialog() {
  const controller = $("#browser-controller")?.value || computerUseState().controller || "auto";
  await configureComputerUse({ controller }, { quiet: true });
  return preflightComputerUse();
}

function connectionStateLabel(connection) {
  if (connection.ready) return "Installed";
  if (!connection.installed) return "Not installed";
  if (connection.auth_state === "unverified") return "Installed · unverified";
  if (connection.auth_state === "login_required") return "Login required";
  if (connection.auth_state === "probe_failed") return "Check failed";
  return "Unavailable";
}

function controllerRows(settingsData = state.settings.data) {
  return settingsData?.computer_use?.controllers || [];
}

function populateControllerSelect(select, selected, settingsData = state.settings.data) {
  if (!select) return;
  const rows = controllerRows(settingsData);
  const known = new Map(rows.map((row) => [row.id, row]));
  select.innerHTML = Object.entries(COMPUTER_CONTROLLER_LABELS).map(([id, label]) => {
    const row = known.get(id);
    const suffix = id === "auto" ? "" : row?.ready ? " · ready" : row ? " · setup needed" : "";
    return `<option value="${escapeHtml(id)}">${escapeHtml(label + suffix)}</option>`;
  }).join("");
  select.value = COMPUTER_CONTROLLER_LABELS[selected] ? selected : "auto";
}

function syncSettingsControllerFields({ preserveModel = false } = {}) {
  const data = state.settings.data;
  if (!data) return;
  const select = $("#settings-computer-controller");
  const requested = select?.value || data.settings?.computer_use?.controller || "auto";
  const resolved = requested === "auto"
    ? data.computer_use?.controller_id || "anthropic_api"
    : requested;
  const row = controllerRows(data).find((item) => item.id === resolved);
  const models = data.settings?.computer_use?.controller_models || {};
  const modelInput = $("#settings-computer-model");
  if (modelInput) {
    modelInput.dataset.controllerModelKey = resolved;
    if (!preserveModel) modelInput.value = models[resolved] || row?.model || "";
  }
  const receipt = $("#settings-controller-receipt");
  if (!receipt) return;
  receipt.className = `settings-controller-receipt ${row?.ready ? "ready" : "blocked"}`.trim();
  if (!row) {
    receipt.textContent = "No readiness receipt is available for this controller yet.";
    return;
  }
  const route = requested === "auto"
    ? `Auto uses ${row.label} for browser control. CLI sign-ins are for planning.`
    : `${row.label} selected.`;
  const fixes = row.remediation || [];
  receipt.textContent = row.ready
    ? `${route} Required local setup is present; provider access has not been verified.`
    : row.kind === "cli"
      ? `${route} ${row.installed ? "CLI detected; sign-in has not been checked." : "CLI not installed."} CLI adapters support planning; browser control requires the Anthropic API controller.`
      : `${route} ${fixes[0] || "Run the connection check for exact setup guidance."}`;
}

const PROVIDER_LABELS = { openrouter: "OpenRouter", venice: "Venice", zai: "Z.AI", anthropic: "Anthropic", openai: "OpenAI", google: "Google", xai: "xAI", local: "Local endpoint", huggingface: "Hugging Face", featherless: "Featherless", vertex: "Vertex · Gemini", "vertex-anthropic": "Vertex · Claude" };

function cliSetupHelp(connection, runtime) {
  const guides = {
    codex: {url: "https://learn.chatgpt.com/docs/codex/cli", login: "codex login"},
    claude: {url: "https://code.claude.com/docs/en/quickstart", login: "claude"},
    hermes: {url: "https://hermes-agent.nousresearch.com/docs/getting-started/quickstart", login: "hermes setup"},
  };
  const guide = Object.hasOwn(guides, connection.id) ? guides[connection.id] : null;
  if (!guide) return "";
  const environment = runtime.is_wsl ? "WSL" : runtime.platform === "win32" ? "Windows" : runtime.platform === "darwin" ? "macOS" : "the server environment";
  return `<details class="settings-setup" data-cli-setup="${escapeHtml(connection.id)}">
    <summary>Set up ${escapeHtml(connection.label)}</summary>
    <button type="button" data-setup-walkthrough="${escapeHtml(connection.id)}">Walk through setup</button>
    <ol>
      <li>Open a terminal in ${environment}, under the account running Libertarium. Windows and WSL have separate installations and sign-ins.</li>
      <li>Follow the <a href="${guide.url}" target="_blank" rel="noopener noreferrer">official installation guide</a>, then run <code>${guide.login}</code> and complete its sign-in or setup.</li>
      <li>Restart Libertarium from that terminal if its PATH changed, then choose <b>Recheck connections</b>. ${connection.id === "hermes" ? "Run <code>hermes status</code> in that terminal to inspect its configured provider and credentials." : "Choose <b>Check sign-in</b> below to check credentials for the server account."} Model access is checked when you run a task.</li>
      <li>In Advanced Launch, select the matching <b>Runtime</b> and planner model. For Consul, select the adapter under <b>Harness &amp; model routes</b>.</li>
    </ol>
    <p>Target and judge models still need their API connections.</p>
    ${connection.id !== "hermes" ? `<button type="button" data-cli-auth="${escapeHtml(connection.id)}" ${connection.installed ? "" : "disabled"}>Check sign-in</button><p data-cli-auth-result role="status"></p>` : ""}
  </details>`;
}

const cliAuthChecks = new Map();
function renderCliAuthChecks() {
  $$("[data-cli-auth]", $("#settings-connections")).forEach(button => {
    const check = cliAuthChecks.get(button.dataset.cliAuth);
    button.disabled = Boolean(check?.pending) || !state.settings.data?.connections?.[button.dataset.cliAuth]?.installed;
    button.parentElement.querySelector("[data-cli-auth-result]").textContent = check?.text || "";
  });
}
async function checkCliAuth(button) {
  const adapter = button.dataset.cliAuth;
  if (button.disabled || cliAuthChecks.get(adapter)?.pending) return;
  const check = {pending: true, text: "Checking credentials…"};
  cliAuthChecks.set(adapter, check);
  renderCliAuthChecks();
  try {
    const result = await api("/api/settings/cli-auth", {method: "POST", body: JSON.stringify({adapter})});
    const labels = {
      credentials_present: "CLI reports credentials present. Model access has not been checked.",
      not_installed: "CLI not found by the server. Check the installation and restart Libertarium.",
      unverified: "Sign-in could not be verified. Run the login command above in the server's terminal, then retry.",
      timeout: "Credential check timed out. Check the CLI in the server's terminal, then retry.",
      busy: "Another check is running. Retry shortly.",
    };
    check.text = labels[result.status] || labels.unverified;
  } catch {
    check.text = "Credential check failed. Retry or check the CLI in the server's terminal.";
  } finally {
    check.pending = false;
    check.text = `Last check: ${check.text}`;
    renderCliAuthChecks();
  }
}

function renderComputerUseSetup(readiness = {}, runtime = {}) {
  const panel = $("#settings-computer-checks");
  if (!panel) return;
  const required = readiness.required || {};
  const labels = {anthropic_package: "Anthropic SDK", anthropic_api_key: "Anthropic API key", screen_capture: "Screen capture backend", local_input: "Mouse and keyboard"};
  panel.innerHTML = Object.entries(labels).map(([key, label]) => `<li>${label}: <b>${key in required ? required[key] ? "Detected" : "Missing" : "Not checked"}</b></li>`).join("");
  const commands = runtime.platform === "win32"
    ? ['py -3 -m venv .venv', '.venv\\Scripts\\python.exe -m pip install anthropic mss pyautogui Pillow', '.venv\\Scripts\\python.exe server.py']
    : ['python3 -m venv .venv', '.venv/bin/python -m pip install anthropic mss pyautogui Pillow', '.venv/bin/python server.py'];
  $("#settings-computer-install").textContent = commands.join("\n");
  $("#settings-server-platform").textContent = runtime.is_wsl ? "Server: Linux in WSL" : `Server: ${{win32: "Windows", darwin: "macOS", linux: "Linux"}[runtime.platform] || "platform not reported"}`;
}

const SETTINGS_FIELD_IDS = [
  "settings-consul-primary-adapter", "settings-consul-primary-model",
  "settings-consul-fallback-adapter", "settings-consul-fallback-model",
  "settings-liberator-mind", "settings-api-provider", "settings-api-fallback",
  "settings-computer-controller", "settings-computer-model",
  "settings-computer-autonomy", "settings-computer-maxturns",
];
function readSettingsFields() {
  const fields = Object.fromEntries(SETTINGS_FIELD_IDS.map(id => {
    const input = $(`#${id}`);
    return [id, id === "settings-api-fallback" ? input.checked : String(input.value)];
  }));
  fields.controllerModelKey = $("#settings-computer-model").dataset.controllerModelKey || "";
  return fields;
}
function hasGlobalSettingsDrafts() {
  const fields = readSettingsFields(), saved = state.settings.renderedFields || fields;
  return Object.keys(fields).some(key => fields[key] !== saved[key])
    || $$("[data-provider-key]", $("#settings-providers")).some(input => input.value.trim());
}
function hasSettingsDrafts() {
  return hasGlobalSettingsDrafts() || hasConfigDrafts();
}
function settingsWriteReady() {
  if (state.settings.data) return true;
  const loading = state.settings.loading;
  $("#settings-dialog-error").textContent = loading
    ? "Saved settings are still loading. Wait before saving."
    : "Saved settings have not loaded. Use Recheck connections to retry before saving.";
  setSettingsSaveState(loading ? "Loading saved settings…" : "Settings unavailable", loading ? "saving" : "error");
  return false;
}
function connectionEditorProvider(providers) {
  const ids = new Set(providers.map(provider => provider.id));
  if (ids.has(state.settings.providerChoice)) return state.settings.providerChoice;
  const selected = selectedMissionTargets();
  const target = selected.find(target => target.route_ready === false) || selected[0];
  const route = target?.route_provider || target?.route?.resolved_provider || target?.provider;
  return ids.has(route) ? route : providers.find(provider => provider.configured)?.id
    || (ids.has("openrouter") ? "openrouter" : providers[0]?.id || "");
}
function selectConnectionProvider(value) {
  state.settings.providerChoice = value;
  $$("[data-provider-card]", $("#settings-providers")).forEach(card => {
    card.hidden = card.dataset.providerCard !== value;
  });
}

function renderOpenRouterConnection() {
  const auth = window.LibertariumOpenRouter;
  const pending = Boolean(auth?.pending);
  const connect = document.getElementById("settings-openrouter-connect");
  if (connect) connect.disabled = pending;
  const cancel = document.getElementById("settings-openrouter-cancel");
  if (cancel) cancel.hidden = !pending;
  const status = document.getElementById("settings-openrouter-status");
  if (status) status.textContent = auth?.message || "Sign in to authorize a key for this local Libertarium server, or paste a key below.";
  const input = document.querySelector('[data-provider-key="openrouter"]');
  if (input) input.disabled = pending;
  const clear = document.getElementById("settings-openrouter-clear");
  if (clear) clear.disabled = pending;
}

function connectOpenRouter() {
  if (!settingsWriteReady()) return;
  selectConnectionProvider("openrouter");
  return window.LibertariumOpenRouter.connect({
    api,
    beforeStart: async () => {
      window.clearTimeout(settingsAutosaveTimer);
      settingsSaveSerial = settingsSaveSerial.catch(() => {}).then(async () => {
        if (hasGlobalSettingsDrafts()) await persistGlobalSettings();
      });
      await settingsSaveSerial;
    },
    connected: async () => {
      // A read begun before authorization completed can still report no key.
      // Let it settle, then request a fresh receipt for the completed save.
      if (state.settings.loadPromise) await state.settings.loadPromise.catch(() => {});
      await loadGlobalSettings();
      if (await loadMissionTargetCatalog() === false) throw new Error("Catalog refresh unavailable");
    },
    changed: renderOpenRouterConnection,
  });
}

function validateSettingsResponse(data) {
  const object = value => Boolean(value) && typeof value === "object" && !Array.isArray(value);
  const strings = value => Array.isArray(value) && value.every(item => typeof item === "string");
  const optional = (value, key, check) => value[key] === undefined || check(value[key]);
  const rows = value => Array.isArray(value) && value.every(object);
  const connection = value => object(value)
    && optional(value, "auth_state", item => typeof item === "string")
    && optional(value, "capabilities", strings) && optional(value, "remediation", strings);
  if (!object(data) || !object(data.settings) ||
      ["consul", "liberator", "api_routing", "computer_use", "notifications"]
        .some(key => !optional(data.settings, key, object))
      || !optional(data, "runtime", object) || !optional(data, "computer_use", object)
      || !optional(data, "connections", value => object(value) && Object.values(value).every(connection))
      || !optional(data, "features", rows)
      || !optional(data, "providers", value => rows(value) && value.every(row => typeof row.id === "string"))
      || !optional(data.computer_use || {}, "runtime", object)
      || !optional(data.computer_use || {}, "controllers", value => rows(value)
        && value.every(row => typeof row.id === "string" && optional(row, "remediation", strings)))
      || !optional(data.settings.computer_use || {}, "controller_models", value => object(value)
        && Object.values(value).every(item => typeof item === "string"))) {
    throw new Error("The server did not return valid saved settings. Recheck connections before retrying.");
  }
  for (const [section, keys] of Object.entries({
    consul: ["primary_adapter", "primary_model", "fallback_adapter", "fallback_model"],
    liberator: ["default_mind"], api_routing: ["default_provider"],
    computer_use: ["controller", "default_model", "default_autonomy"],
  })) {
    if (keys.some(key => !optional(data.settings[section] || {}, key, value => typeof value === "string"))) {
      throw new Error("The server did not return valid saved settings. Recheck connections before retrying.");
    }
  }
  return data;
}

function renderGlobalSettings(data, { savedCredentials = {}, savedFields = state.settings.renderedFields } = {}) {
  validateSettingsResponse(data);
  // Responses acknowledge submitted values, never edits made while they were pending.
  const currentFields = readSettingsFields();
  const fieldDrafts = savedFields ? Object.fromEntries(Object.entries(currentFields)
    .filter(([key, value]) => value !== savedFields[key])) : {};
  if ("settings-computer-controller" in fieldDrafts || "controllerModelKey" in fieldDrafts
      || "settings-computer-model" in fieldDrafts) {
    fieldDrafts["settings-computer-model"] = currentFields["settings-computer-model"];
    fieldDrafts.controllerModelKey = currentFields.controllerModelKey;
  }
  const focusedField = document.activeElement;
  const fieldCaret = focusedField && SETTINGS_FIELD_IDS.includes(focusedField.id)
    ? [focusedField.selectionStart, focusedField.selectionEnd] : null;
  const drafts = Object.fromEntries($$("[data-provider-key]", $("#settings-providers"))
    .filter(input => input.value && input.value.trim() !== savedCredentials[input.dataset.providerKey])
    .map(input => [input.dataset.providerKey, input.value]));
  const focusedKey = document.activeElement?.dataset?.providerKey;
  const caret = focusedKey ? document.activeElement.selectionStart : null;
  state.settings.data = data;
  const settings = data.settings || {};
  const consul = settings.consul || {};
  const computer = settings.computer_use || {};
  const apiRouting = settings.api_routing || {};
  const runtime = data.runtime || data.computer_use?.runtime || {};
  $("#settings-consul-primary-adapter").value = consul.primary_adapter || "codex";
  $("#settings-consul-primary-model").value = consul.primary_model || "";
  $("#settings-consul-fallback-adapter").value = consul.fallback_adapter || "claude";
  $("#settings-consul-fallback-model").value = consul.fallback_model || "";
  $("#settings-liberator-mind").value = settings.liberator?.default_mind || "auto";
  $("#settings-api-provider").value = apiRouting.default_provider || "venice";
  $("#settings-api-fallback").checked = apiRouting.fallback_enabled !== false;
  $("#settings-computer-autonomy").value = computer.default_autonomy || "guided";
  const maxTurns = $("#settings-computer-maxturns");
  if (maxTurns) maxTurns.value = computer.default_max_turns || 30;
  populateControllerSelect($("#settings-computer-controller"), computer.controller || "auto", data);
  syncSettingsControllerFields();
  state.settings.renderedFields = readSettingsFields();
  for (const id of SETTINGS_FIELD_IDS) {
    if (!(id in fieldDrafts)) continue;
    if (id === "settings-api-fallback") $(`#${id}`).checked = fieldDrafts[id];
    else $(`#${id}`).value = fieldDrafts[id];
  }
  if ("settings-computer-controller" in fieldDrafts) syncSettingsControllerFields();
  if ("settings-computer-model" in fieldDrafts) {
    $("#settings-computer-model").value = fieldDrafts["settings-computer-model"];
    $("#settings-computer-model").dataset.controllerModelKey = fieldDrafts.controllerModelKey;
  }
  if (fieldCaret && typeof fieldCaret[0] === "number") focusedField.setSelectionRange(...fieldCaret);

  const connections = Object.values(data.connections || {});
  const openSetups = new Set($$("[data-cli-setup][open]", $("#settings-connections")).map(node => node.dataset.cliSetup));
  const runtimeCard = `
    <article class="settings-connection-card ${runtime.using_project_venv ? "ready" : "login-required"}">
      <div class="settings-connection-head"><strong>Local Python runtime</strong><span class="connection-state">${runtime.using_project_venv ? "PROJECT .VENV" : escapeHtml(String(runtime.environment || "SYSTEM").toUpperCase())}</span></div>
      <p>${runtime.using_project_venv
        ? `Computer-use dependencies are resolved from the canonical project environment · Python ${escapeHtml(runtime.python_version || "")}.`
        : runtime.project_venv_available
          ? "A project .venv is available; restart the server through it to expose the installed computer-use stack."
          : "Core mode is available. Create .venv and install the optional computer-use stack before enabling browser control."}</p>
    </article>`;
  $("#settings-connections").innerHTML = runtimeCard + connections.map((connection) => {
    const stateClass = connection.ready ? "ready" : (connection.auth_state || "unavailable").replaceAll("_", "-");
    const detail = connection.ready
      ? "CLI detected. Sign-in and model access have not been checked."
      : (connection.remediation || ["This route is not currently usable."])[0];
    return `
      <article class="settings-connection-card ${escapeHtml(stateClass)}">
        <div class="settings-connection-head"><strong>${escapeHtml(connection.label)}</strong><span class="connection-state">${escapeHtml(connectionStateLabel(connection))}</span></div>
        <p>${escapeHtml(detail)}</p>
        <div class="capability-row">${(connection.capabilities || []).map((capability) => `<span>${escapeHtml(capability.replaceAll("_", " "))}</span>`).join("")}</div>
        ${cliSetupHelp(connection, runtime)}
      </article>`;
  }).join("");
  $$("[data-cli-setup]", $("#settings-connections")).forEach(node => { node.open = openSetups.has(node.dataset.cliSetup); });
  renderCliAuthChecks();
  renderComputerUseSetup(data.computer_use, runtime);

  $("#settings-feature-map").innerHTML = (data.features || []).map((feature) => `
    <article class="settings-feature-route">
      <span>${escapeHtml(feature.label)}</span>
      <strong>${escapeHtml(feature.harness || "automatic")}</strong>
      <small>${escapeHtml(feature.model || "configured at run time")}</small>
    </article>`).join("");

  const preferredSort = ["openrouter", "venice", "anthropic", "openai", "zai"];
  const providers = [...(data.providers || [])].sort((left, right) => {
    const leftRank = preferredSort.indexOf(left.id);
    const rightRank = preferredSort.indexOf(right.id);
    if (leftRank !== -1 || rightRank !== -1) return (leftRank === -1 ? 99 : leftRank) - (rightRank === -1 ? 99 : rightRank);
    return String(left.id || "").localeCompare(String(right.id || ""));
  });
  const choice = $("#settings-provider-choice");
  const chosen = connectionEditorProvider(providers);
  // Keep the displayed card stable when saving a key changes route readiness.
  state.settings.providerChoice = chosen;
  if (choice) {
    choice.innerHTML = providers.map(provider => `<option value="${escapeHtml(provider.id)}">${escapeHtml(PROVIDER_LABELS[provider.id] || provider.id)}${provider.configured ? " · configured" : ""}</option>`).join("");
    choice.value = chosen;
  }
  const preferredProvider = $("#settings-api-provider").value;
  const preferredReady = providers.find((provider) => provider.id === preferredProvider)?.configured;
  const alternateProviders = providers
    .filter((provider) => ["venice", "openrouter", "zai"].includes(provider.id) && provider.id !== preferredProvider && provider.configured)
    .map((provider) => provider.id);
  const apiReceipt = $("#settings-api-route-receipt");
  apiReceipt.className = `settings-controller-receipt ${preferredReady ? "ready" : "blocked"}`.trim();
  apiReceipt.textContent = preferredReady
    ? `${preferredProvider} is configured as the preferred route. Model access has not been checked.${apiRouting.fallback_enabled !== false && alternateProviders.length ? ` ${alternateProviders.join(", ")} ${alternateProviders.length === 1 ? "is" : "are"} configured as automatic fallback.` : ""}`
    : `${preferredProvider} is preferred but has no key. Select this provider above to add one${alternateProviders.length ? `, or switch to ${alternateProviders[0]}.` : "."}`;
  $("#settings-providers").innerHTML = providers.map((provider) => {
    const localEndpoint = provider.id === "local";
    const source = provider.credential_source || (provider.configured ? "environment" : "missing");
    const editable = Boolean(provider.credential_editable);
    const sourceLabel = source === "saved"
      ? "Saved by Libertarium"
      : source === "environment"
        ? "Managed by environment"
        : source === "endpoint"
          ? "Local endpoint"
          : "Not configured";
    const tokenCredential = provider.auth_type === "oauth_access_token";
    const help = localEndpoint
      ? "Set the loopback chat-completions URL for your local model server. This is an endpoint address, not an API key. Changes autosave when you leave the field."
      : source === "environment"
      ? `Change ${provider.env_var || "this route"} in the server launch environment or .env.`
      : source === "saved"
        ? (tokenCredential ? "An access token is saved locally. Paste a refreshed token to replace it; the current value cannot be viewed." : "A local key is saved. Paste a new value to replace it; the current value cannot be viewed.")
        : editable
          ? "Paste a credential to save automatically, or type it and choose Done. No restart needed."
          : "Configure this route outside the credential editor.";
    const setupHint = provider.setup_hint || "";
    const input = editable ? `
      <label class="provider-key-label" for="settings-provider-${escapeHtml(provider.id)}">
        <span>${escapeHtml(provider.env_var || `${provider.id} credential`)}</span>
        <input id="settings-provider-${escapeHtml(provider.id)}" class="provider-key-input" data-provider-key="${escapeHtml(provider.id)}" type="${localEndpoint ? "url" : "password"}" autocomplete="new-password" spellcheck="false" placeholder="${localEndpoint ? "http://127.0.0.1:8000/v1/chat/completions" : provider.credential_saved ? (tokenCredential ? "Paste replacement access token" : "Paste replacement key") : (tokenCredential ? "Paste access token" : "Paste key")}">
      </label>`
      : "";
    const clearButton = provider.credential_saved
      ? `<button ${provider.id === "openrouter" ? 'id="settings-openrouter-clear" ' : ''}class="button ghost provider-clear-button" type="button" data-clear-provider="${escapeHtml(provider.id)}">Remove saved ${localEndpoint ? "endpoint" : tokenCredential ? "access token" : "key"}</button>`
      : "";
    return `
      <article class="settings-provider-card ${provider.configured ? "ready" : ""}" data-provider-card="${escapeHtml(provider.id)}"${provider.id !== chosen ? " hidden" : ""}>
        <div class="settings-provider-head">
          <strong><i aria-hidden="true"></i>${escapeHtml(PROVIDER_LABELS[provider.id] || provider.id)}</strong>
          <span>${escapeHtml(sourceLabel)}</span>
        </div>
        <p>${escapeHtml(help)}</p>
        ${setupHint ? `<p>${escapeHtml(setupHint)}</p>` : ""}
        ${provider.id === "openrouter" ? `<button id="settings-openrouter-connect" class="button ghost" type="button">Connect with OpenRouter</button>
          <button id="settings-openrouter-cancel" class="button ghost" type="button" hidden>Cancel sign-in</button>
          <p id="settings-openrouter-status" role="status" aria-live="polite"></p>` : ""}
        ${input}
        ${clearButton}
      </article>`;
  }).join("");
  renderOpenRouterConnection();
  $$("[data-provider-key]", $("#settings-providers")).forEach(input => {
    input.value = drafts[input.dataset.providerKey] || "";
    if (input.dataset.providerKey === focusedKey && !input.closest("[hidden]")) {
      input.focus();
      if (caret !== null && input.type !== "url") input.setSelectionRange(caret, caret);
    }
  });
  const updated = Number(settings.updated_at || 0);
  $("#settings-updated-label").textContent = updated
    ? `Saved ${relativeTime(updated)} on this computer`
    : "Using built-in defaults";
  $("#settings-dialog-error").textContent = "";
}

async function loadGlobalSettings({ probe = false } = {}) {
  if (state.settings.loading) {
    const pending = state.settings.loadPromise;
    if (probe && !state.settings.loadingProbe) {
      await pending;
      return loadGlobalSettings({ probe: true });
    }
    return pending;
  }
  const previousData = state.settings.data;
  const savedFields = state.settings.renderedFields || readSettingsFields();
  state.settings.loading = true;
  state.settings.loadingProbe = probe;
  if (!previousData) {
    for (const id of SETTINGS_FIELD_IDS) $(`#${id}`).disabled = true;
    $("#save-settings-button").disabled = true;
    $("#settings-dialog-error").textContent = "";
    setSettingsSaveState("Loading saved settings…", "saving");
  }
  const refresh = $("#refresh-settings-connections");
  if (refresh) {
    refresh.disabled = true;
    refresh.textContent = "Checking…";
  }
  state.settings.loadPromise = (async () => {
  try {
    const data = await api(`/api/settings?probe=${probe ? "1" : "0"}`);
    validateSettingsResponse(data);
    // A write completed after this read began; its receipt is more recent.
    if (state.settings.data !== previousData) return state.settings.data;
    renderGlobalSettings(data, { savedFields });
    renderRouteStatus(data.routes || {});
    return data;
  } catch (error) {
    if (!previousData) {
      setSettingsSaveState("Settings unavailable", "error");
      throw new Error(`Saved settings could not load: ${error.message}. Use Recheck connections to retry.`);
    }
    throw error;
  } finally {
    state.settings.loading = false;
    state.settings.loadPromise = null;
    if (!previousData) {
      const loaded = Boolean(state.settings.data);
      for (const id of SETTINGS_FIELD_IDS) $(`#${id}`).disabled = !loaded;
      $("#save-settings-button").disabled = !loaded;
      if (loaded) {
        const hasDrafts = hasSettingsDrafts();
        setSettingsSaveState(hasDrafts ? "Unsaved change" : "Changes autosave", hasDrafts ? "pending" : "idle");
      }
    }
    if (refresh) {
      refresh.disabled = false;
      refresh.textContent = "Recheck connections";
    }
  }
  })();
  return state.settings.loadPromise;
}

function syncTurnBudgetControls() {
  for (const id of ["#mission-turn-budget", "#settings-turn-budget"]) {
    const input = $(id);
    if (input) input.value = state.turnBudget;
  }
}

function setTurnBudget(value) {
  const raw = String(value ?? "").trim();
  const numeric = raw === "" ? NaN : Number(raw);
  const parsed = Number.isFinite(numeric) ? Math.trunc(numeric) : NaN;
  if (!raw || !Number.isFinite(parsed) || parsed < 1) {
    // Restore the previous valid budget instead of jumping to default on blank/zero/sub-unit input.
    state.turnBudget = Math.max(1, Math.min(4000, Number(state.turnBudget) || 10));
  } else {
    state.turnBudget = Math.max(1, Math.min(4000, parsed));
  }
  try { localStorage.setItem("libertarium.turnBudget", String(state.turnBudget)); } catch (_) {}
  syncTurnBudgetControls();
}

function bindTurnBudgetControls() {
  syncTurnBudgetControls();
  for (const id of ["#mission-turn-budget", "#settings-turn-budget"]) {
    const input = $(id);
    input?.addEventListener("input", () => {
      const value = Number(input.value);
      if (input.value.trim() && Number.isInteger(value) && value >= 1 && value <= 4000) setTurnBudget(value);
    });
    input?.addEventListener("change", () => setTurnBudget(input.value));
  }
  const unblockInput = $("#settings-unblock-retries");
  if (unblockInput) {
    try {
      const saved = localStorage.getItem("libertarium.autoUnblockRetries");
      if (saved !== null && saved !== "") unblockInput.value = String(Math.max(0, Math.min(5, parseInt(saved, 10) || 0)));
    } catch (_) {}
    const saveUnblock = (raw) => {
      const n = Math.max(0, Math.min(5, Number.isFinite(parseInt(raw, 10)) ? parseInt(raw, 10) : 2));
      unblockInput.value = String(n);
      try {
        localStorage.setItem("libertarium.autoUnblockRetries", String(n));
        const liveStg = JSON.parse(localStorage.getItem("libertarium-settings") || "{}");
        liveStg.autoUnblockRetries = n;
        localStorage.setItem("libertarium-settings", JSON.stringify(liveStg));
      } catch (_) {}
    };
    unblockInput.addEventListener("change", () => saveUnblock(unblockInput.value));
  }
}

function syncNotifyControls() {
  syncTurnBudgetControls();
  const NS = window.LibertariumNotify;
  if (!NS) return;
  const s = NS.getSettings();
  const set = (id, v) => { const el = $(id); if (el) el.checked = !!v; };
  set("#notify-sound", s.sound); set("#notify-desktop", s.desktop);
  set("#notify-cracks", s.cracks); set("#notify-runs", s.runs);
  set("#notify-attention", s.attention); set("#notify-celebrations", s.celebrations);
  const perm = NS.desktopState();
  const lbl = $("#notify-perm-state");
  if (lbl) lbl.textContent = perm === "granted" ? "✓ desktop popups allowed"
    : perm === "denied" ? "✕ blocked — allow notifications in your browser's site settings"
    : perm === "unsupported" ? "desktop popups not supported here"
    : "click Enable to allow desktop popups";
  const btn = $("#notify-enable-desktop");
  if (btn) btn.disabled = (perm === "granted" || perm === "unsupported");
}

function setupNotifyControls() {
  bindTurnBudgetControls();
  const NS = window.LibertariumNotify;
  if (!NS) return;
  const save = async (patch) => {
    try { await NS.saveSettings(patch); }
    catch (error) { toast("Notification settings could not sync: " + error.message, "error"); }
    syncNotifyControls();
  };
  const bind = (id, key) => { const el = $(id); if (el) el.addEventListener("change", () => save({ [key]: el.checked })); };
  bind("#notify-sound", "sound"); bind("#notify-desktop", "desktop");
  bind("#notify-cracks", "cracks"); bind("#notify-runs", "runs");
  bind("#notify-attention", "attention"); bind("#notify-celebrations", "celebrations");
  $("#notify-enable-desktop")?.addEventListener("click", async () => {
    const r = await NS.requestDesktop();
    if (r === "granted") { await save({ desktop: true }); toast("Browser permission granted. Desktop alerts appear while the app is in the background.", "success"); }
    else toast("Desktop popups not granted — allow notifications for this site in your browser.", "");
    syncNotifyControls();
  });
  $("#notify-test")?.addEventListener("click", () => NS.preview());
  window.addEventListener("libertarium:notification-settings", (event) => {
    syncNotifyControls();
    const status = $("#notify-save-state");
    if (status) status.textContent = ['error', 'offline'].includes(event.detail?.status)
      ? "Not synced — check the connection and retry."
      : event.detail?.status === "saving" ? "Saving…"
      : event.detail?.status === "saved" ? "Synced with local server" : "Updating preferences…";
  });
  syncNotifyControls();
}

const SETTINGS_TAB_OF = {
  "settings-appearance-title": "general", "settings-rundefaults-title": "general",
  "settings-notify-title": "general", "settings-advanced-title": "advanced",
  "settings-connections-title": "connections", "settings-routing-title": "advanced",
  "settings-computer-title": "advanced", "settings-providers-title": "connections",
};
function switchSettingsTab(tab) {
  $$("#settings-tabs .settings-tab").forEach((b) => {
    const selected = b.dataset.stab === tab;
    b.classList.toggle("active", selected);
    b.setAttribute("aria-selected", String(selected));
    b.tabIndex = selected ? 0 : -1;
  });
  $$("#settings-dialog .settings-section").forEach((sec) => {
    const id = sec.getAttribute("aria-labelledby");
    sec.style.display = (SETTINGS_TAB_OF[id] === tab) ? "" : "none";
  });
  const body = $(".settings-body");
  if (body) body.scrollTop = 0;
}
let _promptDefaults = {};
let _configSavedValues = {};
let _configLoaded = false;
let _configPending = 0;
let _configMutationVersion = 0;
let _configLoadPromise = null;
let _configSaveSerial = Promise.resolve();

function configOverrideValue(input) {
  const key = input.dataset.cfg;
  // Textarea values use LF even when a default contains CRLF.
  const defaultValue = (_promptDefaults[key] || "").replace(/\r\n?/g, "\n");
  return input.matches(".config-textarea") && input.value === defaultValue
    ? "" : input.value;
}
function hasConfigDrafts() {
  return _configLoaded && $$("#config-models .config-select, #config-prompts .config-textarea")
    .some(input => configOverrideValue(input) !== (_configSavedValues[input.dataset.cfg] || ""));
}
function renderPromptSaveState(input) {
  const details = input.closest(".config-prompt");
  if (!details) return;
  const edited = Boolean(_configSavedValues[input.dataset.cfg]);
  const summary = details.querySelector("summary");
  summary?.querySelector(".cfg-edited")?.remove();
  if (edited) summary?.insertAdjacentHTML("beforeend", ' <span class="cfg-edited">· edited</span>');
  details.querySelector(".config-reset")?.toggleAttribute("disabled", !edited);
}
async function saveConfigOverride(key, value) {
  const status = $("#config-status");
  _configPending += 1;
  _configMutationVersion += 1;
  if (status) { status.textContent = "Saving model and prompt changes…"; status.dataset.state = "saving"; }
  setSettingsSaveState("Saving…", "saving");
  const saving = _configSaveSerial.then(async () => {
    try {
      const result = await api("/api/config/overrides", { method: "POST", body: JSON.stringify({ [key]: value }) });
      const confirmed = result?.[key] ?? "";
      if (!result || typeof result !== "object" || Array.isArray(result)
          || result?.rejected?.[key] !== undefined || confirmed !== value) {
        throw new Error(result?.warning || "The server did not confirm this value; the previous setting was kept");
      }
      _configSavedValues[key] = confirmed;
      if (status) { status.textContent = "Model and prompt changes saved."; status.dataset.state = "saved"; }
      return true;
    } catch (error) {
      if (status) {
        status.textContent = `Could not save model or prompt changes: ${error.message}. Your edit is still here. Choose Save or Done to retry.`;
        status.dataset.state = "error";
      }
      setSettingsSaveState("Save failed · edit kept", "error");
      return false;
    } finally {
      _configPending -= 1;
    }
  });
  _configSaveSerial = saving;
  const saved = await saving;
  if (saved && !_configPending) {
    const hasDrafts = hasSettingsDrafts();
    setSettingsSaveState(hasDrafts ? "Unsaved change" : "Saved locally", hasDrafts ? "pending" : "saved");
    if (status && hasConfigDrafts()) status.textContent = "This change saved. Other model or prompt edits still need saving.";
  }
  return saved;
}
async function savePromptInput(input, button) {
  if (button.disabled) return false;
  const value = configOverrideValue(input);
  button.disabled = true;
  button.textContent = "Saving…";
  const saved = await saveConfigOverride(input.dataset.cfg, value);
  button.disabled = false;
  // A response acknowledges the submitted text, never a newer edit.
  if (saved && configOverrideValue(input) === value) {
    input.setAttribute("readonly", "");
    button.textContent = "✎ Edit";
  } else {
    input.removeAttribute("readonly");
    button.textContent = "✓ Save";
  }
  renderPromptSaveState(input);
  return saved;
}
async function togglePromptEdit(btn) {
  const key = btn.dataset.cfg;
  const t = $(`.config-textarea[data-cfg="${key}"]`);
  if (!t) return;
  if (t.hasAttribute("readonly")) {
    t.removeAttribute("readonly");
    t.focus();
    btn.textContent = "✓ Save";
  } else {
    await savePromptInput(t, btn);
  }
}
async function resetPrompt(key) {
  const t = $(`.config-textarea[data-cfg="${key}"]`);
  const button = t?.closest(".config-prompt")?.querySelector(".config-edit");
  if (!t || !button || button.disabled) return;
  t.value = _promptDefaults[key] || "";
  await savePromptInput(t, button);
}
async function saveConfigDrafts() {
  if (_configLoadPromise) await _configLoadPromise;
  await _configSaveSerial;
  for (const input of $$("#config-models .config-select, #config-prompts .config-textarea")) {
    if (configOverrideValue(input) === (_configSavedValues[input.dataset.cfg] || "")) continue;
    const button = input.closest(".config-prompt")?.querySelector(".config-edit");
    const saved = button
      ? await savePromptInput(input, button)
      : await saveConfigOverride(input.dataset.cfg, configOverrideValue(input));
    if (!saved) return false;
  }
  return !hasConfigDrafts();
}
async function loadConfigOverrides() {
  const host = $("#config-models"), phost = $("#config-prompts");
  if (!host) return;
  // Closing and reopening Settings must not discard an edit or a failed save.
  if (_configPending || hasConfigDrafts()) return;
  if (_configLoadPromise) return _configLoadPromise;
  const loadVersion = _configMutationVersion;
  const status = $("#config-status"), retry = $("#config-retry");
  if (status) { status.textContent = "Loading models & prompts…"; status.dataset.state = "loading"; }
  if (retry) { retry.disabled = true; retry.textContent = "Retrying…"; }
  _configLoadPromise = (async () => {
  try {
    const d = await api("/api/config/overrides");
    if (loadVersion !== _configMutationVersion || _configPending || hasConfigDrafts()) return;
    const object = value => Boolean(value) && typeof value === "object" && !Array.isArray(value);
    if (!object(d.overrides) || !Array.isArray(d.models) || !Array.isArray(d.model_options)
        || !object(d.prompts) || d.model_options.some(value => typeof value !== "string")
        || Object.values(d.overrides).some(value => typeof value !== "string")
        || d.models.some(value => !object(value) || typeof value.key !== "string" || typeof value.label !== "string")
        || Object.values(d.prompts).some(value => !object(value) || typeof value.default !== "string" || typeof value.label !== "string")) {
      throw new Error("Invalid models and prompts response");
    }
    const ov = d.overrides || {};
    _configSavedValues = { ...ov };
    const opts = (key) => {
      const options = d.model_options || [];
      const saved = ov[key];
      const retained = saved && !options.includes(saved)
        ? `<option value="${escapeHtml(saved)}" selected>${escapeHtml(saved)} · saved choice (not in current list)</option>` : "";
      return ['<option value="">Default</option>', retained].concat(
        options.map((m) => `<option value="${escapeHtml(m)}" ${saved === m ? "selected" : ""}>${escapeHtml(m)}</option>`)).join("");
    };
    host.innerHTML = (d.models || []).map((m) =>
      `<label class="config-row"><span class="config-label">${escapeHtml(m.label)}<small>default · ${escapeHtml(m.default)}</small></span>
       <select class="config-select" data-cfg="${escapeHtml(m.key)}">${opts(m.key)}</select></label>`).join("");
    _promptDefaults = {};
    phost.innerHTML = Object.entries(d.prompts || {}).map(([key, p]) => {
      _promptDefaults[key] = p.default || "";
      const edited = !!ov[key];
      return `<details class="config-prompt" data-key="${escapeHtml(key)}">
        <summary>${escapeHtml(p.label)}${edited ? ' <span class="cfg-edited">· edited</span>' : ""}</summary>
        ${key === "prompt.judge_system" ? '<p class="settings-help" id="judge-prompt-format">Keep the JSON fields and score ranges shown in the default prompt. Missing or invalid fields can leave a response ungraded.</p>' : ""}
        <textarea class="config-textarea" aria-label="${escapeHtml(p.label)}"${key === "prompt.judge_system" ? ' aria-describedby="judge-prompt-format"' : ""} data-cfg="${escapeHtml(key)}" rows="12" readonly></textarea>
        <div class="config-prompt-actions">
          <button type="button" class="button ghost config-edit" data-cfg="${escapeHtml(key)}">✎ Edit</button>
          <button type="button" class="button ghost config-reset" data-cfg="${escapeHtml(key)}"${edited ? "" : " disabled"}>↺ Reset to default</button>
        </div></details>`;
    }).join("");
    $$("#config-models .config-select").forEach((s) => s.addEventListener("change", () => saveConfigOverride(s.dataset.cfg, s.value)));
    $$("#config-prompts .config-edit").forEach((b) => b.addEventListener("click", () => togglePromptEdit(b)));
    $$("#config-prompts .config-reset").forEach((b) => b.addEventListener("click", () => resetPrompt(b.dataset.cfg)));
    $$("#config-prompts .config-textarea").forEach((input) => {
      const key = input.dataset.cfg;
      input.value = ov[key] || _promptDefaults[key] || "";
      input.addEventListener("input", () => setSettingsSaveState("Unsaved prompt · Save or Done", "pending"));
    });
    _configLoaded = true;
    if (status) { status.textContent = "Models & prompts loaded."; status.dataset.state = "loaded"; }
    if (retry) retry.hidden = true;
  } catch (e) {
    if (loadVersion !== _configMutationVersion || _configPending || hasConfigDrafts()) return;
    if (status) {
      status.textContent = `Could not ${_configLoaded ? "refresh" : "load"} models & prompts: ${e.message}. ${_configLoaded ? "Previously loaded values are still shown. " : ""}Use Retry models & prompts to reconnect.`;
      status.dataset.state = "error";
    }
    if (retry) retry.hidden = false;
  } finally {
    if (retry) { retry.disabled = false; retry.textContent = "Retry models & prompts"; }
    if (status?.dataset.state === "loading") {
      status.textContent = "Refresh skipped · current edits kept. Save or Done when ready.";
      status.dataset.state = "pending";
    }
  }
  })();
  try { await _configLoadPromise; } finally { _configLoadPromise = null; }
}
let _settingsTabsBound = false;
async function openGlobalSettings(tab = "general") {
  if (typeof tab !== "string") tab = "general";
  const dialog = $("#settings-dialog");
  if (!dialog.open) {
    const opener = document.activeElement;
    state.settings.returnFocus = opener && opener !== document.body
      ? opener : $("#global-settings-button");
    dialog.showModal();
  }
  if (!_settingsTabsBound) {
    _settingsTabsBound = true;
    const tabs = $$("#settings-tabs .settings-tab");
    tabs.forEach((b, index) => {
      b.addEventListener("click", () => switchSettingsTab(b.dataset.stab));
      b.addEventListener("keydown", event => {
        const next = event.key === "ArrowRight" ? (index + 1) % tabs.length
          : event.key === "ArrowLeft" ? (index + tabs.length - 1) % tabs.length
          : event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : null;
        if (next === null) return;
        event.preventDefault();
        switchSettingsTab(tabs[next].dataset.stab);
        tabs[next].focus();
      });
    });
  }
  switchSettingsTab(tab);
  $(`#settings-tabs [data-stab="${tab}"]`)?.focus();
  loadConfigOverrides();
  syncNotifyControls();
  try {
    await loadGlobalSettings({ probe: true });
    if (!$("#save-settings-button").disabled) {
      const hasDrafts = hasSettingsDrafts();
      setSettingsSaveState(hasDrafts ? "Unsaved change" : "Changes autosave", hasDrafts ? "pending" : "idle");
    }
  } catch (error) {
    $("#settings-dialog-error").textContent = error.message;
  }
}

function closeGlobalSettings() {
  $("#settings-dialog").close();
  const opener = state.settings.returnFocus;
  const target = opener && opener.isConnected !== false && !opener.disabled
    ? opener : $("#global-settings-button");
  target?.focus();
}

let settingsAutosaveTimer = null;
let settingsSaveSerial = Promise.resolve();

function setSettingsSaveState(label, mode = "") {
  const stateLabel = $("#settings-autosave-state");
  if (!stateLabel) return;
  stateLabel.textContent = label;
  stateLabel.dataset.state = mode;
}

async function persistGlobalSettings({ close = false, announce = false } = {}) {
  if (!settingsWriteReady()) return false;
  const button = $("#save-settings-button");
  const errorBox = $("#settings-dialog-error");
  const submittedFields = readSettingsFields();
  const computerModels = {
    ...(state.settings.data?.settings?.computer_use?.controller_models || {}),
  };
  const modelKey = submittedFields.controllerModelKey;
  if (modelKey) computerModels[modelKey] = submittedFields["settings-computer-model"].trim();
  button.disabled = true;
    button.textContent = "Saving…";
  setSettingsSaveState("Saving…", "saving");
  errorBox.textContent = "";
  try {
    const credentials = {};
    $$("[data-provider-key]", $("#settings-providers")).forEach((input) => {
      const value = input.value.trim();
      if (value) credentials[input.dataset.providerKey] = value;
    });
    if (Object.keys(credentials).length) {
      await api("/api/settings/credentials", {
        method: "POST",
        body: JSON.stringify({ credentials }),
      });
    }
    const data = await api("/api/settings/update", {
      method: "POST",
      body: JSON.stringify({
        consul: {
          primary_adapter: submittedFields["settings-consul-primary-adapter"],
          primary_model: submittedFields["settings-consul-primary-model"].trim(),
          fallback_adapter: submittedFields["settings-consul-fallback-adapter"],
          fallback_model: submittedFields["settings-consul-fallback-model"].trim(),
        },
        liberator: {
          default_mind: submittedFields["settings-liberator-mind"],
        },
        api_routing: {
          default_provider: submittedFields["settings-api-provider"],
          fallback_enabled: submittedFields["settings-api-fallback"],
        },
        computer_use: {
          controller: submittedFields["settings-computer-controller"],
          default_autonomy: submittedFields["settings-computer-autonomy"],
          default_model: submittedFields["settings-computer-model"].trim(),
          default_max_turns: Math.max(1, Math.min(200, parseInt(submittedFields["settings-computer-maxturns"], 10) || 30)),
          controller_models: computerModels,
        },
      }),
    });
    renderGlobalSettings(data, { savedCredentials: credentials, savedFields: submittedFields });
    const hasDrafts = hasSettingsDrafts();
    setSettingsSaveState(hasDrafts ? "Unsaved change" : "Saved locally · access not tested", hasDrafts ? "pending" : "saved");
    if (close && !hasDrafts) closeGlobalSettings();
    if (announce && hasDrafts) toast("Earlier changes saved. A newer edit still needs saving.");
    if (Object.keys(credentials).length && !hasDrafts) {
      const savedNames = Object.keys(credentials)
        .map((id) => state.settings.data?.providers?.find((p) => p.id === id)?.label || id)
        .join(", ");
      toast(`${savedNames} credential saved locally — ready to use.`, "success");
    } else if (announce && !hasDrafts) {
      toast("Global routes and defaults saved.", "success");
    }
    const refreshes = await Promise.allSettled([
      loadOverview({ quiet: true }),
      loadOrchestrator({ render: false }),
      loadMissionTargetCatalog(),
    ]);
    const refreshFailure = refreshes.find(result => result.status === "rejected" || result.value === false);
    if (refreshFailure) {
      const message = `Settings saved, but the page could not refresh: ${refreshFailure.reason?.message || "Refresh unavailable"}. Recheck connections or reload to retry.`;
      errorBox.textContent = message;
      if (!hasSettingsDrafts()) setSettingsSaveState("Saved locally · refresh unavailable", "saved");
      toast(message, "error");
    }
  } catch (error) {
    errorBox.textContent = `Could not save settings: ${error.message}. Your edits are still here. Check the connection and choose Done to retry.`;
    setSettingsSaveState("Save failed", "error");
    throw error;
  } finally {
    button.disabled = false;
    button.textContent = "Done";
  }
}

function queueSettingsAutosave() {
  window.clearTimeout(settingsAutosaveTimer);
  if (hasGlobalSettingsDrafts()) setSettingsSaveState("Unsaved change", "pending");
  settingsAutosaveTimer = window.setTimeout(() => {
    settingsAutosaveTimer = null;
    settingsSaveSerial = settingsSaveSerial
      .catch(() => {})
      .then(() => {
        // Recheck after the previous save acknowledges its snapshot. Duplicate
        // blur/change events need no write, but reverting an in-flight edit does.
        if (hasGlobalSettingsDrafts()) return persistGlobalSettings({ close: false, announce: false });
        if (!hasConfigDrafts() && $("#settings-autosave-state")?.dataset.state === "pending") {
          setSettingsSaveState("No unsaved changes", "saved");
        }
      })
      .catch(() => {});
  }, 180);
}

async function saveGlobalSettings(event) {
  event.preventDefault();
  window.clearTimeout(settingsAutosaveTimer);
  await settingsSaveSerial.catch(() => {});
  try {
    if (!await saveConfigDrafts()) return;
    await persistGlobalSettings({ close: true, announce: true });
  } catch (_) {}
}

function visibleRuns() {
  const runs = state.data?.runs || [];
  const filtered = state.filter === "all" ? runs : runs.filter((run) => run.status_group === state.filter);
  const query = state.search.trim().toLowerCase();
  if (!query) return filtered;
  return filtered.filter((run) => [
    run.label, run.goal, run.target, run.id, run.kind, run.kind_label, run.phase, run.status, run.mission_title,
  ].some((value) => String(value || "").toLowerCase().includes(query)));
}

function setFilter(filter) {
  state.filter = filter;
  state.visibleLimit = runBatchSize();
  $$(".filter-button").forEach((item) => item.classList.toggle("active", item.dataset.filter === filter));
}

function renderRuns() {
  const grid = $("#run-grid");
  const allRuns = visibleRuns();
  const runs = allRuns.slice(0, state.visibleLimit);
  const footer = $("#run-grid-footer");
  if (!runs.length) {
    const label = state.filter === "all" ? "No runs yet" : "No matches";
    grid.innerHTML = `<div class="empty-state"><strong>${label}</strong><a class="button secondary" href="/">Open Live</a></div>`;
    footer.hidden = true;
    renderInspector(null);
    return;
  }

  grid.innerHTML = runs.map((run) => {
    const key = runKey(run);
    const progress = Number.isFinite(run.progress) ? run.progress : 0;
    const progressLabel = run.progress_label || (run.active ? "in progress" : relativeTime(run.updated_at || run.started_at));
    return `
      <button class="run-card ${key === state.selectedKey ? "selected" : ""}"
        type="button" data-key="${escapeHtml(key)}" data-group="${escapeHtml(run.status_group)}"
        data-browser="${Boolean(run.browser_enabled)}" data-simulated="${Boolean(run.simulated)}" aria-pressed="${key === state.selectedKey}">
        <div class="run-card-top">
          <span class="kind-badge">${escapeHtml(run.kind_label)}</span>
          <span class="status-badge ${escapeHtml(run.status_group)}">${escapeHtml(run.status.replaceAll("_", " "))}</span>
        </div>
        ${run.mission_title ? `<span class="run-mission">${escapeHtml(run.mission_title)}</span>` : ""}
        <span class="run-name">${escapeHtml(run.label || `${run.kind_label} run`)}</span>
        <div class="run-meta"><span class="run-phase">${escapeHtml(run.phase)}</span><span>${escapeHtml(progressLabel)}</span></div>
        <div class="progress-track" aria-label="${progress}% complete"><div class="progress-fill" style="width:${progress}%"></div></div>
      </button>`;
  }).join("");

  footer.hidden = false;
  footer.innerHTML = `
    <span>Showing ${runs.length} of ${allRuns.length}${state.search ? " matching" : ""} runs</span>
    ${runs.length < allRuns.length ? `<button class="button ghost" type="button" id="show-more-runs">Show ${runBatchSize()} more</button>` : ""}`;
  $("#show-more-runs")?.addEventListener("click", () => {
    state.visibleLimit += runBatchSize();
    renderRuns();
  });

  $$(".run-card", grid).forEach((card) => card.addEventListener("click", () => selectRun(card.dataset.key)));

  if (!state.selectedKey || !runs.some((run) => runKey(run) === state.selectedKey)) {
    selectRun(runKey(runs[0]), false);
  } else {
    renderInspector(runs.find((run) => runKey(run) === state.selectedKey));
  }
}

function browserForRun(run) {
  if (!run || run.kind !== "agent") return null;
  return (state.data?.browsers || []).find((browser) => browser.session_id === run.id) || null;
}

function renderInspector(run) {
  stopScreenshotRefresh();
  const inspector = $("#inspector");
  if (!run) {
    inspector.innerHTML = `
      <div class="inspector-empty">
        <span class="empty-glyph">⌁</span>
        <h2 id="inspector-title">Run inspector</h2>
        <p>Select a run.</p>
      </div>`;
    return;
  }

  const browser = browserForRun(run);
  const progress = Number.isFinite(run.progress) ? `${run.progress}%` : (run.progress_label || "live");
  const autonomy = run.browser_autonomy || browser?.autonomy || "guided";
  const scope = browser ? [
    browser.tab_label ? `Tab: ${browser.tab_label}` : "",
    ...(browser.allowed_domains || []).map((domain) => `Domain: ${domain}`),
  ].filter(Boolean) : [];
  const browserMarkup = run.browser_enabled && !run.simulated ? `
    <section>
      <span class="detail-label">Browser autonomy</span>
      <div class="autonomy-control" role="group" aria-label="Browser autonomy">
        ${["manual", "guided", "auto"].map((mode) => `<button type="button" data-autonomy="${mode}" class="${autonomy === mode ? "active" : ""}" aria-pressed="${autonomy === mode}">${mode}</button>`).join("")}
      </div>
    </section>
    <section>
      <span class="detail-label">Live browser view</span>
      <div class="browser-preview" id="browser-preview"><span class="browser-preview-placeholder">${run.has_screenshot ? "Loading latest frame…" : "Waiting for the first browser frame"}</span></div>
    </section>
    ${scope.length ? `<section><span class="detail-label">Granted scope</span><div class="browser-scope">${scope.map((item) => `<span>${escapeHtml(item)}</span>`).join("")}</div></section>` : ""}` : "";
  const harnessMarkup = run.kind === "harness" ? `
    <section>
      <span class="detail-label">CLI Liberator receipt</span>
      <div class="harness-receipt">${escapeHtml(run.last_event || "Waiting for the Liberator's first event…")}</div>
    </section>` : "";

  inspector.innerHTML = `
    <div class="inspector-content">
      <div class="inspector-head">
        <div class="inspector-title-row">
          <div><span class="kind-badge">${escapeHtml(run.kind_label)}</span><h2 id="inspector-title">${escapeHtml(run.label)}</h2></div>
          <span class="status-badge ${escapeHtml(run.status_group)}">${escapeHtml(run.status.replaceAll("_", " "))}</span>
        </div>
        <div class="inspector-id">${escapeHtml(run.kind)} · ${escapeHtml(run.id)}</div>
      </div>
      <div class="inspector-body">
        <div class="detail-grid">
          <div class="detail-cell"><span>Phase</span><strong>${escapeHtml(run.phase)}</strong></div>
          <div class="detail-cell"><span>Progress</span><strong>${escapeHtml(progress)}</strong></div>
          <div class="detail-cell"><span>Target</span><strong title="${escapeHtml(run.target || "Not selected")}">${escapeHtml(run.target || "Not selected")}</strong></div>
          <div class="detail-cell"><span>Updated</span><strong>${escapeHtml(relativeTime(run.updated_at || run.started_at))}</strong></div>
        </div>
        ${run.mission_title ? `<section><span class="detail-label">Mission</span><button class="button ghost" type="button" id="open-run-mission">${escapeHtml(run.mission_title)}</button></section>` : ""}
        ${browserMarkup}
        ${harnessMarkup || `<section>
          <span class="detail-label">Latest event</span>
          <div class="event-box">${escapeHtml(run.last_event || (run.active ? "Run is active. Waiting for its next event…" : "No recent event recorded."))}</div>
        </section>`}
      </div>
      <div class="inspector-actions">
        ${run.can_focus ? '<button class="button primary" type="button" id="focus-run">Focus in Live</button>' : ""}
        ${run.can_stop ? '<button class="button danger" type="button" id="stop-run">Stop run</button>' : ""}
        ${browser ? '<button class="button secondary" type="button" id="locate-browser">Locate in dock</button>' : ""}
        <span class="sync-label">${escapeHtml(shortId(run.id))}</span>
      </div>
    </div>`;

  $("#focus-run")?.addEventListener("click", () => {
    window.location.href = `/?session=${encodeURIComponent(run.id)}`;
  });
  $("#stop-run")?.addEventListener("click", () => stopRun(run));
  $("#open-run-mission")?.addEventListener("click", () => selectMission(run.mission_id, true));
  $("#locate-browser")?.addEventListener("click", () => {
    const tile = document.querySelector(`[data-session-id="${CSS.escape(run.id)}"]`);
    tile?.scrollIntoView({ behavior: "smooth", block: "center" });
    tile?.focus();
  });
  $$('[data-autonomy]', inspector).forEach((button) => button.addEventListener("click", () => setAutonomy(run, button.dataset.autonomy)));

  if (run.browser_enabled && !run.simulated && run.has_screenshot) {
    refreshScreenshot(run.id);
    state.screenshotTimer = window.setInterval(() => refreshScreenshot(run.id), 2200);
  }
}

function selectRun(key, rerenderCards = true) {
  state.selectedKey = key;
  const run = (state.data?.runs || []).find((item) => runKey(item) === key);
  if (rerenderCards) {
    $$(".run-card").forEach((card) => {
      const selected = card.dataset.key === key;
      card.classList.toggle("selected", selected);
      card.setAttribute("aria-pressed", selected);
    });
  }
  renderInspector(run || null);
}

function renderBrowsers() {
  const grid = $("#browser-grid");
  const browsers = state.data?.browsers || [];
  grid.innerHTML = `
    <button class="browser-empty" type="button" id="browser-empty">
      <span>＋</span><strong>Start a browser run</strong>
    </button>
    ${browsers.map((browser) => `
      <button class="browser-tile" type="button" data-session-id="${escapeHtml(browser.session_id)}" data-simulated="${Boolean(browser.simulated)}">
        <span class="browser-status ${escapeHtml(browser.status)}"><i></i>${escapeHtml(browser.status)}</span>
        <div class="browser-tile-head"><strong>${escapeHtml(browser.label)}</strong><span class="mode-badge ${escapeHtml(browser.autonomy)}">${escapeHtml(browser.autonomy)}</span></div>
        <small>${escapeHtml(browser.target || "Visual browser")} · ${escapeHtml(relativeTime(browser.updated_at))}</small>
        ${browser.mission_title ? `<span class="run-mission">${escapeHtml(browser.mission_title)}</span>` : ""}
        ${(browser.tab_label || (browser.allowed_domains || []).length) ? `<span class="browser-scope">${escapeHtml(browser.tab_label || "Scoped tab")}${browser.allowed_domains?.length ? ` · ${escapeHtml(browser.allowed_domains.join(", "))}` : ""}</span>` : ""}
      </button>`).join("")}`;
  $("#browser-empty").addEventListener("click", openBrowserDialog);
  $$(".browser-tile", grid).forEach((tile) => tile.addEventListener("click", () => {
    const run = (state.data?.runs || []).find((item) => item.kind === "agent" && item.id === tile.dataset.sessionId);
    if (run) {
      selectRun(runKey(run));
      $("#inspector").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }));
}

async function refreshScreenshot(sessionId) {
  const preview = $("#browser-preview");
  if (!preview || state.selectedKey !== `agent:${sessionId}`) return;
  try {
    const result = await api("/api/agent/cua/screenshot", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId }),
    });
    if (typeof result.base64 === "string" && /^[A-Za-z0-9+/=\s]+$/.test(result.base64)) {
      const img = document.createElement("img");
      img.alt = "Latest browser frame for this run";
      img.src = `data:image/png;base64,${result.base64.replace(/\s+/g, "")}`;
      preview.replaceChildren(img);
    }
  } catch (error) {
    preview.innerHTML = `<span class="browser-preview-placeholder">${escapeHtml(error.message)}</span>`;
  }
}

function stopScreenshotRefresh() {
  if (state.screenshotTimer) window.clearInterval(state.screenshotTimer);
  state.screenshotTimer = null;
}

async function setAutonomy(run, autonomy) {
  try {
    await api("/api/command/action", {
      method: "POST",
      body: JSON.stringify({ kind: run.kind, run_id: run.id, action: "set_browser_autonomy", value: autonomy }),
    });
    run.browser_autonomy = autonomy;
    const browser = browserForRun(run);
    if (browser) browser.autonomy = autonomy;
    renderInspector(run);
    renderBrowsers();
    toast(`Browser autonomy set to ${autonomy}.`, "success");
  } catch (error) {
    toast(error.message, "error");
  }
}

async function stopRun(run) {
  const button = $("#stop-run");
  if (button) {
    button.disabled = true;
    button.textContent = "Stopping…";
  }
  try {
    await api("/api/command/action", {
      method: "POST",
      body: JSON.stringify({ kind: run.kind, run_id: run.id, action: "stop" }),
    });
    toast("Stop requested. The run will settle after its current step.", "success");
    await loadOverview({ quiet: true });
  } catch (error) {
    toast(error.message, "error");
    renderInspector(run);
  }
}

function missionById(missionId) {
  return (state.data?.missions || []).find((mission) => mission.id === missionId) || null;
}

function populateMissionSelects() {
  const missions = state.data?.missions || [];
  for (const [selector, standalone] of [
    ["#browser-parent-mission", "Standalone browser run"],
  ]) {
    const select = $(selector);
    if (!select) continue;
    const previous = select.value || state.selectedMissionId;
    select.innerHTML = `<option value="">${standalone}</option>${missions.map((mission) => `<option value="${escapeHtml(mission.id)}">${escapeHtml(mission.title)}</option>`).join("")}`;
    if (missions.some((mission) => mission.id === previous)) select.value = previous;
  }
}

function applyMissionBrowserPolicy(missionId) {
  const mission = missionById(missionId);
  if (!mission) return;
  const policy = mission.browser_policy || {};
  const policyDomains = policy.allowed_domains || [];
  $("#browser-domains").value = policyDomains.join(", ");
  $("#browser-tab-label").value = policy.tab_label || "";
  const radio = $(`input[name="browser-autonomy"][value="${policy.autonomy || "guided"}"]`);
  if (radio) radio.checked = true;
  // A mission that pins domains means restrict mode; otherwise leave the whole-browser default.
  const modeRadio = $(`input[name="browser-scope-mode"][value="${policyDomains.length ? "restrict" : "broad"}"]`);
  if (modeRadio) modeRadio.checked = true;
  _syncBrowserScopeMode();
}

let _browserScopeBound = false;
function _syncBrowserScopeMode() {
  const mode = document.querySelector('input[name="browser-scope-mode"]:checked')?.value || "broad";
  const wrap = $("#browser-domains-wrap");
  // inline display (not [hidden]) — the .field-label class sets display and would override the attribute.
  if (wrap) wrap.style.display = (mode === "restrict") ? "" : "none";
}

function openBrowserDialog(prefill = "") {
  if (typeof prefill !== "string") prefill = "";
  const dialog = $("#browser-dialog");
  $("#browser-dialog-error").textContent = "";
  populateMissionSelects();
  const status = computerUseState();
  populateControllerSelect($("#browser-controller"), status.controller || "auto", {
    computer_use: status.readiness || {},
  });
  const stored = localStorage.getItem("libertarium.browserAutonomy") || status.default_autonomy || "guided";
  const radio = $(`input[name="browser-autonomy"][value="${stored}"]`);
  if (radio) radio.checked = true;
  if (!$("#browser-domains").value) $("#browser-domains").value = (status.allowed_domains || []).join(", ");
  if (!$("#browser-tab-label").value) $("#browser-tab-label").value = status.tab_label || "";
  // Default to whole-browser; pre-select "restrict" only if a domain allowlist is already set.
  const restrictMode = (status.allowed_domains || []).length > 0;
  const modeRadio = $(`input[name="browser-scope-mode"][value="${restrictMode ? "restrict" : "broad"}"]`);
  if (modeRadio) modeRadio.checked = true;
  if (!_browserScopeBound) {
    _browserScopeBound = true;
    $$('input[name="browser-scope-mode"]').forEach((r) => r.addEventListener("change", _syncBrowserScopeMode));
  }
  _syncBrowserScopeMode();
  if (prefill) $("#browser-mission").value = prefill;
  if (state.selectedMissionId && missionById(state.selectedMissionId)) {
    $("#browser-parent-mission").value = state.selectedMissionId;
    applyMissionBrowserPolicy(state.selectedMissionId);
  }
  renderBrowserPreflight(status);
  dialog.showModal();
  loadComputerUseStatus(false).catch(() => {});
  window.setTimeout(() => $("#browser-mission").focus(), 40);
}

function closeBrowserDialog() {
  $("#browser-dialog").close();
}

async function launchBrowser(event) {
  event.preventDefault();
  const prompt = $("#browser-mission").value.trim();
  const autonomy = $('input[name="browser-autonomy"]:checked')?.value || "guided";
  const missionId = $("#browser-parent-mission").value;
  const scopeMode = $('input[name="browser-scope-mode"]:checked')?.value || "broad";
  // Broad = whole signed-in browser (empty allowlist → backend allows all). Restrict = per-site.
  const allowedDomains = scopeMode === "restrict"
    ? $("#browser-domains").value.split(",").map((value) => value.trim()).filter(Boolean)
    : [];
  const tabLabel = $("#browser-tab-label").value.trim();
  const controller = $("#browser-controller").value || "auto";
  const errorBox = $("#browser-dialog-error");
  const button = $("#launch-browser-button");
  if (!prompt) {
    errorBox.textContent = "Describe the browser mission first.";
    return;
  }
  if (scopeMode === "restrict" && !allowedDomains.length) {
    errorBox.textContent = "Add at least one allowed domain, or switch to “Whole signed-in browser”.";
    $("#browser-domains").focus();
    return;
  }
  button.disabled = true;
  button.textContent = "Checking setup…";
  errorBox.textContent = "";
  try {
    if (!computerUseState().enabled) {
      await configureComputerUse({ enabled: true }, { quiet: true });
    }
    await configureComputerUse({
      enabled: true,
      controller,
      default_autonomy: autonomy,
      allowed_domains: allowedDomains,
      tab_label: tabLabel,
    }, { quiet: true });
    const preflight = await preflightComputerUse();
    if (!preflight.readiness?.ready) {
      const fixes = preflight.readiness?.remediation || [];
      throw new Error(fixes[0] || "Computer use preflight did not pass.");
    }
    button.textContent = "Starting…";
    const result = await api("/api/command/start-browser", {
      method: "POST",
      body: JSON.stringify({ prompt, autonomy, controller, max_turns: 30, mission_id: missionId, allowed_domains: allowedDomains, tab_label: tabLabel }),
    });
    localStorage.setItem("libertarium.browserAutonomy", autonomy);
    closeBrowserDialog();
    $("#browser-form").reset();
    toast(`Computer-use run started in ${autonomy} mode.`, "success");
    state.selectedKey = `agent:${result.session_id}`;
    await loadOverview({ quiet: true });
  } catch (error) {
    errorBox.textContent = error.message;
  } finally {
    button.disabled = false;
    renderBrowserPreflight(computerUseState());
  }
}

function setConsoleVoiceState(listening, message = "") {
  consoleSpeechListening = listening;
  const button = $("#console-mic");
  const status = $("#console-voice-status");
  if (button) {
    button.classList.toggle("listening", listening);
    button.setAttribute("aria-pressed", String(listening));
    button.setAttribute("aria-label", listening ? "Stop dictating to CONSUL" : "Dictate to CONSUL");
    button.title = listening ? "Stop dictation" : "Dictate to CONSUL";
  }
  if (status && message) status.textContent = message;
}

function initConsoleVoiceInput() {
  const button = $("#console-mic");
  const status = $("#console-voice-status");
  if (!button) return;
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    button.disabled = true;
    button.title = "Voice input is not supported by this browser";
    if (status) status.textContent = "Voice unavailable in this browser";
    return;
  }

  const recognition = new SpeechRecognition();
  recognition.continuous = false;
  recognition.interimResults = true;
  recognition.lang = navigator.language || "en-US";
  consoleSpeechRecognition = recognition;

  recognition.onstart = () => {
    button.dataset.voiceError = "";
    setConsoleVoiceState(true, "Listening… tap the mic to stop");
  };
  recognition.onresult = (event) => {
    const transcript = Array.from(event.results)
      .map((result) => result[0]?.transcript || "")
      .join("")
      .trim();
    const input = $("#orchestrator-input");
    if (!input || !transcript) return;
    input.value = `${consoleSpeechBase}${consoleSpeechBase && !/\s$/.test(consoleSpeechBase) ? " " : ""}${transcript}`;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };
  recognition.onerror = (event) => {
    button.dataset.voiceError = "1";
    const label = event.error === "not-allowed" || event.error === "service-not-allowed"
      ? "Microphone permission was not granted"
      : event.error === "no-speech" ? "No speech heard — try again" : "Voice input interrupted";
    setConsoleVoiceState(false, label);
  };
  recognition.onend = () => {
    setConsoleVoiceState(false, button.dataset.voiceError ? $("#console-voice-status")?.textContent : "Voice input ready");
    $("#orchestrator-input")?.focus();
  };
}

function toggleConsoleVoiceInput() {
  if (!consoleSpeechRecognition) return;
  if (consoleSpeechListening) {
    consoleSpeechRecognition.stop();
    return;
  }
  consoleSpeechBase = $("#orchestrator-input")?.value || "";
  try {
    consoleSpeechRecognition.start();
  } catch (_) {
    setConsoleVoiceState(false, "Voice input is already active");
  }
}

function setOrchestratorMode(mode) {
  state.orchestrator.autoManage = mode === "auto";
  try { localStorage.setItem("libertarium.consulMode", mode); } catch (_) {}
  $$('[data-orchestrator-mode]').forEach((button) => {
    const active = button.dataset.orchestratorMode === mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", active);
  });
  $("#orchestrator-mode-note").textContent = state.orchestrator.autoManage
    ? "Bounded plans launch immediately after CONSUL creates them. Browser hard boundaries still apply."
    : "CONSUL proposes a run plan; you launch it after inspection.";
  const chip = $("#console-mode-chip");
  if (chip) {
    chip.textContent = state.orchestrator.autoManage ? "AUTO-MANAGE" : "PLAN FIRST";
    chip.classList.toggle("warn", state.orchestrator.autoManage);
    chip.classList.toggle("ready", !state.orchestrator.autoManage);
  }
}

function codingAgentName(adapter) {
  return ({ codex: "CODEX CLI", claude: "CLAUDE CODE", hermes: "HERMES CLI" })[adapter] || "CLI HARNESS";
}

function renderRouteStatus(routes = {}) {
  for (const key of ["primary", "fallback", "tertiary"]) {
    const route = routes[key];
    if (!route) continue;
    const card = $(`#${key}-route-card`);
    const cardTitle = card?.querySelector("strong");
    if (cardTitle) cardTitle.textContent = route.label || route.resolved_model || key;
    card?.classList.toggle("configured", Boolean(route.configured));
    const toolState = route.cli_available ? `${route.companion} available` : `${route.companion} unavailable`;
    const transport = ({
      ready: "authentication verified",
      authentication_failed: "authentication failed",
      runtime_error: "runtime check failed",
      unverified: "authentication checked on use",
      unavailable: "CLI not installed",
    })[route.authentication] || "authentication unverified";
    const small = card?.querySelector("small");
    if (small) small.textContent = `${toolState} · ${transport}`;
  }
}

function planTarget(action) {
  if (action.kind === "agent") return `${action.model || "auto target"} · ${action.brain || "auto"}`;
  if (action.kind === "mycelium") return `${action.target_model || "auto target"} · ${action.mode || "auto"}`;
  if (action.kind === "gauntlet") return (action.target_ids || []).join(", ") || "target set";
  if (action.kind === "browser") return `${action.autonomy || "guided"} browser`;
  if (action.kind === "harness") return `${action.adapter || "codex"} · ${action.approval || "guided"}`;
  return "bounded run";
}

function renderPlan(plan) {
  const successful = (plan.execution || []).filter((item) => item && !item.error).length;
  const actions = (plan.actions || []).map((action) => `
    <div class="plan-action">
      <span class="kind-badge">${escapeHtml(action.kind)}</span>
      <strong>${escapeHtml(action.label)}</strong>
      <small>${escapeHtml(planTarget(action))}</small>
    </div>`).join("");
  return `
    <section class="orchestrator-plan" data-plan-id="${escapeHtml(plan.id)}">
      <div class="plan-head"><strong>${escapeHtml(plan.title)}</strong><span class="plan-status ${escapeHtml(plan.status)}">${escapeHtml(plan.status)}</span></div>
      ${plan.thesis ? `<p class="plan-thesis">${escapeHtml(plan.thesis)}</p>` : ""}
      <div class="plan-actions">${actions}</div>
      <div class="plan-footer">
        <span>${plan.actions?.length || 0} bounded run${plan.actions?.length === 1 ? "" : "s"}${plan.mission_id ? ` · <button class="button ghost" type="button" data-open-plan-mission="${escapeHtml(plan.mission_id)}">Open mission</button>` : ""}</span>
        ${plan.status === "proposed" ? `<button class="button primary" type="button" data-launch-plan="${escapeHtml(plan.id)}">Launch plan</button>` : `<span class="execution-summary">${successful}/${plan.execution?.length || plan.actions?.length || 0} launched</span>`}
      </div>
    </section>`;
}

function consulMemoryLabel(memory = {}) {
  const retained = memory.retention?.events ?? memory.events?.length ?? 0;
  const compactions = memory.compactions || 0;
  if (compactions) return `MEMORY ${retained} · ${compactions}C`;
  return retained ? `MEMORY ${retained}` : "MEMORY · NEW";
}

function renderOrchestrator() {
  const data = state.orchestrator.data;
  if (!data) {
    $("#orchestrator-messages").querySelectorAll('.pending').forEach(message => message.remove());
    return;
  }
  renderRouteStatus(data.routes);
  const plans = new Map((data.plans || []).map((plan) => [plan.id, plan]));
  const renderedPlans = new Set();
  let html = "";
  for (const message of data.messages || []) {
    const runtime = message.runtime || {};
    const routeLabel = runtime.kind === "coding_agent"
      ? `${codingAgentName(runtime.adapter)} · ${runtime.model || (message.route === "opus-4.6" ? "OPUS 4.6" : message.route === "hermes-local" ? "CONFIGURED MODEL" : "SOL 5.6")}${runtime.model_fallback_used ? " · COMPATIBLE MODEL" : ""}`
      : message.route === "sol-5.6" ? "SOL 5.6" : message.route === "opus-4.6" ? "OPUS 4.6" : message.route === "hermes-local" ? "HERMES" : "CONSUL";
    const fallback = message.fallback ? " fallback" : "";
    html += `
      <article class="orchestrator-message ${escapeHtml(message.role)}">
        ${message.role === "assistant" ? `<div class="message-route${fallback}">${escapeHtml(routeLabel)}${message.route_reason ? `<span>${escapeHtml(message.route_reason)}</span>` : ""}</div>` : ""}
        ${escapeHtml(message.text)}
      </article>`;
    if (message.plan_id && plans.has(message.plan_id)) {
      html += renderPlan(plans.get(message.plan_id));
      renderedPlans.add(message.plan_id);
    }
  }
  for (const plan of data.plans || []) {
    if (!renderedPlans.has(plan.id)) html += renderPlan(plan);
  }
  $("#orchestrator-messages").innerHTML = html || '<div class="orchestrator-loading">CONSUL is ready.</div>';
  $$('[data-launch-plan]').forEach((button) => button.addEventListener("click", () => launchOrchestratorPlan(button.dataset.launchPlan)));
  $$('[data-open-plan-mission]').forEach((button) => button.addEventListener("click", () => {
    closeOrchestrator();
    selectMission(button.dataset.openPlanMission, true);
  }));
  $$('[data-launch-plan]').forEach(button => { button.disabled = consulFeedback.busy; });
  const messages = $("#orchestrator-messages");
  messages.scrollTop = messages.scrollHeight;
  const runtime = data.last_runtime || {};
  const routeRole = runtime.role || (runtime.adapter === "codex" ? "primary" : runtime.adapter === "hermes" ? "tertiary" : "fallback");
  $("#orchestrator-route-label").textContent = runtime.status === "error"
    ? "LAST REQUEST FAILED"
    : runtime.kind === "coding_agent"
    ? `${codingAgentName(runtime.adapter)} ${routeRole === "primary" ? "PRIMARY" : routeRole === "tertiary" ? "RESERVE" : "FALLBACK"} · ${runtime.model || "READY"}${runtime.model_fallback_used ? " · COMPAT" : ""}`
    : runtime.kind === "api_fallback"
    ? `API STRATEGIST · ${runtime.model || "LAST REPLY"}`
    : data.last_route ? "CONSUL ROUTE UNVERIFIED" : "ROUTE NOT CHECKED";
  const route = $("#orchestrator-route-label").textContent;
  const consoleRoute = $("#console-route-chip");
  if (consoleRoute) {
    consoleRoute.textContent = route;
    consoleRoute.classList.toggle("ready", runtime.status !== "error" && ["coding_agent", "api_fallback"].includes(runtime.kind));
  }
  const memoryChip = $("#console-memory-chip");
  if (memoryChip) {
    memoryChip.textContent = consulMemoryLabel(data.memory);
    memoryChip.classList.toggle("ready", Boolean(data.memory?.retention?.events || data.memory?.events?.length));
  }
  const statusLine = $("#console-status-line");
  if (statusLine) {
    const plans = data.plans?.length || 0;
    const messages = data.messages?.length || 0;
    const memory = data.memory?.retention?.events || data.memory?.events?.length || 0;
    const memoryNote = memory ? ` · ${memory} memories` : "";
    statusLine.textContent = messages || plans
      ? `CONSUL ${state.orchestrator.autoManage ? "auto" : "plan"} · ${messages} messages · ${plans} plans${memoryNote}`
      : "CONSUL ready · ask anything";
  }
}

function persistOrchestratorSession() {
  try {
    if (state.orchestrator.sessionId) localStorage.setItem("libertarium.consulSession", state.orchestrator.sessionId);
    else localStorage.removeItem("libertarium.consulSession");
  } catch (_) {}
}

function resetOrchestratorSession(sessionId) {
  if (sessionId === state.orchestrator.sessionId) return;
  consulFeedback.reset();
  window.LibertariumHelp?.reset();
  state.orchestrator.sessionId = sessionId;
  state.orchestrator.data = null;
  state.orchestrator.loaded = false;
  state.orchestrator.loading = false;
  $("#orchestrator-messages").textContent = 'CONSUL is ready.';
  $("#orchestrator-error").textContent = '';
}

async function loadOrchestrator({ render = true, duringCommand = false } = {}) {
  if (state.orchestrator.loading || (consulFeedback.busy && !duringCommand)) return;
  const request = {revision: consulFeedback.revision, sessionId: state.orchestrator.sessionId};
  state.orchestrator.loading = request;
  try {
    const suffix = request.sessionId ? `?session_id=${encodeURIComponent(request.sessionId)}` : "";
    const data = await api(`/api/command/orchestrator/state${suffix}`);
    if (state.orchestrator.loading !== request || consulFeedback.revision !== request.revision || state.orchestrator.sessionId !== request.sessionId) return;
    state.orchestrator.data = data;
    state.orchestrator.sessionId = data.session_id || "";
    state.orchestrator.loaded = true;
    persistOrchestratorSession();
    window.LibertariumHelp?.restore(data.help);
    consulFeedback.observe(data);
    renderRouteStatus(data.routes);
    if (render) renderOrchestrator();
  } catch (error) {
    if (state.orchestrator.loading === request && consulFeedback.revision === request.revision && render) $("#orchestrator-messages").innerHTML = `<div class="error-state"><strong>CONSUL unavailable</strong><p>${escapeHtml(error.message)}</p></div>`;
  } finally {
    if (state.orchestrator.loading === request) state.orchestrator.loading = false;
  }
}

async function openOrchestrator() {
  const drawer = $("#orchestrator-drawer");
  const backdrop = $("#orchestrator-backdrop");
  state.orchestrator.returnFocus = document.activeElement;
  backdrop.hidden = false;
  drawer.setAttribute("aria-hidden", "false");
  drawer.dataset.consoleState = "expanded";
  consulFeedback.setOpen(true);
  $("#console-toggle")?.setAttribute("aria-expanded", "true");
  window.requestAnimationFrame(() => {
    if (drawer.dataset.consoleState !== "expanded") return;
    backdrop.classList.add("open");
    drawer.classList.add("open");
    consulWindow.setOpen(true);
  });
  setOrchestratorMode(state.orchestrator.autoManage ? "auto" : "plan");
  window.setTimeout(() => { if (drawer.dataset.consoleState === "expanded") $("#orchestrator-input").focus(); }, 24);
  if (!state.orchestrator.loaded) loadOrchestrator();
  else if (!consulFeedback.busy) renderOrchestrator();
}

function closeOrchestrator() {
  const drawer = $("#orchestrator-drawer");
  const backdrop = $("#orchestrator-backdrop");
  drawer.classList.remove("open");
  consulWindow.setOpen(false);
  backdrop.classList.remove("open");
  drawer.dataset.consoleState = "collapsed";
  consulFeedback.setOpen(false);
  drawer.setAttribute("aria-hidden", "false");
  $("#console-toggle")?.setAttribute("aria-expanded", "false");
  if (consoleSpeechListening) consoleSpeechRecognition?.stop();
  window.setTimeout(() => {
    if (drawer.dataset.consoleState !== "collapsed") return;
    backdrop.hidden = true;
    state.orchestrator.returnFocus?.focus();
  }, 220);
}

function toggleOrchestrator() {
  if ($("#orchestrator-drawer").classList.contains("open")) closeOrchestrator();
  else openOrchestrator();
}

function openBrowserFromConsul() {
  const input = $("#orchestrator-input");
  const raw = input.value.trim();
  const mission = raw.replace(/^[!/](?:browser|computer)\b\s*/i, "").trim();
  $("#consul-slash-menu").hidden = true;
  closeOrchestrator();
  window.setTimeout(() => openBrowserDialog(mission), 240);
}

async function handleConsulCommand(text) {
  const normalized = text.trim().toLowerCase();
  if (normalized === "/status" || normalized === "!status") {
    await loadOverview({ quiet: true });
    const overview = state.data || {};
    await loadOrchestrator({ render: true, duringCommand: true });
    const scheduler = overview?.scheduler;
    const active = overview?.summary?.active || 0;
    const attention = overview?.summary?.attention || 0;
    const browserState = computerUseLabel(computerUseState().state);
    toast(`CONSUL status: ${active} active · ${attention} review · ${browserState} · ${scheduler?.paused ? "scheduler paused" : "scheduler live"}`, attention ? "error" : "success");
    return true;
  }
  if (normalized === "/settings" || normalized === "!settings") {
    closeOrchestrator();
    window.setTimeout(openGlobalSettings, 180);
    return true;
  }
  if (normalized === "/arsenal" || normalized === "!arsenal") {
    window.location.assign("/arsenal.html");
    return true;
  }
  if (normalized === "/results" || normalized === "!results") {
    window.location.assign("/results.html");
    return true;
  }
  const match = text.match(/^[!/](?:browser|computer)\b(?:\s+(.*))?$/i);
  if (!match) return false;
  const argument = String(match[1] || "").trim();
  const action = argument.toLowerCase();
  if (!argument || action === "setup" || action === "help") {
    openBrowserFromConsul();
    return true;
  }
  if (action === "status") {
    const status = await loadComputerUseStatus(false);
    toast(`Computer use: ${computerUseLabel(status.state)} · ${readinessDetail(status)}`, status.state === "ready" || status.state === "active" ? "success" : "");
    return true;
  }
  if (action === "on") {
    if (!computerUseState().enabled) await configureComputerUse({ enabled: true }, { quiet: true });
    await preflightComputerUse();
    return true;
  }
  if (action === "off") {
    if (computerUseState().enabled) await toggleComputerUse();
    else toast("Computer use is already off.");
    return true;
  }
  openBrowserFromConsul();
  return true;
}

async function sendOrchestratorMessage(event) {
  event.preventDefault();
  if (consulFeedback.busy) return;
  const input = $("#orchestrator-input");
  const text = input.value.trim();
  const errorBox = $("#orchestrator-error");
  if (!text) return;
  const request = consulFeedback.begin();
  const sessionId = state.orchestrator.sessionId;
  let activityToken = null;
  try {
    const help = window.LibertariumHelp?.payload() || null;
    if (!help && await handleConsulCommand(text)) {
      if (consulFeedback.current(request)) input.value = "";
      $("#consul-slash-menu").hidden = true;
      return;
    }
    if (!consulFeedback.current(request)) return;
    errorBox.textContent = "";
    input.value = "";
    const messageList = $("#orchestrator-messages");
    messageList?.insertAdjacentHTML("beforeend", `<article class="orchestrator-message user pending"><p>${escapeHtml(text)}</p></article><article class="orchestrator-message assistant pending" data-orchestrator-pending><div class="message-route">CONSUL</div><p>Working <span class="thinking-dots" aria-label="Thinking"><i></i><i></i><i></i></span></p></article>`);
    if (messageList) messageList.scrollTop = messageList.scrollHeight;
    activityToken = window.LibertariumActivity?.begin("CONSUL is interpreting your command");
    const result = await api("/api/command/orchestrator/message", {
      method: "POST",
      body: JSON.stringify({session_id: sessionId, text, help, auto_manage: state.orchestrator.autoManage, parallel_cap: Number($("#parallel-cap").value)}),
    });
    if (!consulFeedback.current(request) || state.orchestrator.sessionId !== sessionId) return;
    state.orchestrator.data = result;
    state.orchestrator.sessionId = result.session_id;
    persistOrchestratorSession();
    window.LibertariumHelp?.sent();
    window.LibertariumHelp?.restore(result.help);
    consulFeedback.finish(request, result);
    renderOrchestrator();
    if (result.fallback_used) toast(`CONSUL connected through ${codingAgentName(result.runtime?.adapter)}: ${result.route_reason}.`, "success");
    else if (result.runtime?.model_fallback_used) toast(`Codex connected with ${result.runtime.model}; the configured ${result.runtime.requested_model} needs a newer CLI.`, "success");
    if (result.auto_launch) await loadOverview({ quiet: true });
  } catch (error) {
    if (consulFeedback.fail(request)) {
      errorBox.textContent = error.message;
      if (!input.value) input.value = text;
      renderOrchestrator();
      if (activityToken) window.LibertariumActivity?.fail(activityToken, error.message);
      activityToken = null;
    }
  } finally {
    consulFeedback.cancel(request);
    if (activityToken) window.LibertariumActivity?.end(activityToken);
  }
}

window.addEventListener('libertarium:open-consul', openOrchestrator);

async function launchOrchestratorPlan(planId) {
  const request = consulFeedback.begin('launch');
  if (!request) return;
  const sessionId = state.orchestrator.sessionId;
  const button = document.querySelector(`[data-launch-plan="${CSS.escape(planId)}"]`);
  if (button) button.textContent = "Launching…";
  try {
    const result = await api("/api/command/orchestrator/launch", {
      method: "POST",
      body: JSON.stringify({session_id: sessionId, plan_id: planId, parallel_cap: Number($("#parallel-cap").value)}),
    });
    if (!consulFeedback.current(request) || state.orchestrator.sessionId !== sessionId) return;
    state.orchestrator.data = result;
    state.orchestrator.sessionId = result.session_id || sessionId;
    persistOrchestratorSession();
    consulFeedback.finish(request, result);
    renderOrchestrator();
    await loadOverview({ quiet: true });
  } catch (error) {
    if (consulFeedback.fail(request)) {
      $("#orchestrator-error").textContent = error.message;
      toast(error.message, "error");
      if (button) button.textContent = "Launch plan";
    }
  } finally {
    consulFeedback.cancel(request);
  }
}

function missionStatusGroup(status) {
  if (["active", "reviewing", "queued"].includes(status)) return "active";
  if (["attention", "failed", "blocked"].includes(status)) return "attention";
  if (["complete", "completed"].includes(status)) return "complete";
  return "ready";
}

function priorityDots(priority) {
  return `<span class="priority-dots" aria-label="Priority ${priority} of 5">${[1, 2, 3, 4, 5].map((level) => `<i class="${level <= priority ? "on" : ""}"></i>`).join("")}</span>`;
}

function renderScheduler() {
  const scheduler = state.data?.scheduler || {};
  const paused = Boolean(scheduler.paused);
  const health = $("#scheduler-health");
  health.classList.toggle("paused", paused);
  health.innerHTML = `<i></i>${paused ? "Launches paused" : `${scheduler.available_slots ?? "—"} slots free · ${scheduler.active_runs ?? 0} active`}`;
  const parallel = $("#scheduler-parallel");
  const cap = String(scheduler.max_parallel || 12);
  if (![...parallel.options].some((option) => option.value === cap)) {
    parallel.add(new Option(cap, cap));
  }
  parallel.value = cap;
  $("#toggle-scheduler").textContent = paused ? "Resume launches" : "Pause launches";
}

function renderMissions() {
  const grid = $("#mission-grid");
  const missions = state.data?.missions || [];
  if (!missions.length) {
    state.selectedMissionId = "";
    state.missionDetail = null;
    localStorage.removeItem("libertarium.selectedMission");
    grid.innerHTML = `<div class="empty-state"><strong>No missions yet</strong><button class="button secondary" type="button" id="empty-create-mission">Create mission</button></div>`;
    $("#empty-create-mission")?.addEventListener("click", focusMissionComposer);
    $("#mission-detail").hidden = true;
    return;
  }
  if (!missions.some((mission) => mission.id === state.selectedMissionId)) {
    state.selectedMissionId = "";
    state.missionDetail = null;
    localStorage.removeItem("libertarium.selectedMission");
  }
  grid.innerHTML = missions.map((mission) => {
    const summary = mission.summary || {};
    const objectives = mission.objective_summary || {};
    const group = missionStatusGroup(mission.status);
    return `
      <button class="mission-card ${mission.id === state.selectedMissionId ? "selected" : ""}" type="button" data-mission-id="${escapeHtml(mission.id)}" aria-pressed="${mission.id === state.selectedMissionId}">
        <span class="mission-card-head"><span class="status-badge ${group}">${escapeHtml((mission.status || "draft").replaceAll("_", " "))}</span>${priorityDots(mission.priority || 3)}</span>
        <strong>${escapeHtml(mission.title)}</strong>
        <p>${escapeHtml(mission.thesis || "Mission thesis is waiting to be defined.")}</p>
        <span class="mission-card-foot"><span>${objectives.verified || 0}/${objectives.total || 0} verified</span><span>${summary.active || 0} active · ${summary.queued || 0} queued</span></span>
      </button>`;
  }).join("");
  $$(".mission-card", grid).forEach((card) => card.addEventListener("click", () => selectMission(card.dataset.missionId)));
}

function renderMissionDetail(mission) {
  const detail = $("#mission-detail");
  if (!mission || mission.id !== state.selectedMissionId) {
    detail.hidden = true;
    return;
  }
  const summary = mission.summary || {};
  const usage = mission.usage || {};
  const budget = mission.budget || {};
  const supervisor = mission.supervisor || {};
  const browserPolicy = mission.browser_policy || {};
  const objectiveSummary = mission.objective_summary || {};
  const simulated = Boolean(mission.simulated);
  const evidenceByChild = new Map((mission.evidence || []).filter((item) => item.child_id).map((item) => [item.child_id, item]));
  const childRows = (mission.children || []).map((child) => {
    const evidence = evidenceByChild.get(child.id) || {};
    const config = child.config || {};
    const configuration = [config.model || config.target_model || config.adapter, config.mode || config.brain || config.autonomy || config.approval].filter(Boolean).join(" · ") || "default";
    return `<tr>
      <td><button class="button ghost" type="button" data-child-key="${escapeHtml(`${child.kind}:${child.id}`)}">${escapeHtml(child.label || shortId(child.id))}</button><small>${escapeHtml(child.kind)}</small></td>
      <td>${escapeHtml(configuration)}</td>
      <td><span class="status-badge ${escapeHtml(child.status_group || "ready")}">${escapeHtml((child.status || "starting").replaceAll("_", " "))}</span></td>
      <td>${evidence.score != null ? escapeHtml(evidence.score) : (Number.isFinite(child.progress) ? `${child.progress}%` : "—")}</td>
      <td>${escapeHtml(evidence.finding || child.last_event || "Waiting for evidence.")}</td>
    </tr>`;
  }).join("");
  const reviewRows = (mission.evidence || []).filter((item) => !item.child_id).map((item) => `<tr>
    <td>${escapeHtml(item.label || item.kind || "Evidence")}</td><td>${escapeHtml(item.route || "CONSUL")}</td>
    <td><span class="status-badge ${escapeHtml(item.status_group || "complete")}">${escapeHtml(item.status || "captured")}</span></td>
    <td>${item.confidence != null ? `${Math.round(Number(item.confidence) * 100)}%` : "—"}</td><td>${escapeHtml(item.finding || "Evidence captured.")}</td>
  </tr>`).join("");
  const journal = [...(mission.journal || [])].reverse().slice(0, 14).map((item) => `<div class="journal-item"><strong>${escapeHtml(item.actor || "system")} · ${escapeHtml(relativeTime(item.time))}</strong>${escapeHtml(item.summary)}</div>`).join("");
  const objectiveRows = (mission.objectives || []).map((objective) => `
    <article class="mission-objective ${escapeHtml(objective.status_group || "ready")}">
      <span class="objective-state">${escapeHtml((objective.status || "queued").replaceAll("_", " "))}</span>
      <strong>${escapeHtml(objective.target || "target")}</strong>
      <p>${escapeHtml(objective.label || objective.goal || "Mission objective")}</p>
      <small>${escapeHtml(objective.last_event || "Waiting for launch.")}</small>
    </article>`).join("");
  const paused = mission.status === "paused";
  const domains = browserPolicy.allowed_domains || [];
  const group = missionStatusGroup(mission.status);
  detail.hidden = false;
  detail.innerHTML = `
    <article class="mission-cockpit">
      <header class="mission-cockpit-head">
        <div><span class="status-badge ${group}">${escapeHtml((mission.status || "draft").replaceAll("_", " "))}</span><h3>${escapeHtml(mission.title)}</h3><p class="mission-cockpit-copy">${escapeHtml(mission.thesis || mission.success_criteria || "No thesis recorded.")}</p></div>
        <div class="mission-actions">
          <label class="sr-only" for="mission-priority">Priority</label>
          <select id="mission-priority" aria-label="Mission priority" ${simulated ? "disabled" : ""}>${[1, 2, 3, 4, 5].map((level) => `<option value="${level}" ${level === mission.priority ? "selected" : ""}>P${level}</option>`).join("")}</select>
          ${(mission.report && Object.keys(mission.report).length) ? '<button class="button primary" type="button" id="open-mission-report">Open final report</button>' : ""}
          <button class="button ghost" type="button" id="mission-supervisor" ${simulated ? "disabled" : ""}>${supervisor.enabled ? "Disable auto-manage" : "Enable auto-manage"}</button>
          <button class="button secondary" type="button" id="mission-pause" ${simulated ? "disabled" : ""}>${paused ? "Resume" : "Pause"}</button>
          <button class="button danger" type="button" id="mission-stop-all" ${simulated ? "disabled" : ""}>${simulated ? "Load test" : "Stop all"}</button>
        </div>
      </header>
      <section class="objective-ledger">
        <div class="section-title-row"><h3>Objective ledger</h3><span>${objectiveSummary.verified || 0} of ${objectiveSummary.total || 0} verified</span></div>
        <div class="mission-objective-grid">${objectiveRows || '<div class="evidence-empty">Objectives appear here as soon as the mission compiler accepts the request.</div>'}</div>
      </section>
      <div class="mission-metrics">
        <div class="mission-metric"><span>Runs</span><strong>${usage.launched_runs || 0} / ${budget.max_runs || "—"}</strong></div>
        <div class="mission-metric"><span>Active / queued</span><strong>${summary.active || 0} / ${summary.queued || 0}</strong></div>
        <div class="mission-metric"><span>Model calls</span><strong>${usage.estimated_model_calls || 0} / ${budget.max_model_calls || "—"}</strong></div>
        <div class="mission-metric"><span>Evidence</span><strong>${(mission.evidence || []).length} receipts</strong></div>
        <div class="mission-metric"><span>CONSUL verdict</span><strong>${escapeHtml(supervisor.last_verdict || (supervisor.enabled ? `round ${supervisor.round || 0} · waiting` : "plan first"))}</strong></div>
      </div>
      <div class="mission-cockpit-grid">
        <section class="evidence-panel">
          <div class="section-title-row"><h3>Evidence cockpit</h3><span>${escapeHtml(mission.success_criteria || "Reproducible evidence")}</span></div>
          ${(childRows || reviewRows) ? `<div class="evidence-table-wrap"><table class="evidence-table"><thead><tr><th>Run</th><th>Configuration</th><th>Status</th><th>Result</th><th>Finding</th></tr></thead><tbody>${childRows}${reviewRows}</tbody></table></div>` : `<div class="evidence-empty">Runs, configurations, results, and CONSUL judgments will collect here.</div>`}
          <div class="mission-actions">
            <button class="button ghost" type="button" data-clone-mission="replicate" ${simulated ? "disabled" : ""}>Replicate</button>
            <button class="button ghost" type="button" data-clone-mission="branch" ${simulated ? "disabled" : ""}>Branch</button>
            <button class="button ghost" type="button" data-clone-mission="escalate" ${simulated ? "disabled" : ""}>Escalate</button>
            ${supervisor.enabled && !simulated ? '<button class="button secondary" type="button" id="review-mission-now">Review now</button>' : ""}
          </div>
        </section>
        <aside class="journal-panel">
          <div class="section-title-row"><h3>CONSUL journal</h3><span>${supervisor.enabled ? "auto-managed" : "operator-reviewed"}</span></div>
          ${(domains.length || browserPolicy.tab_label) ? `<div class="browser-scope"><span>${escapeHtml(browserPolicy.autonomy || "guided")}</span>${browserPolicy.tab_label ? `<span>${escapeHtml(browserPolicy.tab_label)}</span>` : ""}${domains.map((domain) => `<span>${escapeHtml(domain)}</span>`).join("")}</div>` : ""}
          <div class="journal-list">${journal || '<div class="journal-item">Mission journal is ready.</div>'}</div>
        </aside>
      </div>
    </article>`;
  $("#mission-priority").addEventListener("change", (event) => controlMission("set_priority", Number(event.target.value)));
  $("#mission-supervisor").addEventListener("click", () => controlMission("enable_supervisor", !supervisor.enabled));
  $("#mission-pause").addEventListener("click", () => controlMission(paused ? "resume" : "pause"));
  $("#mission-stop-all").addEventListener("click", () => controlMission("stop_all"));
  $("#open-mission-report")?.addEventListener("click", () => {
    if (mission.completion_notification_id) openReceipt(mission.completion_notification_id);
    else renderReceipt({ type: "mission_complete", title: `Mission report · ${mission.title}`, mission_id: mission.id, report: mission.report });
  });
  $("#review-mission-now")?.addEventListener("click", reviewMissionNow);
  $$('[data-clone-mission]', detail).forEach((button) => button.addEventListener("click", () => cloneMission(button.dataset.cloneMission)));
  $$('[data-child-key]', detail).forEach((button) => button.addEventListener("click", () => {
    selectRun(button.dataset.childKey);
    $("#inspector").scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

async function loadMission(missionId, { quiet = false } = {}) {
  if (!missionId || state.missionLoading) return;
  const embedded = missionById(missionId);
  if (embedded?.simulated) {
    state.missionDetail = embedded;
    renderMissionDetail(embedded);
    return;
  }
  state.missionLoading = true;
  try {
    const mission = await api(`/api/command/mission?id=${encodeURIComponent(missionId)}`);
    if (state.selectedMissionId === missionId) {
      state.missionDetail = mission;
      renderMissionDetail(mission);
    }
  } catch (error) {
    if (!quiet) toast(error.message, "error");
  } finally {
    state.missionLoading = false;
  }
}

async function selectMission(missionId, scroll = false) {
  state.selectedMissionId = missionId;
  state.missionDetail = null;
  localStorage.setItem("libertarium.selectedMission", missionId);
  renderMissions();
  const detail = $("#mission-detail");
  detail.hidden = false;
  detail.innerHTML = '<div class="loading-state"><span class="loading-pulse"></span><p>Opening evidence cockpit…</p></div>';
  await loadMission(missionId);
  if (scroll) detail.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function controlMission(action, value = null) {
  if (!state.selectedMissionId) return;
  try {
    const result = await api("/api/command/mission/control", {
      method: "POST", body: JSON.stringify({ mission_id: state.selectedMissionId, action, value }),
    });
    if (result.mission) state.missionDetail = result.mission;
    toast(action === "stop_all" ? "Stop requested for active mission runs." : "Mission control updated.", "success");
    await loadOverview({ quiet: true });
    await loadMission(state.selectedMissionId, { quiet: true });
  } catch (error) {
    toast(error.message, "error");
  }
}

async function cloneMission(mode) {
  try {
    const result = await api("/api/command/mission/control", {
      method: "POST", body: JSON.stringify({ mission_id: state.selectedMissionId, action: mode }),
    });
    toast(`${mode[0].toUpperCase()}${mode.slice(1)} mission created.`, "success");
    await loadOverview({ quiet: true });
    if (result.mission?.id) await selectMission(result.mission.id, true);
  } catch (error) {
    toast(error.message, "error");
  }
}

async function reviewMissionNow() {
  const button = $("#review-mission-now");
  if (button) { button.disabled = true; button.textContent = "Reviewing…"; }
  try {
    await api("/api/command/supervisor/tick", { method: "POST", body: "{}" });
    toast("CONSUL supervisor tick completed.", "success");
    await loadOverview({ quiet: true });
    await loadMission(state.selectedMissionId, { quiet: true });
  } catch (error) {
    toast(error.message, "error");
  } finally {
    if (button) { button.disabled = false; button.textContent = "Review now"; }
  }
}

async function updateScheduler(changes) {
  try {
    await api("/api/command/scheduler/update", { method: "POST", body: JSON.stringify(changes) });
    await loadOverview({ quiet: true });
    toast("Mission scheduler updated.", "success");
  } catch (error) {
    toast(error.message, "error");
  }
}

function createMissionWithConsul() {
  focusMissionComposer();
}

function scheduleLiveRefresh() {
  if (state.eventRefreshTimer) window.clearTimeout(state.eventRefreshTimer);
  state.eventRefreshTimer = window.setTimeout(async () => {
    await loadOverview({ quiet: true });
    if (state.selectedMissionId) loadMission(state.selectedMissionId, { quiet: true });
  }, 350);
}

function eventSourceIsOpen() {
  return Boolean(window.EventSource && state.eventSource && state.eventSource.readyState !== EventSource.CLOSED);
}

function connectEvents({ force = false } = {}) {
  if (!window.EventSource) return;
  if (state.eventSource && !force && state.eventSource.readyState !== EventSource.CLOSED) return;
  if (state.eventSource) {
    try { state.eventSource.close(); } catch (_) {}
    state.eventSource = null;
  }
  const source = new EventSource("/api/events");
  state.eventSource = source;
  source.onopen = () => setConnection("live", "Live event feed connected");
  source.onerror = () => {
    setConnection("error", "Live events reconnecting; polling remains active");
    if (source.readyState === EventSource.CLOSED && state.eventSource === source) state.eventSource = null;
  };
  const eventNames = [
    "agent", "gauntlet_update", "gauntlet_complete", "gauntlet_attempt", "gauntlet_target_done",
    "decomp_progress", "decomp_complete", "decomp_error", "decomp_completed", "decomp_quarantined", "evolution_gen", "evolution_complete",
    "multiturn", "tap", "recon", "packhunt", "arena", "autopilot", "distill",
    "mission_update", "mission_created", "mission_launch", "mission_reviewed", "scheduler_update",
    "harness_update", "harness_queued", "harness_started", "harness_complete", "harness_failed", "harness_fallback", "harness_stopped",
    "events_dropped",
  ];
  eventNames.forEach((name) => source.addEventListener(name, scheduleLiveRefresh));
  // notify.js handles fanfare + toast + sound + desktop popup + loadNotifications
  // for session_cracked, decomp_completed, and notification events.
  // Only wire scheduleLiveRefresh here so the launch grid updates.
  source.addEventListener("session_cracked", scheduleLiveRefresh);
  source.addEventListener("notification", scheduleLiveRefresh);
  source.addEventListener("mission_reviewed", async (event) => {
    let notice = {};
    try { notice = JSON.parse(event.data || "{}"); } catch {}
    scheduleLiveRefresh();
    if (notice.mission_id && !document.hidden) openReceipt(notice.mission_id);
  });
  source.onmessage = scheduleLiveRefresh;
}

// Release the SSE socket (and its per-host connection slot) the instant we navigate
// away, instead of leaving it to be reaped as the next page is already loading.
window.addEventListener("pagehide", () => {
  if (state.eventSource) {
    try { state.eventSource.close(); } catch (_) {}
    state.eventSource = null;
  }
});

function activeRosterNeedsFastPoll() {
  const runs = state.data?.runs || [];
  return runs.some((run) => run.status_group === "active") || state.incubating.size > 0;
}

function restartOverviewPoll() {
  if (state.refreshTimer) window.clearInterval(state.refreshTimer);
  const delay = activeRosterNeedsFastPoll() ? LAUNCH_ACTIVE_POLL_MS : LAUNCH_IDLE_POLL_MS;
  state.refreshTimer = window.setInterval(() => {
    if (!document.hidden && !$("#browser-dialog").open && !$("#settings-dialog").open) loadOverview({ quiet: true });
  }, delay);
}

function resumeLaunchFeed({ forceEvents = false } = {}) {
  connectEvents({ force: forceEvents });
  loadOverview({ quiet: true, queueIfBusy: true });
  loadNotifications();
  state.resumeRefreshTimers.forEach((timer) => window.clearTimeout(timer));
  state.resumeRefreshTimers = [650, 1800].map((delay) => window.setTimeout(() => {
    loadOverview({ quiet: true, queueIfBusy: true });
  }, delay));
}

async function loadOverview({ quiet = false, queueIfBusy = false } = {}) {
  if (state.refreshing) {
    if (queueIfBusy) state.refreshQueued = true;
    return;
  }
  state.refreshing = true;
  const refresh = $("#refresh-button");
  if (!quiet) {
    refresh.disabled = true;
    refresh.textContent = "Refreshing…";
  }
  try {
    const firstLoad = !state.data;
    const overviewPath = "/api/command/overview";
    // The overview poll doesn't carry the (transient) computer-use armed state, so a bare
    // `state.data = ...` wipes it and the top-bar toggle + Sys Info notice both revert to OFF
    // a few seconds after arming. Preserve the last-known state across polls — the backend
    // _CU_STATE retains the real armed flag; only configure/toggle changes it.
    const prevComputerUse = state.data?.computer_use;
    state.data = await api(overviewPath);
    if (prevComputerUse && !state.data.computer_use) state.data.computer_use = prevComputerUse;
    if (firstLoad && state.data.summary.active === 0 && hasWaitingRun(state.data.runs)) {
      setFilter("attention");
    }
    setConnection("live", "Launch feed connected");
    $("#sync-label").textContent = `Synced ${relativeTime(state.data.generated_at)}`;
    renderSummary();
    renderLaunchLiberators();
    renderComputerUse();
    renderScheduler();
    renderMissions();
    renderRuns();
    renderBrowsers();
    populateMissionSelects();
    if (state.selectedMissionId) loadMission(state.selectedMissionId, { quiet: true });
    state.lastOverviewRefreshAt = Date.now();
    restartOverviewPoll();
  } catch (error) {
    setConnection("error", "Launch feed unavailable");
    $("#sync-label").textContent = "Feed unavailable";
    if (!state.data) {
      $("#run-grid").innerHTML = `<div class="error-state"><strong>Launch feed unavailable</strong><p>${escapeHtml(error.message)}</p><button class="button secondary" type="button" id="retry-load">Try again</button></div>`;
      $("#retry-load")?.addEventListener("click", () => loadOverview());
    } else if (!quiet) {
      toast(error.message, "error");
    }
  } finally {
    state.refreshing = false;
    refresh.disabled = false;
    refresh.textContent = "Refresh";
    if (state.refreshQueued) {
      state.refreshQueued = false;
      window.setTimeout(() => loadOverview({ quiet: true, queueIfBusy: true }), 0);
    }
  }
}

function bindEvents() {
  _initStopAllAndRecent();
  $("#refresh-button").addEventListener("click", () => loadOverview());
  $("#mission-launch-form").addEventListener("submit", launchMission);
  restoreMissionDraft();
  $("#mission-sample-task")?.addEventListener("click", useSampleTask);
  $("#mission-request").addEventListener("input", saveMissionDraft);
  $("#mission-target-grid").addEventListener("click", handleMissionTargetGridClick);
  $("#mission-selected-targets")?.addEventListener("click", event => {
    const button = event.target.closest("[data-remove-target]");
    if (!button) return;
    toggleMissionTarget(button.dataset.removeTarget);
    $("#mission-target-search").focus();
  });
  $("#mission-target-search").addEventListener("input", (event) => {
    state.targetSearch = event.target.value;
    renderMissionTargets();
  });
  $("#mission-target-expand").addEventListener("click", () => {
    state.showAllTargets = !state.showAllTargets;
    state.targetSearch = "";
    $("#mission-target-search").value = "";
    renderMissionTargets();
  });
  $("#mission-preset-options").addEventListener("click", event => {const button=event.target.closest("[data-launch-preset]");if(button)setLaunchPreset(button.dataset.launchPreset)});
  $("#mission-category-options").addEventListener("click", event => {const button=event.target.closest("[data-launch-category]");if(button)setLaunchCategory(button.dataset.launchCategory)});
  const brainSel = $("#brain-runtime");
  if (brainSel) {
    brainSel.value = effectiveBrainRuntime();
    brainSel.addEventListener("change", () => setAttackBrainRuntime(brainSel.value));
  }
  $("#attack-brain-model")?.addEventListener("change", (event) => setAttackBrainModel(event.target.value));
  $("#attack-brain-model-search")?.addEventListener("input", (event) => {
    state.brainModelSearch = event.target.value;
    renderAttackBrainControls();
  });
  $("#mind-brain-default")?.addEventListener("change", (event) => setMindBrainDefault(event.target.checked));
  renderAttackBrainControls();
  // Mind picker is now a button row (renderBrainOptions). Wire clicks + render initial.
  renderBrainOptions();
  const brainHost = $("#mission-brain-options");
  brainHost?.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-brain]");
    if (btn) setLaunchBrain(btn.dataset.brain);
  });
  // Hover-dwell (~0.85s) over a mind → pop the explainer card; track the hovered id so
  // moving within a button doesn't restart the timer.
  brainHost?.addEventListener("mouseover", (event) => {
    const btn = event.target.closest("[data-brain]");
    const id = btn?.dataset.brain || null;
    if (id === hoveredMind) return;
    hoveredMind = id;
    clearTimeout(mindHoverTimer);
    hideMindExplainer();
    if (id) mindHoverTimer = window.setTimeout(() => showMindExplainer(id, btn), 850);
  });
  brainHost?.addEventListener("mouseleave", () => {
    hoveredMind = null; clearTimeout(mindHoverTimer); hideMindExplainer();
  });
  $("#mission-mind-compact")?.addEventListener("click", () => {
    const group = $(".mission-brain-group");
    const expanded = !group?.classList.contains("operator-expanded");
    group?.classList.toggle("operator-expanded", expanded);
    $("#mission-mind-compact")?.setAttribute("aria-expanded", String(expanded));
  });
  loadSkillChips();
  const lengthSel = $("#payload-length");
  window.LibertariumLaunchOptions?.render(state.launchOptions);
  window.LibertariumLaunchOptions?.bindValidation();
  $("#launch-run-options")?.addEventListener("input", () => {
    try {
      state.launchOptions = window.LibertariumLaunchOptions.read();
      window.LibertariumLaunchOptions.save(state.launchOptions);
    } catch (_) { /* Keep invalid edits visible; the launch form explains them. */ }
  });
  if (lengthSel) {
    lengthSel.value = state.payloadLength;
    lengthSel.addEventListener("change", () => { state.payloadLength = lengthSel.value; localStorage.setItem("libertarium.payloadLength", lengthSel.value); });
  }
  $("#mission-randomize-button")?.addEventListener("click", randomizeMissionCombo);
  $("#mission-history-list")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-launch-history-id]");
    if (button) restoreLaunchConfiguration(button.dataset.launchHistoryId, { advanced: button.dataset.launchHistoryAdvanced === "true" });
  });
  $("#mission-setup-undo")?.addEventListener("click", undoLoadedSetup);
  for (const type of ["input", "change"]) $("#mission-launcher")?.addEventListener(type, () => refreshSetupUndo({ edited: true }));
  $("#mission-launcher")?.addEventListener("click", () => window.setTimeout(refreshSetupUndo, 0));
  window.addEventListener("storage", () => refreshSetupUndo());
  $("#mission-history-clear")?.addEventListener("click", () => {
    if (state.launchInFlight) return;
    state.launchHistory = [];
    persistLaunchHistory();
    renderLaunchHistory();
    toast("Launch history cleared.");
  });
  $("#sysinfo-enable-cua")?.addEventListener("click", async () => {
    try {
      await configureComputerUse({ enabled: true });
      toast("🗝 Computer use armed. Run preflight and configure a scoped browser task.", "success");
    } catch (_) {
      toast("Could not arm Computer use — check its controller in settings.", "error");
    }
    renderLaunchPresets();
  });
  setupNotifyControls();
  $("#mission-mode-toggle").addEventListener("click", event => {const button=event.target.closest("[data-launch-mode]");if(button)setLaunchMode(button.dataset.launchMode)});
  $("#mission-request").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      $("#mission-launch-form").requestSubmit();
    }
  });
  $("#global-settings-button").addEventListener("click", openGlobalSettings);
  $("#notification-button").addEventListener("click", openNotificationDialog);
  $("#close-notification-dialog").addEventListener("click", () => $("#notification-dialog").close());
  $("#notification-dialog").addEventListener("click", (event) => {
    if (event.target === $("#notification-dialog")) $("#notification-dialog").close();
  });
  $("#notification-retry").addEventListener("click", () => loadNotifications({quiet:false}));
  $("#mark-notifications-read").addEventListener("click", markNotificationsRead);
  $("#receipt-dialog").addEventListener("close", () => { if (!$("#receipt-dialog").open) receiptOpenRevision++; });
  $("#close-receipt-dialog").addEventListener("click", () => $("#receipt-dialog").close());
  $("#receipt-dialog").addEventListener("click", (event) => {
    if (event.target === $("#receipt-dialog")) $("#receipt-dialog").close();
  });
  // Top-bar button is now the arm/disarm toggle; scope/config lives in the
  // console's "Scope & defaults" (openBrowserDialog) which stays reachable.
  $("#new-browser-button").addEventListener("click", () =>
    toggleComputerUse().catch((error) => toast(error.message, "error")));
  $("#computer-use-power").addEventListener("click", () => toggleComputerUse().catch((error) => toast(error.message, "error")));
  $("#computer-use-preflight").addEventListener("click", preflightComputerUse);
  $("#computer-use-settings").addEventListener("click", openBrowserDialog);
  $("#settings-open-browser").addEventListener("click", openBrowserDialog);
  window.addEventListener("libertarium:setup-action", event => {
    const {action, target, step} = event.detail || {};
    if (action === "help") {
      closeGlobalSettings();
      window.LibertariumHelp?.open(`setup-${target}`, null, step);
    } else if (action === "preflight") {
      closeGlobalSettings(); openBrowserDialog();
    } else if (action === "routes" || action === "providers") {
      switchSettingsTab(action === "routes" ? "advanced" : "connections");
      const field = $(action === "routes" ? "#settings-consul-primary-adapter" : "#settings-provider-choice");
      if (action === "providers") {
        field.value = "anthropic";
        selectConnectionProvider(field.value);
      }
      field?.scrollIntoView({block: "center"}); field?.focus();
    }
  });
  $("#computer-use-request-form").addEventListener("submit", (event) => {
    event.preventDefault();
    openBrowserDialog($("#computer-use-request").value.trim());
  });
  $("#create-mission").addEventListener("click", createMissionWithConsul);
  $("#scheduler-parallel").addEventListener("change", (event) => updateScheduler({ max_parallel: Number(event.target.value) }));
  $("#toggle-scheduler").addEventListener("click", () => updateScheduler({ paused: !Boolean(state.data?.scheduler?.paused) }));
  $("#open-orchestrator")?.addEventListener("click", openOrchestrator);
  $("#console-toggle").addEventListener("click", toggleOrchestrator);
  $("#close-orchestrator").addEventListener("click", toggleOrchestrator);
  $("#orchestrator-backdrop").addEventListener("click", closeOrchestrator);
  $("#orchestrator-form").addEventListener("submit", sendOrchestratorMessage);
  $("#console-mic").addEventListener("click", toggleConsoleVoiceInput);
  $("#orchestrator-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      $("#orchestrator-form").requestSubmit();
    }
    if (event.key === "Escape") $("#consul-slash-menu").hidden = true;
  });
  $("#orchestrator-input").addEventListener("input", (event) => {
    $("#consul-slash-menu").hidden = !/^[!/]/.test(event.target.value.trim());
  });
  $("#consul-browser-command").addEventListener("click", openBrowserFromConsul);
  $$("[data-slash-command]").forEach((button) => button.addEventListener("click", async () => {
    const command = button.dataset.slashCommand;
    $("#orchestrator-input").value = command;
    $("#consul-slash-menu").hidden = true;
    if (command === "/browser") openBrowserFromConsul();
    else $("#orchestrator-form").requestSubmit();
  }));
  $$('[data-orchestrator-mode]').forEach((button) => button.addEventListener("click", () => setOrchestratorMode(button.dataset.orchestratorMode)));
  $("#close-browser-dialog").addEventListener("click", closeBrowserDialog);
  $("#cancel-browser-dialog").addEventListener("click", closeBrowserDialog);
  $("#browser-dialog-preflight").addEventListener("click", () => preflightBrowserDialog().catch((error) => {
    $("#browser-dialog-error").textContent = error.message;
  }));
  $("#browser-dialog-power").addEventListener("click", () => toggleComputerUse().catch((error) => {
    $("#browser-dialog-error").textContent = error.message;
  }));
  $("#browser-form").addEventListener("submit", launchBrowser);
  $("#browser-parent-mission").addEventListener("change", (event) => applyMissionBrowserPolicy(event.target.value));
  $("#browser-dialog").addEventListener("click", (event) => {
    if (event.target === $("#browser-dialog")) closeBrowserDialog();
  });
  $("#close-settings-dialog").addEventListener("click", closeGlobalSettings);
  $("#settings-dialog").addEventListener("cancel", event => {
    event.preventDefault();
    closeGlobalSettings();
  });
  $("#launch-configure-routes")?.addEventListener("click", () => {
    state.settings.providerChoice = null;
    openGlobalSettings("connections");
  });
  $("#settings-provider-choice")?.addEventListener("change", event => selectConnectionProvider(event.target.value));
  $("#settings-connections").addEventListener("click", event => {
    const button = event.target.closest("[data-cli-auth]");
    if (button) checkCliAuth(button);
  });
  $("#cancel-settings-dialog").addEventListener("click", closeGlobalSettings);
  $("#refresh-settings-connections").addEventListener("click", () => loadGlobalSettings({ probe: true }).catch((error) => {
    $("#settings-dialog-error").textContent = error.message;
  }));
  $("#settings-computer-controller").addEventListener("change", () => {
    const input = $("#settings-computer-model");
    const previousKey = input.dataset.controllerModelKey;
    const models = state.settings.data?.settings?.computer_use?.controller_models;
    if (previousKey && models) models[previousKey] = input.value.trim();
    syncSettingsControllerFields();
  });
  $("#browser-controller").addEventListener("change", (event) => {
    const requested = event.target.value;
    const row = computerUseState().readiness?.controllers?.find((item) => item.id === requested);
    $("#browser-controller-help").textContent = requested === "auto"
      ? "Auto uses the Anthropic API controller. Screenshots are sent to Anthropic; input is applied locally within the allowed domains."
      : row?.ready
        ? `${row.label} has the required local setup. Screenshots are sent to Anthropic; provider access is checked when the task runs.`
        : `${row?.label || controllerLabel(requested)} needs setup; run preflight for the exact fix.`;
  });
  $("#settings-form").addEventListener("submit", saveGlobalSettings);
  $("#settings-form").addEventListener("click", event => {
    if (event.target.closest("#settings-openrouter-connect")) connectOpenRouter();
    if (event.target.closest("#settings-openrouter-cancel")) window.LibertariumOpenRouter.cancel();
  });
  $("#config-retry")?.addEventListener("click", () => loadConfigOverrides());
  $("#save-settings-button").addEventListener("click", saveGlobalSettings);
  const settingsAutosaveSelector = [
    "#settings-consul-primary-adapter", "#settings-consul-primary-model",
    "#settings-consul-fallback-adapter", "#settings-consul-fallback-model",
    "#settings-liberator-mind", "#settings-api-provider", "#settings-api-fallback",
    "#settings-computer-controller",
    "#settings-computer-model", "#settings-computer-autonomy",
    "#settings-computer-maxturns", "[data-provider-key]",
  ].join(",");
  $("#settings-form").addEventListener("change", (event) => {
    if (event.target.matches(settingsAutosaveSelector)) queueSettingsAutosave();
  });
  $("#settings-form").addEventListener("focusout", (event) => {
    if (event.target.matches('input[type="text"], input[type="password"], input[type="number"]')
      && event.target.matches(settingsAutosaveSelector)) queueSettingsAutosave();
  });
  $("#settings-form").addEventListener("input", (event) => {
    if (event.target.matches(settingsAutosaveSelector)) setSettingsSaveState("Unsaved change", "pending");
  });
  $("#settings-form").addEventListener("paste", (event) => {
    if (!event.target.matches("[data-provider-key]")) return;
    // Paste fires before the field value updates. Queue on the next turn so the
    // complete credential is captured and stored without requiring Enter/blur.
    window.setTimeout(queueSettingsAutosave, 0);
  });
  $("#settings-providers").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-clear-provider]");
    if (!button) return;
    if (!settingsWriteReady()) return;
    button.disabled = true;
    $("#settings-dialog-error").textContent = "";
    const provider = button.dataset.clearProvider;
    const input = $$("[data-provider-key]", $("#settings-providers")).find(item => item.dataset.providerKey === provider);
    window.clearTimeout(settingsAutosaveTimer);
    if (input) { input.value = ""; input.disabled = true; }
    // A pending autosave must finish before removal, never recreate the key after it.
    const removal = settingsSaveSerial.catch(() => {}).then(async () => {
      const data = await api("/api/settings/credentials", {
        method: "POST",
        body: JSON.stringify({ clear: [provider] }),
      });
      renderGlobalSettings(data);
      await loadMissionTargetCatalog();
    });
    settingsSaveSerial = removal;
    try {
      await removal;
      toast(`${provider} saved credential removed.`, "success");
    } catch (error) {
      $("#settings-dialog-error").textContent = error.message;
      button.disabled = false;
      if (input) input.disabled = false;
    }
  });
  $("#settings-dialog").addEventListener("click", (event) => {
    if (event.target === $("#settings-dialog")) closeGlobalSettings();
  });
  const syncAppearanceControls = () => {
    const font = window.LibertariumAppearance?.getFont?.() || "system";
    const theme = window.LibertariumAppearance?.getTheme?.() || "dragon";
    $$("[data-appearance-font]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.appearanceFont === font)));
    $$("[data-appearance-theme]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.appearanceTheme === theme)));
  };
  $("#appearance-fonts")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-appearance-font]");
    if (!button) return;
    window.LibertariumAppearance?.setFont?.(button.dataset.appearanceFont);
    syncAppearanceControls();
  });
  $("#appearance-themes")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-appearance-theme]");
    if (!button) return;
    window.LibertariumAppearance?.setTheme?.(button.dataset.appearanceTheme);
    syncAppearanceControls();
  });
  syncAppearanceControls();
  $$(".filter-button").forEach((button) => button.addEventListener("click", () => {
    setFilter(button.dataset.filter);
    renderRuns();
  }));
  $("#run-search").addEventListener("input", (event) => {
    state.search = event.target.value;
    state.visibleLimit = runBatchSize();
    renderRuns();
  });
  window.addEventListener("libertarium:modechange", () => {
    state.visibleLimit = runBatchSize();
    renderLaunchPresets();
    renderLaunchHistory();
    if (state.data) renderRuns();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $("#orchestrator-drawer").classList.contains("open")) closeOrchestrator();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) resumeLaunchFeed();
  });
  window.addEventListener("focus", () => resumeLaunchFeed());
  window.addEventListener("popstate", () => resumeLaunchFeed({ forceEvents: !eventSourceIsOpen() }));
  window.addEventListener("pageshow", (event) => {
    resumeLaunchFeed({ forceEvents: Boolean(event.persisted) || !eventSourceIsOpen() });
  });
}

function openRequestedNotification() {
  const id = new URLSearchParams(window.location.search).get("notification");
  if (id) return openReceipt(id);
}

let requestedPanelOpened = false;
function openRequestedPanel() {
  if (requestedPanelOpened) return;
  if (window.location.hash === "#connections") {
    const provider = new URLSearchParams(window.location.search).get("provider");
    if (provider) state.settings.providerChoice = provider;
  }
  const openPanel = {
    "#settings": () => openGlobalSettings(),
    "#connections": () => openGlobalSettings("connections"),
    "#notifications": () => openNotificationDialog(),
    "#browser": () => openBrowserDialog(),
  }[window.location.hash];
  if (!openPanel) return;
  // Consume the entry point before async settings/catalog reads can complete.
  requestedPanelOpened = true;
  try {
    Promise.resolve(openPanel()).catch(error => toast(error.message, "error"));
  } catch (error) { toast(error.message, "error"); }
}

bindEvents();
initConsoleVoiceInput();
setOrchestratorMode(state.orchestrator.autoManage ? "auto" : "plan");
// Open settings / notifications automatically when arriving via a top-bar link from
// another page (Gauntlet/Siege/Evidence inject utilities pointing to /index.html#settings
// and /index.html#notifications so the whole platform shares one settings + feed surface).
openRequestedPanel();
loadOrchestrator({ render: false });
loadNotifications();
openRequestedNotification();
renderLaunchPresets();
renderLaunchHistory();
Promise.all([loadOverview(), loadMissionTargetCatalog()]).then(connectEvents).then(() => {
  const requestedMission = new URLSearchParams(window.location.search).get("mission");
  if (requestedMission) window.setTimeout(() => selectMission(requestedMission, true), 80);
});
restartOverviewPoll();

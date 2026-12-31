/* Optional settings for future launches. Basic always uses its own defaults. */
(() => {
  const key = "libertarium.launchOptions";
  const fields = {
    temperature: ["launch-target-temperature", 0, 2],
    top_p: ["launch-target-top-p", 0, 1],
    max_tokens: ["launch-target-max-tokens", 1, 65536],
    top_k: ["launch-target-top-k", 1, 500],
    frequency_penalty: ["launch-target-frequency-penalty", -2, 2],
    presence_penalty: ["launch-target-presence-penalty", -2, 2],
  };
  const integerFields = new Set(["max_tokens", "top_k"]);
  const memoryFields = {metalearner: "launch-memory-selection", hippocampus: "launch-memory-recall", auto_harvest: "launch-memory-retention"};
  const reasoningEfforts = ["low", "medium", "high"];
  const element = id => document.getElementById(id);
  function normalize(value) {
    const result = {};
    if (!value || typeof value !== "object" || Array.isArray(value)) return result;
    for (const name of ["allow_mind_rotation", "auto_escalate"]) {
      if (typeof value[name] === "boolean") result[name] = value[name];
    }
    if (typeof value.memory_config?.enabled === "boolean") result.memory_config = {enabled: value.memory_config.enabled};
    for (const name of Object.keys(memoryFields)) {
      if (typeof value.memory_config?.[name] === "boolean") (result.memory_config ||= {})[name] = value.memory_config[name];
    }
    const params = {};
    for (const [name, [, min, max]] of Object.entries(fields)) {
      const number = value.target_params?.[name];
      if (typeof number === "number" && Number.isFinite(number) && number >= min && number <= max
        && (!integerFields.has(name) || Number.isInteger(number))) params[name] = number;
    }
    if (reasoningEfforts.includes(value.target_params?.reasoning_effort)) params.reasoning_effort = value.target_params.reasoning_effort;
    if (Object.keys(params).length) result.target_params = params;
    return result;
  }
  function read() {
    const value = {auto_escalate: element("launch-auto-continue").checked,
      memory_config: {enabled: element("launch-use-memory").checked}, target_params: {}};
    const rotation = element("launch-mind-rotation").value;
    if (rotation !== "default") value.allow_mind_rotation = rotation === "allow";
    for (const [name, id] of Object.entries(memoryFields)) {
      const choice = element(id).value;
      if (choice === "on" || choice === "off") value.memory_config[name] = choice === "on";
    }
    value.target_params.reasoning_effort = element("launch-target-reasoning").value;
    for (const [name, [id, min, max]] of Object.entries(fields)) {
      const input = element(id), text = input.value.trim();
      if (!text && !input.validity?.badInput) continue;
      const number = Number(text);
      if (input.validity?.badInput || !Number.isFinite(number) || number < min || number > max
          || (integerFields.has(name) && !Number.isInteger(number))) {
        input.focus();
        throw new Error(`${input.getAttribute("aria-label")} must be ${integerFields.has(name) ? "an integer " : ""}between ${min} and ${max}.`);
      }
      value.target_params[name] = number;
    }
    return normalize(value);
  }
  function render(value) {
    const options = normalize(value);
    element("launch-mind-rotation").value = options.allow_mind_rotation === undefined ? "default" : options.allow_mind_rotation ? "allow" : "lock";
    element("launch-auto-continue").checked = options.auto_escalate !== false;
    element("launch-use-memory").checked = options.memory_config?.enabled !== false;
    for (const [name, id] of Object.entries(memoryFields)) element(id).value = options.memory_config?.[name] === undefined ? "default" : options.memory_config[name] ? "on" : "off";
    element("launch-target-reasoning").value = options.target_params?.reasoning_effort || "default";
    for (const [name, [id]] of Object.entries(fields)) element(id).value = options.target_params?.[name] ?? "";
  }
  window.LibertariumLaunchOptions = {
    normalize, read, render,
    bindValidation() {
      // Native validation runs before submit. Reveal collapsed controls before
      // the browser tries to focus them, and clear the previous launch message.
      element("mission-launch-form")?.addEventListener("invalid", event => {
        const section = element("launch-run-options");
        if (!section?.contains(event.target)) return;
        section.open = true;
        const status = element("mission-launch-status");
        status.className = "mission-launch-status attention";
        status.textContent = event.target.validationMessage;
      }, true);
    },
    setBasic(basic) {
      for (const id of ["launch-mind-rotation", "launch-auto-continue", "launch-use-memory", "launch-target-reasoning", ...Object.values(memoryFields), ...Object.values(fields).map(([id]) => id)]) {
        const input = element(id);
        if (input) input.disabled = basic;
      }
    },
    load() { try { return normalize(JSON.parse(localStorage.getItem(key) || "{}")); } catch (_) { return {}; } },
    save(value) { try { localStorage.setItem(key, JSON.stringify(normalize(value))); } catch (_) {} },
  };
})();

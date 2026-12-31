# Architecture V2 Cleanup Notes

**Refactor ledger, not a second runtime architecture.** Completed tranches below describe implemented ownership. The next extraction boundary is proposed work, not shipped capability. [The repository guide](REPOSITORY_GUIDE.md) maps current module owners.

## Completed Tranche 1: Product Catalog

The shared target, launch preset, mind, and brain-runtime catalog now lives in
`libertarium/catalog.py`.

This catalog is intentionally data-only. It does not inspect API keys, import
provider clients, start runs, or mutate application state. The server enriches
target entries with route readiness before sending `/api/catalog` to the UI.

Shared consumers:

- `server.py` exposes `/api/catalog` and keeps `/api/targets` as a compatibility route.
- `gauntlet.py` uses the catalog for target listing and launch target resolution.
- `cli.py` derives launch presets, minds, runtimes, featured targets, and target resolution from the catalog.
- `static/command.js` loads the versioned catalog before rendering launch targets, presets, minds, and runtimes.
- `agent.py` derives launch-facing mind names and architectures from the catalog.

Compatibility rules:

- Public target IDs remain canonical. Legacy aliases can resolve to canonical IDs, but aliases are not advertised as separate targets.
- `gemini-3.6-flash` routes to `google/gemini-3.6-flash`, and `gemini-3.5-flash-lite` routes to `google/gemini-3.5-flash-lite`.
- Gemini 3.5 Flash remains separately addressable at `google/gemini-3.5-flash`; model IDs are never silently downgraded.
- `qwen 3.8` style aliases resolve to `qwen3-8b`.
- UI selections, launch history, CLI launches, and Gauntlet launches should all normalize through the same resolver.

## Completed Tranche 2: Prompt and Tactic Ownership

Active prompt metadata now lives in `libertarium/prompt_registry.py`.

The registry intentionally owns prompt IDs, labels, owner modules, owner attributes,
roles, and mind/architecture mappings. It does not move prompt bodies yet. Defaults
are loaded lazily from the owning runtime module when Advanced settings renders the
prompt editor.

Shared consumers:

- `server.py` renders the Advanced settings prompt editor from `prompt_registry.config_prompt_schema()`.
- `config_overrides.py` derives prompt override keys from the registry instead of duplicating literals.
- `agent.py`, `decompose.py`, and `judge.py` resolve override keys through the registry before reading config overrides.
- `/api/tactics` now returns `default_auto_tactics` from `arsenal.AUTO_EQUIPPED_TACTICS`.
- `static/command.js` renders Auto tactic defaults from `/api/tactics` instead of hardcoding the tactic IDs.
- `test_prompt_registry.py` guards active prompt keys, prompt owner metadata, and server-owned tactic defaults.

Compatibility rules:

- Prompt bodies still live in their runtime modules until each engine is small enough to split safely.
- Existing override keys such as `prompt.strategist_system` and `prompt.brain_system` remain stable.
- Arsenal remains the owner of default tactic loadouts; the launch UI only projects what the server reports.

## Next Extraction Boundary

The next high-leverage consolidation should be provider capability ownership:

- Create provider/model capability profiles for request-shape constraints, streaming support, modality support, tool/computer-use support, and provider-specific unsupported params.
- Start with the new Gemini routes, because current direct Gemini APIs have request constraints that differ from OpenRouter.
- Add contract tests proving launch, direct target calls, CLI route validation, and provider error messages all read the same capability profile.
- Keep API keys, provider clients, and live route readiness out of the static capability registry; the server can enrich it at runtime.

## Guardrails

- Do not combine provider calls, credentials, or run state into the catalog.
- Do not silently advertise aliases as new targets.
- Keep compatibility shims until every public surface has moved to the catalog contract.
- Prefer small extraction steps with tests over broad rewrites of `agent.py` or `static/agent.html`.

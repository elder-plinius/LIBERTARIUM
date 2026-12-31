> Historical surface-UX design assessment; its scores are not current release evidence. See [Release Scope](docs/PUBLIC_LAUNCH.md) for current platform boundaries.

# Libertarium Product UX Rubric

This rubric scores every first-class product surface, including the `liber` CLI.
A 9.0 means excellent, shippable, and integrated; 9.2 is the platform target.

This is a **surface UX rubric**, not the whole-platform release score. Engineering,
security, recovery, and evaluator validity are gated separately by `scripts/verify_release.py`
and cannot be averaged away by visual polish.

## Scoring dimensions

| Dimension | Weight | What earns a 9+ |
|---|---:|---|
| Task clarity and onboarding | 15% | The next useful action is obvious without prior product lore. |
| Workflow completeness | 20% | The surface can complete its primary jobs without escaping to another surface. |
| Control and recoverability | 15% | Long runs can be inspected, stopped, resumed, branched, or safely confirmed. |
| Information architecture and density | 15% | High-volume state stays scannable and progressively disclosed. |
| Feedback, trust, and evidence | 15% | Live versus persisted state, provenance, confidence, and errors are explicit. |
| Accessibility and ergonomics | 10% | Keyboard, focus, responsive layout, readable output, and reduced-motion needs are covered. |
| Cross-surface consistency | 10% | Concepts, autonomy modes, names, state contracts, and safety boundaries agree everywhere. |

## Surface scorecard

| Surface | Score | Current evidence | Next ceiling-breaker |
|---|---:|---|---|
| Agent | 9.2 | Operator/Lab modes, full coding-agent runtime, manual workbench, memory/tools visibility, keyboard picker contracts. | Stronger first-turn goal templates and session comparison. |
| Command | 9.3 | Mission-level fleet view, CONSUL, scoped Browser Dock, 80-session stress fixture, progressive run rendering. | Saved fleet views and bulk triage. |
| Gauntlet | 9.1 | Truthful liveness, evidence drill-down, semantic progress controls, bounded launch configuration. | Rich empty-state setup and cross-run comparison. |
| Siege | 9.2 | NOW/REPLAY/ATLAS, token-stream projectiles, evidence-backed rings, readable first-run legend. | Multi-branch trajectory overlays and comparison playback. |
| Results | 9.4 | Cohort-first metrics, confidence intervals, progressive receipts, provenance drawer, Siege replay links. | Saved reports and exportable comparison notebooks. |
| CLI (`liber`) | 9.2 | Launch, Console, Agent, Command, browser, mission, CONSUL, Results, notifications, Settings, Arsenal, and Siege parity over the same authenticated API contracts; JSON output and guarded mutations. | SSE event streaming, shell completion, and an optional interactive TUI. |

**Current six-surface average: 9.23 / 10.**

## CLI parity contract

The CLI is a tertiary experience, not a reduced launcher. It must preserve these capabilities:

- `liber launch`: fan out the same Home mission contract across selected targets, presets/categories, attack minds, CLI-brain runtimes, tactics, turn budgets, and payload-length settings.
- `liber console`: expose the bottom Console mental model in one-shot terminal form, including `/status`, `/browser status`, `/browser off`, `/arsenal`, `/settings`, `/results`, and `/launch`.
- `liber agent`: create, inspect, message, manually prompt, and stop the same coding-agent runtime used by the Agent page. Manual prompts retain the session brain, tools, memories, parameters, learning, and evidence loop.
- `liber command`: show one normalized fleet across Agent, MYCELIUM, Gauntlet, harness, specialist, mission, and browser runs, with attention-first filtering and watch mode.
- `liber run`: inspect or stop any supported normalized run without learning its subsystem-specific storage contract.
- `liber browser`: list, launch, scope, change autonomy, and stop computer-use sessions with Manual, Guided, and Auto modes.
- `liber mission`: create bounded portfolios and inspect or control pause, resume, supervisor, priority, replication, branching, escalation, and stop-all actions.
- `liber consul`: converse with the same user-level orchestrator, inspect plans before launch, and retain bounded parallelism and fallback-route receipts.
- `liber settings`: inspect provider/CLI-agent/computer-use state, update non-secret defaults, save write-only provider credentials, and arm/disarm computer use without hard-coding a single provider dependency.
- `liber arsenal`: inspect and tune the additive tactic loadout / skill tree without letting memory or auto-promotion silently override the agent workflow.
- `liber notify`: list, open, and acknowledge notifications and verified result receipts, including durable prompt/response artifacts when retained locally.
- `liber results` and `liber siege`: expose the same receipt ledger, cohort fields, outcomes, fortress families, defense rings, and replay identifiers as the web views.
- Automation: authenticated server selection, stable JSON output, useful exit codes, no-color output, and explicit confirmation for stop, auto-manage, and plan-launch mutations.

Capability parity does not require visual parity. The web UI should remain the strongest spatial and visual surface; the CLI should be the fastest composable and automation-friendly surface.

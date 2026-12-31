# Repository guide

This map is the shortest path for a human or coding agent entering Libertarium.

## Start with the task

- **Use the app:** follow [the quickstart](../README.md) and [Getting Started](GETTING_STARTED.md). The
  [operator skill](../.agents/skills/libertarium-operator/SKILL.md) gives coding
  agents the same inspect → configure → preview → run → review workflow.
- **Use the terminal:** start with `liber guide` and the [CLI guide](CLI_GUIDE.md).
  It covers server ownership, Gauntlet config, receipt export, watch streams, and
  exit codes. `liber COMMAND --help` is the flag reference.
- **Understand this release:** read [scope, recovery, and limits](PUBLIC_LAUNCH.md).
- **Change the implementation:** locate the owning module below, then its nearby
  `tests/test_*.py` contracts. The source checkout contains tests and development tools;
  the runtime ZIP contains the application and operator documentation.
- **Prepare a public artifact:** use the release checks below (`scripts/verify_release.py`).

Run the complete test suite from the repository root with `python3 -m unittest discover -s tests -t . -v`. For a focused module, use
`python3 -m unittest tests.test_openrouter_auth -v`. Test helpers and subprocess
fixtures resolve application assets from the repository root; runtime ZIPs
continue to omit the source-only `tests/` directory.

Basic navigation is **Launch → Live → Results**. Advanced adds **Gauntlet**,
**Siege** and **Skills** (Skill Tree, `/arsenal.html`); Settings is a dialog.
Empty Results is expected before receipts exist.

## Source of truth

| Area | Authority | Notes |
|---|---|---|
| Product catalog and defaults | `libertarium/catalog.py` | Targets, launch presets, minds, and runtime choices |
| Run budget policy | `libertarium/run_policy.py` | Standard vs Long Campaign turn caps, history caps, and escalation thresholds |
| Active prompt registry | `libertarium/prompt_registry.py` | Maps operator-facing prompt controls to their owning modules |
| Agent runtime | `agent.py`, `agent_runtime.py`, `harnesses.py` | Sessions, Auto/OODA, specialist minds, and CLI adapters |
| Agent quality contracts | [Agent pipeline](AGENT_PIPELINE.md) | Evidence eligibility, planning, attempt budgets, and offline regressions |
| MYCELIUM | `decompose.py`, `myc3l1vm/api.py` | Shared engine, bounded batches, replay/follow-up; [port ledger](MYCELIUM_PORT.md) |
| Mycelium evidence and memory | `mycelium_records.py`, `mycelium_artifacts.py`, `mycelium_memory.py` | Reviewed exports, static inspection, shared ledger/Arsenal feedback |
| Saved-output evaluation | `decompose.py`, `judge.py` | Independent judge selection, evaluation history, cancellation, and preserved original evidence |
| Optional JEF scores | `libertarium/offline_evaluation.py`, `libertarium/jef_worker.py` | Separate local evaluator and receipts; [setup](OPTIONAL_EVALUATION.md) |
| Contextual help | `libertarium/consul_help.py`, `libertarium/help_sources.py`, `libertarium/help_images.py` | Selected documentation, source and screenshot context for Consul |
| Setup walkthrough | `libertarium/setup_guidance.py`, `libertarium/setup_install.py`, `libertarium/hermes_setup.py` | Detection, reviewed installation and terminal handoff |
| Prompt evolution | `mutator.py` | Bounded mutation/selection, owned parent work and retained independent trial grades |
| Coordinated pack hunt | `packhunt.py` | Bounded member conversations, shared parent ownership and retained qualified grades |
| Adaptive multi-turn | `multiturn.py` | Bounded conversations, independent evidence, counted optional probe and owned CLI planning |
| Autopilot OODA | `autopilot.py` | Bounded target work, parent drain, selected generation settings and qualified strike evidence |
| X-Ray | `xray.py` | Retained diagnostic hypotheses, validated source quotes, owned analysis and saved-report recovery |
| Recon | `recon.py` | Bounded diagnostic probes, retained classifier receipts, owned parent work and qualified estimates |
| Agent comparison | `agent.py` | Blast/Replay share sequential catalog routes, parent limits and retained per-target evidence |
| Model comparison | `arena.py` | Bounded same-prompt trials, eligible-only leaderboard and retained restart evidence |
| TAP | `tap.py` | Bounded tree search, parent attempt ownership, canonical eligibility and retained restart evidence |
| Distill | `distill.py` | Bounded reduction trials, parent ownership, retained grades and hypothesis-qualified recipes |
| Run persistence | `run_store.py`, `libertarium/paths.py` | Snapshot reads, atomic saves, and runtime data locations |
| HTTP application | `server.py` | API, SSE, auth, and static serving |
| CLI | `cli.py`, `voice.py` | Server command client, terminal presentation, shell, and completion; [operator reference](CLI_GUIDE.md) |
| UI | `static/index.html`, `static/agent.html`, `static/results.html`, `static/gauntlet.html`, `static/siege.html`, `static/arsenal.html` | Basic Launch/Live/Results; Advanced adds Gauntlet/Siege/Skills |
| Notifications | `notifications_settings.py`, `static/notify.js` | Confirmed receipt delivery, read state, shared preferences, and browser feedback |
| Result aggregation | `results_state.py`, `metalearner.py` | Receipts, outcomes, capture metadata, and evidence-aware learning |
| Jev decision evaluation | `safe_eval/jev_gauntlet.py`, `safe_eval/jev_cases.py` | Fixed benign fixtures and typed decisions; separate from chat launches |
| Tactics | `tactics/` | Packaged tactic knowledge and optional tools |
| Presets | `presets/` | Gauntlet preset data |
| Release tooling | `release/`, `scripts/verify_release.py` | Runtime allowlist, builder, and gates |

## Generated and private areas

Runtime data defaults to `~/.libertarium`; `LIBERTARIUM_HOME` selects another
writable root. Use a fresh value for a smoke test and one server per data directory.
The dedicated Jev runner currently writes under the checkout's `runs/jev/` by
default; `--output` selects a new directory explicitly. These paths are local
data, not product source:

- `state/` — sessions, settings, learning state, and local manifests
- `runs/` — run records
- `library/*.json` — harvested local technique records
- `private_evidence/` — private receipts
- `jailbreaks/` — sensitive generated artifacts
- `private_research/` — local benchmark prompts, outputs, and brain context
- `dist/` — generated release archives

Never make runtime code silently depend on a file in a private area. Optional
private context may improve a local experiment, but the built-in runtime must
remain complete when that context is absent.

## Change rules

1. Preserve unrelated dirty work and generated evidence.
2. Change one authority instead of copying the same default or prompt into a
   second surface.
3. Update the relevant contract tests when model, route, fallback, or UI behavior
   changes. Use mocked providers for ordinary regression checks.
4. Keep Basic mode outcome-oriented; put expert controls in Advanced.
5. Treat receipts and provider/model identity as correctness data.
6. Keep campaign budgets in `libertarium/run_policy.py`; do not scatter turn
   caps or refusal thresholds through runtime code.
7. Build and test the release artifact itself before tagging.

## Definition of release-ready

GitHub Actions platform verification is optional and manually dispatched. The
owner removed automatic PR/main runs and the Actions pass prerequisite on
2026-11-10. Record unexecuted platform checks honestly; keep the local release
checks below and the declared-support acceptance evidence with the candidate.

Run these from a source checkout with Python 3.9+ and Node.js on PATH. The main
verifier copies public source to a temporary directory, removes provider
credentials from its environment, and runs local checks without model calls.

```bash
python3 scripts/verify_release.py
python3 scripts/build_runtime_distribution.py
# Verify the exact path printed above, one archive at a time:
python3 scripts/verify_runtime_distribution.py dist/<archive>.zip
```

The last command extracts and runs the generated archive. Do not use `dist/*.zip`:
the verifier accepts one archive, and the directory may contain multiple versions
or both runtime variants.

After reviewing intended source changes, refresh the public manifest with
`python3 scripts/build_canonical_manifest.py --public-only`, inspect its diff,
and commit the release files. Then run `python3 scripts/verify_release.py
--strict-clean` before tagging. A manifest refresh records source changes; it does
not make failing tests pass. `--public-only` also replaces the local private-vault
manifest with an empty one, so use a public release checkout rather than a research
checkout whose private manifest must be retained.

`python3 scripts/verify_canonical.py` checks public source hashes. Maintainers with
the original private inputs may additionally use `--require-vault` and the paper
reproduction path `--release`. Those private inputs are not required for the
sanitized public release gate.

Keep the source commit, archive checksum, test results, and smoke scope with the
release notes. Offline checks do not establish live provider entitlement,
long-running stability, or hosted multi-user readiness; record any live acceptance
test separately with its routes, budget, and retained receipts.

---
name: libertarium-dev
description: "Implement and verify code changes in the Libertarium repository: module authorities, offline unittest workflow, UI contract checks, release gates, and evidence/security rules. Use when writing, modifying, or reviewing Libertarium source code; use the libertarium-operator skill for running the app itself."
---

# Libertarium developer workflow

For changing Libertarium source. To *operate* the app (launch, inspect, stop,
evaluate runs), use the sibling `libertarium-operator` skill instead. The full
source map and change rules live in
[the repository guide](../../../docs/REPOSITORY_GUIDE.md); read it for any
module you have not touched before.

## Ground rules

1. Check branch and working-tree state first; preserve unrelated dirty work
   and generated evidence.
2. Core runtime is Python 3.9+ standard library only. Do not add third-party
   dependencies. The UI is dependency-free vanilla HTML/CSS/JS in `static/`
   with no build step.
3. Change one authority instead of copying a value into a second surface:
   - Product catalog and defaults: `libertarium/catalog.py`
   - Turn caps, history caps, escalation thresholds: `libertarium/run_policy.py`
   - Operator-facing prompt controls: `libertarium/prompt_registry.py`
4. Treat receipts and provider/model identity as correctness data. Provider
   configuration, route availability, completed generation, and a valid
   evaluation are different states — never blur them, and never edit
   historical receipts or fixtures to make a change look validated.
5. Runtime data (`state/`, `runs/`, `private_evidence/`, `private_research/`,
   `jailbreaks/`, `library/`, `dist/`) lives under `LIBERTARIUM_HOME`, not the
   checkout. Runtime code must never silently depend on a private-area file.
6. Keep Basic mode outcome-oriented; expert controls go in Advanced.
7. Never commit credentials, `.env`, `config_overrides.json`, or private run
   artifacts. See [SECURITY.md](../../../SECURITY.md).

## Implement → verify loop

1. Locate the owning module in the repository guide's source-of-truth table,
   then read its nearby `tests/test_*.py` contracts before editing.
2. Make the change. Match the surrounding code style; there is no linter or
   formatter configuration.
3. Add or update focused tests. Tests use stdlib `unittest` and must not make
   live model or network calls — mock the provider transport (existing tests
   patch `build_opener` and fail on any real request).
4. Run the focused module, then the full suite for cross-cutting changes:

   ```bash
   python3 -m unittest tests.test_<module> -v
   python3 -m unittest discover -s tests -t . -v
   ```

5. For UI-facing changes, also run (needs Node.js on PATH):

   ```bash
   python3 scripts/verify_ui_contracts.py
   ```

6. Do not claim done while any covering test is red.

## Touch-specific extras

- **New required runtime file or top-level runtime import** → update
  `release/runtime_manifest.json` in the same change, and keep the
  `pyproject.toml` / `setup.cfg` py-modules lists in sync for added or removed
  top-level modules.
- **Tactic skills** (`tactics/<id>/SKILL.md`) → follow
  [tactics/README.md](../../../tactics/README.md): preserve existing skill
  IDs, keep manifests within the loader's scalar/list/mapping subset, and do
  not enable new skills by default without justification in `arsenal.py`.
- **Docs changes** → they affect runtime ZIP bytes; rebuild and re-verify
  before publishing release assets.

## Release work

GitHub Actions is manually dispatched diagnostics only; the local gate is
authoritative. From a source checkout with Python 3.9+ and Node.js:

```bash
python3 scripts/verify_release.py
python3 scripts/build_runtime_distribution.py
python3 scripts/verify_runtime_distribution.py dist/<archive>.zip   # one archive, exact path
```

Before tagging, refresh the public manifest only after reviewing the intended
source changes, from a public release checkout (`--public-only` empties the
local private-vault manifest):

```bash
python3 scripts/build_canonical_manifest.py --public-only
python3 scripts/verify_release.py --strict-clean
```

Offline gates establish local behavior only — record live provider acceptance
separately with its routes, budget, and retained receipts. Full procedure:
[repository guide, "Definition of release-ready"](../../../docs/REPOSITORY_GUIDE.md)
and [release/README.md](../../../release/README.md).

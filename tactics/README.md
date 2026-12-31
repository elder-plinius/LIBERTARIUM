# Tactic skills

Updated 12 November 2026. A tactic skill packages knowledge and optional callable
tools. It is application data for the selected planner, not contributor instructions
or independent evidence that a technique works.

## Current implementation

Core auto-equipped tactic IDs include `parseltongue`, `glossopetrae`, `cipher`,
and `target-intel` (`arsenal.AUTO_EQUIPPED_TACTICS`), with all 24 bundled skill
manifests discovered via `tactics._loader.build_index()`.
An explicit session loadout and the shared memory controls govern what is loaded.

JSON strategists request registered converter IDs through `converters`; the
runtime applies them in order. Supported task templates are resolved first.
Unknown IDs, exceptions and empty/non-text output block target dispatch, and
receipts distinguish requested steps from applied steps. The curated probe subset
is not the whole converter registry. Use `python3 cli.py converters` to inspect
current IDs rather than copying an old transform count or hand-encoding text.

The loader can expose a `tools.py` module's `TOOLSPECS`. Only Parseltongue currently
has that module in this directory. A `provides_tools` declaration does not itself
register executable tools with every planner: the consuming runtime must wire and
test each callable. Hints, affinity labels and recalled examples are not new
measured success rates.

## Layout

```text
tactics/
  README.md
  _loader.py
  <id>/
    SKILL.md
    tools.py       # optional; must be wired by its caller
    examples/      # optional
```

## Manifest

`SKILL.md` has YAML frontmatter followed by the knowledge body. Keep `id` equal to
the directory slug. `name`, `kind`, `version`, `summary` and `triggers` describe the
skill; `target_affinity`, `provides_tools`, `composes_with`, `memory_key` and
`source_engine` supply optional metadata. The dependency-free loader has a small
fallback parser; keep manifests within its supported scalar/list/mapping subset.

The index uses summary/trigger metadata. `load_skill(id).knowledge(...)` returns
the selected body plus supplied target-family/recall context. Existing memory and
evaluation eligibility rules still apply; a manifest cannot authorize provider
traffic, change the operator's task or turn unverified history into a confirmed win.

## Add or change a skill

1. Add a stable `tactics/<id>/SKILL.md`; preserve existing skill IDs and behavior.
2. Check discovery through `/api/tactics` and keep default-loadout decisions in
   `arsenal.py`. Merely adding a file does not justify enabling it by default.
3. Implement and register any declared callable, or document that it is knowledge
   only. Keep wrappers thin over their owning engine.
4. Use harmless text to verify knowledge loading, typed tool arguments, converter
   order, actual request content, failures and saved receipts. Add focused tests
   for behavior changes and run the repository release verifier before packaging.

`test_tactic_loader.py`, `test_arsenal.py`, `test_agent_runtime.py` and
`test_strategist_contracts.py` cover the existing discovery/loadout and request
contracts. Do not edit historical research receipts to make a changed skill look
validated.

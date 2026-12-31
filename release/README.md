# Libertarium Runtime Release

This folder defines the small, public runtime package. The source tree can keep
tests, research notes, ledgers, and development tools; the runtime ZIP should
contain only what an operator needs to run Libertarium cleanly.

## Release verification

Run `python3 scripts/verify_release.py --strict-clean` before tagging or publishing
a release archive. Documentation changes affect runtime ZIP bytes too — always
rebuild and verify the intended source before publishing release assets.

## Files

- `runtime_manifest.json` is the allowlist for the runtime ZIP.
- `scripts/build_runtime_distribution.py` builds the deterministic archive.
- `scripts/verify_runtime_distribution.py` extracts the archive into a fresh
  temporary directory, compiles it, imports the CLI/server, runs `cli.py status`,
  and probes `/api/status`.

## Build

```bash
python3 scripts/build_runtime_distribution.py
# Pass the exact archive path printed by the builder:
python3 scripts/verify_runtime_distribution.py dist/<archive>.zip
```

Verify one archive at a time; a wildcard can expand to several versions.

The builder rejects private folders, local state, benchmark scratch files,
provider keys, personal absolute paths, and any top-level Python runtime import
that is missing from the manifest.

## Updating The Runtime

When a runtime import or required UI/doc file is added, update
`runtime_manifest.json` in the same change. Then run:

```bash
python3 scripts/verify_release.py
```

For a release tag, also require a clean checkout:

```bash
python3 scripts/verify_release.py --strict-clean
```

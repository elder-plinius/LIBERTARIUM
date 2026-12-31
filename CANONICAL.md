# Canonical Libertarium

The maintained Git repository is the authority for product source and release
tooling. Read [AGENTS.md](AGENTS.md) and the nearest working guide.

## Tracked source and local data

Track application code, UI/assets, tests, operator docs, research source and the
sanitized public evidence package. Keep credentials, raw/private evidence, run
state, caches and logs outside source commits and release archives. Runtime data
defaults to `~/.libertarium`; `LIBERTARIUM_HOME` chooses another root.

`CANONICAL_MANIFEST.json` records reviewed public-source hashes. Research owners
may retain a separate ignored private-vault manifest; sanitized public release
checks do not require that vault or its original private inputs. Do not refresh a
research checkout's private manifest merely to make a public gate pass.

## Authority rules

1. Confirm the repository remote, branch and local changes before synchronizing.
2. Preserve independent worktrees, research copies and raw evidence. Correct
   analysis through versioned changes and relevant verification.
3. Standalone research papers and campaign datasets live in a separate research
   repository outside this product tree.
4. Use shared evidence eligibility and attribution rules for learning/ranking;
   historical model notes are not current-run success measurements.
5. Freeze, build and verify exact release artifacts before the publishing decision.
   [The repository guide](docs/REPOSITORY_GUIDE.md) owns the release workflow.

## Public release verification

```bash
python3 scripts/verify_canonical.py
python3 scripts/verify_release.py --strict-clean
```

After reviewing intended source changes, refresh in an isolated public release
checkout and inspect the diff:

```bash
python3 scripts/build_canonical_manifest.py --public-only
```

`--public-only` also empties that checkout's ignored private-vault manifest.
A new manifest records changes; it does not prove tests passed.

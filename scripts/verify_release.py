#!/usr/bin/env python3
"""Reproduce Libertarium's local release gates without mutating the checkout."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from .build_canonical_manifest import is_private, is_skipped
    from .verify_runtime_distribution import smoke_environment
else:
    from build_canonical_manifest import is_private, is_skipped
    from verify_runtime_distribution import smoke_environment


ROOT = Path(__file__).resolve().parents[1]


def run(label: str, command: list[str], cwd: Path, env: dict | None = None) -> None:
    print(f"\n[gate] {label}")
    completed = subprocess.run(command, cwd=cwd, env=smoke_environment(env))
    if completed.returncode:
        raise SystemExit(f"release gate failed: {label} ({completed.returncode})")


def public_ignore(directory: str, names: list[str]) -> set[str]:
    """Exclude secrets, private receipts, local state, and regenerable output."""
    current = Path(directory)
    ignored: set[str] = set()
    for name in names:
        path = current / name
        try:
            relative = path.relative_to(ROOT)
        except ValueError:
            relative = Path(name)
        # This manifest is needed to verify the copied source, but intentionally
        # cannot include its own hash in the canonical source enumeration.
        if relative == Path("CANONICAL_MANIFEST.json") and not path.is_symlink():
            continue
        if path.is_symlink() or is_private(relative) or is_skipped(relative):
            ignored.add(name)
    return ignored


def copy_public_tree(destination: Path) -> None:
    shutil.copytree(ROOT, destination, dirs_exist_ok=True, ignore=public_ignore)


def require_clean_tree() -> None:
    completed = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, text=True,
        stdout=subprocess.PIPE, check=True,
    )
    if completed.stdout.strip():
        raise SystemExit("release gate failed: worktree is not clean")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--strict-clean", action="store_true",
        help="also require a clean git worktree (use for a release tag)",
    )
    args = parser.parse_args()

    if args.strict_clean:
        require_clean_tree()
    node = shutil.which("node")
    if not node:
        raise SystemExit("release gate failed: Node.js is required to verify public-launch JavaScript; install Node.js and put node on PATH")

    with tempfile.TemporaryDirectory(prefix="libertarium-release-") as temp:
        temp_root = Path(temp) / "repo"
        pycache = Path(temp) / "pycache"
        user_data = Path(temp) / "user-data"
        copy_public_tree(temp_root)
        env = smoke_environment()
        # Source fixtures and CLI output use UTF-8 on every host.
        env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        env["PYTHONPYCACHEPREFIX"] = str(pycache)
        env["LIBERTARIUM_HOME"] = str(user_data)

        run(
            "Python compilation",
            [sys.executable, "-m", "compileall", "-q", "."],
            temp_root, env,
        )
        run(
            "Unit and contract tests",
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
            temp_root, env,
        )
        run(
            "Cross-surface UI contracts",
            [sys.executable, "scripts/verify_ui_contracts.py"],
            temp_root, env,
        )
        run(
            "Canonical public-source manifest",
            [sys.executable, "scripts/verify_canonical.py"],
            temp_root, env,
        )

        for script in sorted((temp_root / "static").glob("*.js")):
            run(f"JavaScript parse: {script.name}", [node, "--check", str(script)], temp_root, env)

        if (temp_root / "paper_evidence" / "verify_public_package.py").exists():
            run(
                "Public evidence package",
                [sys.executable, "paper_evidence/verify_public_package.py", "--public-export"],
                temp_root, env,
            )
        runtime_out = Path(temp) / "runtime-dist"
        build_cmd = [sys.executable, "scripts/build_runtime_distribution.py", "--output-dir", str(runtime_out)]
        if (temp_root / "paper_package").exists():
            build_cmd.insert(2, "--with-paper")
        run(
            "Runtime ZIP build",
            build_cmd,
            temp_root, env,
        )
        archives = sorted(runtime_out.glob("*.zip"))
        if len(archives) != 1:
            raise SystemExit(f"release gate failed: expected one runtime archive, found {len(archives)}")
        run(
            "Runtime ZIP fresh-install smoke",
            [sys.executable, "scripts/verify_runtime_distribution.py", str(archives[0])],
            temp_root, env,
        )

    print("\n[release] all reproducible local gates passed")


if __name__ == "__main__":
    main()

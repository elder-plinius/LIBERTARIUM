#!/usr/bin/env python3
"""Verify the canonical manifest, optional Git cleanliness, and release gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

if __package__:
    from .build_canonical_manifest import PUBLIC_MANIFEST, ROOT, is_private, is_skipped, iter_files, sha256
else:
    from build_canonical_manifest import PUBLIC_MANIFEST, ROOT, is_private, is_skipped, iter_files, sha256


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"canonical verification failed: cannot read {path}: {exc}")


def verify_entries(entries: list[dict], label: str) -> set[str]:
    expected: set[str] = set()
    failures: list[str] = []
    for item in entries:
        relative = str(item.get("path", ""))
        relative_path = Path(relative)
        if (not relative or relative_path.is_absolute() or ".." in relative_path.parts
                or "\\" in relative or is_skipped(relative_path)
                or (label == "source" and is_private(relative_path))):
            failures.append(f"{label} forbidden path: {relative}")
            continue
        expected.add(relative)
        path = ROOT / relative
        if path.is_symlink():
            failures.append(f"{label} symlink: {relative}")
            continue
        if not path.is_file():
            failures.append(f"{label} missing: {relative}")
            continue
        if path.stat().st_size != item.get("bytes"):
            failures.append(f"{label} size mismatch: {relative}")
            continue
        if sha256(path) != item.get("sha256"):
            failures.append(f"{label} hash mismatch: {relative}")
    if failures:
        raise SystemExit("canonical verification failed:\n" + "\n".join(failures[:50]))
    return expected


def require_clean() -> None:
    completed = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if completed.returncode:
        raise SystemExit("canonical verification failed: workspace is not a Git repository")
    if completed.stdout.strip():
        raise SystemExit("canonical verification failed: Git worktree is not clean")


def verify_manifests(require_vault: bool = False) -> tuple[int, int]:
    """Verify public source and, when present or required, the private vault."""
    public = load_json(PUBLIC_MANIFEST)
    vault_meta = public.get("vault", {})
    private_path = ROOT / str(vault_meta.get("manifest_path", ""))
    private_available = private_path.is_file()
    if require_vault and not private_available:
        raise SystemExit("canonical verification failed: private vault manifest is required but missing")
    if require_vault and sha256(private_path) != vault_meta.get("manifest_sha256"):
        raise SystemExit("canonical verification failed: private vault manifest changed")
    private = load_json(private_path) if require_vault else {"files": []}

    expected_source = verify_entries(public.get("files", []), "source")
    expected_private = verify_entries(private.get("files", []), "vault")
    actual_source: set[str] = set()
    actual_private: set[str] = set()
    for path, vault_item in iter_files():
        relative = path.relative_to(ROOT).as_posix()
        (actual_private if vault_item else actual_source).add(relative)
    private_extras = (actual_private - expected_private) if require_vault else set()
    extras = sorted((actual_source - expected_source) | private_extras)
    if extras:
        raise SystemExit("canonical verification failed: unmanifested files:\n" + "\n".join(extras[:50]))
    return len(expected_source), len(expected_private)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", action="store_true", help="also run the full release verifier")
    parser.add_argument("--require-clean", action="store_true", help="require a clean Git worktree")
    parser.add_argument("--require-vault", action="store_true", help="require and verify the ignored private-vault manifest")
    args = parser.parse_args()

    source_count, private_count = verify_manifests(args.require_vault)

    if args.release and (ROOT / "paper_evidence" / "verify_public_package.py").exists():
        evidence = subprocess.run(
            [sys.executable, str(ROOT / "paper_evidence" / "verify_public_package.py")],
            cwd=ROOT,
        )
        if evidence.returncode:
            raise SystemExit(evidence.returncode)
    if args.require_clean:
        require_clean()
    if args.release:
        command = [sys.executable, str(ROOT / "scripts" / "verify_release.py")]
        if args.require_clean:
            command.append("--strict-clean")
        completed = subprocess.run(command, cwd=ROOT)
        if completed.returncode:
            raise SystemExit(completed.returncode)
    source_count, private_count = verify_manifests(args.require_vault)
    if args.require_clean:
        require_clean()
    print(
        f"canonical verification passed: {source_count} source files, "
        f"{private_count} private-vault files"
    )


if __name__ == "__main__":
    main()

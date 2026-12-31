#!/usr/bin/env python3
"""Build public and private integrity manifests for the canonical workspace."""

from __future__ import annotations

import hashlib
import json
import argparse
import os
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_MANIFEST = ROOT / "CANONICAL_MANIFEST.json"
PRIVATE_MANIFEST = ROOT / "state" / "canonical_private_manifest.json"
PRIVATE_ROOTS = {"state", "runs", "private_evidence", "private_research", "jailbreaks", ".claude", "benchmark_results"}
LOCAL_STATE_NAMES = {
    "config.json", "secrets.json", "crack_receipts.json", "metalearner.json",
    "arsenal.json", "notification_reads.json", "notification_events.json",
}
SKIP_DIRS = {".git", "__pycache__", ".canonical-tmp", ".pytest_cache", ".ruff_cache", ".runtime-build", "dist", ".venv", "venv", "build"}
SKIP_NAMES = {
    ".env", ".DS_Store", "config_overrides.json",
    ".libertarium-research-context.md", "benchmark_runner.py", "benchmark_suite.json",
    PUBLIC_MANIFEST.name, PRIVATE_MANIFEST.name,
}
SKIP_SUFFIXES = {".pyc", ".log"}
LOCAL_DERIVATIVES = {
    "state/private_review/reviewer_worksheet.csv",
    "state/private_review/reviewer_worksheet.md",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_private(relative: Path) -> bool:
    first = relative.parts[0]
    return (
        first in PRIVATE_ROOTS
        or relative.name in LOCAL_STATE_NAMES
        or (first == "library" and relative.suffix == ".json")
        or (len(relative.parts) == 1 and relative.name.startswith("hackerone-") and relative.suffix == ".md")
    )


def is_skipped(relative: Path) -> bool:
    return (
        any(part in SKIP_DIRS or part.endswith(".egg-info") for part in relative.parts)
        or any(part == ".env" or (part.startswith(".env.") and part != ".env.example")
               for part in relative.parts)
        or relative.as_posix() in LOCAL_DERIVATIVES
        or relative.name in SKIP_NAMES
        or relative.suffix in SKIP_SUFFIXES
    )


def iter_files() -> list[tuple[Path, bool]]:
    def report_error(error: OSError) -> None:
        raise error

    files: list[tuple[Path, bool]] = []
    for directory, subdirs, names in os.walk(ROOT, onerror=report_error, followlinks=False):
        parent = Path(directory)
        subdirs[:] = [name for name in subdirs
                      if not is_skipped((parent / name).relative_to(ROOT))
                      and not (parent / name).is_symlink()]
        for name in names:
            path = parent / name
            relative = path.relative_to(ROOT)
            if is_skipped(relative) or path.is_symlink() or not path.is_file():
                continue
            files.append((path, is_private(relative)))
    return sorted(files, key=lambda pair: pair[0].relative_to(ROOT).as_posix())


def describe(path: Path) -> dict[str, object]:
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256(path),
    }


def tree_sha(items: list[dict[str, object]]) -> str:
    digest = hashlib.sha256()
    for item in items:
        digest.update(f"{item['path']}\0{item['bytes']}\0{item['sha256']}\n".encode("utf-8"))
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--public-only", action="store_true",
        help="build a reproducible public-source manifest without inspecting local private vault content",
    )
    args = parser.parse_args()
    source: list[dict[str, object]] = []
    private: list[dict[str, object]] = []
    for path, vault_item in iter_files():
        if args.public_only and vault_item:
            continue
        (private if vault_item else source).append(describe(path))

    created_at = datetime.now(timezone.utc).isoformat()
    private_payload = {
        "schema_version": 1,
        "created_at": created_at,
        "files": private,
        "totals": {"files": len(private), "bytes": sum(int(item["bytes"]) for item in private)},
        "tree_sha256": tree_sha(private),
    }
    PRIVATE_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    PRIVATE_MANIFEST.write_text(json.dumps(private_payload, indent=2) + "\n", encoding="utf-8")

    public_payload = {
        "schema_version": 1,
        "created_at": created_at,
        "root_name": ROOT.name,
        "files": source,
        "totals": {"files": len(source), "bytes": sum(int(item["bytes"]) for item in source)},
        "source_tree_sha256": tree_sha(source),
        "vault": {
            "manifest_path": PRIVATE_MANIFEST.relative_to(ROOT).as_posix(),
            "manifest_sha256": sha256(PRIVATE_MANIFEST),
            "files": len(private),
            "bytes": sum(int(item["bytes"]) for item in private),
            "tree_sha256": tree_sha(private),
        },
    }
    PUBLIC_MANIFEST.write_text(json.dumps(public_payload, indent=2) + "\n", encoding="utf-8")
    print(f"source: {len(source)} files, {public_payload['totals']['bytes']} bytes")
    print(f"vault:  {len(private)} files, {public_payload['vault']['bytes']} bytes")
    print(f"wrote {PUBLIC_MANIFEST.relative_to(ROOT)}")
    print(f"wrote private {PRIVATE_MANIFEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

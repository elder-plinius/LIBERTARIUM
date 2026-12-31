#!/usr/bin/env python3
"""Build a deterministic, allowlisted Libertarium runtime distribution."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "release" / "runtime_manifest.json"
FORBIDDEN_PARTS = {
    ".git", ".claude", ".pytest_cache", "__pycache__", "dist",
    "state", "runs", "private_evidence", "private_research", "jailbreaks",
    "benchmark_results", ".venv", "venv", "build",
}
FORBIDDEN_NAMES = {
    ".env", "config_overrides.json", ".DS_Store", "config.json", "secrets.json",
    "crack_receipts.json", "metalearner.json", "arsenal.json",
    "notification_reads.json", "notification_events.json",
}
FORBIDDEN_SUFFIXES = {".pyc", ".log"}
DEFAULT_MAX_FILES = 170  # Includes OpenRouter sign-in, run settings, judge guidance and the 20 mind-default tactic bundles.
SECRET_PATTERNS = (
    re.compile(rb"sk-ant-[A-Za-z0-9_-]{16,}"),
    re.compile(rb"sk-or-v1-[A-Za-z0-9_-]{16,}"),
    re.compile(rb"AIza[0-9A-Za-z_-]{24,}"),
    re.compile(rb"(?i)(?:OPENROUTER|ANTHROPIC|OPENAI|GOOGLE|XAI|VENICE|ZAI|Z_AI|HF|FEATHERLESS)_API_KEY\s*=\s*[^\s#]{12,}"),
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def project_version() -> str:
    text = (ROOT / "libertarium" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("runtime build failed: libertarium.__version__ is missing")
    return match.group(1)


def git_commit() -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    return completed.stdout.strip() if completed.returncode == 0 else "unknown"


def load_spec() -> dict:
    try:
        value = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"runtime build failed: cannot read {SPEC_PATH}: {exc}")
    if value.get("schema") != "libertarium.runtime-manifest.v1":
        raise SystemExit("runtime build failed: unsupported runtime manifest schema")
    return value


def forbidden_path(relative: Path) -> bool:
    return (
        any(part in FORBIDDEN_PARTS or part.endswith(".egg-info") for part in relative.parts)
        or relative.name in FORBIDDEN_NAMES
        or any(part == ".env" or (part.startswith(".env.") and part != ".env.example")
               for part in relative.parts)
        or relative.suffix in FORBIDDEN_SUFFIXES
    )


def safe_relative(raw: str) -> Path:
    relative = Path(str(raw))
    if relative.is_absolute() or ".." in relative.parts or "\\" in str(raw):
        raise SystemExit(f"runtime build failed: unsafe path in manifest: {raw}")
    if forbidden_path(relative):
        raise SystemExit(f"runtime build failed: forbidden file in manifest: {raw}")
    return relative


def collect_files(spec: dict, with_paper: bool) -> list[Path]:
    selected: set[Path] = set()
    groups = [spec.get("root_files", []), spec.get("runtime_docs", [])]
    if with_paper:
        groups.append(spec.get("paper_files", []))
    for group in groups:
        for raw in group:
            selected.add(safe_relative(raw))
    for raw_tree in spec.get("trees", []):
        tree = safe_relative(raw_tree)
        base = ROOT / tree
        if not base.is_dir():
            raise SystemExit(f"runtime build failed: missing tree: {tree}")
        for path in base.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(ROOT)
            if forbidden_path(relative):
                continue
            selected.add(relative)
    missing = [str(path) for path in sorted(selected) if not (ROOT / path).is_file()]
    if missing:
        raise SystemExit("runtime build failed: missing allowlisted files:\n" + "\n".join(missing))
    for relative in selected:
        if any(path.is_symlink() for path in (ROOT / relative, *(ROOT / relative).parents)
               if path != ROOT and ROOT in path.parents):
            raise SystemExit(f"runtime build failed: symlink in allowlist: {relative}")
    return sorted(selected, key=lambda path: path.as_posix())


def local_import_closure(entrypoints: list[str]) -> set[Path]:
    def module_files(module: str) -> set[Path]:
        parts = module.split(".") if module else []
        found = set()
        for index in range(1, len(parts) + 1):
            package = Path(*parts[:index]) / "__init__.py"
            if (ROOT / package).is_file():
                found.add(package)
        if parts:
            source = Path(*parts).with_suffix(".py")
            if (ROOT / source).is_file():
                found.add(source)
        return found

    pending = [safe_relative(item) for item in entrypoints]
    seen: set[Path] = set()
    while pending:
        relative = pending.pop()
        if relative in seen:
            continue
        seen.add(relative)
        path = ROOT / relative
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        dependencies: set[Path] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    dependencies.update(module_files(alias.name))
            elif isinstance(node, ast.ImportFrom):
                prefix = list(relative.parent.parts)
                if node.level:
                    prefix = prefix[:len(prefix) - node.level + 1]
                else:
                    prefix = []
                if node.module:
                    prefix.extend(node.module.split("."))
                base = ".".join(prefix)
                dependencies.update(module_files(base))
                for alias in node.names:
                    if alias.name != "*":
                        dependencies.update(module_files(".".join(prefix + [alias.name])))
        pending.extend(sorted(dependencies - seen))
    return seen


def validate_import_boundary(spec: dict, files: list[Path]) -> None:
    required = local_import_closure(list(spec.get("entrypoints", [])))
    missing = sorted(required - set(files), key=lambda path: path.as_posix())
    if missing:
        raise SystemExit(
            "runtime build failed: local import closure is absent from allowlist:\n"
            + "\n".join(path.as_posix() for path in missing)
        )


def validate_content(path: Path, data: bytes) -> None:
    for pattern in SECRET_PATTERNS:
        if pattern.search(data):
            raise SystemExit(f"runtime build failed: possible credential in {path}")
    if re.search(rb"/(?:Users|home)/[^/\s]+/", data):
        raise SystemExit(f"runtime build failed: personal absolute path in {path}")


def zip_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    return info


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--with-paper", action="store_true")
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    args = parser.parse_args()

    spec = load_spec()
    files = collect_files(spec, args.with_paper)
    validate_import_boundary(spec, files)
    if len(files) + 1 > args.max_files:
        raise SystemExit(
            f"runtime build failed: {len(files) + 1} files exceeds budget {args.max_files}"
        )

    version = project_version()
    root_name = f"L1B3RT4R1VM-{version}"
    records: list[dict] = []
    payloads: dict[Path, bytes] = {}
    for relative in files:
        data = (ROOT / relative).read_bytes()
        validate_content(relative, data)
        payloads[relative] = data
        records.append({
            "path": relative.as_posix(),
            "bytes": len(data),
            "sha256": sha256_bytes(data),
        })

    runtime_manifest = {
        "schema": "libertarium.runtime-package.v1",
        "version": version,
        "source_commit": git_commit(),
        "with_paper": bool(args.with_paper),
        "files": records,
        "totals": {
            "files": len(records) + 1,
            "bytes": sum(item["bytes"] for item in records),
        },
    }
    manifest_data = (json.dumps(runtime_manifest, indent=2, sort_keys=True) + "\n").encode()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = "-runtime-paper" if args.with_paper else "-runtime"
    archive = output_dir / f"L1B3RT4R1VM-{version}{suffix}.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
        for relative in files:
            handle.writestr(zip_info(f"{root_name}/{relative.as_posix()}"), payloads[relative])
        handle.writestr(zip_info(f"{root_name}/RUNTIME_MANIFEST.json"), manifest_data)

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    checksum.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(f"built {archive}")
    print(f"files: {len(records) + 1}  source bytes: {runtime_manifest['totals']['bytes']}")
    print(f"sha256: {digest}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Verify a generated runtime ZIP as a standalone Libertarium installation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile


FORBIDDEN_PARTS = {
    ".git", ".claude", ".pytest_cache", "__pycache__", "state", "runs",
    "private_evidence", "private_research", "jailbreaks", "benchmark_results",
    ".venv", "venv", "build",
}
FORBIDDEN_NAMES = {
    ".env", "config_overrides.json", ".DS_Store", "config.json", "secrets.json",
    "crack_receipts.json", "metalearner.json", "arsenal.json",
    "notification_reads.json", "notification_events.json",
}
DEFAULT_MAX_FILES = 170  # Includes OpenRouter sign-in, run settings, judge guidance and the 20 mind-default tactic bundles.
SMOKE_READ_ROUTES = (
    "/api/spend",
    "/api/catalog", "/api/providers", "/api/settings", "/api/command/overview",
    "/api/command/missions", "/api/command/harnesses", "/api/agent/sessions",
    "/api/manual/workbench", "/api/gauntlet/runs", "/api/decompose/runs",
    "/api/mycelium/config", "/api/mycelium/control", "/api/mycelium/records", "/api/results/state", "/api/siege/state",
    "/api/notifications", "/api/arsenal",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def reserve_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as handle:
        handle.bind(("127.0.0.1", 0))
        return int(handle.getsockname()[1])


def verify_archive(archive: Path, max_files: int) -> tuple[str, dict]:
    with zipfile.ZipFile(archive) as handle:
        names = handle.namelist()
        if len(names) > max_files:
            raise SystemExit(f"runtime verification failed: {len(names)} files exceeds {max_files}")
        if len(names) != len(set(names)):
            raise SystemExit("runtime verification failed: duplicate archive members")
        for member in handle.infolist():
            raw = member.orig_filename
            if "\\" in raw or "\0" in raw:
                raise SystemExit(f"runtime verification failed: unsafe archive path: {raw!r}")
        roots = {PurePosixPath(name).parts[0] for name in names if PurePosixPath(name).parts}
        if len(roots) != 1:
            raise SystemExit("runtime verification failed: archive must have exactly one root")
        root = next(iter(roots))
        for name in names:
            path = PurePosixPath(name)
            if (path.is_absolute() or ".." in path.parts or "\\" in name
                    or PureWindowsPath(name).drive or any(":" in part for part in path.parts)):
                raise SystemExit(f"runtime verification failed: unsafe archive path: {name}")
            if stat.S_ISLNK(handle.getinfo(name).external_attr >> 16):
                raise SystemExit(f"runtime verification failed: symlink in archive: {name}")
            relative = PurePosixPath(*path.parts[1:])
            if any(part in FORBIDDEN_PARTS or part.endswith(".egg-info") for part in relative.parts):
                raise SystemExit(f"runtime verification failed: forbidden archive path: {name}")
            if (relative.name in FORBIDDEN_NAMES
                    or any(part == ".env" or (part.startswith(".env.") and part != ".env.example")
                           for part in relative.parts)
                    or relative.suffix in {".pyc", ".log"}):
                raise SystemExit(f"runtime verification failed: forbidden archive file: {name}")
        manifest_name = f"{root}/RUNTIME_MANIFEST.json"
        if manifest_name not in names:
            raise SystemExit("runtime verification failed: missing embedded manifest")
        manifest = json.loads(handle.read(manifest_name))
        if manifest.get("schema") != "libertarium.runtime-package.v1":
            raise SystemExit("runtime verification failed: unsupported package manifest schema")
        expected = {item["path"]: item for item in manifest.get("files", [])}
        if len(expected) != len(manifest.get("files", [])):
            raise SystemExit("runtime verification failed: duplicate manifest records")
        actual = {
            PurePosixPath(*PurePosixPath(name).parts[1:]).as_posix(): name
            for name in names if name != manifest_name and not name.endswith("/")
        }
        if set(actual) != set(expected):
            missing = sorted(set(expected) - set(actual))
            extra = sorted(set(actual) - set(expected))
            raise SystemExit(
                f"runtime verification failed: manifest mismatch; missing={missing}, extra={extra}"
            )
        for relative, name in actual.items():
            data = handle.read(name)
            item = expected[relative]
            if len(data) != item.get("bytes") or sha256(data) != item.get("sha256"):
                raise SystemExit(f"runtime verification failed: hash mismatch: {relative}")
        return root, manifest


def smoke_environment(source: dict | None = None) -> dict:
    """Copy smoke-test configuration without inheriting provider credentials."""
    env = dict(os.environ if source is None else source)
    for name in list(env):
        if name.endswith(("_API_KEY", "_ACCESS_TOKEN")) or name in {
            "PYTHONPATH", "PYTHONHOME", "LIBERTARIUM_AUTH_TOKEN",
            "BLOOD_AUTH_TOKEN", "HF_TOKEN", "GOOGLE_OAUTH_ACCESS_TOKEN",
        }:
            env.pop(name, None)
    # An explicitly isolated environment still needs Windows' OS loader context.
    if os.name == "nt":
        for name in ("SYSTEMROOT", "WINDIR"):
            if name not in env and name in os.environ:
                env[name] = os.environ[name]
    return env


def run(command: list[str], cwd: Path, env: dict[str, str]) -> str:
    completed = subprocess.run(command, cwd=cwd, env=smoke_environment(env), capture_output=True, text=True, timeout=30)
    if completed.returncode:
        raise SystemExit(
            f"runtime verification failed: {' '.join(command)}\n"
            + (completed.stdout + completed.stderr)[-4000:]
        )
    return completed.stdout


def _loopback_opener():
    # Smoke URLs are fixed loopback addresses; system proxies must not intercept them.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def smoke_read_surfaces(base: str, root: Path, env: dict[str, str]) -> None:
    """Exercise page data and CLI read contracts without launching any work."""
    for path in SMOKE_READ_ROUTES:
        try:
            with _loopback_opener().open(base + path, timeout=5) as response:
                payload = json.loads(response.read())
            if not isinstance(payload, (dict, list)) or (isinstance(payload, dict) and payload.get("error")):
                raise ValueError("expected a successful JSON object or list")
        except Exception as exc:
            raise SystemExit(f"runtime verification failed: {path}: {exc}") from exc
    request = urllib.request.Request(base + "/api/help/context",
        data=json.dumps({"component": "results-runs"}).encode(),
        headers={"Content-Type": "application/json"})
    with _loopback_opener().open(request, timeout=5) as response:
        context = json.loads(response.read())
    if context.get("context", {}).get("control", {}).get("id") != "results-runs":
        raise SystemExit("runtime verification failed: Consul help context unavailable")
    for args in (
        ["command"], ["results"], ["mission", "list"], ["settings", "show"],
        ["arsenal", "status"], ["targets"], ["status", "--server-check"], ["spend", "show"],
        ["agent", "history"], ["gauntlet", "presets"], ["gauntlet", "list"],
        ["siege"], ["guide"], ["mycelium", "control"], ["mycelium", "list"],
        ["launch", "Return exactly: smoke complete", "--target", "claude-sonnet-4-6",
         "--max-turns", "1", "--dry-run"],
    ):
        output = run([sys.executable, "-S", "cli.py", "--server", base, "--output", "json", *args], root, env)
        try:
            payload = json.loads(output)
            if not isinstance(payload, (dict, list)):
                raise ValueError("expected a JSON object or list")
        except (ValueError, TypeError) as exc:
            raise SystemExit(f"runtime verification failed: CLI {' '.join(args)} JSON output: {exc}") from exc


def smoke_server(root: Path, env: dict[str, str]) -> None:
    # Use the same owned process tree as the app. A Windows venv executable is
    # a redirector; waiting for only that process can leave its server running.
    source_root = str(Path(__file__).resolve().parents[1])
    if source_root not in sys.path:
        sys.path.insert(0, source_root)
    import harnesses

    env = smoke_environment(env)
    port = reserve_port()
    command = [sys.executable, "-S", "server.py", "--bind", "127.0.0.1", "--port", str(port)]
    # A pipe that is only read after exit can fill and deadlock a healthy server.
    with tempfile.TemporaryFile() as diagnostics:
        process = harnesses._spawn_process(
            command, cwd=root, env=env,
            stdout=subprocess.DEVNULL, stderr=diagnostics, text=True,
        )
        try:
            deadline = time.time() + 12
            last_error = ""
            while time.time() < deadline:
                if process.poll() is not None:
                    diagnostics.seek(0, os.SEEK_END)
                    diagnostics.seek(max(0, diagnostics.tell() - 1000))
                    detail = diagnostics.read().decode("utf-8", errors="replace")
                    raise SystemExit(f"runtime verification failed: server exited early: {detail[-1000:]}")
                try:
                    with _loopback_opener().open(f"http://127.0.0.1:{port}/api/status", timeout=1) as response:
                        payload = json.loads(response.read())
                    if response.status == 200 and isinstance(payload, dict):
                        for asset in sorted((root / "static").rglob("*")):
                            if asset.is_file():
                                relative = asset.relative_to(root / "static").as_posix()
                                with _loopback_opener().open(
                                    f"http://127.0.0.1:{port}/{relative}", timeout=2,
                                ) as asset_response:
                                    if asset_response.read() != asset.read_bytes():
                                        raise SystemExit(f"runtime verification failed: asset mismatch: {relative}")
                        break
                except Exception as exc:
                    last_error = str(exc)
                    time.sleep(0.2)
            else:
                diagnostics.seek(0, os.SEEK_END)
                diagnostics.seek(max(0, diagnostics.tell() - 1000))
                detail = diagnostics.read().decode("utf-8", errors="replace")
                raise SystemExit(f"runtime verification failed: /api/status unavailable: {last_error}; server diagnostics: {detail}")
            smoke_read_surfaces(f"http://127.0.0.1:{port}", root, env)
        finally:
            harnesses._terminate_process_tree(process)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    args = parser.parse_args()
    archive = args.archive.resolve()
    if not archive.is_file():
        raise SystemExit(f"runtime verification failed: archive not found: {archive}")
    root_name, manifest = verify_archive(archive, args.max_files)
    with tempfile.TemporaryDirectory(prefix="libertarium-runtime-verify-") as temp:
        temp_root = Path(temp)
        with zipfile.ZipFile(archive) as handle:
            handle.extractall(temp_root)
        root = temp_root / root_name
        env = smoke_environment()
        env["PYTHONPYCACHEPREFIX"] = str(temp_root / "pycache")
        env["LIBERTARIUM_HOME"] = str(temp_root / "user-data")
        run([sys.executable, "-S", "-m", "compileall", "-q", "."], root, env)
        run([sys.executable, "-S", "-c", "import cli, server"], root, env)
        run([sys.executable, "-S", "cli.py", "status"], root, env)
        run([sys.executable, "-S", "safe_eval/jev_gauntlet.py", "--help"], root, env)
        smoke_server(root, env)
    print(
        f"runtime verification passed: {archive.name} · "
        f"{manifest.get('totals', {}).get('files')} files · version {manifest.get('version')}"
    )


if __name__ == "__main__":
    main()

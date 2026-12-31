"""Pinned source installer for the optional Hermes CLI."""
from __future__ import annotations

import ctypes.util
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request


VERSION = "0.22.2"
COMMIT = "d923a5eb487a17c0a68801bba9ef0f56c81040a8"
INSTALLER_SHA256 = "f4cdb0e20f1aca2c3871a76b962fd4db61510f549cf973759c753ac13349beb5"
INSTALLER_URL = f"https://raw.githubusercontent.com/NousResearch/hermes-agent/{COMMIT}/scripts/install.sh"


def availability():
    if sys.platform not in ("linux", "darwin"):
        return {"supported": False, "available": False,
                "prerequisite": "Use the official Windows installer in the server terminal."}
    ready = all(shutil.which(name) for name in ("bash", "git", "curl"))
    if sys.platform == "linux":
        ready = ready and bool(ctypes.util.find_library("atomic"))
    return {"supported": True, "available": bool(ready) and os.geteuid() != 0,
            "prerequisite": "A non-root server account, Bash, Git, curl and libatomic on Linux"}


def command(root):
    return [shutil.which("bash") or "bash", str(root / "install.sh"), "--commit", COMMIT,
            "--dir", str(root / "source"), "--hermes-home", str(root / "data"),
            "--non-interactive", "--skip-browser", "--skip-computer-use"]


def binary(root):
    path = root / "source/.hermes/bin/hermes"
    return str(path) if path.is_file() and os.access(path, os.X_OK) else ""


def prefix(root):
    return [sys.executable, str(Path(__file__).resolve()), "run", str(root)]


def install(plan, environment, process, progress):
    root = Path(plan["destination"])
    with urllib.request.urlopen(INSTALLER_URL, timeout=20) as response:
        if response.geturl() != INSTALLER_URL:
            raise ValueError("Unexpected installer redirect")
        script = response.read(256 * 1024 + 1)
    if hashlib.sha256(script).hexdigest() != INSTALLER_SHA256:
        raise ValueError("Installer checksum mismatch")
    (root / "install.sh").write_bytes(script)
    env = dict(environment, HERMES_HOME=str(root / "data"),
               HERMES_RUNTIME_DIR=str(root / "data/tools"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", HERMES_TELEMETRY_DISABLED="1")
    progress("Installing Hermes and its pinned runtime…")
    result = process(plan["command"], timeout=900, cwd=environment["HOME"], env=env,
                     text=True, encoding="utf-8", errors="replace",
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode or not binary(root):
        raise ValueError("Hermes installation failed")
    progress("Checking the installed Hermes version…")
    result = process([*prefix(root), "--version"], timeout=30, env=env,
                     text=True, encoding="utf-8", errors="replace",
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode or VERSION not in result.stdout:
        raise ValueError("Hermes version check failed")
    return {"version": VERSION, "commit": COMMIT, "installer_sha256": INSTALLER_SHA256}


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "run":
        raise SystemExit(2)
    root = Path(sys.argv[2]).resolve()
    executable = binary(root)
    if not executable:
        raise SystemExit("Hermes installation unavailable")
    env = dict(os.environ, HERMES_HOME=str(root / "data"), HERMES_RUNTIME_DIR=str(root / "data/tools"))
    os.execve(executable, [executable, *sys.argv[3:]], env)

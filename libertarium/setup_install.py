"""Explicit, per-user CLI installs from fixed package names."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

from libertarium.paths import state_dir
from libertarium.session_activity import QueryError
from libertarium import hermes_setup


PACKAGES = {"codex": "@openai/codex", "claude": "@anthropic-ai/claude-code"}
TARGETS = {*PACKAGES, "computer", "hermes"}
_plans = {}
_jobs = {}
_lock = threading.RLock()


class InstallError(ValueError):
    pass


def _npm():
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        return None
    path = Path(npm).resolve()
    script = path.parent / "node_modules/npm/bin/npm-cli.js" if path.suffix.lower() in (".cmd", ".ps1") else path
    return [node, str(script)] if script.is_file() else None


def availability(target):
    if target == "hermes":
        return hermes_setup.availability()
    if target == "computer":
        return {"supported": True, "available": True, "prerequisite": "Python venv and pip support"}
    return {"supported": target in PACKAGES, "available": target in PACKAGES and _npm() is not None,
            "prerequisite": "Node.js 22 or later and npm"}


def _directory(target):
    return state_dir("installed_tools", target)


def _venv_python(root):
    return root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def managed_python():
    root = _directory("computer")
    try:
        record = json.loads((root / "current.json").read_text(encoding="utf-8"))
        identity = record["installation"]
        if not re.fullmatch(r"install-[a-f0-9]{32}", identity):
            return ""
        path = _venv_python(root / identity)
        return str(path) if path.is_file() else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def managed_binary(target):
    if target not in PACKAGES and target != "hermes":
        return ""
    root = _directory(target)
    try:
        record = json.loads((root / "current.json").read_text(encoding="utf-8"))
        identity = record["installation"]
        if not re.fullmatch(r"install-[a-f0-9]{32}", identity):
            return ""
        if target == "hermes":
            return hermes_setup.binary(root / identity)
        suffix = ".cmd" if os.name == "nt" else ""
        path = root / identity / "node_modules/.bin" / (target + suffix)
        if not path.resolve().is_relative_to((root / identity).resolve()):
            return ""
        return str(path) if path.is_file() else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _entry_command(root, target, node):
    package_json = root / "node_modules" / PACKAGES[target] / "package.json"
    with package_json.open(encoding="utf-8") as stream:
        package = json.loads(stream.read(65536))
    entry = package["bin"]
    entry = entry[target] if isinstance(entry, dict) else entry
    script = (package_json.parent / entry).resolve()
    if not script.is_relative_to(root.resolve()) or not script.is_file():
        raise ValueError("Executable outside installation")
    if script.suffix in (".js", ".mjs", ".cjs"):
        return [node, str(script)]
    return [str(script)]


def command_prefix(target, binary):
    managed = managed_binary(target)
    if not managed or Path(managed).resolve() != Path(binary).resolve():
        return [binary]
    if target == "hermes":
        return hermes_setup.prefix(Path(managed).parents[3])
    root = Path(managed).parent.parent.parent
    record = json.loads((root.parent / "current.json").read_text(encoding="utf-8"))
    node = shutil.which(record.get("node") or "node")
    if not node:
        raise ValueError("Node.js is required by the installed CLI")
    return _entry_command(root, target, node)


def _version(package):
    url = "https://registry.npmjs.org/" + package.replace("/", "%2f") + "/latest"
    with urllib.request.urlopen(url, timeout=20) as response:
        if response.geturl() != url:
            raise QueryError("Unexpected package registry redirect")
        raw = response.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise QueryError("Package metadata exceeds the size limit")
    value = json.loads(raw)
    version = value.get("version")
    if value.get("name") != package or not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?", version):
        raise QueryError("Invalid package metadata")
    return version


def preview(body):
    if (not isinstance(body, dict) or set(body) != {"target"}
            or not isinstance(body["target"], str) or body["target"] not in TARGETS):
        raise QueryError("Unknown installation target")
    target = body["target"]
    if target == "hermes":
        if not hermes_setup.availability()["available"]:
            raise QueryError(hermes_setup.availability()["prerequisite"])
        import harnesses
        if harnesses._binary(target):
            raise QueryError("This CLI is already detected. Use its official updater to change the installed version.", 409)
        identity = "install-" + uuid.uuid4().hex
        destination = _directory(target) / identity
        return _remember_plan({"id": identity, "target": target, "version": hermes_setup.VERSION,
                               "package": "Hermes Agent", "destination": str(destination),
                               "command": hermes_setup.command(destination), "created_at": time.time(),
                               "expires_at": time.time() + 900, "installer_sha256": hermes_setup.INSTALLER_SHA256,
                               "notice": "Downloads the official source installer and pinned runtime. Browser tools, computer use and sign-in are skipped."})
    if target == "computer":
        if managed_python():
            raise QueryError("The environment is already prepared. Use the displayed restart command.", 409)
        identity = "install-" + uuid.uuid4().hex
        destination = _directory(target) / identity
        commands = [[sys.executable, "-m", "venv", str(destination)],
                    [str(_venv_python(destination)), "-m", "pip", "install", "--no-input", "--disable-pip-version-check",
                     "--index-url", "https://pypi.org/simple", "anthropic", "mss", "pyautogui", "Pillow"]]
        plan = {"id": identity, "target": target, "version": "compatible with Python " + sys.version.split()[0],
                "package": "Computer-use dependencies", "destination": str(destination),
                "command": commands[0], "commands": commands, "created_at": time.time(), "expires_at": time.time() + 900}
        return _remember_plan(plan)
    npm = _npm()
    if npm is None:
        raise QueryError("Install Node.js 22 or later in the server environment, then recheck detection.")
    import harnesses
    if harnesses._binary(target):
        raise QueryError("This CLI is already detected. Use its official updater to change the installed version.", 409)
    try:
        check = harnesses._bounded_process([npm[0], "--version"], timeout=5, text=True,
                                           env=_environment(state_dir("setup_probe")),
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if check.returncode or not re.match(r"v(?:2[2-9]|[3-9][0-9])\.", check.stdout.strip()):
            raise QueryError("Node.js 22 or later is required")
        version = _version(PACKAGES[target])
    except QueryError:
        raise
    except Exception:
        raise QueryError("Could not read the package version. Check the server connection and retry.", 502) from None
    identity = "install-" + uuid.uuid4().hex
    destination = _directory(target) / identity
    command = [*npm, "install", "--prefix", str(destination), "--registry", "https://registry.npmjs.org",
               "--no-audit", "--no-fund", PACKAGES[target] + "@" + version]
    plan = {"id": identity, "target": target, "version": version, "package": PACKAGES[target],
            "destination": str(destination), "command": command, "created_at": time.time(),
            "expires_at": time.time() + 900}
    return _remember_plan(plan)


def _remember_plan(plan):
    with _lock:
        for key in list(_plans):
            if _plans[key]["expires_at"] < time.time():
                del _plans[key]
        if len(_plans) >= 8:
            del _plans[next(iter(_plans))]
        _plans[plan["id"]] = plan
    return copy.deepcopy(plan)


def latest(target):
    with _lock:
        matching = [value for value in _jobs.values() if value["target"] == target]
        return copy.deepcopy(matching[-1]) if matching else None


def _environment(directory):
    names = ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
    env = {key: os.environ[key] for key in names if key in os.environ}
    env.update(HOME=str(directory), USERPROFILE=str(directory), LANG="C.UTF-8", CI="1",
               NPM_CONFIG_USERCONFIG=str(directory / "npmrc"), NPM_CONFIG_GLOBALCONFIG=str(directory / "global-npmrc"),
               NPM_CONFIG_CACHE=str(directory / "cache"), NPM_CONFIG_UPDATE_NOTIFIER="false")
    return env


def start(body):
    if not isinstance(body, dict) or set(body) != {"plan_id"} or not isinstance(body["plan_id"], str):
        raise QueryError("Review an installation plan first")
    with _lock:
        if any(row["status"] == "installing" for row in _jobs.values()):
            raise QueryError("An installation is already running", 409)
        plan = _plans.pop(body["plan_id"], None)
        if plan is None or plan["expires_at"] < time.time():
            raise QueryError("Installation preview expired. Review it again.", 409)
        job = {key: plan[key] for key in ("id", "target", "version", "destination")}
        job.update(status="installing", started_at=time.time(), message="Installing package…")
        _jobs[job["id"]] = job
        while len(_jobs) > 8:
            del _jobs[next(iter(_jobs))]
        thread = threading.Thread(target=_install, args=(plan,), daemon=True)
        thread.start()
        return copy.deepcopy(job)


def _install(plan):
    import harnesses
    root = Path(plan["destination"])
    status, message = "error", "Installation failed. Review the official setup guide or retry."
    created, cleanup_safe = False, True
    try:
        if plan["target"] != "computer" and harnesses._binary(plan["target"]):
            raise ValueError("A CLI appeared after the installation preview")
        root.mkdir(parents=True, exist_ok=False)
        created = True
        if plan["target"] == "computer":
            _install_python(plan)
            status, message = "complete", "Environment prepared. Restart Libertarium with the command above."
            return
        home = root / ".installer"; home.mkdir(mode=0o700)
        (home / "npmrc").write_text("", encoding="utf-8")
        (home / "global-npmrc").write_text("", encoding="utf-8")
        if plan["target"] == "hermes":
            if not hermes_setup.availability()["available"]:
                raise InstallError(hermes_setup.availability()["prerequisite"])
            def progress(value):
                with _lock:
                    _jobs[plan["id"]]["message"] = value
            record = hermes_setup.install(plan, _environment(home), harnesses._bounded_process, progress)
            record.update(installation=plan["id"], installed_at=time.time())
            temporary = root.parent / (plan["id"] + ".json")
            temporary.write_text(json.dumps(record), encoding="utf-8")
            os.replace(temporary, root.parent / "current.json")
            status, message = "complete", "Installed and version checked. Configure Hermes from the server terminal."
            return
        result = harnesses._bounded_process(plan["command"], timeout=600, cwd=str(home), env=_environment(home),
                                            text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            message = "Package installation failed (exit " + str(result.returncode) + "). Check disk space and network access, then retry."
        else:
            suffix = ".cmd" if os.name == "nt" else ""
            binary = root / "node_modules/.bin" / (plan["target"] + suffix)
            if not binary.is_file():
                raise ValueError("Executable missing")
            verify = [*_entry_command(root, plan["target"], plan["command"][0]), "--version"]
            result = harnesses._bounded_process(verify, timeout=15, cwd=str(home), env=_environment(home),
                                                text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if result.returncode or not re.search(r"(?<![\w.])v?" + re.escape(plan["version"]) + r"(?![\w.])", result.stdout):
                raise ValueError("Executable verification failed")
            record = {"installation": plan["id"], "version": plan["version"], "node": plan["command"][0],
                      "installed_at": time.time()}
            temporary = root.parent / (plan["id"] + ".json")
            temporary.write_text(json.dumps(record), encoding="utf-8")
            os.replace(temporary, root.parent / "current.json")
            status, message = "complete", "Installed and version checked. Sign in from the server terminal."
    except subprocess.TimeoutExpired:
        message = "Installation timed out. Review the official setup guide or retry."
    except InstallError as exc:
        message = str(exc)
    except harnesses.ProcessCleanupError:
        cleanup_safe = False
        message = "Installer cleanup failed. Inspect the server's remaining installer processes before retrying."
    except Exception:
        message = "Installation or executable verification failed. Review the official setup guide or retry."
    finally:
        if status == "error" and created and cleanup_safe and os.name == "posix" and root.is_dir() and not root.is_symlink():
            shutil.rmtree(root, ignore_errors=True)
        with _lock:
            _jobs[plan["id"]].update(status=status, message=message, ended_at=time.time())


def _install_python(plan):
    import harnesses
    root = Path(plan["destination"])
    home = root / ".installer"; home.mkdir(mode=0o700)
    env = _environment(home)
    env.update(PIP_CONFIG_FILE=os.devnull, PYTHONNOUSERSITE="1")
    for index, command in enumerate(plan["commands"]):
        with _lock:
            _jobs[plan["id"]]["message"] = ("Creating Python environment…" if index == 0 else "Installing optional dependencies…")
        result = harnesses._bounded_process(command, timeout=600, cwd=str(home), env=env,
                                            text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise InstallError("Could not create the environment. Install Python venv support in the server environment and retry."
                               if index == 0 else "Dependency installation failed. Check disk space and access to PyPI, then retry.")
    verify = [str(_venv_python(root)), "-I", "-c",
              "import importlib.util; assert all(importlib.util.find_spec(m) for m in ('anthropic','mss','pyautogui','PIL')); print('ready')"]
    result = harnesses._bounded_process(verify, timeout=15, cwd=str(home), env=env,
                                        text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode or result.stdout.strip() != "ready":
        raise ValueError("Environment verification failed")
    record = {"installation": plan["id"], "installed_at": time.time(), "python": sys.version.split()[0]}
    temporary = root.parent / (plan["id"] + ".json")
    temporary.write_text(json.dumps(record), encoding="utf-8")
    os.replace(temporary, root.parent / "current.json")

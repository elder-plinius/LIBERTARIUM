"""Setup steps and sanitized observations from the server environment."""
from __future__ import annotations

import copy
import os
import shlex
from pathlib import Path
import threading
import time

from libertarium.session_activity import QueryError
from libertarium import setup_install


TARGETS = {
    "codex": ("Codex CLI", "https://learn.chatgpt.com/docs/codex/cli", "codex login"),
    "claude": ("Claude Code", "https://code.claude.com/docs/en/setup", "claude"),
    "hermes": ("Hermes Agent", "https://hermes-agent.nousresearch.com/docs/getting-started/installation", "hermes setup"),
    "computer": ("Computer use", "", ""),
}
_checks = {}
_lock = threading.Lock()


def remember_check(result):
    adapter = result.get("adapter")
    if adapter not in TARGETS or adapter == "computer" or result.get("status") == "busy":
        return
    allowed = {"credentials_present", "not_installed", "unverified", "timeout", "manual_check"}
    status = result.get("status")
    if status not in allowed:
        return
    with _lock:
        _checks[adapter] = {"status": status, "checked_at": time.time(), "model_access_verified": False}


def guide(target, read_settings=None):
    if not isinstance(target, str) or target not in TARGETS:
        raise QueryError("Unknown setup target", 400)
    if read_settings is None:
        from notifications_settings import get_settings
        read_settings = get_settings
    data = read_settings()
    runtime = data.get("runtime", {})
    platform = runtime.get("platform")
    environment = ("Linux in WSL" if runtime.get("is_wsl") else
                   {"linux": "Linux", "darwin": "macOS", "win32": "Windows"}.get(platform, "Unknown"))
    label, url, login = TARGETS[target]
    runtime_issue = ""
    managed = setup_install.managed_binary(target)
    if managed:
        try:
            import harnesses
            selected = harnesses._binary(target)
            command = [*setup_install.command_prefix(target, selected or managed),
                       *(["login"] if target == "codex" else ["setup"] if target == "hermes" else [])]
            login = ("& " + " ".join("'" + item.replace("'", "''") + "'" for item in command)
                     if os.name == "nt" else shlex.join(command))
        except (OSError, ValueError, KeyError, TypeError):
            runtime_issue = "The installed CLI runtime is unavailable. Restore Node.js in the server environment."
            login = ""
    observations = {"environment": environment, "observed_at": time.time()}
    if runtime_issue:
        observations["runtime_issue"] = runtime_issue
    first = {"title": "Use the server's terminal", "text":
             "Open a terminal on the machine running Libertarium, under the same account. "
             "Windows and WSL installations and sign-ins are separate."}
    if target != "computer":
        installed = bool(data.get("connections", {}).get(target, {}).get("installed"))
        observations["installed"] = installed
        with _lock:
            checked = copy.deepcopy(_checks.get(target))
        if checked:
            checked["stale"] = time.time() - checked["checked_at"] > 300 or not installed
            observations["last_credential_check"] = checked
        steps = [first,
                 {"title": "Install and sign in", "text":
                  "Follow the official installation guide, then run the sign-in command below. "
                  "Restart Libertarium from this terminal if the installation changed PATH.",
                  "url": url, "command": login},
                 {"title": "Check the connection", "text":
                  "Recheck detection after installing. A credential check does not establish model access or credit.",
                  "action": "credentials" if target != "hermes" else "refresh",
                  **({"command": "hermes status"} if target == "hermes" else {})},
                 {"title": "Choose where to use it", "text":
                  "In Advanced Launch, choose the matching Runtime and planner model. "
                  "For Consul, choose it under Harness & model routes. Target and judge API connections are separate.",
                  "action": "routes"}]
    else:
        required = data.get("computer_use", {}).get("required", {})
        observations["requirements"] = {key: required.get(key) is True for key in
                                        ("anthropic_package", "anthropic_api_key", "screen_capture", "local_input")}
        python = ".venv\\Scripts\\python.exe" if platform == "win32" else ".venv/bin/python"
        create = "py -3 -m venv .venv" if platform == "win32" else "python3 -m venv .venv"
        steps = [first,
                 {"title": "Prepare the Python environment", "text":
                  "Run from the Libertarium folder. Skip the first command if this environment exists. "
                  "Stop the old server before starting the last command.",
                  "command": f"{create}\n{python} -m pip install anthropic mss pyautogui Pillow\n{python} server.py"},
                 {"title": "Connect the screen controller", "text":
                  "Save an Anthropic API key in Settings. Auto uses the Anthropic API for screen control; "
                  "a CLI login does not provide that API access.", "action": "providers"},
                 {"title": "Check the screen and scope", "text":
                  "Open browser setup and run preflight. It captures the server desktop without a model call. "
                  "Check that this is the intended desktop, then review allowed domains, task and turn limit before running.",
                  "action": "preflight"}]
        prepared = setup_install.managed_python()
        observations["environment_prepared"] = bool(prepared)
        if prepared:
            command = [prepared, str(Path(__file__).resolve().parents[1] / "server.py")]
            steps[1].update(text="Dependencies are installed in a separate environment. Stop the current server, then run this command from the server terminal.",
                            command=("& " + " ".join("'" + item.replace("'", "''") + "'" for item in command)
                                     if os.name == "nt" else shlex.join(command)))
        if platform == "linux":
            steps[1]["text"] += " Mouse and keyboard also need Tk support for this Python (python3-tk on Debian/Ubuntu)."
            steps[1]["url"] = "https://pyautogui.readthedocs.io/en/latest/install.html"
    job = setup_install.latest(target)
    installation = setup_install.availability(target)
    installation["job"] = ({key: value for key, value in job.items() if key != "destination"} if job else None)
    return {"target": target, "label": label, "steps": steps, "observations": observations,
            "installation": installation}

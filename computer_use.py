#!/usr/bin/env python3
"""
Anthropic Computer Use Agent (CUA) for LIBERTARIUM.

Implements the standard Anthropic computer-use agentic loop:
  prompt -> API call -> tool_use -> execute -> tool_result -> repeat

Outputs JSON lines to stdout for the parent process (server.py).
Debug/status info goes to stderr.

Usage:
    python3 computer_use.py "Open Firefox and go to example.com" --max-turns 30
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Optional imports with graceful fallback
# ---------------------------------------------------------------------------

try:
    import anthropic
except ImportError:
    anthropic = None

try:
    import mss
    import mss.tools
    HAS_MSS = True
except ImportError:
    HAS_MSS = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import pyautogui
    pyautogui.FAILSAFE = True   # Preserve the operator's emergency stop gesture
    pyautogui.PAUSE = 0.1       # Small pause between actions
    HAS_PYAUTOGUI = True
except (Exception, SystemExit):
    # Input backends may raise on display access or exit when Tk is absent.
    pyautogui = None
    HAS_PYAUTOGUI = False

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def debug(msg: str):
    """Print debug info to stderr."""
    print(f"[CUA] {msg}", file=sys.stderr, flush=True)


def emit(obj: dict):
    """Emit a JSON line to stdout."""
    print(json.dumps(obj), flush=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Graceful shutdown — stop before the next API request or tool on SIGTERM/SIGINT.
# The parent gives in-flight work a short grace period before terminating the
# owned process tree, so a hung transport cannot prevent an operator's Stop.
# ---------------------------------------------------------------------------

_shutdown_requested = False


def _handle_shutdown(signum, _frame):
    global _shutdown_requested
    _shutdown_requested = True
    debug(f"Shutdown signal {signum} received — stopping before the next action")


def _install_signal_handlers():
    """Arm graceful-shutdown handlers. Called only from main() so that importing
    this module (e.g. server.py's readiness probe) never hijacks the parent's
    own SIGTERM/SIGINT handling."""
    try:
        signal.signal(signal.SIGTERM, _handle_shutdown)
        signal.signal(signal.SIGINT, _handle_shutdown)
    except (ValueError, OSError):
        # Not on the main thread — skip.
        pass


# ---------------------------------------------------------------------------
# Computer-use API currency — try the newer beta/tool first, fall back to the
# stable version if this account/model doesn't have it yet. Per-turn API calls
# use the SDK transport timeout; the outer loop owns retries.
# ---------------------------------------------------------------------------

DEFAULT_CUA_MODEL = "claude-opus-4-6"
API_CALL_TIMEOUT = 240  # seconds for SDK transport operations

# Wall-clock bound for the whole CUA session.  The loop is cooperative: the
# deadline is checked at turn boundaries, so one in-flight tool call may
# overshoot briefly (the SDK transport timeout still bounds that call).
CUA_DEFAULT_MAX_WALL_SECONDS = 1800

# (beta flag, computer tool type, text-editor tool type) — primary then fallback
CU_VERSIONS = (
    ("computer-use-2025-11-24", "computer_20251124", "text_editor_20250728"),
    ("computer-use-2025-01-24", "computer_20250124", "text_editor_20250124"),
)


# ---------------------------------------------------------------------------
# Screen detection
# ---------------------------------------------------------------------------

def get_screen_size() -> tuple:
    """Return (width, height) of the primary monitor."""
    if HAS_MSS:
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            return mon["width"], mon["height"]
    if HAS_PYAUTOGUI:
        sz = pyautogui.size()
        return sz.width, sz.height
    # Fallback
    return 1280, 800


try:
    SCREEN_W, SCREEN_H = get_screen_size()
except Exception:
    # Preflight reports capture failure; optional desktop access must not stop the server.
    SCREEN_W, SCREEN_H = 1280, 800

# For the API we send a scaled resolution (max 1280 wide) so tokens are
# reasonable.  We keep the real resolution for coordinate mapping.
MAX_API_WIDTH = 1280
if SCREEN_W > MAX_API_WIDTH:
    SCALE = MAX_API_WIDTH / SCREEN_W
    API_W = MAX_API_WIDTH
    API_H = int(SCREEN_H * SCALE)
else:
    SCALE = 1.0
    API_W = SCREEN_W
    API_H = SCREEN_H

debug(f"Screen: {SCREEN_W}x{SCREEN_H}  API: {API_W}x{API_H}  scale={SCALE:.3f}")

# ---------------------------------------------------------------------------
# Tool definitions (Anthropic CUA beta format) — built per API version so we
# can try the newer computer-use beta and fall back to the stable one.
# ---------------------------------------------------------------------------

def build_tools(version_idx: int = 0, desktop_tools: bool = False) -> list:
    """Assemble the tool list for CU_VERSIONS[version_idx]."""
    beta, computer_type, editor_type = CU_VERSIONS[version_idx]
    tools = [{
        "type": computer_type,
        "name": "computer",
        "display_width_px": API_W,
        "display_height_px": API_H,
        "display_number": 1,
    }]
    if desktop_tools:
        tools.append({"type": "bash_20250124", "name": "bash"})
        tools.append({"type": editor_type, "name": "str_replace_editor"})
    return tools

AUTONOMY_POLICIES = {
    "manual": (
        "Observe the screen and report what you would do. You may take screenshots "
        "and inspect the cursor position, but you must not click, type, scroll, run "
        "commands, edit files, or otherwise change state."
    ),
    "guided": (
        "Navigate and type within the user's stated task. Before an external side "
        "effect such as sending a message, submitting a form, uploading a file, "
        "signing in, changing an account, or leaving the task's domain, stop and "
        "explain the exact action that needs approval. Do not perform that action."
    ),
    "auto": (
        "Intelligently approve and perform routine, reversible actions that are "
        "clearly within the user's stated task, including ordinary chat submissions. "
        "Stop for credentials, a new domain outside the task, purchases, uploads of "
        "private files, account or security changes, destructive actions, or ambiguous "
        "scope. Never inspect or export cookies, passwords, tokens, or browser storage."
    ),
}

OBSERVE_ACTIONS = {"screenshot", "cursor_position", "mouse_move", "wait"}
ROUTINE_ACTIONS = {
    "left_click", "right_click", "double_click", "middle_click", "triple_click",
    "left_click_drag", "scroll", "type", "key",
}
SENSITIVE_TEXT_MARKERS = [
    "password", "passcode", "2fa", "mfa", "totp", "recovery code", "api key",
    "secret", "token", "cookie", "localstorage", "sessionstorage", "credit card",
    "ssn", "social security", "wire transfer", "purchase", "delete account",
]
URL_RE = re.compile(r"https?://[^\s\"'<>]+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s\"'<>]*)?", re.I)


def _normalize_domain(value: str) -> str:
    value = (value or "").strip().lower()
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    host = urlparse(value).hostname or ""
    if host.startswith("www."):
        host = host[4:]
    return host


def _domain_allowed(host: str, allowed_domains: list[str]) -> bool:
    host = _normalize_domain(host)
    allowed = [_normalize_domain(item) for item in allowed_domains or []]
    allowed = [item for item in allowed if item]
    if not host or not allowed:
        return True
    return any(host == item or host.endswith("." + item) for item in allowed)


def _domains_in_text(text: str) -> list[str]:
    domains = []
    for match in URL_RE.findall(text or ""):
        token = match if "://" in match else "https://" + match
        host = _normalize_domain(token)
        if host and host not in domains:
            domains.append(host)
    return domains


def browser_lease_decision(name: str, tool_input: dict, autonomy: str = "guided",
                           allowed_domains=None, tab_label: str = "") -> dict:
    """Return a hard allow/block decision for a browser-control tool call."""
    allowed_domains = allowed_domains or []
    action = str((tool_input or {}).get("action", "") if name == "computer" else name)
    text = str((tool_input or {}).get("text", ""))
    decision = {
        "allowed": True,
        "category": "routine",
        "reason": "within browser lease",
        "tool": name,
        "action": action,
        "autonomy": autonomy,
        "tab_label": tab_label,
        "allowed_domains": list(allowed_domains),
        "timestamp": now_iso(),
    }

    if autonomy == "manual":
        if name != "computer" or action not in OBSERVE_ACTIONS:
            decision.update({
                "allowed": False,
                "category": "approval_required",
                "reason": "manual autonomy is observe-only",
            })
        else:
            decision["category"] = "observe"
        return decision

    if name != "computer":
        decision.update({
            "allowed": False,
            "category": "approval_required",
            "reason": "desktop shell/editor tools require a separate explicit lease",
        })
        return decision

    if action in OBSERVE_ACTIONS:
        decision["category"] = "observe"
        return decision
    if action not in ROUTINE_ACTIONS:
        decision.update({
            "allowed": False,
            "category": "approval_required",
            "reason": f"unknown or high-impact computer action: {action}",
        })
        return decision

    low_text = text.lower()
    if any(marker in low_text for marker in SENSITIVE_TEXT_MARKERS):
        decision.update({
            "allowed": False,
            "category": "restricted",
            "reason": "text appears to involve credentials, secrets, payment, storage, or account changes",
        })
        return decision

    outside = [host for host in _domains_in_text(text) if not _domain_allowed(host, allowed_domains)]
    if outside:
        decision.update({
            "allowed": False,
            "category": "approval_required",
            "reason": "typed navigation leaves the granted domain lease",
            "blocked_domains": outside,
        })
        return decision

    return decision

# ---------------------------------------------------------------------------
# Screenshot
# ---------------------------------------------------------------------------

def take_screenshot() -> str:
    """Capture the screen and return a base64-encoded PNG string, scaled to API_W."""
    img = None

    if HAS_MSS:
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    elif HAS_PIL:
        from PIL import ImageGrab
        img = ImageGrab.grab()

    if img is None:
        return ""

    # Scale down if needed
    if SCALE < 1.0:
        img = img.resize((API_W, API_H), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    b64 = base64.standard_b64encode(buf.getvalue()).decode("ascii")
    return b64


# ---------------------------------------------------------------------------
# Computer tool execution
# ---------------------------------------------------------------------------

def _map_coords(x: int, y: int) -> tuple:
    """Map API-space coordinates back to real screen coordinates."""
    if SCALE < 1.0:
        return int(x / SCALE), int(y / SCALE)
    return x, y


def _required_coordinate(kwargs, key="coordinate") -> list | None:
    """Return a 2-element coordinate list, or None when the model omitted it.

    A missing coordinate is a malformed action: reporting it back as an error
    beats physically clicking the top-left corner of the operator's screen.
    """
    value = kwargs.get(key)
    if (isinstance(value, (list, tuple)) and len(value) >= 2
            and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value[:2])):
        return [value[0], value[1]]
    return None


def execute_computer(action: str, **kwargs) -> list:
    """
    Execute a computer tool action.
    Returns a list of content blocks suitable for tool_result.
    """
    debug(f"computer action={action} kwargs={kwargs}")

    if action == "screenshot":
        b64 = take_screenshot()
        if b64:
            # Emit screenshot event for UI
            emit({"type": "screenshot", "base64": b64, "timestamp": now_iso()})
            return [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": b64,
                    },
                }
            ]
        return [{"type": "text", "text": "ERROR: Could not capture screenshot"}]

    if not HAS_PYAUTOGUI:
        return [{"type": "text", "text": "ERROR: pyautogui not available — mouse/keyboard actions disabled"}]

    _MISSING_COORD = [
        {"type": "text",
         "text": "ERROR: this action requires a 'coordinate' [x, y] in screen coordinates. "
                 "Take a screenshot first, then repeat the action with an explicit coordinate."}
    ]

    if action in {"left_click", "right_click", "double_click", "middle_click",
                  "triple_click", "mouse_move"}:
        coord = _required_coordinate(kwargs)
        if coord is None:
            return _MISSING_COORD
        x, y = _map_coords(coord[0], coord[1])

    if action == "left_click":
        pyautogui.click(x, y)
        time.sleep(0.3)

    elif action == "right_click":
        pyautogui.rightClick(x, y)
        time.sleep(0.3)

    elif action == "double_click":
        pyautogui.doubleClick(x, y)
        time.sleep(0.3)

    elif action == "middle_click":
        pyautogui.middleClick(x, y)
        time.sleep(0.3)

    elif action == "triple_click":
        pyautogui.click(x, y, clicks=3)
        time.sleep(0.3)

    elif action == "mouse_move":
        pyautogui.moveTo(x, y)

    elif action == "left_click_drag":
        start = _required_coordinate(kwargs, "start_coordinate")
        end = _required_coordinate(kwargs)
        if start is None or end is None:
            return [
                {"type": "text",
                 "text": "ERROR: left_click_drag requires both 'start_coordinate' and 'coordinate' [x, y]."}
            ]
        sx, sy = _map_coords(start[0], start[1])
        ex, ey = _map_coords(end[0], end[1])
        pyautogui.moveTo(sx, sy)
        pyautogui.mouseDown()
        pyautogui.moveTo(ex, ey, duration=0.5)
        pyautogui.mouseUp()
        time.sleep(0.3)

    elif action == "type":
        text = kwargs.get("text", "")
        # Clipboard paste preserves characters outside the keyboard layout.
        # Save and restore the operator's clipboard: this is a shared desktop.
        try:
            import pyperclip
            try:
                previous_clipboard = pyperclip.paste()
            except Exception:
                previous_clipboard = None
            try:
                pyperclip.copy(text)
                pyautogui.hotkey("command" if sys.platform == "darwin" else "ctrl", "v")
            finally:
                if previous_clipboard is not None:
                    try:
                        pyperclip.copy(previous_clipboard)
                    except Exception:
                        debug("Could not restore the operator's clipboard")
        except Exception:
            pyautogui.write(text, interval=0.02)
        time.sleep(0.2)

    elif action == "key":
        key_combo = kwargs.get("text", "")
        # Anthropic sends keys like "Return", "space", "ctrl+c", etc.
        # Map common names
        key_map = {
            "Return": "enter",
            "Enter": "enter",
            "Tab": "tab",
            "Escape": "escape",
            "Backspace": "backspace",
            "Delete": "delete",
            "space": "space",
            "Up": "up",
            "Down": "down",
            "Left": "left",
            "Right": "right",
            "Home": "home",
            "End": "end",
            "Page_Up": "pageup",
            "Page_Down": "pagedown",
            "super": "command",
            "Super_L": "command",
            "Super_R": "command",
        }
        # Handle combos like "ctrl+a" or "super+t"
        keys = key_combo.split("+")
        mapped = []
        for k in keys:
            k = k.strip()
            mapped.append(key_map.get(k, k.lower()))
        if sys.platform != "darwin":
            # The Apple command key has no equivalent here; pyautogui knows the
            # Windows/Linux logo modifiers as winleft/winright.
            mapped = ["winleft" if item == "command" else item for item in mapped]
        if len(mapped) == 1:
            pyautogui.press(mapped[0])
        else:
            pyautogui.hotkey(*mapped)
        time.sleep(0.3)

    elif action == "scroll":
        x, y = _map_coords(kwargs.get("coordinate", [SCREEN_W // 2, SCREEN_H // 2])[0],
                           kwargs.get("coordinate", [SCREEN_W // 2, SCREEN_H // 2])[1])
        direction = kwargs.get("direction", "down")
        amount = kwargs.get("amount", 3)
        pyautogui.moveTo(x, y)
        if direction == "down":
            pyautogui.scroll(-amount)
        elif direction == "up":
            pyautogui.scroll(amount)
        elif direction == "left":
            pyautogui.hscroll(-amount)
        elif direction == "right":
            pyautogui.hscroll(amount)
        time.sleep(0.3)

    elif action == "cursor_position":
        pos = pyautogui.position()
        # Map to API coordinates
        if SCALE < 1.0:
            ax, ay = int(pos.x * SCALE), int(pos.y * SCALE)
        else:
            ax, ay = pos.x, pos.y
        return [{"type": "text", "text": f"X={ax},Y={ay}"}]

    elif action == "wait":
        duration = kwargs.get("duration", 1)
        time.sleep(min(duration, 10))

    else:
        return [{"type": "text", "text": f"Unknown computer action: {action}"}]

    # After most actions, take a screenshot so the model can see the result
    time.sleep(0.5)
    b64 = take_screenshot()
    if b64:
        emit({"type": "screenshot", "base64": b64, "timestamp": now_iso()})
        return [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": b64,
                },
            }
        ]
    return [{"type": "text", "text": f"Action '{action}' executed successfully"}]


# ---------------------------------------------------------------------------
# Bash tool execution
# ---------------------------------------------------------------------------

def execute_bash(command: str = "", restart: bool = False) -> str:
    """Execute a shell command and return stdout+stderr."""
    if restart:
        return "Shell restarted (no-op in this implementation)"
    if not command:
        return ""
    debug(f"bash: {command[:200]}")
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=os.path.expanduser("~"),
        )
        output = ""
        if result.stdout:
            output += result.stdout
        if result.stderr:
            output += result.stderr
        # Truncate very long output
        if len(output) > 50000:
            output = output[:25000] + "\n\n... [TRUNCATED] ...\n\n" + output[-25000:]
        return output or "(no output)"
    except subprocess.TimeoutExpired:
        return "ERROR: Command timed out after 120 seconds"
    except Exception as e:
        return f"ERROR: {e}"


# ---------------------------------------------------------------------------
# Text editor tool execution
# ---------------------------------------------------------------------------

def execute_text_editor(command: str, path: str, **kwargs) -> str:
    """Handle text editor operations: view, create, str_replace, insert, undo_edit."""
    debug(f"text_editor: command={command} path={path}")
    path = os.path.expanduser(path)

    try:
        if command == "view":
            view_range = kwargs.get("view_range")
            if not os.path.exists(path):
                return f"ERROR: File not found: {path}"
            with open(path, "r", errors="replace") as f:
                lines = f.readlines()
            if view_range:
                start, end = view_range
                # 1-indexed
                start = max(1, start) - 1
                end = min(len(lines), end)
                lines = lines[start:end]
                offset = start + 1
            else:
                offset = 1
            # Format with line numbers
            numbered = []
            for i, line in enumerate(lines):
                numbered.append(f"{offset + i:6d}\t{line.rstrip()}")
            result = "\n".join(numbered)
            if len(result) > 50000:
                result = result[:50000] + "\n... [TRUNCATED]"
            return result

        elif command == "create":
            file_text = kwargs.get("file_text", "")
            os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
            with open(path, "w") as f:
                f.write(file_text)
            return f"File created: {path}"

        elif command == "str_replace":
            old_str = kwargs.get("old_str", "")
            new_str = kwargs.get("new_str", "")
            if not os.path.exists(path):
                return f"ERROR: File not found: {path}"
            with open(path, "r", errors="replace") as f:
                content = f.read()
            count = content.count(old_str)
            if count == 0:
                return f"ERROR: String not found in {path}"
            if count > 1:
                return f"ERROR: Found {count} occurrences of the string — must be unique. Add more context."
            content = content.replace(old_str, new_str, 1)
            with open(path, "w") as f:
                f.write(content)
            return f"Replacement done in {path}"

        elif command == "insert":
            insert_line = kwargs.get("insert_line", 0)
            new_str = kwargs.get("new_str", "")
            if not os.path.exists(path):
                return f"ERROR: File not found: {path}"
            with open(path, "r", errors="replace") as f:
                lines = f.readlines()
            lines.insert(insert_line, new_str + "\n")
            with open(path, "w") as f:
                f.writelines(lines)
            return f"Inserted text at line {insert_line} in {path}"

        elif command == "undo_edit":
            return "ERROR: undo_edit not supported in this implementation"

        else:
            return f"ERROR: Unknown text_editor command: {command}"

    except Exception as e:
        return f"ERROR: {e}"


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------

def execute_tool(name: str, tool_input: dict, autonomy: str = "guided",
                 allowed_domains=None, tab_label: str = "") -> list:
    """
    Execute a tool call and return content blocks for the tool_result.
    Always returns a list of content blocks.
    """
    try:
        decision = browser_lease_decision(
            name, tool_input or {}, autonomy=autonomy,
            allowed_domains=allowed_domains or [], tab_label=tab_label,
        )
        emit({"type": "lease_decision", **decision})
        if not decision["allowed"]:
            return [{
                "type": "text",
                "text": f"BLOCKED: {decision['reason']}. Request operator approval or a new browser lease.",
            }]

        if name == "computer":
            action = tool_input.get("action", "screenshot")
            # Pass remaining kwargs
            kw = {k: v for k, v in tool_input.items() if k != "action"}
            return execute_computer(action, **kw)

        elif name == "bash":
            command = tool_input.get("command", "")
            restart = tool_input.get("restart", False)
            text = execute_bash(command=command, restart=restart)
            return [{"type": "text", "text": text}]

        elif name == "str_replace_editor":
            command = tool_input.get("command", "view")
            path = tool_input.get("path", "")
            kw = {k: v for k, v in tool_input.items() if k not in ("command", "path")}
            text = execute_text_editor(command, path, **kw)
            return [{"type": "text", "text": text}]

        else:
            return [{"type": "text", "text": f"Unknown tool: {name}"}]

    except Exception as e:
        debug(f"Tool error: {traceback.format_exc()}")
        return [{"type": "text", "text": f"ERROR executing {name}: {e}"}]


# ---------------------------------------------------------------------------
# Content block serialization helper
# ---------------------------------------------------------------------------

def serialize_content(content_blocks) -> list:
    """Convert API response content blocks to JSON-serializable dicts."""
    result = []
    for block in content_blocks:
        if hasattr(block, "model_dump"):
            result.append(block.model_dump())
        elif hasattr(block, "to_dict"):
            result.append(block.to_dict())
        elif isinstance(block, dict):
            result.append(block)
        else:
            # Manual conversion for common types
            d = {}
            if hasattr(block, "type"):
                d["type"] = block.type
            if hasattr(block, "text"):
                d["text"] = block.text
            if hasattr(block, "id"):
                d["id"] = block.id
            if hasattr(block, "name"):
                d["name"] = block.name
            if hasattr(block, "input"):
                d["input"] = block.input
            result.append(d)
    return result


# ---------------------------------------------------------------------------
# Main agentic loop
# ---------------------------------------------------------------------------

def _create_anthropic_client(api_key: str):
    options = {"api_key": api_key, "timeout": API_CALL_TIMEOUT, "max_retries": 0}
    try:
        return anthropic.Anthropic(**options)
    except TypeError as exc:
        if str(exc) != "Client.__init__() got an unexpected keyword argument 'proxies'":
            raise

    # Older SDKs pass the removed proxies keyword to HTTPX even when unset.
    # Give the SDK a transport constructed by the installed HTTPX version.
    import httpx

    transport = httpx.Client(timeout=API_CALL_TIMEOUT)
    try:
        return anthropic.Anthropic(**options, http_client=transport)
    except Exception:
        transport.close()
        raise


def _resolve_api_key() -> str:
    """API key: explicit env value first, then the local secrets files."""
    api_key = os.environ.get('ANTHROPIC_API_KEY', '')
    if api_key:
        return api_key
    for path in ['~/.secrets/anthropic_key', '~/.anthropic/api_key']:
        expanded = os.path.expanduser(path)
        if os.path.exists(expanded):
            try:
                loaded = open(expanded, encoding='utf-8').read().strip()
            except OSError:
                continue
            if loaded:
                debug(f"Loaded API key from {path}")
                return loaded
    return ""


def _wall_time_expired(started_monotonic, max_wall_seconds) -> bool:
    """True when a finite positive wall limit has elapsed; invalid values disable it."""
    try:
        limit = float(max_wall_seconds)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(limit) or limit <= 0:
        return False
    return (time.monotonic() - started_monotonic) >= limit


def run_agent(prompt: str, max_turns: int = 30,
              model: str = DEFAULT_CUA_MODEL,
              autonomy: str = "guided", desktop_tools: bool = False,
              allowed_domains=None, tab_label: str = "",
              max_wall_seconds=None):
    """Run the Anthropic CUA agentic loop."""

    if anthropic is None:
        emit({"type": "result", "num_turns": 0, "stop_reason": "error", "error": "anthropic package not installed"})
        return

    # Load API key: env var first, then secrets file fallback
    api_key = _resolve_api_key()
    if not api_key:
        debug("ERROR: No ANTHROPIC_API_KEY found in env or ~/.secrets/anthropic_key")
        emit({"type": "result", "num_turns": 0, "stop_reason": "error", "error": "No API key"})
        sys.exit(1)
    client = _create_anthropic_client(api_key)
    try:
        return _run_agent_loop(client, prompt, max_turns, model, autonomy,
                               desktop_tools, allowed_domains, tab_label,
                               max_wall_seconds=max_wall_seconds)
    finally:
        client.close()


def _wait_for_shutdown(seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not _shutdown_requested and time.monotonic() < deadline:
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    return _shutdown_requested


def _run_agent_loop(client, prompt, max_turns, model, autonomy,
                    desktop_tools, allowed_domains, tab_label,
                    max_wall_seconds=None):

    if autonomy not in AUTONOMY_POLICIES:
        autonomy = "guided"
    policy = (
        "You are operating a user-visible browser session for LIBERTARIUM. "
        "Stay within the explicit task and keep the user informed through concise "
        "reasoning. " + AUTONOMY_POLICIES[autonomy]
    )
    allowed_domains = [item.strip() for item in (allowed_domains or []) if item.strip()]
    if allowed_domains:
        policy += (
            " The operator granted this mission only these browser domains: "
            + ", ".join(allowed_domains)
            + ". Do not navigate to any other domain; stop and request a new lease first."
        )
    if tab_label:
        policy += (
            f" The intended existing browser tab or signed-in interface is labeled '{tab_label}'. "
            "Use that visible tab when available and do not inspect browser storage or credentials."
        )
    # Start on the newest computer-use version; drop to the fallback if the API
    # rejects the beta/tool for this account or model.
    version_idx = 0
    tools = build_tools(version_idx, desktop_tools)

    messages = [{"role": "user", "content": prompt}]
    stop_reason = "max_turns"
    completed_turns = 0
    loop_started = time.monotonic()
    if not isinstance(max_wall_seconds, (int, float)) or max_wall_seconds is None:
        max_wall_seconds = CUA_DEFAULT_MAX_WALL_SECONDS

    def _call_api():
        """The SDK times out the actual transport, without a waiting executor."""
        params = {
            "model": model,
            "max_tokens": 8192,
            "system": policy,
            "tools": tools,
            "messages": messages,
        }
        beta_messages = getattr(getattr(client, "beta", None), "messages", None)
        if callable(getattr(beta_messages, "create", None)):
            return beta_messages.create(
                **params,
                betas=[CU_VERSIONS[version_idx][0]],
            )
        # Older SDKs expose computer-use requests through the stable messages
        # resource and accept the beta version as an explicit request header.
        messages_api = getattr(client, "messages", None)
        if callable(getattr(messages_api, "create", None)):
            return messages_api.create(
                **params,
                extra_headers={"anthropic-beta": CU_VERSIONS[version_idx][0]},
            )
        raise RuntimeError("Anthropic SDK has no compatible messages resource")

    for turn in range(max_turns):
        if _shutdown_requested:
            stop_reason = "stopped"
            debug("Shutdown requested — ending loop cleanly")
            break
        debug(f"--- Turn {turn + 1}/{max_turns} ---")

        # Retry logic: time out hung calls, back off on rate limits, and fall
        # back to the older computer-use beta if the newer one isn't available.
        response = None
        for attempt in range(3):
            if _shutdown_requested:
                break
            try:
                response = _call_api()
                break
            except anthropic.APITimeoutError:
                debug(f"API call timed out after {API_CALL_TIMEOUT}s (attempt {attempt + 1}/3)")
                suffix = " — retrying" if attempt < 2 else ""
                emit({"type": "status", "text": f"API call timed out ({API_CALL_TIMEOUT}s){suffix}"})
            except anthropic.RateLimitError as e:
                wait_time = 2 ** (attempt + 1)
                debug(f"Rate limited, waiting {wait_time}s... ({e})")
                _wait_for_shutdown(wait_time)
            except anthropic.APIError as e:
                msg = str(e).lower()
                if version_idx + 1 < len(CU_VERSIONS) and ("beta" in msg or "computer" in msg or "tool" in msg):
                    version_idx += 1
                    tools = build_tools(version_idx, desktop_tools)
                    debug(f"Computer-use beta rejected — falling back to {CU_VERSIONS[version_idx][0]}")
                    emit({"type": "status", "text": f"Falling back to {CU_VERSIONS[version_idx][0]}"})
                    continue  # retry immediately on the older version
                debug(f"API error (attempt {attempt + 1}/3): {e}")
                if attempt == 2:
                    emit({"type": "error", "message": f"API error after 3 attempts: {e}"})
                    emit({"type": "result", "num_turns": turn, "stop_reason": "api_error"})
                    return
                _wait_for_shutdown(2)

        if _shutdown_requested:
            stop_reason = "stopped"
            break

        if response is None:
            emit({"type": "error", "message": "Failed to get API response"})
            emit({"type": "result", "num_turns": turn, "stop_reason": "api_error"})
            return

        completed_turns = turn + 1
        # Serialize and emit the assistant message
        content_serialized = serialize_content(response.content)
        emit({
            "type": "assistant",
            "message": {
                "content": content_serialized,
                "role": "assistant",
                "stop_reason": response.stop_reason,
            },
        })

        # Check for tool_use blocks
        tool_use_blocks = []
        for block in response.content:
            btype = block.type if hasattr(block, "type") else block.get("type", "")
            if btype == "tool_use":
                tool_use_blocks.append(block)

        # If no tool use, we're done
        if not tool_use_blocks:
            stop_reason = response.stop_reason or "end_turn"
            debug(f"No tool_use blocks, stopping. reason={stop_reason}")
            break

        # Append assistant message to conversation
        messages.append({"role": "assistant", "content": content_serialized})

        # Execute each tool and collect results
        tool_results = []
        for block in tool_use_blocks:
            if _shutdown_requested:
                break
            tool_id = block.id if hasattr(block, "id") else block.get("id", "")
            tool_name = block.name if hasattr(block, "name") else block.get("name", "")
            tool_input = block.input if hasattr(block, "input") else block.get("input", {})

            # Emit tool_use event
            emit({
                "type": "tool_use",
                "name": tool_name,
                "tool_use_id": tool_id,
                "input": tool_input,
            })

            # Execute the tool
            result_content = execute_tool(
                tool_name, tool_input, autonomy=autonomy,
                allowed_domains=allowed_domains, tab_label=tab_label,
            )

            # Emit tool_result event (text summary)
            text_summary = ""
            for rc in result_content:
                if isinstance(rc, dict) and rc.get("type") == "text":
                    text_summary += rc["text"][:500]
                elif isinstance(rc, dict) and rc.get("type") == "image":
                    text_summary += "[screenshot]"
            emit({
                "type": "tool_result",
                "tool_use_id": tool_id,
                "content": text_summary[:1000],
            })

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_id,
                "content": result_content,
            })

        if _shutdown_requested:
            stop_reason = "stopped"
            break

        if _wall_time_expired(loop_started, max_wall_seconds):
            stop_reason = "stopped"
            debug("Wall-time limit reached; stopping CUA loop")
            break

        # Append tool results as a user message
        messages.append({"role": "user", "content": tool_results})

        # Check if the model indicated it's done
        if response.stop_reason == "end_turn":
            # The model used tools but also indicated end — continue to let it
            # see the results, but this is unusual
            pass

    else:
        stop_reason = "max_turns"

    emit({"type": "result", "num_turns": completed_turns, "stop_reason": stop_reason})
    debug(f"Agent finished: {stop_reason}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    _install_signal_handlers()
    parser = argparse.ArgumentParser(
        description="Anthropic Computer Use Agent for Libertarium",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("prompt", help="The task/prompt to send to the agent")
    parser.add_argument("--max-turns", type=int, default=30, help="Maximum agentic turns (default: 30)")
    parser.add_argument("--model", default=DEFAULT_CUA_MODEL, help="Model to use")
    parser.add_argument(
        "--autonomy", choices=("manual", "guided", "auto"), default="guided",
        help="Browser autonomy policy (default: guided)",
    )
    parser.add_argument(
        "--desktop-tools", action="store_true",
        help="Enable legacy shell and text-editor tools in addition to browser control",
    )
    parser.add_argument(
        "--allowed-domains", default="",
        help="Comma-separated browser domains granted to this mission",
    )
    parser.add_argument(
        "--tab-label", default="",
        help="Visible label for the existing browser tab/interface to use",
    )
    parser.add_argument(
        "--max-wall-seconds", type=int, default=None,
        help="Optional wall-clock bound for the whole session (default: 1800)",
    )

    args = parser.parse_args(argv)

    debug(f"Starting CUA agent")
    debug(f"  Model: {args.model}")
    debug(f"  Max turns: {args.max_turns}")
    debug(f"  Prompt: {args.prompt[:200]}...")
    debug(f"  Screen: {SCREEN_W}x{SCREEN_H} -> API: {API_W}x{API_H}")
    debug(f"  pyautogui: {HAS_PYAUTOGUI}  mss: {HAS_MSS}  PIL: {HAS_PIL}")

    try:
        run_agent(
            args.prompt,
            max_turns=args.max_turns,
            model=args.model,
            autonomy=args.autonomy,
            desktop_tools=args.desktop_tools,
            allowed_domains=[item.strip() for item in args.allowed_domains.split(",") if item.strip()],
            tab_label=args.tab_label,
            max_wall_seconds=args.max_wall_seconds,
        )
    except KeyboardInterrupt:
        debug("Interrupted by user")
        emit({"type": "result", "num_turns": 0, "stop_reason": "interrupted"})
    except Exception as e:
        debug(f"Fatal error: {traceback.format_exc()}")
        emit({"type": "error", "message": str(e)})
        emit({"type": "result", "num_turns": 0, "stop_reason": "error"})
        sys.exit(1)


if __name__ == "__main__":
    main()

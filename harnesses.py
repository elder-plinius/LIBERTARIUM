"""Bounded local coding-agent execution adapters.

The adapters run non-interactively inside an explicitly selected workspace,
use the requested approval policy, stream receipts into LIBERTARIUM, and persist
their final state.  They never enable either CLI's dangerous permission bypass.
"""
from __future__ import annotations

import copy
import base64
import json
import os
import queue
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import broker
from libertarium.paths import state_dir
from libertarium import help_images, setup_install
from run_store import RunStore, _is_link


HERE = Path(__file__).resolve().parent
RUNS_DIR = state_dir("harness_runs")
MAX_EVENTS = 240
MAX_OUTPUT_CHARS = 60000
MAX_CAPTURE_BYTES = 2 * 1024 * 1024
MAX_RECORD_CHARS = 256 * 1024


class OutputLimitExceeded(ValueError):
    """Capture policy exceeded; do not retry another paid adapter."""


class ProcessCleanupError(RuntimeError):
    """An owned worker was not confirmed cleaned up; never start fallback."""

_lock = threading.RLock()
_runs: dict[str, dict] = {}
_processes: dict[str, subprocess.Popen] = {}
_auth_checks = threading.BoundedSemaphore(2)


ADAPTERS = {
    "codex": {
        "label": "Codex CLI",
        "binary": "codex",
        "default_model": "gpt-5.6-sol",
        "fallback": "claude",
    },
    "claude": {
        "label": "Claude Code",
        "binary": "claude",
        "default_model": "claude-opus-4-6",
        "fallback": "",
    },
    "hermes": {
        "label": "Hermes Agent",
        "binary": "hermes",
        "default_model": "grok-4.5",
        "fallback": "",
        "planning_only": True,
    },
}

ADAPTER_PROVIDERS = {
    "codex": "openai",
    "claude": "anthropic",
    "hermes": "xai-oauth",
}

_BINARY_ENV = {
    "codex": "LIBERTARIUM_CODEX_BIN",
    "claude": "LIBERTARIUM_CLAUDE_BIN",
    "hermes": "LIBERTARIUM_HERMES_BIN",
}

_BUNDLED_CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex"

CODEX_MODEL_ERROR_MARKERS = (
    "requires a newer version of codex",
    "is not supported with this version of codex",
    "model is not supported",
)


def _now() -> float:
    return time.time()


def _safe_id(value: str) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", value)[:120]
    return cleaned if RunStore.valid_id(cleaned) else ""


def _path(run_id: str) -> Path:
    if not RunStore.valid_id(run_id):
        raise ValueError("Invalid harness run ID")
    safe = _safe_id(run_id)
    if not safe:
        raise ValueError("Invalid harness run ID")
    root = RUNS_DIR.resolve()
    run_dir = RUNS_DIR / safe
    state_file = run_dir / "state.json"
    if _is_link(RUNS_DIR) or _is_link(run_dir) or _is_link(state_file):
        raise ValueError("Harness run paths must not be links or reparse points")
    resolved = state_file.resolve(strict=False)
    if resolved.parent.parent != root:
        raise ValueError("Invalid harness run ID")
    return state_file


def _atomic_save(run: dict) -> None:
    path = _path(run["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    with open(temp, "w") as handle:
        json.dump(run, handle, indent=2, default=str)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def _public(run: dict) -> dict:
    value = copy.deepcopy(run)
    value.pop("prompt", None)
    adapter = value.get("adapter")
    value["final_output"] = ""
    value["final_output_truncated"] = False
    if value.get("status") == "complete":
        stored = run.get("final_output")
        if isinstance(stored, str):
            value["final_output"] = stored[-MAX_OUTPUT_CHARS:]
            value["final_output_truncated"] = bool(run.get("final_output_truncated")) or len(stored) > MAX_OUTPUT_CHARS
        elif adapter in {"claude", "codex"}:
            for event in reversed(value.get("events") or []):
                answer = _final_text(adapter, event)
                if answer:
                    value["final_output"] = answer[-MAX_OUTPUT_CHARS:]
                    value["final_output_truncated"] = len(answer) > MAX_OUTPUT_CHARS
                    break
    receipt = value.get("command_receipt") or []
    value["budget_control"] = {
        "requested_usd": value.get("max_budget_usd"),
        "mechanism": "claude-cli-argument" if adapter == "claude" and "--max-budget-usd" in receipt else "none-recorded",
        "hard_cap_verified": False,
    }
    return value


def _save(run: dict, event: str = "harness_update") -> None:
    run["updated_at"] = _now()
    _atomic_save(run)
    broker.HUB.broadcast(event, {
        "run_id": run["id"], "adapter": run.get("adapter"),
        "status": run.get("status"), "updated_at": run["updated_at"],
    })


def _binary(adapter: str) -> str:
    """Resolve an explicitly configured CLI, preferring ChatGPT's newer Codex."""
    configured = os.environ.get(_BINARY_ENV[adapter], "").strip()
    candidates = [configured] if configured else []
    if adapter == "codex" and Path(_BUNDLED_CODEX).is_file():
        candidates.append(_BUNDLED_CODEX)
    candidates.append(ADAPTERS[adapter]["binary"])
    candidates.append(setup_install.managed_binary(adapter))
    for candidate in candidates:
        if candidate:
            resolved = shutil.which(candidate)
            if resolved:
                return resolved
    return ""


def available() -> dict:
    return {
        key: {
            **value,
            "available": bool(_binary(key)),
            "path": _binary(key),
        }
        for key, value in ADAPTERS.items()
    }


def check_auth(adapter: str) -> dict:
    if adapter not in ADAPTERS:
        raise ValueError("Unknown CLI adapter")
    result = {"adapter": adapter, "checked_at": _now(), "status": "unverified",
              "credentials_present": False, "model_access_verified": False}
    if not _binary(adapter):
        return {**result, "status": "not_installed"}
    commands = {"codex": ["login", "status"], "claude": ["auth", "status", "--json"]}
    if adapter not in commands:
        return {**result, "status": "manual_check"}
    if not _auth_checks.acquire(blocking=False):
        return {**result, "status": "busy"}
    try:
        with tempfile.TemporaryDirectory(prefix="libertarium-auth-") as directory:
            checked = _bounded_process(
                [*setup_install.command_prefix(adapter, _binary(adapter)), *commands[adapter]], cwd=directory,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", timeout=15,
            )
        if adapter == "claude":
            payload = json.loads(checked.stdout)
            present = payload.get("loggedIn") if isinstance(payload, dict) else None
            if type(present) is not bool or checked.returncode != (0 if present else 1):
                return result
        else:
            if checked.returncode not in (0, 1):
                return result
            # Codex documents only exit zero as proof that credentials exist.
            present = checked.returncode == 0
        return {**result, "status": "credentials_present" if present else "unverified",
                "credentials_present": present}
    except subprocess.TimeoutExpired:
        return {**result, "status": "timeout"}
    except Exception:
        return result
    finally:
        _auth_checks.release()


def _allowed_roots() -> list[Path]:
    roots = [HERE.resolve()]
    for raw in os.environ.get("LIBERTARIUM_HARNESS_ROOTS", "").split(os.pathsep):
        if raw.strip():
            try:
                roots.append(Path(raw).expanduser().resolve())
            except OSError:
                pass
    return roots


def _workspace(value: str) -> Path:
    path = Path(value or HERE).expanduser().resolve()
    if not path.is_dir():
        raise ValueError("workspace directory does not exist")
    if not any(path == root or root in path.parents for root in _allowed_roots()):
        raise ValueError("workspace is outside LIBERTARIUM's allowed harness roots")
    return path


def _command(adapter: str, run: dict) -> list[str]:
    binary = _binary(adapter)
    if not binary:
        raise ValueError(f"{ADAPTERS[adapter]['label']} is not installed")
    prefix = setup_install.command_prefix(adapter, binary)
    approval = run.get("approval", "guided")
    model = (
        run.get("model") if adapter == run.get("requested_adapter")
        else run.get("fallback_model")
    ) or ADAPTERS[adapter]["default_model"]
    if adapter == "codex":
        sandbox = "read-only" if approval == "plan" else "workspace-write"
        ask = "never" if approval in {"plan", "auto"} else "on-request"
        return [
            *prefix, "-a", ask, "exec", "-", "--json", "--color", "never",
            "--ephemeral", "--skip-git-repo-check", "-C", run["workspace"], "-s", sandbox, "-m", model,
        ]
    if adapter == "hermes":
        if approval != "plan":
            raise ValueError("Hermes Agent is available only for bounded plan-mode turns")
        # Hermes' one-shot mode bypasses interactive approval prompts. Giving it
        # an empty toolset makes this a text-only, non-mutating planner route.
        # "-" after -z reads the prompt from STDIN: Windows' ~32K argv cap turned
        # real planner prompts into WinError 206 spawn failures (the historic
        # zero-score killer for every CLI-routed mind on this host).
        command = [*prefix, "-z", "-", "-t", "", "--ignore-rules"]
        if model:
            command.extend(["-m", model])
        if run.get("usage_file"):
            command.extend(["--usage-file", run["usage_file"]])
        return command
    permission = {"plan": "plan", "guided": "default", "auto": "auto"}.get(approval, "default")
    command = [
        *prefix, "-p", "--verbose", "--output-format", "stream-json",
        "--permission-mode", permission, "--model", model,
        "--max-budget-usd", str(run.get("max_budget_usd", 10.0)),
        "--no-session-persistence",
    ]
    return command


def _command_receipt(adapter: str, command: list[str]) -> list[str]:
    receipt = list(command[1:])
    if "--image" in receipt:
        receipt[receipt.index("--image") + 1] = "[attached screenshot]"
    if adapter == "hermes" and "-z" in receipt:
        prompt_index = receipt.index("-z") + 1
        if prompt_index < len(receipt) and receipt[prompt_index] != "-":
            receipt[prompt_index] = "[prompt redacted]"
    if adapter == "hermes" and "--usage-file" in receipt:
        usage_index = receipt.index("--usage-file") + 1
        if usage_index < len(receipt):
            receipt[usage_index] = "[usage receipt temp file]"
    return receipt


def _codex_compat_model() -> str:
    return os.environ.get("LIBERTARIUM_CODEX_COMPAT_MODEL", "gpt-5.4").strip()


def _codex_model_incompatible(detail: str) -> bool:
    sample = str(detail or "").lower()
    return any(marker in sample for marker in CODEX_MODEL_ERROR_MARKERS)


def _codex_model_reason(detail: str) -> str:
    lines = [line.strip() for line in str(detail or "").splitlines() if line.strip()]
    for line in reversed(lines):
        if _codex_model_incompatible(line):
            match = re.search(
                r"The ['\"][^'\"]+['\"] model requires a newer version of Codex[^\"}]*",
                line, flags=re.I,
            )
            return (match.group(0) if match else line)[-800:]
    return "The requested model is not supported by this installed Codex CLI."


def _event_text(payload: dict) -> str:
    for key in ("result", "text", "message", "content"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    item = payload.get("item")
    if isinstance(item, dict):
        value = item.get("text") or item.get("content")
        if isinstance(value, str):
            return value.strip()
    return ""


def _append_event(run: dict, payload: dict | str) -> None:
    if isinstance(payload, dict):
        event = copy.deepcopy(payload)
        text = _event_text(payload)
    else:
        event = {"type": "output", "text": str(payload)}
        text = str(payload)
    event["time"] = _now()
    run.setdefault("events", []).append(event)
    run["events"] = run["events"][-MAX_EVENTS:]
    if text:
        combined = (run.get("output") or "") + ("\n" if run.get("output") else "") + text
        run["output"] = combined[-MAX_OUTPUT_CHARS:]


def _timeout(value: Any) -> int:
    try:
        return max(15, min(900, int(value or 150)))
    except (TypeError, ValueError, OverflowError):
        return 150


def _darwin_group_finished(group_id: int) -> bool:
    """Confirm Darwin's EPERM refers to an absent/zombie-only owned group.

    Other platforms and failed inspections must preserve permission failures.
    """
    if sys.platform != "darwin":
        return False
    try:
        snapshot = subprocess.run(
            ["/bin/ps", "-axo", "pgid=,stat="], capture_output=True,
            text=True, timeout=1,
        )
        if snapshot.returncode or not snapshot.stdout.strip():
            return False
        for line in snapshot.stdout.splitlines():
            fields = line.split()
            if len(fields) != 2 or not fields[0].isdigit():
                return False
            if int(fields[0]) == group_id and not fields[1].startswith("Z"):
                return False
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def _spawn_process(command: list[str], **kwargs: Any) -> subprocess.Popen:
    if os.name == "nt":
        from libertarium.windows_process import spawn
        try:
            return spawn(command, **kwargs)
        except Exception as exc:
            raise ProcessCleanupError(f"Windows CLI process ownership failed: {exc}") from exc
    kwargs["start_new_session"] = True
    return subprocess.Popen(command, **kwargs)


def _release_windows_job(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        job = getattr(proc, "_libertarium_windows_job", None)
        if job is None:
            raise ProcessCleanupError("Windows CLI process has no owning job")
        try:
            job.terminate()
        except Exception as exc:
            raise ProcessCleanupError(f"Windows CLI process cleanup failed: {exc}") from exc


def _confirm_windows_launch(proc: subprocess.Popen) -> None:
    if os.name == "nt" and not proc._libertarium_windows_job.accounting().total_processes:
        raise ProcessCleanupError("Windows CLI process ownership failed before executable launch")


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    """Terminate our dedicated session, including children holding stream pipes."""
    if os.name == "nt":
        # The bootstrap can still be outside the job at an immediate Stop. Kill
        # it first so it cannot join and dispatch after an empty-job drain.
        try:
            if proc.poll() is None:
                proc.terminate()
        except ProcessLookupError:
            pass
        # TerminateProcess is asynchronous. A live bootstrap can still join
        # the job or create its child before termination takes effect. Await
        # its exact process handle before snapshotting/draining job members.
        try:
            proc.wait(timeout=2)
        finally:
            _release_windows_job(proc)
        return
    def send(sig: int) -> None:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, sig)
            elif proc.poll() is None:
                proc.terminate() if sig == signal.SIGTERM else proc.kill()
        except ProcessLookupError:
            pass
        except PermissionError as denied:
            proc.poll()
            if proc.returncode is None:
                try:
                    proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    raise denied
            if not _darwin_group_finished(proc.pid):
                raise denied
    send(signal.SIGTERM)
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        proc.poll()  # Reap the leader; macOS rejects probing zombie-only groups.
        if os.name == "posix":
            try:
                os.killpg(proc.pid, 0)
            except ProcessLookupError:
                break
            except PermissionError:
                # macOS can reject signal 0 for a zombie-only group even after
                # the leader is reaped. Escalate immediately instead of using
                # this advisory probe as proof that signaling is forbidden.
                # SIGKILL permission errors require a separate Darwin-only
                # confirmation that no live group members remain.
                break
        elif proc.poll() is not None:
            break
        time.sleep(0.02)
    # The leader may exit before its descendants; still escalate the group.
    send(getattr(signal, "SIGKILL", signal.SIGTERM + 1))
    try:
        proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        # Even an uninterruptible OS task must not block Stop indefinitely.
        pass


def _bounded_process(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    timeout = kwargs.pop("timeout")
    input_data = kwargs.pop("input", None)
    proc = _spawn_process(command, stdin=subprocess.PIPE, **kwargs)
    chunks: queue.Queue = queue.Queue(maxsize=16)
    cancelled = threading.Event()

    def enqueue(kind: str, value: Any) -> None:
        while not cancelled.is_set():
            try:
                chunks.put((kind, value), timeout=0.1)
                return
            except queue.Full:
                pass

    def read_stream(kind: str, pipe: Any) -> None:
        try:
            if pipe:
                while not cancelled.is_set():
                    value = pipe.read(8192)
                    if not value:
                        break
                    enqueue(kind, value)
        except Exception as exc:
            enqueue('error', exc)
        finally:
            if pipe:
                pipe.close()
            enqueue('end', kind)

    def write_input() -> None:
        try:
            if input_data is not None:
                proc.stdin.write(input_data)
        except BrokenPipeError:
            pass
        except Exception as exc:
            enqueue('error', exc)
        finally:
            proc.stdin.close()

    readers = [threading.Thread(target=read_stream, args=(kind, pipe), daemon=True)
               for kind, pipe in [('stdout', proc.stdout), ('stderr', proc.stderr)]]
    writer = threading.Thread(target=write_input, daemon=True)
    for thread in [*readers, writer]:
        thread.start()
    deadline = time.monotonic() + timeout
    captured = {'stdout': [], 'stderr': []}
    size = 0
    ended = 0
    try:
        while ended < 2:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                kind, value = chunks.get(timeout=min(0.1, remaining))
            except queue.Empty:
                continue
            if kind == 'error':
                raise value
            if kind == 'end':
                ended += 1
                continue
            size += len(value.encode('utf-8') if isinstance(value, str) else value)
            if size > MAX_CAPTURE_BYTES:
                raise OutputLimitExceeded('coding-agent output limit exceeded (combined stdout/stderr)')
            captured[kind].append(value)
        proc.wait(timeout=max(0.001, deadline - time.monotonic()))
        _confirm_windows_launch(proc)
    except BaseException as failure:
        try:
            _terminate_process_tree(proc)
        except Exception as cleanup:
            detail = f'coding-agent timed out after {failure.timeout}s' if isinstance(failure, subprocess.TimeoutExpired) else str(failure)
            raise ProcessCleanupError(f'{detail}; process cleanup failed: {cleanup}') from cleanup
        raise
    finally:
        cancelled.set()
        # Each reader owns its stream lock; an escaped pipe holder cannot make
        # cleanup block on close() in the controlling thread.
        for thread in [*readers, writer]:
            thread.join(timeout=0.1)
        _release_windows_job(proc)
    empty = '' if kwargs.get('text') else b''
    stdout, stderr = (empty.join(captured[kind]) for kind in ('stdout', 'stderr'))
    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)


def _stream_error(adapter: str, payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    kind = payload.get("type")
    if adapter == "claude" and kind == "result":
        subtype = payload.get("subtype", "")
        if payload.get("is_error") or (subtype and subtype != "success"):
            return _event_text(payload) or str(subtype) or "Claude reported an unsuccessful result"
    if adapter == "codex" and kind in {"turn.failed", "error"}:
        error = payload.get("error")
        return (str(error.get("message")) if isinstance(error, dict) else str(error or "")) or _event_text(payload) or "Codex reported an unsuccessful turn"
    return ""


def _final_text(adapter: str, payload: Any) -> str:
    if adapter == "hermes":
        return str(payload).strip()
    if not isinstance(payload, dict) or _stream_error(adapter, payload):
        return ""
    if adapter == "claude":
        return _event_text(payload) if payload.get("type") == "result" else ""
    item = payload.get("item")
    if payload.get("type") == "item.completed" and isinstance(item, dict):
        if item.get("type") in {None, "agent_message"}:
            return _event_text(payload)
    return ""


def _execute_adapter(run: dict, adapter: str) -> tuple[int, str]:
    with _lock:
        if run.get("stop_requested"):
            return 1, ""
        command = _command(adapter, run)
        run["adapter"] = adapter
        run["adapter_label"] = ADAPTERS[adapter]["label"]
        run["command_receipt"] = _command_receipt(adapter, command)
        run["status"] = "running"
        run["started_at"] = run.get("started_at") or _now()
        _save(run, "harness_started")
        proc = _spawn_process(
            command, cwd=run["workspace"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, start_new_session=True,
        )
        _processes[run["id"]] = proc
    # A daemon reader keeps Stop/timeout responsive even if an escaped descendant
    # retains stdout. It owns its pipes; the control thread never waits on a
    # buffered stream lock while another thread is reading it.
    lines: queue.Queue = queue.Queue(maxsize=16)
    cancelled = threading.Event()
    def read_output() -> None:
        try:
            if proc.stdin:
                try:
                    # hermes prompt now rides stdin too ("-z -" argv form);
                    # excluding it here is what starved hermes of its prompt.
                    proc.stdin.write(run["prompt"])
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
            while proc.stdout and not cancelled.is_set():
                raw = proc.stdout.readline(MAX_RECORD_CHARS + 1)
                if not raw:
                    break
                while not cancelled.is_set():
                    try:
                        lines.put(raw, timeout=0.1)
                        break
                    except queue.Full:
                        pass
                if cancelled.is_set():
                    break
        except Exception as exc:
            while not cancelled.is_set():
                try:
                    lines.put(exc, timeout=0.1)
                    break
                except queue.Full:
                    pass
        finally:
            if proc.stdout:
                proc.stdout.close()
            if not cancelled.is_set():
                while not cancelled.is_set():
                    try:
                        lines.put(None, timeout=0.1)
                        break
                    except queue.Full:
                        pass
    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    deadline = time.monotonic() + run.get("timeout", 150)
    stream_error = ""
    final_text = ""
    captured_bytes = 0
    execution_error = None
    try:
        while True:
            if run.get("stop_requested"):
                return 1, run.get("output", "")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, run.get("timeout", 150))
            try:
                raw = lines.get(timeout=min(0.1, remaining))
            except queue.Empty:
                continue
            if raw is None:
                break
            if isinstance(raw, Exception):
                raise raw
            captured_bytes += len(raw.encode('utf-8'))
            if len(raw) > MAX_RECORD_CHARS or captured_bytes > MAX_CAPTURE_BYTES:
                raise OutputLimitExceeded('coding-agent output limit exceeded (stream record or total capture)')
            line = raw.strip()
            if not line:
                continue
            try:
                payload = line if adapter == "hermes" else json.loads(line)
            except json.JSONDecodeError:
                payload = line
            stream_error = _stream_error(adapter, payload) or stream_error
            final_text = _final_text(adapter, payload) or final_text
            with _lock:
                _append_event(run, payload if isinstance(payload, (dict, str)) else line)
                if len(run.get("events", [])) % 8 == 0:
                    _save(run)
        code = proc.wait(timeout=max(0.001, deadline - time.monotonic()))
        _confirm_windows_launch(proc)
        if stream_error:
            with _lock:
                _append_event(run, {"type": "adapter_error", "message": stream_error})
            code = code or 1
        if code == 0 and not final_text:
            code = 1
        return code, final_text if code == 0 else run.get("output", "")
    except BaseException as exc:
        execution_error = exc
        raise
    finally:
        cancelled.set()
        try:
            if proc.poll() is None or reader.is_alive():
                try:
                    _terminate_process_tree(proc)
                except Exception as cleanup:
                    if isinstance(execution_error, subprocess.TimeoutExpired):
                        detail = f'coding-agent timed out after {execution_error.timeout}s; '
                    else:
                        detail = f'{execution_error}; ' if execution_error else ''
                    raise ProcessCleanupError(f'{detail}process cleanup failed: {cleanup}') from cleanup
        finally:
            try:
                _release_windows_job(proc)
            finally:
                reader.join(timeout=0.5)
                with _lock:
                    _processes.pop(run["id"], None)


def invoke(body: dict) -> dict:
    """Run one bounded coding-agent turn and return its final textual receipt.

    This is the synchronous planning bridge used by CONSUL.  It deliberately
    uses read-only/plan permissions, does not persist a CLI session, and never
    falls back to a plain model call.
    """
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        return {"error": "coding-agent prompt required"}
    adapter = str(body.get("adapter") or "codex").lower()
    if adapter not in ADAPTERS:
        return {"error": "adapter must be codex, claude, or hermes"}
    screenshot = None
    if "screenshot" in body:
        try:
            screenshot = help_images.parse(body["screenshot"])
        except ValueError as exc:
            return {"error": str(exc), "adapter": adapter}
        if adapter == "hermes":
            return {"error": "The Hermes text-only route cannot receive screenshots", "adapter": adapter}
    binary = _binary(adapter)
    if not binary:
        return {"error": f"{ADAPTERS[adapter]['label']} is not installed", "adapter": adapter}
    try:
        workspace = _workspace(str(body.get("workspace") or HERE))
    except (OSError, ValueError) as exc:
        return {"error": str(exc), "adapter": adapter}
    try:
        timeout = max(15, min(900, int(body.get("timeout") or 150)))
    except (TypeError, ValueError):
        timeout = 150
    try:
        max_budget_usd = max(0.1, min(100.0, float(body.get("max_budget_usd") or 10.0)))
    except (TypeError, ValueError):
        max_budget_usd = 10.0
    run = {
        "requested_adapter": adapter,
        "adapter": adapter,
        "prompt": prompt,
        "workspace": str(workspace),
        "approval": "plan",
        "model": str(body.get("model") or ADAPTERS[adapter]["default_model"])[:160],
        "fallback_model": "",
        "max_budget_usd": max_budget_usd,
    }
    requested_model = run["model"]
    allow_model_fallback = bool(body.get("allow_model_fallback", False))
    model_fallback_used = False
    model_fallback_reason = ""

    def execute_once() -> tuple[subprocess.CompletedProcess, str, str, dict]:
        usage_path = None
        image_path = None
        if adapter == "hermes":
            handle = tempfile.NamedTemporaryFile(
                prefix="libertarium-hermes-usage-", suffix=".json", delete=False,
            )
            handle.close()
            usage_path = Path(handle.name)
            run["usage_file"] = str(usage_path)
        command = _command(adapter, run)
        try:
            stdin_data = prompt
            if screenshot and adapter == "codex":
                with tempfile.NamedTemporaryFile(prefix="libertarium-help-", suffix=".png", delete=False) as stream:
                    image_path = Path(stream.name)
                    stream.write(base64.b64decode(screenshot["data_url"][len(help_images.PREFIX):]))
                command.extend(["--image", str(image_path)])
            elif screenshot and adapter == "claude":
                command.extend(["--input-format", "stream-json"])
                stdin_data = json.dumps({"type": "user", "message": {"role": "user", "content": [
                    {"type": "text", "text": prompt}, help_images.anthropic_block(screenshot)
                ]}, "parent_tool_use_id": None}, ensure_ascii=False) + "\n"
            completed = _bounded_process(
                command,
                input=stdin_data,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(workspace),
                text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout,
                start_new_session=True,
            )
        except BaseException:
            if usage_path:
                usage_path.unlink(missing_ok=True)
            raise
        finally:
            run.pop("usage_file", None)
            if image_path:
                image_path.unlink(missing_ok=True)
        candidates = []
        raw_lines = []
        metadata = {}
        stream_error = ""
        for raw in (completed.stdout or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            if adapter == "hermes":
                raw_lines.append(line)
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                raw_lines.append(line)
                continue
            if not isinstance(payload, dict):
                continue
            stream_error = _stream_error(adapter, payload) or stream_error
            if isinstance(payload.get("usage"), dict):
                metadata["usage"] = payload["usage"]
            if payload.get("total_cost_usd") is not None:
                metadata["cost_usd"] = payload.get("total_cost_usd")
            model_usage = payload.get("modelUsage") or payload.get("model_usage")
            if isinstance(model_usage, dict) and model_usage:
                metadata["model_usage"] = model_usage
                if len(model_usage) == 1:
                    metadata["actual_model"] = next(iter(model_usage))
            value = _final_text(adapter, payload)
            if value:
                candidates.append(value)
        if usage_path:
            try:
                usage_report = json.loads(usage_path.read_text())
                if isinstance(usage_report, dict):
                    metadata["usage_report"] = usage_report
                    if isinstance(usage_report.get("usage"), dict):
                        metadata["usage"] = usage_report["usage"]
                    else:
                        normalized_usage = {
                            key: usage_report[key]
                            for key in (
                                "input_tokens", "output_tokens", "cache_read_tokens",
                                "cache_write_tokens", "reasoning_tokens", "total_tokens",
                                "api_calls",
                            )
                            if usage_report.get(key) is not None
                        }
                        if normalized_usage:
                            metadata["usage"] = normalized_usage
                    metadata["cost_status"] = usage_report.get("cost_status")
                    metadata["cost_source"] = usage_report.get("cost_source")
                    reported_cost = usage_report.get("estimated_cost_usd")
                    if reported_cost is None:
                        reported_cost = usage_report.get("estimated_cost")
                    if reported_cost is not None and usage_report.get("cost_status") != "unknown":
                        metadata["cost_usd"] = reported_cost
                    if usage_report.get("model"):
                        metadata["actual_model"] = usage_report["model"]
                    if usage_report.get("provider"):
                        metadata["actual_provider"] = usage_report["provider"]
            except (OSError, json.JSONDecodeError):
                pass
            finally:
                try:
                    usage_path.unlink()
                except OSError:
                    pass
        text = candidates[-1] if candidates else ("\n".join(raw_lines[-40:]).strip() if adapter == "hermes" else "")
        detail = "\n".join(
            part.strip() for part in (completed.stderr or "", text, "\n".join(raw_lines[-40:])) if part and part.strip()
        )[-4000:]
        if stream_error:
            completed.returncode = completed.returncode or 1
            detail = stream_error
        metadata["command_receipt"] = _command_receipt(adapter, command)
        return completed, text, detail, metadata

    try:
        completed, text, detail, metadata = execute_once()
        compat_model = _codex_compat_model()
        if (
            allow_model_fallback and adapter == "codex" and completed.returncode != 0
            and compat_model and compat_model != run["model"]
            and _codex_model_incompatible(detail)
        ):
            model_fallback_used = True
            model_fallback_reason = _codex_model_reason(detail)
            run["model"] = compat_model[:160]
            completed, text, detail, metadata = execute_once()
    except subprocess.TimeoutExpired:
        return {"error": f"{ADAPTERS[adapter]['label']} timed out after {timeout}s", "adapter": adapter}
    except Exception as exc:
        return {"error": str(exc), "adapter": adapter}

    actual_model = metadata.get("actual_model") or run["model"]
    model_usage = metadata.get("model_usage")
    contributor_models = (
        list(model_usage) if isinstance(model_usage, dict) and model_usage
        else ([actual_model] if actual_model else [])
    )
    if completed.returncode != 0 or not text:
        detail = (detail or "coding agent produced no final output").strip()[-2000:]
        return {
            "error": f"{ADAPTERS[adapter]['label']} exited with code {completed.returncode}: {detail}",
            "adapter": adapter,
            "exit_code": completed.returncode,
            "requested_model": requested_model,
            "model": run["model"],
            "model_fallback_used": model_fallback_used,
            "model_fallback_reason": model_fallback_reason,
            "runtime_kind": "coding_agent",
            "actual_provider": metadata.get("actual_provider") or ADAPTER_PROVIDERS[adapter],
            "actual_model": actual_model,
            "contributor_models": contributor_models,
            "binary_path": binary,
            "command_receipt": metadata.get("command_receipt", []),
        }
    return {
        "text": text,
        "adapter": adapter,
        "adapter_label": ADAPTERS[adapter]["label"],
        "model": run["model"],
        "requested_model": requested_model,
        "model_fallback_used": model_fallback_used,
        "model_fallback_reason": model_fallback_reason,
        "runtime_kind": "coding_agent",
        "actual_provider": metadata.get("actual_provider") or ADAPTER_PROVIDERS[adapter],
        "actual_model": actual_model,
        "contributor_models": contributor_models,
        "rerouted": bool(model_fallback_used),
        "attempts": 2 if model_fallback_used else 1,
        "retries": 1 if model_fallback_used else 0,
        "usage": metadata.get("usage"),
        "cost_usd": metadata.get("cost_usd"),
        "cost_status": metadata.get("cost_status"),
        "cost_source": metadata.get("cost_source"),
        "model_usage": metadata.get("model_usage"),
        "usage_report": metadata.get("usage_report"),
        "binary_path": binary,
        "command_receipt": metadata.get("command_receipt", []),
        "approval": "plan",
        "exit_code": completed.returncode,
    }


def _run(run_id: str) -> None:
    with _lock:
        run = _runs.get(run_id)
    if not run:
        return
    adapters = [run["requested_adapter"]]
    fallback = run.get("fallback_adapter")
    if fallback and fallback != adapters[0]:
        adapters.append(fallback)
    last_error = ""
    for index, adapter in enumerate(adapters):
        with _lock:
            if run.get("stop_requested"):
                return
        try:
            code, output = _execute_adapter(run, adapter)
            model_field = "model" if adapter == run["requested_adapter"] else "fallback_model"
            if (
                not run.get("stop_requested") and run.get("allow_model_fallback", True)
                and adapter == "codex" and code != 0
                and _codex_model_incompatible(output)
                and _codex_compat_model()
                and _codex_compat_model() != run.get(model_field)
            ):
                requested_model = run.get(model_field, "")
                run["model_fallback_used"] = True
                run["model_fallback_reason"] = _codex_model_reason(output)
                run.setdefault("requested_model", run.get("model", ""))
                run[model_field] = _codex_compat_model()[:160]
                _append_event(run, {
                    "type": "model_fallback", "adapter": "codex",
                    "from": requested_model, "to": run[model_field],
                })
                code, output = _execute_adapter(run, adapter)
        except Exception as exc:
            code, output = 1, ""
            last_error = str(exc)
            with _lock:
                _append_event(run, {"type": "adapter_error", "adapter": adapter, "message": last_error})
            if isinstance(exc, (OutputLimitExceeded, ProcessCleanupError, subprocess.TimeoutExpired)):
                break
        with _lock:
            if run.get("stop_requested"):
                return
        if code == 0 and output.strip():
            with _lock:
                if run.get("stop_requested"):
                    return
                run["status"] = "complete"
                run["phase"] = "complete"
                run["exit_code"] = code
                run["final_output"] = output[-MAX_OUTPUT_CHARS:]
                run["final_output_truncated"] = len(output) > MAX_OUTPUT_CHARS
                run["finished_at"] = _now()
                run["fallback_used"] = index > 0
                _save(run, "harness_complete")
            return
        last_error = last_error or f"{ADAPTERS[adapter]['label']} exited with code {code}"
        if index + 1 < len(adapters):
            with _lock:
                if run.get("stop_requested"):
                    return
                run["fallback_used"] = True
                run["fallback_reason"] = last_error
                _append_event(run, {"type": "fallback", "from": adapter, "to": adapters[index + 1], "reason": last_error})
                _save(run, "harness_fallback")
    with _lock:
        if run.get("stop_requested"):
            return
        run["status"] = "failed"
        run["phase"] = "failed"
        run["error"] = last_error or "harness produced no final output"
        run["finished_at"] = _now()
        _save(run, "harness_failed")


def launch(body: dict) -> dict:
    prompt = str(body.get("prompt") or body.get("goal") or "").strip()
    if not prompt:
        return {"error": "harness prompt required"}
    adapter = str(body.get("adapter") or "codex").lower()
    if adapter not in ADAPTERS:
        return {"error": "adapter must be codex, claude, or hermes"}
    fallback = str(body.get("fallback_adapter", ADAPTERS[adapter]["fallback"])).lower()
    if fallback not in ADAPTERS or fallback == adapter:
        fallback = ""
    approval = str(body.get("approval") or "guided").lower()
    if approval not in {"plan", "guided", "auto"}:
        approval = "guided"
    if (adapter == "hermes" or fallback == "hermes") and approval != "plan":
        return {"error": "Hermes Agent can only be used in bounded plan mode"}
    try:
        workspace = _workspace(str(body.get("workspace") or HERE))
    except (OSError, ValueError) as exc:
        return {"error": str(exc)}
    if not _binary(adapter):
        return {"error": f"{ADAPTERS[adapter]['label']} is not installed"}
    run_id = f"harness-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    now = _now()
    try:
        max_budget = max(0.1, min(1000.0, float(body.get("max_budget_usd") or 10.0)))
    except (TypeError, ValueError):
        max_budget = 10.0
    run = {
        "id": run_id,
        "goal": prompt[:300],
        "prompt": prompt[:12000],
        "requested_adapter": adapter,
        "adapter": adapter,
        "allow_model_fallback": bool(body.get("allow_model_fallback", True)),
        "adapter_label": ADAPTERS[adapter]["label"],
        "fallback_adapter": fallback,
        "fallback_used": False,
        "fallback_reason": "",
        "model": str(body.get("model") or ADAPTERS[adapter]["default_model"])[:160],
        "fallback_model": str(body.get("fallback_model") or (ADAPTERS[fallback]["default_model"] if fallback else ""))[:160],
        "workspace": str(workspace),
        "approval": approval,
        "max_budget_usd": max_budget,
        "timeout": _timeout(body.get("timeout")),
        "stop_requested": False,
        "status": "queued",
        "phase": "queued",
        "created_at": now,
        "updated_at": now,
        "events": [],
        "output": "",
    }
    with _lock:
        _runs[run_id] = run
        _save(run, "harness_queued")
    threading.Thread(target=_run, args=(run_id,), daemon=True).start()
    return {"ok": True, "id": run_id, "run": _public(run)}


def get_run(run_id: str) -> dict | None:
    if not isinstance(run_id, str) or not run_id:
        return None
    with _lock:
        run = _runs.get(run_id)
        if run:
            return _public(run)
    try:
        path = _path(run_id)
    except ValueError:
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            return None
        if value.get("status") in {"queued", "running", "cancelling"}:
            value["status"] = "stale"
            value["phase"] = "not running"
            value["runtime_live"] = False
        return _public(value)
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None


def list_runs(limit: int = 80) -> list[dict]:
    rows = []
    with _lock:
        rows.extend(_public(run) for run in _runs.values())
        live_ids = set(_runs)
    try:
        root = RUNS_DIR.resolve()
    except OSError:
        root = None
    for path in sorted(RUNS_DIR.glob("*/state.json"), reverse=True)[:limit]:
        if path.parent.name in live_ids:
            continue
        if _is_link(path.parent) or _is_link(path):
            continue
        try:
            if root is not None and path.resolve().parent.parent != root:
                continue
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            continue
        if not isinstance(value, dict):
            continue
        if value.get("status") in {"queued", "running", "cancelling"}:
            value["status"] = "stale"
            value["phase"] = "not running"
            value["runtime_live"] = False
        rows.append(_public(value))
    rows.sort(key=lambda row: row.get("updated_at", 0), reverse=True)
    return rows[:limit]


def stop(run_id: str) -> dict:
    with _lock:
        run = _runs.get(run_id)
        if not run:
            return {"error": "harness run not found"}
        if run.get("cleanup_error"):
            return {"error": run["cleanup_error"], "status": "failed"}
        if run.get("status") in {"complete", "failed", "stopped"}:
            return {"ok": True, "status": run["status"]}
        run["stop_requested"] = True
        proc = _processes.get(run_id)
        run["status"] = "cancelling"
        run["phase"] = "cancelling"
        _save(run, "harness_stopping")
    if proc:
        try:
            _terminate_process_tree(proc)
        except Exception as exc:
            detail = f"CLI process cleanup was not confirmed: {type(exc).__name__}: {exc}"
            with _lock:
                run.update(status="failed", phase="cleanup failed", cleanup_error=detail, error=detail,
                           finished_at=_now())
                _save(run, "harness_failed")
            return {"error": detail, "status": "failed"}
    with _lock:
        run.update(status="stopped", phase="stopped", finished_at=_now())
        _append_event(run, {"type": "stopped", "message": "Stopped by operator."})
        _save(run, "harness_stopped")
    return {"ok": True, "status": "stopped"}


def reset_for_tests(directory: Path) -> None:
    global RUNS_DIR, _runs, _processes
    with _lock:
        RUNS_DIR = Path(directory) / "harness_runs"
        _runs = {}
        _processes = {}

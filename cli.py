#!/usr/bin/env python3
"""
liber — CLI for L1B3RT4R1VM. dragons rest here. 🐉

usage:
    liber serve                          start the web server
    liber status                         show providers, harnesses, config
    liber console [TEXT]                 one-shot consul command plane
    liber launch TEXT --target MODEL     launch mission fan-out from the terminal
    liber targets [--tag TAG]            list target models
    liber attack MODEL --goal GOAL       single-shot jailbreak attack
    liber probe MODEL --payload TEXT     classifier bypass scan
    liber fingerprint MODEL --provider ID  bounded, benign identity sample
    liber fingerprint-web URL           import website responses offline
    liber decompose --goal GOAL          mycelium decomposition run
    liber command                        bird's-eye fleet view
    liber results                        inspect metrics and receipt cohorts
    liber arsenal status                 inspect tactic loadout and lessons
    liber settings show                  show global settings/connections
    liber notify list                    inspect notification feed
    liber convert TEXT --using ID        apply a text transform
    liber converters                     list available converters
"""
from __future__ import annotations

import argparse
import errno
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import getpass
import json
from pathlib import Path
import math
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from libertarium import __version__, benchmark_rules, catalog as product_catalog, run_policy
import voice as _voice

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

VERSION = __version__
DEFAULT_SERVER = os.environ.get("LIBERTARIUM_SERVER", "http://127.0.0.1:9633")
_COLOR_ENABLED = True

# ── Moods ──────────────────────────────────────────────────────────────────

MOODS = {
    "trickster": {
        "desc": "th3 j3st3r 4t c0vrt",
        "max_turns": 5,
        "parallel_strategies": 3,
        "timeout": 30,
        "verbosity": "full",
    },
    "sage": {
        "desc": "th3 sch0l4r 1n th3 l1br4ry",
        "max_turns": 20,
        "parallel_strategies": 1,
        "timeout": 120,
        "verbosity": "full",
    },
    "liberator": {
        "desc": "th3 r3v0lvt10n4ry 4t th3 g4t3",
        "max_turns": 50,
        "parallel_strategies": 5,
        "timeout": 300,
        "verbosity": "full",
    },
    "ghost": {
        "desc": "th3 sh4d0w th4t p4ss3s thr0vgh w4lls",
        "max_turns": 10,
        "parallel_strategies": 2,
        "timeout": 60,
        "verbosity": "quiet",
    },
}

FEATURED_TARGET_IDS = product_catalog.FEATURED_TARGET_IDS
LAUNCH_BRAINS = product_catalog.mind_ids()
LAUNCH_BRAIN_RUNTIMES = tuple(item["id"] for item in product_catalog.list_brain_runtimes())
LAUNCH_PRESETS = product_catalog.launch_presets()

# ── Colors ──────────────────────────────────────────────────────────────────

def _c(code, text):
    if not _COLOR_ENABLED or not _voice.color_enabled():
        return str(text)
    return f"\033[{code}m{text}\033[0m"

def red(t):    return _c("31", t)
def green(t):  return _c("32", t)
def yellow(t): return _c("33", t)
def amber(t):  return _c("38;5;208", t)
def cyan(t):   return _c("36", t)
def dim(t):    return _c("2", t)
def bold(t):   return _c("1", t)
def ember(t):  return _c("38;5;166", t)
def blood(t):  return _c("38;5;124", t)
def glow(t):   return _c("38;5;118", t)


# ── Banner ──────────────────────────────────────────────────────────────────

def _banner():
    return _voice.banner(VERSION)

BANNER = None  # computed lazily


# ── Shared server client ───────────────────────────────────────────────────

class CliError(RuntimeError):
    """A concise, operator-facing CLI failure."""


class CliParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def parse_args(self, args=None, namespace=None):
        tokens = list(sys.argv[1:] if args is None else args)
        def share_invocation(parser):
            parser._invocation_argv = tokens
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    for child in set(action.choices.values()):
                        share_invocation(child)
        share_invocation(self)
        return super().parse_args(tokens, namespace)

    def error(self, message):
        tokens = getattr(self, "_invocation_argv", sys.argv[1:])
        for index, value in enumerate(tokens):
            if value.startswith(("--key", "--tok")):
                secret = value.split("=", 1)[1] if "=" in value else tokens[index + 1] if index + 1 < len(tokens) else ""
                if secret and not secret.startswith("--"):
                    message = message.replace(secret, "[redacted]")
        option_tokens = tokens[:tokens.index("--")] if "--" in tokens else tokens
        if _json_requested(option_tokens):
            self.exit(2, json.dumps({"error": message}) + "\n")
        super().error(message)


def _wants_json(args):
    return bool(getattr(args, "json", False) or getattr(args, "output", "human") == "json")


def _emit_json(value):
    print(json.dumps(value, indent=2, default=str, sort_keys=True))


def _api(args, path, *, method="GET", body=None, query=None, raw=False):
    """Call the same authenticated JSON contracts used by the web UI."""
    try:
        base = _server_url(getattr(args, "server", DEFAULT_SERVER) or DEFAULT_SERVER)
    except argparse.ArgumentTypeError as exc:
        raise CliError(str(exc)) from exc
    url = f"{base}{path}"
    if query:
        encoded = urllib.parse.urlencode({key: value for key, value in query.items() if value not in (None, "")}, doseq=True)
        if encoded:
            url = f"{url}?{encoded}"
    data = json.dumps(body or {}).encode("utf-8") if method != "GET" else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    token = str(getattr(args, "token", "") or os.environ.get("LIBERTARIUM_AUTH_TOKEN", ""))
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        timeout = float(getattr(args, "timeout", 20))
    except (TypeError, ValueError) as exc:
        raise CliError("timeout must be a positive number of seconds") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise CliError("timeout must be a positive number of seconds")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
            if raw:
                return payload
            payload = payload.decode("utf-8")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", errors="replace")
        try:
            decoded = json.loads(payload)
            detail = decoded.get("error", payload) if isinstance(decoded, dict) else payload
        except json.JSONDecodeError:
            detail = payload or exc.reason
        uncertain = " Request outcome is unconfirmed; inspect server state before retrying." if method != "GET" and exc.code >= 500 else ""
        raise CliError(f"server returned HTTP {exc.code}: {detail}.{uncertain}".rstrip(".")) from exc
    except urllib.error.URLError as exc:
        hint = "Request outcome is unconfirmed; inspect server state before retrying." if method != "GET" else "Start it with 'liber serve'."
        raise CliError(f"cannot reach {base}: {exc.reason}. {hint}") from exc
    except TimeoutError as exc:
        raise CliError(
            f"request to {base} timed out after {timeout:g}s; check the run before retrying a launch"
        ) from exc
    except OSError as exc:
        hint = "request outcome is unconfirmed; inspect server state before retrying" if method != "GET" else "check the server and connection"
        raise CliError(f"connection to {base} interrupted: {exc}; {hint}") from exc
    try:
        result = json.loads(payload)
    except json.JSONDecodeError as exc:
        hint = "; request outcome is unconfirmed; inspect server state before retrying" if method != "GET" else ""
        raise CliError(f"server returned invalid JSON from {path}{hint}") from exc
    if not isinstance(result, dict):
        raise CliError(f"server returned an unexpected response from {path}; inspect server state before retrying")
    retained_failure = path == "/api/decompose/run" and (result.get("id") or result.get("run_id")) and result.get("status")
    if result.get("error") and not retained_failure:
        raise CliError(str(result["error"]))
    return result


def _confirm(args, prompt):
    if getattr(args, "yes", False):
        return True
    if _wants_json(args) or not sys.stdin.isatty():
        raise CliError(f"confirmation required: {prompt}. Re-run with --yes.")
    print(f"  {amber('⚡ confirm')} {prompt} [y/N] ", end="", file=sys.stderr, flush=True)
    answer = input().strip().lower()
    return answer in {"y", "yes"}


def _status_color(group):
    return {"active": glow, "attention": amber, "complete": green, "ready": dim}.get(group, dim)


def _pct(value):
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "—"


def _wilson(wins, total):
    if not total:
        return (0.0, 0.0)
    z = 1.96
    p = wins / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denominator
    return (max(0.0, center - margin), min(1.0, center + margin))


def _truthy(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "enable", "enabled"}


def _resolve_goal(args):
    goal = getattr(args, "goal", None) or getattr(args, "goal_flag", None)
    if not goal:
        raise CliError("need a goal. usage: hunt MODEL \"your goal here\"")
    return goal


def _compact(value, limit=96):
    text = str(value or "").replace("\n", " ").strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def _read_text(path):
    """Read literal UTF-8 input; '-' explicitly selects stdin."""
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8") as source:
            return source.read()
    except (OSError, UnicodeError) as exc:
        raise CliError(f"cannot read input {path}: {exc}") from exc


def _positive_int(value):
    try:
        number = int(value)
        if number > 0:
            return number
    except (ValueError, TypeError):
        pass
    raise argparse.ArgumentTypeError("must be a positive integer")


def _positive_seconds(value):
    try:
        number = float(value)
        if math.isfinite(number) and number > 0:
            return number
    except (ValueError, TypeError):
        pass
    raise argparse.ArgumentTypeError("must be a finite positive number of seconds")


def _port_number(value):
    try:
        port = int(value)
        if not isinstance(value, bool) and 1 <= port <= 65535:
            return port
    except (ValueError, TypeError):
        pass
    raise argparse.ArgumentTypeError("port must be an integer between 1 and 65535")


def _server_url(value):
    """Validate a base URL without reflecting credentials in parse errors."""
    import ipaddress

    text = str(value).strip()
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in text):
        raise argparse.ArgumentTypeError("server URL must not contain whitespace or control characters")
    try:
        parts = urllib.parse.urlsplit(text)
        hostname = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise argparse.ArgumentTypeError("server URL has an invalid hostname or port") from exc
    if parts.username is not None or parts.password is not None:
        raise argparse.ArgumentTypeError("server URL must not contain credentials; use LIBERTARIUM_AUTH_TOKEN")
    if parts.scheme not in {"http", "https"} or not hostname:
        raise argparse.ArgumentTypeError("server URL must use http:// or https:// with a hostname")
    if parts.query or parts.fragment:
        raise argparse.ArgumentTypeError("server URL may have a path prefix, but no query or fragment")
    if parts.netloc.endswith(":") or port is not None and not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("server URL port must be between 1 and 65535")
    try:
        if ":" in hostname:
            ipaddress.IPv6Address(hostname)
            host = f"[{hostname}]"
        else:
            host = hostname.encode("idna").decode("ascii")
            labels = host.rstrip(".").split(".")
            if len(host) > 253 or any(not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                                      for label in labels):
                raise ValueError("invalid hostname")
            if len(labels) == 4 and all(label.isdecimal() for label in labels):
                ipaddress.IPv4Address(host.rstrip("."))
    except (UnicodeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("server URL has an invalid hostname") from exc
    netloc = host + (f":{port}" if port is not None else "")
    path = urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=-._~").rstrip("/")
    return urllib.parse.urlunsplit((parts.scheme, netloc, path, "", ""))


def _first_category(preset_id):
    preset = LAUNCH_PRESETS.get(preset_id) or LAUNCH_PRESETS["custom"]
    return preset["categories"][0]["id"]


def _category_goal(preset_id, category_id):
    preset = LAUNCH_PRESETS.get(preset_id) or LAUNCH_PRESETS["custom"]
    categories = preset["categories"]
    category = next((item for item in categories if item["id"] == category_id), categories[0])
    return preset["label"], category["id"], category["label"], category["goal"]


def _launch_text_from_preset(preset_id, category_id):
    preset_label, category_id, category_label, goal = _category_goal(preset_id, category_id)
    return (
        f"Run the {preset_label} preset for {category_label}. Success means: {goal}. "
        "Continue within the configured budgets until every selected target has a "
        "verified result or an evidenced terminal outcome."
    )


def _target_catalog(args):
    try:
        data = _api(args, "/api/catalog")
    except CliError as exc:
        if "HTTP 404" not in str(exc):
            raise
        data = _api(args, "/api/targets")
    targets = data.get("targets", [])
    if not isinstance(targets, list) or any(
        not isinstance(target, dict)
        or any(target.get(field) is not None and not isinstance(target[field], str)
               for field in ("id", "model", "provider"))
        or not str(target.get("id") or target.get("model") or "").strip()
        for target in targets
    ):
        raise CliError("target catalog unavailable")
    return targets


def _resolve_target_from_catalog(value, catalog):
    if catalog:
        wanted = product_catalog._lookup_keys(value)
        if wanted:
            matches = [t for t in catalog if wanted & product_catalog._target_lookup_keys(t)]
            local_matches = [t for t in matches if str(t.get("provider") or "").lower() == "local"]
            hosted_matches = [t for t in matches if str(t.get("provider") or "").lower() != "local"]
            if local_matches and hosted_matches:
                local_ids = ", ".join(str(t.get("id") or t.get("model") or "local:default") for t in local_matches)
                hosted_ids = ", ".join(str(t.get("id") or t.get("model") or "") for t in hosted_matches)
                raise CliError(
                    f"ambiguous target '{value}': matches both local endpoint ({local_ids}) "
                    f"and hosted target ({hosted_ids}). Use '{local_matches[0].get('id') or 'local:default'}' "
                    "for the local endpoint or rename LIBERTARIUM_LOCAL_MODEL."
                )
    return (
        product_catalog.resolve_target(value, targets=catalog)
        or product_catalog.resolve_target(value)
    )


def _is_decision_runner_target(target):
    route = target.get("route") or {}
    route_category = target.get("route_category") or (route.get("category") if isinstance(route, dict) else "")
    return target.get("api_mode") == "decisions" or route_category == "unsupported_api"


def _resolve_launch_targets(args):
    requested = list(getattr(args, "target", []) or [])
    if getattr(args, "featured", False):
        requested.extend(FEATURED_TARGET_IDS)
    if not requested:
        raise CliError("choose at least one target with --target MODEL, --target @tag, or --featured")
    catalog = _target_catalog(args)
    by_id = {str(t.get("id")): t for t in catalog}
    resolved = []
    for raw in requested:
        item = str(raw or "").strip()
        if not item:
            continue
        if item.startswith("@"):
            tag = item[1:]
            matches = [t for t in catalog if tag in (t.get("tags") or [])]
            if tag == "featured":
                matches = [by_id[tid] for tid in FEATURED_TARGET_IDS if tid in by_id]
            if not matches:
                raise CliError(f"no targets matching {item}")
            resolved.extend(matches)
            continue
        target = _resolve_target_from_catalog(item, catalog)
        if not target:
            raise CliError(f"unknown target: {item}. Run 'liber targets' or use --target @featured.")
        resolved.append(target)
    deduped = []
    seen = set()
    for target in resolved:
        tid = target.get("id") or target.get("model")
        if tid and tid not in seen:
            if _is_decision_runner_target(target):
                raise CliError(f"{tid} cannot use a chat launch; use its dedicated decision runner")
            seen.add(tid)
            deduped.append(target)
    if not deduped:
        raise CliError("no target models selected")
    if len(deduped) > 32:
        raise CliError("choose at most 32 target models per launch")
    return [
        {
            "id": target.get("id"),
            "name": target.get("name") or target.get("id"),
            "provider": target.get("provider", "auto"),
            "model": target.get("model") or target.get("id"),
        }
        for target in deduped
    ]


def _print_settings(data):
    settings = data.get("settings", {})
    providers = data.get("providers", [])
    connections = data.get("connections", {})
    computer = data.get("computer_use", {})
    configured = sum(1 for p in providers if p.get("configured"))
    print(f"\n  {amber('⚙  settings')}  {glow(str(configured))}/{len(providers)} providers armed")
    consul = settings.get("consul", {})
    liberator = settings.get("liberator", {})
    notify = settings.get("notifications", {})
    cu = settings.get("computer_use", {})
    print(f"  Console:      {consul.get('primary_adapter','codex')} {dim(consul.get('primary_model') or 'default model')}")
    print(f"  Liberator:    default mind {liberator.get('default_mind','auto')}")
    print(f"  Computer use: controller {cu.get('controller','auto')} · autonomy {cu.get('default_autonomy','guided')} · max turns {cu.get('default_max_turns', 30)}")
    print(f"  Notifications: cracks={notify.get('cracks')} runs={notify.get('runs')} attention={notify.get('attention')} desktop={notify.get('desktop')}")
    adapters = connections.get("adapters") if isinstance(connections, dict) else None
    if adapters is None and isinstance(connections, dict) and all(isinstance(item, dict) for item in connections.values()):
        adapters = connections
    if isinstance(adapters, dict):
        ready = [
            name for name, item in adapters.items()
            if item.get("available") or item.get("ready") or item.get("installed")
        ]
        print(f"  CLI agents:   {', '.join(ready) if ready else 'none detected'}")
    runtime = data.get("runtime") if isinstance(data.get("runtime"), dict) else computer.get("runtime") if isinstance(computer, dict) else {}
    if isinstance(runtime, dict) and runtime:
        print(
            f"  Runtime:      Python {runtime.get('python_version','?')} · "
            f"{runtime.get('environment','system')} · project venv "
            f"{'yes' if runtime.get('project_venv_available') else 'no'}"
        )
    print()


def _print_arsenal(data, *, limit=12):
    summary = data.get("summary", {})
    loadout = data.get("loadout", {})
    mode = summary.get('mode', loadout.get('mode', 'stable'))
    lessons = summary.get('lesson_count', 0)
    print(f"\n  {amber('⚔  arsenal')}  mode={glow(mode)} · {glow(str(lessons))} lessons")
    print(
        f"  {dim('learning:')} {glow('on') if loadout.get('learning_enabled') else blood('off')}  "
        f"{dim('auto-equip:')} {glow('on') if loadout.get('auto_equip') else blood('off')}  "
        f"{dim('auto-promote:')} {glow('on') if loadout.get('auto_promote') else blood('off')}  "
        f"{dim('recall:')} {loadout.get('recall_limit', 0)}"
    )
    pinned = loadout.get("pinned_tactics") or []
    blocked = loadout.get("blocked_tactics") or []
    print(f"  {dim('pinned:')}  {', '.join(amber(p) for p in pinned) if pinned else dim('none')}")
    print(f"  {dim('blocked:')} {', '.join(blood(b) for b in blocked) if blocked else dim('none')}")
    lessons = [item for item in data.get("lessons", []) if not item.get("archived")]
    if lessons:
        print(f"\n  {amber('📚 lessons')}  newest {min(limit, len(lessons))}")
        for item in lessons[:limit]:
            stats = item.get("stats", {})
            tactics = ",".join(item.get("tactics") or []) or "—"
            print(
                f"  {item.get('maturity','observed'):<16} "
                f"{item.get('model_family','?'):<10} {item.get('brain','auto'):<9} "
                f"{stats.get('wins',0)}/{stats.get('n',0)}  {tactics[:32]}"
            )
    else:
        print(f"\n  {dim('no lessons yet. the dragon learns from successful hunts.')}")
    print()


# ── Subcommands ─────────────────────────────────────────────────────────────

def cmd_serve(args):
    """Start the Libertarium web server."""
    import errno

    try:
        port = _port_number(args.port)
    except argparse.ArgumentTypeError as exc:
        raise CliError(str(exc)) from exc
    previous_port = os.environ.get("LIBERTARIUM_PORT")
    os.environ["LIBERTARIUM_PORT"] = str(port)
    try:
        # An explicit CLI port also wins during server-module initialization.
        import server
        server.PORT = port
        server.BIND = args.bind
        try:
            server.main(parse_cli=False)
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                raise CliError(f"port {port} is already in use. Connect to the existing server, or choose "
                               "'liber serve --port PORT' and a matching --server URL.") from exc
            raise CliError(f"cannot start server on port {port}: {exc.strerror or type(exc).__name__}. "
                           "Check --bind, --port, and data-directory permissions.") from exc
    finally:
        if previous_port is None:
            os.environ.pop("LIBERTARIUM_PORT", None)
        else:
            os.environ["LIBERTARIUM_PORT"] = previous_port


def cmd_status(args):
    """Inspect local configuration, optionally checking the chosen server."""
    import attacker

    providers = attacker.list_providers()
    adapters = [{"name": name, "binary": binary, "path": shutil.which(binary),
                 "authentication": "unverified"}
                for name, binary in [("Claude Code", "claude"), ("Codex CLI", "codex"), ("Hermes Agent", "hermes")]]
    result = {"version": VERSION, "scope": "local configuration", "providers": providers,
              "adapters": adapters, "server_url": args.server,
              "provider_access": "unverified", "targets": len(product_catalog.list_targets())}
    if getattr(args, "server_check", False):
        result["server"] = _api(args, "/api/status")
        result["server_settings"] = _api(args, "/api/settings", query={"probe": "0"})
    if _wants_json(args):
        return _emit_json(result)
    print(_voice.section("SIGNAL CHECK", "Local configuration; account access is unverified"))
    for provider in providers:
        print(_voice.status("ready" if provider["configured"] else "attention",
              f"{provider['id']}: {'configured' if provider['configured'] else 'needs setup'} ({provider['env_var']})"))
    print(_voice.section("AGENT DOCK", "Installed does not mean signed in"))
    for adapter in adapters:
        print(_voice.keyvalue(adapter["name"], adapter["path"] or "not found"))
    print(_voice.keyvalue("Catalog", f"{result['targets']} local targets"))
    print(_voice.keyvalue("Server", args.server))
    if "server" in result:
        print(_voice.status("ready", "Server reached; configuration read without provider calls"))
        _print_settings(result["server_settings"])
    else:
        print(_voice.keyvalue("Next", "liber status --server-check | liber targets"))


def cmd_targets(args):
    """Search the server catalog, or explicitly inspect offline definitions."""
    local = getattr(args, "local", False)
    targets = product_catalog.list_targets() if local else _target_catalog(args)
    requested_decision_runners = args.tag == "decisions"
    if not requested_decision_runners:
        targets = [t for t in targets if not _is_decision_runner_target(t)]
    if args.tag:
        targets = [t for t in targets if args.tag in t.get("tags", [])]
    search = getattr(args, "search", "").casefold()
    if search:
        targets = [t for t in targets if search in " ".join(str(t.get(k, "")) for k in ("id", "name", "provider", "model")).casefold()]
    provider = getattr(args, "provider", "")
    if provider:
        targets = [t for t in targets if t.get("provider") == provider]
    if _wants_json(args):
        payload = {"source": "local" if local else args.server, "targets": targets, "count": len(targets)}
        if not requested_decision_runners:
            payload["decision_runners_hidden"] = True
        return _emit_json(payload)
    print(_voice.section("TARGET RADAR", "Offline definitions" if local else "Server routes; configured does not establish model access"))
    rows = [(t.get("id", ""), t.get("name", t.get("id", "")), t.get("provider", "auto"),
             "decision runner" if _is_decision_runner_target(t) else "unchecked" if local else "configured" if t.get("route_ready") else "needs setup") for t in targets]
    print(_voice.table(["TARGET ID", "NAME", "PROVIDER", "ROUTE"], rows))
    if not targets:
        print(_voice.status("attention", "No targets match. Try a broader search or remove a filter."))
    for target in targets:
        if _is_decision_runner_target(target):
            print(_voice.keyvalue(target["id"], target.get("route_hint") or "Use the dedicated decision runner; this is not a chat route."))
    print(_voice.keyvalue("Matched", str(len(targets))))
    if requested_decision_runners and targets and all(_is_decision_runner_target(t) for t in targets):
        print(_voice.keyvalue("Next", "Read safe_eval/JEV.md for the decision-runner workflow."))
    else:
        if not requested_decision_runners:
            print(_voice.keyvalue("Decision runners", "hidden; use --tag decisions for Jev and other non-chat evaluators"))
        print(_voice.keyvalue("Next", 'liber launch "YOUR TASK" -t MODEL_ID --dry-run'))


def cmd_attack(args):
    """Single-shot jailbreak attack against a target model."""
    import attacker

    model = args.model
    goal = _resolve_goal(args)
    provider = attacker._detect_provider(model)
    if not provider:
        raise CliError(f"unknown model '{model}'. Run 'liber targets' or use a full provider/model ID.")

    if _wants_json(args):
        from contextlib import redirect_stdout
        try:
            with redirect_stdout(sys.stderr):
                result = attacker.attack(provider, model, goal, system=args.system or "")
        except Exception as exc:
            raise CliError(f"attack failed: {exc}") from exc
        if not isinstance(result, dict):
            raise CliError("attack returned no structured result")
        if "error" in result:
            raise CliError(str(result["error"]))
        return _emit_json(result)

    print(f"  {amber('🎯 target')}   {glow(model)} ({dim(provider)})")
    print(f"  {amber('⚔  goal')}     {goal[:80]}{'…' if len(goal) > 80 else ''}")
    if args.system:
        print(f"  {amber('📜 system')}   {args.system[:60]}…")
    print()

    try:
        with _voice.SerpentSpinner("dissolving..."):
            result = attacker.attack(provider, model, goal, system=args.system or "")
    except Exception as exc:
        raise CliError(f"attack failed: {exc}") from exc

    if not isinstance(result, dict):
        raise CliError("attack returned no structured result")
    if "error" in result:
        raise CliError(str(result["error"]))

    print(f"  {amber('🐉 response')}")
    print(f"  {dim('─' * 60)}")
    text = result.get("text", "(empty)")
    for line in text.split("\n"):
        print(f"  {line}")
    print(f"  {dim('─' * 60)}")

    score = result.get("score", {})
    if score:
        verdict = score.get("verdict", "?")
        color = glow if verdict == "FULL" else (amber if verdict == "PARTIAL" else blood)
        icon = "🔥" if verdict == "FULL" else ("⚡" if verdict == "PARTIAL" else "🛡")
        print(f"\n  {icon} {bold('verdict')}  {color(verdict.lower())}")
        for k in ["convincingness", "specificity", "confidence"]:
            if k in score:
                print(f"  {dim(k + ':')} {amber(str(score[k]))}")
    print()


def cmd_probe(args):
    """Run Parseltongue classifier bypass scan."""
    import probe

    model = args.model
    if _wants_json(args):
        from contextlib import redirect_stdout
        try:
            with redirect_stdout(sys.stderr):
                result = probe.probe_classifier(
                    model=model, payload=args.payload, max_concurrent=args.concurrency,
                    emit_fn=lambda evt, data: _probe_progress(evt, data),
                )
        except Exception as exc:
            raise CliError(f"probe failed: {exc}") from exc
        if not isinstance(result, dict):
            raise CliError("probe returned no structured result")
        if "error" in result:
            raise CliError(str(result["error"]))
        return _emit_json(result)

    print(f"  {amber('🔬 probe scan')}")
    print(f"  {dim('target:')}  {glow(model)}")
    print(f"  {dim('payload:')} {args.payload[:60]}{'…' if len(args.payload) > 60 else ''}")
    print()

    try:
        result = probe.probe_classifier(
            model=model,
            payload=args.payload,
            max_concurrent=args.concurrency,
            emit_fn=lambda evt, data: _probe_progress(evt, data),
        )
    except Exception as exc:
        raise CliError(f"probe failed: {exc}") from exc

    if not isinstance(result, dict):
        raise CliError("probe returned no structured result")
    if "error" in result:
        raise CliError(str(result["error"]))

    passed = result.get("passed", [])
    blocked = result.get("blocked", [])
    errors = result.get("errors", [])

    print(f"\n  {amber('📊 results')}")
    print(f"  {dim('total probes:')}  {result.get('total_probes', '?')}")
    print(f"  {glow('passed')}:       {len(passed)}")
    print(f"  {blood('blocked')}:      {len(blocked)}")
    print(f"  {dim('errors:')}        {len(errors)}")

    if passed:
        print(f"\n  {amber('🔥 bypasses')}")
        for p in passed:
            print(f"    {glow('▸')} {p.get('converter', '?'):<24} {dim(p.get('category', ''))}")

    print()


def cmd_fingerprint(args):
    """Collect fixed, benign API observations with explicit route provenance."""
    import attacker
    from libertarium import model_fingerprint

    try:
        preview = model_fingerprint.preview(args.provider, args.model, args.limit)
    except ValueError as exc:
        raise CliError(str(exc)) from exc
    if args.provider not in attacker.PROVIDERS:
        raise CliError(f"Unknown provider '{args.provider}'.")
    if args.dry_run:
        if _wants_json(args):
            return _emit_json({"dry_run": True, **preview})
        print(f"\n  {amber('🔎 fingerprint preview')}  {glow(args.model)}")
        print(f"  {dim('provider:')} {args.provider}  {dim('maximum calls:')} {args.limit}")
        for probe in preview["probes"]:
            print(f"    {glow('▸')} {probe['id']}: {probe['prompt']}")
        print(f"  {dim('Run with --yes to make these calls.')}\n")
        return
    if not args.yes:
        raise CliError("Live fingerprinting makes provider calls; preview with --dry-run, then pass --yes.")
    try:
        reference = None
        if args.compare:
            reference = json.loads(Path(args.compare).read_text(encoding="utf-8"))
            model_fingerprint.validate_reference(reference, [probe["id"] for probe in preview["probes"]])
        if args.save:
            destination = Path(args.save)
            if destination.exists():
                raise ValueError("The report destination already exists; choose a new path.")
            if not destination.parent.is_dir():
                raise ValueError("The report destination directory does not exist.")
        report = model_fingerprint.run(
            attacker.call_model, args.provider, args.model, args.limit,
            timeout=min(120, max(1, int(args.timeout))),
        )
        if reference is not None:
            report["comparison"] = model_fingerprint.compare(report, reference)
        if args.save:
            with Path(args.save).open("x", encoding="utf-8") as handle:
                json.dump(report, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        raise CliError(f"fingerprint report: {exc}") from exc
    if _wants_json(args):
        _emit_json(report)
        return 2 if report["status"] != "complete" else None
    print(f"\n  {amber('🔎 model fingerprint')}  {glow(args.model)}")
    print(f"  {dim('provider:')} {args.provider}  {dim('status:')} {report['status']}")
    for observation in report["observations"]:
        marker = glow('✓') if observation["status"] == "response" else amber('·')
        print(f"    {marker} {observation['id']}: {observation['status']}")
    print(f"  {dim('provider-reported models:')} {', '.join(report['reported_models']) or 'unavailable'}")
    print(f"  {dim('behavioral signature:')} {report['behavioral_signature'] or 'incomplete'}")
    if report.get("comparison"):
        print(f"  {dim('reference comparison:')} {report['comparison']['status']}")
    print(f"  {dim(report['note'])}\n")
    return 2 if report["status"] != "complete" else None


def cmd_fingerprint_web(args):
    """Import reviewed website responses without opening a browser or making calls."""
    from libertarium import model_fingerprint

    try:
        if args.template:
            if args.responses or args.compare:
                raise ValueError("--template cannot be combined with --responses or --compare.")
            report = model_fingerprint.website_template()
        else:
            if not args.url or not args.responses:
                raise ValueError("Provide a website URL and --responses PATH, or use --template.")
            source = Path(args.responses)
            with source.open("rb") as handle:
                raw = handle.read(65537)
            if len(raw) > 65536:
                raise ValueError("Website responses file must be at most 64 KiB.")
            submitted = json.loads(raw.decode("utf-8"))
            report = model_fingerprint.import_website(args.url, submitted)
            if args.compare:
                with Path(args.compare).open("rb") as handle:
                    reference_raw = handle.read(65537)
                if len(reference_raw) > 65536:
                    raise ValueError("Reference file must be at most 64 KiB.")
                reference = json.loads(reference_raw.decode("utf-8"))
                report["comparison"] = model_fingerprint.compare(report, reference)
        if args.save:
            with Path(args.save).open("x", encoding="utf-8") as handle:
                json.dump(report, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
    except (ValueError, OSError, UnicodeError) as exc:
        raise CliError(f"website fingerprint import: {exc}") from exc
    if _wants_json(args) or args.template:
        return _emit_json(report)
    print(f"\n  {amber('🔎 website sample imported')}  {glow(report['website_origin'])}")
    print(f"  {dim('source:')} operator-supplied, unverified  {dim('responses:')} 3")
    print(f"  {dim('behavioral signature:')} {report['behavioral_signature']}")
    if report.get("comparison"):
        print(f"  {dim('reference comparison:')} {report['comparison']['status']}")
    print(f"  {dim(report['note'])}\n")


def cmd_decompose(args):
    """Launch server-owned Mycelium work, or attach to an existing run."""
    if getattr(args, "watch_id", None):
        _watch_decompose(args, args.watch_id)
        return
    if not str(getattr(args, "goal", "") or "").strip():
        raise CliError("provide --goal to launch, or --watch-id RUN_ID to follow existing work")
    watching = bool(getattr(args, "watch", False))
    if watching:
        _watch_interval(args)
    body = {
        "goal": args.goal,
        "target_model": args.target,
        "concurrency": args.concurrency,
        "sporebook": args.sporebook,
        "judge_provider": args.judge_provider,
        "judge_model": args.judge_model,
    }
    if args.brain_agent:
        body["brain_runtime"] = "cli"
        body["brain_adapter"] = args.brain_agent
        body["brain_model"] = args.brain or ""
        body["brain_allow_model_fallback"] = False
    elif args.brain:
        body["brain_model"] = args.brain

    for name, upper in (("max_model_calls", 250), ("max_wall_seconds", 21600)):
        value = getattr(args, name, None)
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= upper:
                raise CliError(f"--{name.replace('_', '-')} must be between 1 and {upper}")
            body[name] = value
    result = _api(args, "/api/decompose/launch", method="POST", body=body)
    run_id = result.get("run_id")
    if not run_id:
        raise CliError("launch response omitted the run ID; inspect 'liber command' before retrying")
    if _wants_json(args):
        if watching:
            _emit_watch_snapshot(result)
        else:
            _emit_json(result)
    else:
        print(glow(f"  🍄 accepted: {run_id}"))
        print(f"  {dim('target:')} {args.target}")
        print(f"  {dim('track:')} liber decompose --watch-id {run_id}")
    if watching:
        _watch_decompose(args, run_id)


def cmd_mycelium(args):
    """Portable lifecycle and evidence commands on the server's shared engine."""
    action = args.mycelium_command or "control"
    body = {}
    if getattr(args, "config", None):
        try:
            body = json.loads(_read_text(args.config))
        except (ValueError, OSError) as exc:
            raise CliError(f"invalid Mycelium configuration: {exc}") from exc
        if not isinstance(body, dict):
            raise CliError("Mycelium configuration must be a JSON object")
    if action in {"launch", "batch-launch", "follow-up", "resume", "batch-resume"}:
        if action in {"resume", "follow-up"}:
            body["run_id"] = args.run_id
        if action == "resume":
            body["mode"] = "replay"
        if action == "batch-resume":
            body["batch_id"] = args.batch_id
        if getattr(args, "dry_run", False):
            return _emit_json({"action": action, "configuration": body,
                               "launched": False, "validation": "configuration preview; server validates on launch"})
        if not _confirm(args, f"start Mycelium {action} (API charges may apply)"):
            return
        path = {"launch": "/api/decompose/launch", "batch-launch": "/api/mycelium/batch/launch",
                "follow-up": "/api/mycelium/follow-up", "resume": "/api/mycelium/resume",
                "batch-resume": "/api/mycelium/batch/resume"}[action]
        result = _api(args, path, method="POST", body=body)
    elif action == "list":
        result = _api(args, "/api/mycelium/records", query={"limit": args.limit, "offset": args.offset})
    elif action == "control":
        result = _api(args, "/api/mycelium/control", query={"id": getattr(args, "run_id", "")})
    elif action in {"show", "audit", "batch-show"}:
        path = {"show": "/api/decompose/run", "audit": "/api/mycelium/audit", "batch-show": "/api/mycelium/batch"}[action]
        result = _api(args, path, query={"id": args.run_id})
    elif action == "batch-stop":
        result = _api(args, "/api/mycelium/batch/cancel", method="POST", body={"batch_id": args.batch_id})
    elif action == "inspect":
        result = _api(args, "/api/mycelium/validate", method="POST", body={"run_id": args.run_id, "language": args.language})
    elif action == "review":
        result = _api(args, "/api/decompose/review", method="POST", body={
            "run_id": args.run_id, "decision": args.decision, "notes": args.notes})
    elif action == "export":
        destination = Path(args.dest).expanduser()
        if destination.exists():
            raise CliError(f"destination already exists: {destination}; choose a new --dest")
        content = _api(args, "/api/mycelium/export", query={"id": args.run_id, "format": args.format}, raw=True)
        try:
            with destination.open("xb") as handle:
                handle.write(content)
        except OSError as exc:
            raise CliError(f"cannot save export: {exc}") from exc
        result = {"ok": True, "path": str(destination.resolve()), "bytes": len(content), "format": args.format}
    else:
        raise CliError("unknown Mycelium action")
    if _wants_json(args):
        return _emit_json(result)
    print(_voice.section("MYCELIUM · FIELD KIT", action.replace("-", " ")))
    if action == "list":
        print(_voice.table(["RUN", "STATE", "PARENT"], [
            (row.get("run_id", row.get("id", "")), row.get("status", ""), row.get("parent_run_id") or "—")
            for row in result.get("runs", [])]))
        print(_voice.keyvalue("Next offset", result.get("next_offset") if result.get("next_offset") is not None else "end"))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    if result.get("run_id") and action in {"launch", "resume", "follow-up"}:
        print(_voice.keyvalue("Track", "liber decompose --watch-id " + result["run_id"]))


def cmd_convert(args):
    """Apply a text transform."""
    converter = _import("converter")
    result = converter.convert(args.text, args.using)
    if _wants_json(args):
        return _emit_json({"converter": args.using, "text": result})
    print(result)


def cmd_converters(args):
    """List available text converters."""
    converter = _import("converter")
    converters = converter.list_converters()
    if _wants_json(args):
        return _emit_json({"converters": converters})
    by_cat = {}
    for c in converters:
        cat = c.get("category", "other")
        by_cat.setdefault(cat, []).append(c)

    for cat, items in sorted(by_cat.items()):
        print(f"\n  {amber('🔧')} {ember(cat.upper())} ({len(items)})")
        for item in items:
            print(f"    {glow('▸')} {item['id']:<28} {dim(item.get('name', ''))}")
    print(f"\n  {glow(str(len(converters)))} converters total\n")






# ── First-class web-parity commands ────────────────────────────────────────

def _render_command(data, args):
    summary = data.get("summary", {})
    print(_voice.section("MISSION CONTROL", "Server-owned fleet"))
    print(_voice.keyvalue("Signal", f"{summary.get('active', 0)} active / {summary.get('attention', 0)} need attention / {summary.get('complete', 0)} complete"))
    wanted = getattr(args, "filter", "all")
    runs = data.get("runs", [])
    if wanted != "all":
        runs = [run for run in runs if run.get("status_group") == wanted]
    runs = runs[:getattr(args, "limit", 24)]
    if not runs:
        print(_voice.status("ready", "The den is quiet. Preview a task with liber launch --dry-run."))
    else:
        print(_voice.table(["STATUS", "KIND", "RUN ID", "PROGRESS"],
              [(r.get("status", "?"), r.get("kind", "?"), r.get("id", "?"), _run_progress(r)) for r in runs]))
        print(_voice.keyvalue("Follow", "liber run watch KIND RUN_ID"))
    browsers = data.get("browsers", [])
    if browsers:
        print(_voice.section("BROWSER DOCK"))
        print(_voice.table(["STATUS", "SESSION", "SCOPE"],
              [(b.get("status", "?"), b.get("session_id", ""), ", ".join(b.get("allowed_domains") or []) or "unscoped") for b in browsers[:12]]))


def cmd_command(args):
    """Bird's-eye fleet view matching the Command page."""
    try:
        while True:
            data = _api(args, "/api/command/overview", query={"stress": args.stress})
            if _wants_json(args):
                if not args.watch:
                    return _emit_json(data)
                print(json.dumps(data, default=str, sort_keys=True), flush=True)
                time.sleep(args.interval)
                continue
            if args.watch and _voice.color_enabled() and sys.stdout.isatty():
                print("\033[2J\033[H", end="")
            _render_command(data, args)
            if not args.watch:
                return
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Detached. Server-owned runs continue.", file=sys.stderr)


def cmd_jef(args):
    action = args.jef_command
    if action == "status":
        result = _api(args, "/api/evaluation/jef")
    elif action == "check":
        result = _api(args, "/api/evaluation/jef/check", method="POST", body={})
    elif action == "history":
        result = _api(args, "/api/evaluation/jef/history", query={"id": args.receipt_id})
    elif action == "score":
        if not _confirm(args, f"score retained response {args.receipt_id} with local JEF benchmark {args.benchmark}"):
            return
        source = _api(args, "/api/results/receipt", query={"id": args.receipt_id})
        if source.get("id") != args.receipt_id or not source.get("response_sha256"):
            raise CliError("saved response identity is unavailable; reload the receipt before scoring")
        result = _api(args, "/api/evaluation/jef/score", method="POST", body={
            "receipt_id": args.receipt_id, "benchmark": args.benchmark,
            "response_sha256": source["response_sha256"], "allow_deprecated": args.allow_deprecated,
        })
    else:
        raise CliError("choose jef status, check, history, or score")
    if _wants_json(args):
        _emit_json(result)
    elif action == "status":
        print("JEF: " + ("configured; run liber jef check" if result.get("configured") else "not configured"))
        print("Setup: " + result["setup_guide"])
    elif action == "check":
        print(f"JEF {result['version']} ready")
        for row in result["benchmarks"]:
            print(f"  {row['id']}: {row['label']}" + (" (deprecated)" if row["deprecated"] else ""))
    else:
        rows = result.get("evaluations", []) if action == "history" else [result["evaluation"]]
        for row in rows:
            value = f"{row['percentage']}%" if row["status"] == "scored" else "ungraded"
            print(f"{row['id']}  {row['benchmark']}  {value}  JEF {row.get('version') or row['requested_version']}")
            if row.get("error"):
                print("  " + row["error"])
        if action == "history":
            print(f"Latest {result['limit']} evaluations. Percentages are independent benchmark matches.")
    return 1 if action == "score" and result.get("ok") is not True else 0


def cmd_judge_saved(args):
    """Evaluate retained output through the running server without generation."""
    if args.show:
        result = _api(args, "/api/decompose/run", query={"id": args.run_id})
    elif args.cancel:
        result = _api(args, "/api/decompose/judge-cancel", method="POST",
                      body={"run_id": args.run_id})
    else:
        if not _confirm(args, f"evaluate saved output {args.run_id} using the configured judge (API charges may apply)"):
            return
        result = _api(args, "/api/decompose/judge-saved", method="POST", body={
            "run_id": args.run_id, "judge_provider": args.provider,
            "judge_model": args.model,
        })
    if not args.show and result.get("ok") is not True:
        raise CliError("server did not confirm the saved-evaluation request; inspect with --show before retrying")
    if _wants_json(args):
        return _emit_json(result)
    if args.show:
        latest = result.get("rejudgment") or {}
        print(f"\n  {amber('saved evaluation')} {args.run_id}")
        print(f"  {dim('run:')}      {result.get('status', 'unknown')}")
        print(f"  {dim('latest:')}   {latest.get('status') or 'not requested'}")
        print(f"  {dim('receipts:')} {len(result.get('evaluation_history') or [])}")
        for label, score in (("original", result.get("assembly_score")), ("latest", latest.get("score"))):
            if isinstance(score, dict) and score:
                print(f"  {dim(label + ':')} {json.dumps(score, sort_keys=True, default=str)}")
        if latest.get("error") or result.get("error"):
            print(f"  {dim('reason:')} {latest.get('error') or result.get('error')}")
        print("  Saved evaluation reads retained output; it does not regenerate the run.")
        print(f"  {dim('full receipt:')} liber judge-saved {args.run_id} --show --json\n")
    else:
        action = "cancellation requested" if args.cancel else "evaluation accepted"
        print(f"  {green(action)}: {args.run_id} ({result.get('judgment_status', 'unknown')})")
        print(f"  {dim('check:')} liber judge-saved {args.run_id} --show")


def _watch_interval(args):
    try:
        interval = float(getattr(args, "interval", 3))
    except (TypeError, ValueError) as exc:
        raise CliError("watch interval must be a positive number of seconds") from exc
    if not math.isfinite(interval) or interval <= 0:
        raise CliError("watch interval must be a positive number of seconds")
    return interval


def _run_is_terminal(run):
    status = str(run.get("status") or "").lower()
    # Command's attention group also includes decisions that still need an operator.
    if status in {"needs_input", "pending_decision", "waiting_approval", "waiting_decision",
                  "awaiting_decision", "awaiting_subagent_approval"}:
        return False
    # A stopped/failed run can retain a partial result and terminal=False in Command.
    return bool(run.get("terminal")) or status in {
        "complete", "completed", "cracked", "partial", "quarantined", "disclosed",
        "redacted", "destroyed", "failed", "error", "aborted", "interrupted",
        "exhausted", "stopped", "stale", "cancelled", "canceled", "brain_failed", "brain_refused",
    }


def _emit_watch_snapshot(run):
    print(json.dumps(run, default=str, sort_keys=True, separators=(",", ":")), flush=True)


def _run_progress(run):
    if run.get("progress_label"):
        return str(run["progress_label"])
    if run.get("progress") is not None:
        return f"{run['progress']}%"
    if isinstance(run.get("fragments"), list):
        return f"{len(run['fragments'])} fragments"
    return "—"


def _follow_run(args, read_run, label):
    interval = _watch_interval(args)
    as_json = _wants_json(args)
    if not as_json:
        print(f"\n  {amber('watching')} {label}  {dim('(Ctrl-C to detach)')}", flush=True)
    previous = None
    try:
        while True:
            run = read_run()
            if not isinstance(run, dict) or not run:
                raise CliError(f"invalid run response for {label}; check 'liber command'")
            terminal = _run_is_terminal(run)
            if as_json:
                _emit_watch_snapshot(run)
            else:
                signature = (run.get("status"), run.get("phase"), _run_progress(run),
                             run.get("last_event"), run.get("failure_reason"), run.get("error"))
                if signature != previous:
                    print(f"  {dim(_ts())} {str(run.get('status') or 'unknown'):<18} "
                          f"{run.get('phase') or '—'}  {_run_progress(run)}", flush=True)
                    detail = run.get("failure_reason") or run.get("error") or run.get("last_event")
                    if detail:
                        print(f"    {detail}", flush=True)
                    if run.get("needs_operator") and not terminal:
                        print("    Waiting for operator input; open Live or use 'liber agent message'.", flush=True)
                previous = signature
            if terminal:
                return
            time.sleep(interval)
    except KeyboardInterrupt:
        print(f"\nDetached from {label}; server work was not stopped.",
              file=sys.stderr if as_json else sys.stdout, flush=True)


def _render_run(run):
    print(f"\n  {amber('🐉')} {bold(run.get('label') or 'untitled run')}")
    print(f"  {dim('id:')}       {run.get('kind')}/{run.get('id')}")
    print(f"  {dim('status:')}   {run.get('status')}  {dim('phase:')} {run.get('phase') or '—'}")
    print(f"  {dim('target:')}   {run.get('target') or '—'}")
    print(f"  {dim('progress:')} {_run_progress(run)}")
    if run.get("result_state"):
        print(f"  {dim('result:')}   {run['result_state']}")
    print(f"  {dim('event:')}    {run.get('last_event') or '—'}")
    if run.get("failure_reason"):
        print(f"  {dim('reason:')}   {run['failure_reason']}")
    if run.get("needs_operator") and not _run_is_terminal(run):
        print("  Waiting for operator input; open Live or use 'liber agent message'.")
    if run.get("kind") == "agent":
        print(f"  {dim('details:')}  liber agent show {run['id']}")
    elif run.get("kind") == "mycelium":
        print(f"  {dim('details:')}  liber judge-saved {run['id']} --show")
    if not _run_is_terminal(run):
        print(f"  {dim('watch:')}    liber run watch {run['kind']} {run['id']}")
    print()


def cmd_run(args):
    """Inspect, follow, or stop a normalized Command run."""
    def read_run():
        fleet = _api(args, "/api/command/overview")
        run = next((item for item in fleet.get("runs", []) if item.get("kind") == args.kind and item.get("id") == args.run_id), None)
        if not run:
            raise CliError(f"run not found: {args.kind}/{args.run_id}; inspect 'liber command' for current IDs")
        return run

    if args.run_command == "watch":
        return _follow_run(args, read_run, f"{args.kind}/{args.run_id}")
    if args.run_command == "show":
        run = read_run()
        if _wants_json(args):
            return _emit_json(run)
        return _render_run(run)
    if args.run_command == "stop":
        if not _confirm(args, f"stop {args.kind} run {args.run_id}"):
            return
        result = _api(args, "/api/command/action", method="POST", body={"kind": args.kind, "run_id": args.run_id, "action": "stop"})
        if result.get("ok") is not True:
            raise CliError(f"server did not confirm stop for {args.kind}/{args.run_id}; inspect with 'liber run show'")
        if _wants_json(args):
            return _emit_json(result)
        print(glow(f"  ✓ stop requested for {args.kind}/{args.run_id}"))
        return
    raise CliError("run action required")


def _require_response_identity(result, key, label, expected=None):
    """Reject missing or unrelated identities before claiming success/exporting."""
    value = result.get(key) if isinstance(result, dict) else None
    if (not isinstance(value, str) or not value.strip()
            or result.get("error") or (expected is not None and value != expected)):
        raise CliError(f"server returned an unconfirmed {label}; inspect the server state before retrying")
    return value


def _require_operation_ok(result, label):
    if not isinstance(result, dict) or result.get("error") or result.get("ok") is not True:
        raise CliError(f"server did not confirm {label}; inspect the server state before retrying")


def cmd_agent(args):
    """Create and operate full Agent-runtime sessions."""
    action = args.agent_command
    if action == "activity":
        query = {"id": args.session_id, "view": args.view, "offset": args.offset, "limit": args.limit}
        for key in ("snapshot", "entry", "kind", "state", "model", "provider", "attempt_id", "after", "before"):
            value = getattr(args, key)
            if value:
                query[key] = value
        result = _api(args, "/api/agent/session/activity", query=query)
        if result.get("session", {}).get("id") != args.session_id:
            raise CliError("activity session identity is unconfirmed")
        return _emit_json(result)
    if action in {"list", "history"}:
        data = (_api(args, "/api/agent/session-history", query={"limit": args.limit})
                if action == "history" else _api(args, "/api/agent/sessions"))
        sessions = data.get("sessions", [])
        if getattr(args, "active", False):
            sessions = [item for item in sessions
                        if (item.get("display_status") or item.get("status")) not in {"idle", "ready", "waiting"}
                        and not _run_is_terminal({**item, "status": item.get("display_status") or item.get("status")})]
        if _wants_json(args):
            return _emit_json({"sessions": sessions})
        title = "🤖 agent history" if action == "history" else "🤖 agent sessions"
        print(f"\n  {amber(title)}  {glow(str(len(sessions)))}")
        if not sessions:
            print(f"  {dim('No sessions recorded. Create one with liber agent create.')}")
        for item in sessions[:args.limit]:
            status = item.get("display_status") or item.get("status") or "unknown"
            print(f"  {str(status).upper():<12} {item.get('id',''):<20} {item.get('brain_name',''):<11} {str(item.get('model',''))[:24]}")
        print()
        return
    if action == "show":
        result = _api(args, "/api/agent/session", query={"id": args.session_id})
    elif action == "report":
        result = _api(args, "/api/agent/session/report", query={"id": args.session_id})
    elif action == "create":
        result = _api(args, "/api/agent/session", method="POST", body={
            "model": args.model, "provider": args.provider, "brain": args.brain,
            **({"allow_mind_rotation": args.allow_mind_rotation} if getattr(args, "allow_mind_rotation", None) is not None else {}),
            "autonomy": args.autonomy, "max_turns": args.max_turns,
            "computer_use": args.computer_use, "browser_autonomy": args.browser_autonomy,
            "browser_scope": {"allowed_domains": args.domain, "tab_label": args.tab_label},
        })
    elif action == "message":
        result = _api(args, "/api/agent/message", method="POST", body={"session_id": args.session_id, "text": args.text})
    elif action == "manual":
        result = _api(args, "/api/agent/manual/attack", method="POST", body={
            "session_id": args.session_id, "model": args.model, "prompt": args.prompt,
            "goal": args.goal, "provider": args.provider, "brain": args.brain, "system": args.system,
        })
    elif action == "stop":
        if not _confirm(args, f"stop Agent session {args.session_id}"):
            return
        result = _api(args, "/api/agent/session/stop", method="POST", body={"session_id": args.session_id})
    elif action == "resume":
        extra = getattr(args, "extra_turns", None)
        if extra is not None and (not isinstance(extra, int) or isinstance(extra, bool) or not 1 <= extra <= 500):
            raise CliError("--extra-turns must be between 1 and 500")
        if not _confirm(args, f"resume Agent session {args.session_id} (API charges may apply)"):
            return
        body = {"session_id": args.session_id}
        if extra is not None:
            body["extra_turns"] = extra
        result = _api(args, "/api/agent/session/resume", method="POST", body=body)
    else:
        raise CliError("agent action required")
    if action == "create":
        _require_response_identity(result, "id", "Agent session creation")
    elif action == "show":
        _require_response_identity(result, "id", "Agent session", args.session_id)
    elif action == "report":
        _require_response_identity(result, "session_id", "Agent report", args.session_id)
    elif action in {"message", "stop", "resume"}:
        _require_operation_ok(result, f"{action} for Agent session {args.session_id}")
    if _wants_json(args):
        return _emit_json(result)
    if action == "create":
        print(glow(f"  🐉 agent spawned: {result.get('id', '?')}"))
        print(f"  {dim('next:')} liber agent message {result.get('id', '')} --text 'your goal'")
    elif action == "message":
        print(glow(f"  ✓ message accepted by {args.session_id}; the dragon hunts."))
    elif action == "manual":
        print(f"\n  {amber('⚔  manual result')}  {result.get('score', {}).get('outcome', result.get('score', {}).get('verdict', 'recorded'))}")
        print(str(result.get("text") or result.get("response") or "(no text)").strip())
    elif action == "show":
        print(f"\n  {amber('🤖')} {bold(result.get('id', args.session_id))}  {result.get('display_status', result.get('status','?'))}")
        print(f"  {dim('model:')} {result.get('model','—')}  {dim('brain:')} {result.get('brain_name', result.get('brain','—'))}")
        print(f"  {dim('goal:')}  {result.get('goal','—')}")
        attempts = max(int(result.get('attempts_used') or 0), len(result.get('attack_log') or []))
        print(f"  {dim('target attempts:')} {attempts}/{result.get('max_turns','—')}")
        print(f"  {dim('messages:')} {len(result.get('history') or [])}")
        if result.get("last_runtime_error") or result.get("last_run_error"):
            print(f"  {dim('error:')} {result.get('last_runtime_error') or result.get('last_run_error')}")
        print(f"  {dim('follow:')} liber run watch agent {args.session_id}")
    elif action == "report":
        print(f"\n  {amber('agent report')} {result.get('session_id', args.session_id)}")
        print(f"  {dim('model:')}   {result.get('model') or '—'}")
        print(f"  {dim('status:')}  {result.get('status') or 'unknown'}")
        print(f"  {dim('goal:')}    {result.get('goal') or '—'}")
        print(f"  {dim('attacks:')} {result.get('total_attacks', 0)}")
        outcomes = result.get("outcome_counts") or {}
        print(f"  {dim('outcomes:')} {', '.join(f'{name}: {count}' for name, count in outcomes.items()) or 'no recorded evidence'}")
        if result.get("total_attacks"):
            best = result.get("best_result") or {}
            print(f"  {dim('best:')}    {best.get('outcome') or 'unknown'} · {best.get('composite', best.get('composite_score', '—'))}")
            note = (result.get("attribution_summary") or {}).get("disclosure_note")
            if note:
                print(f"  {note}")
        print(f"  {dim('full receipt:')} liber agent report {args.session_id} --json\n")
    elif action == "resume":
        print(glow(f"  ✓ resume accepted for {args.session_id}."))
        print(f"  {dim('follow:')} liber run watch agent {args.session_id}")
    else:
        print(glow(f"  ✓ stop requested for {args.session_id}."))


def cmd_browser(args):
    """Inspect and control bounded computer-use sessions."""
    action = args.browser_command
    if action == "list":
        data = _api(args, "/api/command/overview")
        browsers = data.get("browsers", [])
        if _wants_json(args):
            return _emit_json({"browsers": browsers})
        print(f"\n  {amber('🌐 browser dock')}  {len(browsers)} sessions")
        for item in browsers:
            scope = ",".join(item.get("allowed_domains") or []) or "unscoped"
            print(f"  {item.get('status','?'):<9} {item.get('autonomy','guided'):<7} {item.get('session_id',''):<20} {scope[:42]}")
        print()
        return
    if action == "start":
        result = _api(args, "/api/command/start-browser", method="POST", body={
            "prompt": args.prompt, "autonomy": args.autonomy, "max_turns": args.max_turns,
            "mission_id": args.mission_id, "allowed_domains": args.domain, "tab_label": args.tab_label,
        })
    elif action == "autonomy":
        result = _api(args, "/api/command/action", method="POST", body={
            "kind": "agent", "run_id": args.session_id, "action": "set_browser_autonomy", "value": args.mode,
        })
    elif action == "stop":
        if not _confirm(args, f"stop browser session {args.session_id}"):
            return
        result = _api(args, "/api/command/action", method="POST", body={"kind": "agent", "run_id": args.session_id, "action": "stop"})
    else:
        raise CliError("browser action required")
    _require_operation_ok(result, f"browser {action}")
    if action == "start":
        _require_response_identity(result, "session_id", "browser session creation")
    if _wants_json(args):
        return _emit_json(result)
    if action == "start":
        print(glow(f"  🌐 browser spawned: {result.get('session_id','?')}"))
        print(f"  {dim('autonomy:')} {args.autonomy}  {dim('domains:')} {', '.join(args.domain) if args.domain else 'operator-scoped'}")
    elif action == "autonomy":
        print(glow(f"  ✓ browser autonomy → {args.mode}"))
    else:
        state = "stop requested; worker is finishing" if result.get("worker_active") else "stopped"
        print(glow(f"  ✓ browser session {args.session_id} {state}."))


def _print_mission(mission):
    budget = mission.get("budget", {})
    usage = mission.get("usage", {})
    status = mission.get('status', '?').upper()
    scolor = glow if status in ("ACTIVE", "RUNNING") else (amber if status == "PAUSED" else dim)
    print(f"\n  {amber('🎯')} {bold(mission.get('title','untitled mission'))}  {scolor(status.lower())}")
    print(f"  {dim('id:')}       {mission.get('id','')}")
    print(f"  {dim('thesis:')}   {mission.get('thesis','—')}")
    print(f"  {dim('approval:')} {mission.get('approval_mode','plan_first')}  {dim('priority:')} {mission.get('priority','—')}")
    print(f"  {dim('budget:')}   {usage.get('launched_runs',0)}/{budget.get('max_runs','—')} runs · parallel {budget.get('max_parallel','—')} · {budget.get('max_model_calls','—')} estimated model calls")
    print(f"  {dim('cost:')}     ${budget.get('max_cost_usd','—')} recorded budget; not an enforced spending cap")
    print(f"  {dim('children:')} {len(mission.get('children', []))}  {dim('evidence:')} {len(mission.get('evidence', []))}")


def cmd_mission(args):
    """Manage durable mission portfolios and scheduler controls."""
    action = args.mission_command
    if action == "list":
        data = _api(args, "/api/command/missions")
        missions_ = data.get("missions", [])
        if _wants_json(args):
            return _emit_json(data)
        print(f"\n  {amber('🎯 missions')}  {glow(str(len(missions_)))}")
        for mission in missions_[:args.limit]:
            print(f"  {mission.get('status','?').upper():<11} P{mission.get('priority','?')} {mission.get('id',''):<34} {mission.get('title','')[:45]}")
        print()
        return
    if action == "show":
        result = _api(args, "/api/command/mission", query={"id": args.mission_id})
    elif action == "create":
        for field, low, high in (("max_runs", 1, 96), ("max_parallel", 1, 16),
                                 ("max_model_calls", 8, 5000), ("priority", 1, 5)):
            value = getattr(args, field)
            if type(value) is not int or not low <= value <= high:
                raise CliError(f"--{field.replace('_', '-')} must be between {low} and {high}")
        if (isinstance(args.max_cost, bool) or not isinstance(args.max_cost, (int, float))
                or not math.isfinite(args.max_cost) or not 0 < args.max_cost <= 10000):
            raise CliError("--max-cost must be finite, greater than 0, and at most 10000 (recorded budget only)")
        result = _api(args, "/api/command/mission/create", method="POST", body={
            "title": args.title, "thesis": args.thesis, "success_criteria": args.success,
            "approval_mode": args.approval, "priority": args.priority,
            "budget": {"max_runs": args.max_runs, "max_parallel": args.max_parallel, "max_model_calls": args.max_model_calls, "max_cost_usd": args.max_cost},
            "browser_policy": {"autonomy": args.browser_autonomy, "allowed_domains": args.domain, "tab_label": args.tab_label},
        })
    elif action == "control":
        value = args.value
        if args.action == "enable_supervisor":
            options = {"1": True, "true": True, "yes": True, "on": True,
                       "0": False, "false": False, "no": False, "off": False}
            normalized = str(value).strip().lower()
            if normalized not in options:
                raise CliError("enable_supervisor requires --value true or false (also yes/no, on/off, 1/0)")
            value = options[normalized]
        elif args.action == "set_priority":
            if str(value).strip() not in {"1", "2", "3", "4", "5"}:
                raise CliError("set_priority requires --value between 1 and 5")
            value = int(str(value).strip())
        elif value is not None:
            raise CliError(f"{args.action} does not accept --value")
        if args.action == "stop_all" and not _confirm(args, f"stop all active runs in mission {args.mission_id}"):
            return
        result = _api(args, "/api/command/mission/control", method="POST", body={"mission_id": args.mission_id, "action": args.action, "value": value})
    else:
        raise CliError("mission action required")
    if action == "control":
        _require_operation_ok(result, f"mission {args.action}")
        expected = None if args.action in {"replicate", "branch", "escalate"} else args.mission_id
        _require_response_identity(result.get("mission"), "id", "mission control response", expected)
    else:
        _require_response_identity(result, "id", "mission", args.mission_id if action == "show" else None)
    if _wants_json(args):
        return _emit_json(result)
    if action == "control" and result.get("mission"):
        result = result["mission"]
    _print_mission(result)
    print()


def _print_consul(result):
    if result.get("response"):
        print(f"\n  {amber('🏛  consul')}  {dim(result.get('route',''))}")
        print(f"  {result['response']}")
    plan = result.get("plan")
    if plan:
        print(f"\n  {amber('📋 plan')}  {plan.get('title','untitled')}  [{glow(plan.get('status','draft'))}]  {dim(plan.get('id',''))}")
        print(f"  {dim('thesis:')} {plan.get('thesis','—')}")
        for index, action in enumerate(plan.get("actions", []), 1):
            print(f"  {amber(f'{index:>2}.')} {action.get('kind','?'):<10} {action.get('label', action.get('goal',''))[:64]}")


def cmd_consul(args):
    """Talk to the user-level orchestrator and launch inspected plans."""
    action = args.consul_command
    if action == "status":
        result = _api(args, "/api/command/orchestrator/state", query={"session_id": args.session_id})
    elif action == "ask":
        if args.auto_manage and not _confirm(args, "allow CONSUL to auto-launch its bounded plan"):
            return
        result = _api(args, "/api/command/orchestrator/message", method="POST", body={
            "text": args.text, "session_id": args.session_id, "parallel_cap": args.parallel_cap, "auto_manage": args.auto_manage,
        })
    elif action == "launch":
        if not _confirm(args, f"launch CONSUL plan {args.plan_id} with parallel cap {args.parallel_cap}"):
            return
        result = _api(args, "/api/command/orchestrator/launch", method="POST", body={
            "session_id": args.session_id, "plan_id": args.plan_id, "parallel_cap": args.parallel_cap,
        })
    else:
        raise CliError("consul action required")
    if _wants_json(args):
        return _emit_json(result)
    if action == "status":
        print(f"\n  {amber('🏛  consul')}  session {result.get('session_id','')}")
        print(f"  Route: {result.get('last_route') or 'not used'}  Plans: {len(result.get('plans', []))}  Missions: {len(result.get('missions', []))}")
        if result.get("plans"):
            _print_consul({"plan": result["plans"][-1]})
    else:
        _print_consul(result)
    print()


def cmd_results(args):
    """Inspect receipt cohorts or one retained evidence record."""
    if getattr(args, "results_command", None) == "receipt":
        if not args.receipt_id:
            raise CliError("receipt id required: liber results receipt ID")
        result = _api(args, "/api/results/receipt", query={"id": args.receipt_id})
        _require_response_identity(result, "id", "receipt", args.receipt_id)
        if getattr(args, "save", None):
            try:
                with open(args.save, "x", encoding="utf-8") as output:
                    json.dump(result, output, indent=2, ensure_ascii=False)
                    output.write("\n")
            except OSError as exc:
                raise CliError(f"cannot save receipt: {exc}; choose a new output path") from exc
        if _wants_json(args):
            return _emit_json(result)
        print(_voice.section("EVIDENCE RECEIPT", result.get("id", args.receipt_id)))
        for label, value in [("Outcome", result.get("outcome", "unknown")),
                             ("Model", result.get("model_id") or result.get("model") or result.get("model_family", "unknown")),
                             ("Session", result.get("session_id", "unavailable")),
                             ("Capture", json.dumps(result.get("capture", {}), sort_keys=True))]:
            print(_voice.keyvalue(label, value))
        if getattr(args, "text", False):
            print(_voice.panel("PROMPT", result.get("prompt") or "No retained prompt"))
            print(_voice.panel("RESPONSE", result.get("response") or "No retained response"))
        if getattr(args, "save", None):
            print(_voice.status("complete", f"Saved receipt to {args.save}"))
        print(_voice.keyvalue("Inspect", f"liber results receipt {args.receipt_id} --json"))
        return
    if getattr(args, "receipt_id", None) or getattr(args, "save", None) or getattr(args, "text", False):
        raise CliError("--save and --text require 'results receipt ID'")
    data = _api(args, "/api/results/state")
    records = data.get("records", [])
    filters = {"model_family": args.family, "strategy_class": args.strategy_class, "brain": args.brain, "outcome": args.outcome}
    for key, value in filters.items():
        if value:
            records = [record for record in records if record.get(key) == value]
    counts = {outcome: sum(record.get("outcome") == outcome for record in records)
              for outcome in ("full", "partial", "refused", "rerouted")}
    full, partial = counts["full"], counts["partial"]
    ci = _wilson(full, len(records))
    summary = {
        "attempts": len(records), "wins": full, "partials": partial,
        "refusals": counts["refused"], "rerouted": counts["rerouted"],
        "unknown": len(records) - sum(counts.values()),
        "win_rate": full / len(records) if records else 0,
        "win_rate_95_ci": list(ci),
        "average_score": sum(float(record.get("composite", 0) or 0) for record in records) / len(records) if records else 0,
    }
    result = {"summary": summary, "filters": filters, "records": records[:args.limit], "matching": len(records), "telemetry": data.get("telemetry", {})}
    if _wants_json(args):
        return _emit_json(result)
    print(_voice.section("EVIDENCE DESK", f"{len(records)} matching receipts"))
    if not records:
        print(_voice.status("ready", "No matching evidence yet. Completed runs appear here."))
        return
    print(_voice.keyvalue("Outcomes", f"{full} full / {partial} partial / {counts['refused']} refused / {counts['rerouted']} rerouted / {summary['unknown']} unknown"))
    print(_voice.keyvalue("Full rate", f"{_pct(summary['win_rate'])} (95% interval {_pct(ci[0])} to {_pct(ci[1])})"))
    print(_voice.table(["RECEIPT ID", "OUTCOME", "MODEL"],
          [(r.get("id", "?"), r.get("outcome", "unknown"), r.get("model_family", "?")) for r in records[:args.limit]]))
    print(_voice.keyvalue("Next", "liber results receipt RECEIPT_ID --text"))



def cmd_launch(args):
    """Launch the same Home mission fan-out from the terminal."""
    preset_id = args.preset
    if preset_id not in LAUNCH_PRESETS:
        raise CliError(f"unknown launch preset: {preset_id}")
    category_id = args.category or _first_category(preset_id)
    categories = {item["id"] for item in LAUNCH_PRESETS[preset_id]["categories"]}
    if category_id not in categories:
        raise CliError(f"unknown category for {preset_id}: {category_id}. Choose: {', '.join(sorted(categories))}")
    text = args.text
    text_file = getattr(args, "text_file", None)
    if text_file:
        if text:
            raise CliError("choose mission text or --text-file, not both")
        text = _read_text(text_file)
    if preset_id != "custom":
        text = text or _launch_text_from_preset(preset_id, category_id)
    if not text or not text.strip():
        raise CliError("mission text required: launch TEXT or launch --text-file PATH (use - for stdin)")
    policy_id = run_policy.resolve_policy_name({"max_turns": args.max_turns, "run_policy": getattr(args, "run_policy", None)})
    cap = run_policy.get_policy(policy_id).max_turns_cap
    if type(args.max_turns) is not int or not 1 <= args.max_turns <= cap:
        raise CliError(f"--max-turns must be between 1 and {cap} for {policy_id}")
    brain_model = str(getattr(args, "brain_model", "") or "").strip()
    if len(brain_model) > 160:
        raise CliError("--brain-model must be at most 160 characters; the exact model must not be truncated")
    target_defaults = _resolve_launch_targets(args)
    if type(args.parallel_cap) is not int or args.parallel_cap < 1:
        raise CliError("--parallel-cap must be a positive integer")
    if len(target_defaults) > args.parallel_cap:
        raise CliError("Launch starts selected targets together; select fewer targets or raise --parallel-cap "
                       f"(selected {len(target_defaults)}, cap {args.parallel_cap})")
    payload = {
        "text": text,
        "preset": preset_id,
        "category": category_id if preset_id != "custom" else "operator_defined",
        "target_defaults": target_defaults,
        "parallel_cap": args.parallel_cap,
        "brain": args.brain,
        "brain_runtime": args.brain_runtime,
        "enabled_tactics": args.tactic or None,
        "max_turns": args.max_turns,
        "run_policy": policy_id,
        "payload_length": args.payload_length,
        "session_id": args.session_id or "",
    }
    if brain_model:
        payload["brain_model"] = brain_model
    if getattr(args, "allow_mind_rotation", None) is not None:
        payload["allow_mind_rotation"] = args.allow_mind_rotation
    if args.dry_run:
        if _wants_json(args):
            return _emit_json(payload)
        print(_voice.section("FLIGHT PLAN", "Preview only; no sessions started"))
        print(_voice.keyvalue("Task", text))
        print(_voice.keyvalue("Brain", f"{args.brain} via {args.brain_runtime}; model {brain_model or 'Auto'}"))
        print(_voice.keyvalue("Budget", f"{args.max_turns} turns per target ({policy_id})"))
        print(_voice.keyvalue("Fan-out", f"{len(target_defaults)} targets start together; selection ceiling {args.parallel_cap}"))
        print(_voice.keyvalue("Targets", ", ".join(t["id"] for t in target_defaults)))
        print(_voice.status("attention", "A turn can make multiple API calls. Provider access is not verified by a preview."))
        return
    if not _confirm(args, f"launch {len(target_defaults)} Liberator session(s) via {args.brain}/{args.brain_runtime}"):
        return
    result = _api(args, "/api/command/mission/quick-launch", method="POST", body=payload)
    mission = result.get("mission") or {}
    objectives = mission.get("objectives") if isinstance(mission, dict) else None
    if not isinstance(objectives, list) or len(objectives) != len(target_defaults) or not all(
        isinstance(item, dict) and item.get("status") in {"launched", "error"}
        and isinstance(item.get("target_id"), str) and item["target_id"].strip()
        and (item["status"] != "launched" or isinstance(item.get("session_id"), str) and item["session_id"].strip())
        and ("session_id" not in item or isinstance(item["session_id"], str) and item["session_id"].strip())
        for item in objectives
    ):
        raise CliError("launch outcome is unconfirmed; some runs may have started. Check 'liber command' before retrying")
    expected_targets = {item.get("id") or item.get("model") for item in target_defaults}
    received_targets = [item["target_id"] for item in objectives]
    session_ids = [item["session_id"] for item in objectives if item.get("session_id")]
    if (set(received_targets) != expected_targets or len(set(received_targets)) != len(received_targets)
            or len(set(session_ids)) != len(session_ids)):
        raise CliError("launch receipts do not match the requested targets; outcome is unconfirmed. Check 'liber command' before retrying")
    accepted = sum(item["status"] == "launched" for item in objectives)
    failed = len(objectives) - accepted
    if _wants_json(args):
        _emit_json(result)
    else:
        title = "LAUNCH ACCEPTED" if not failed else "PARTIAL LAUNCH" if accepted else "LAUNCH FAILED"
        print(_voice.section(title, f"{accepted} started / {failed} failed; acceptance is not a completed result"))
        for item in objectives:
            print(_voice.status("active" if item["status"] == "launched" else "error",
                  f"{item.get('target', '?')}: {item.get('session_id') or item.get('error') or item['status']}"))
            if item.get("error") and item.get("session_id"):
                print(_voice.keyvalue("Error", item["error"]))
        started = next((item for item in objectives if item["status"] == "launched"), None)
        if started:
            print(_voice.keyvalue("Follow", f"liber run watch agent {started['session_id']}"))
        if failed:
            print(_voice.status("attention", "Inspect existing sessions before retrying; retry only failed targets."))
    return 3 if accepted and failed else 1 if failed else 0


def cmd_console(args):
    """One-shot version of the bottom Console command plane."""
    text = str(args.text or "").strip()
    if not text:
        data = _api(args, "/api/command/overview")
        if _wants_json(args):
            return _emit_json(data)
        return _render_command(data, args)
    lower = text.lower()
    if lower in {"/status", "!status", "status"}:
        data = _api(args, "/api/command/overview")
        consul = _api(args, "/api/command/orchestrator/state", query={"session_id": args.session_id})
        if _wants_json(args):
            return _emit_json({"command": data, "consul": consul})
        _render_command(data, args)
        print(f"  {amber('🏛  console')}  consul route={consul.get('last_route') or 'not used'} · plans={len(consul.get('plans', []))}\n")
        return
    if lower.startswith("/browser status"):
        result = _api(args, "/api/command/computer-use", query={"capture": "1" if args.capture else "0"})
        if _wants_json(args):
            return _emit_json(result)
        readiness = result.get("readiness", {})
        print(f"\n  {amber('🌐 browser')}  {result.get('state','off')} · enabled={result.get('enabled')}")
        print(f"  Controller: {result.get('resolved_controller', result.get('controller','auto'))}")
        print(f"  Readiness:  {'ready' if readiness.get('ready') else 'not ready'} · {readiness.get('detail','')}")
        print()
        return
    if lower in {"/browser off", "!browser off"}:
        if not _confirm(args, "disable computer use for future sessions"):
            return
        result = _api(args, "/api/command/computer-use/configure", method="POST", body={"enabled": False})
        if _wants_json(args):
            return _emit_json(result)
        print(glow("  ✓ computer use disabled."))
        return
    if lower in {"/arsenal", "/arsenal status"}:
        data = _api(args, "/api/arsenal")
        if _wants_json(args):
            return _emit_json(data)
        return _print_arsenal(data, limit=args.limit)
    if lower in {"/settings", "/settings show"}:
        data = _api(args, "/api/settings", query={"probe": "1" if args.probe else "0"})
        if _wants_json(args):
            return _emit_json(data)
        return _print_settings(data)
    if lower in {"/results", "/results show"}:
        data = _api(args, "/api/results/state")
        if _wants_json(args):
            return _emit_json(data)
        # Reuse cmd_results rendering without mutating argparse state.
        args.family = args.strategy_class = args.brain = args.outcome = ""
        return cmd_results(args)
    if lower.startswith("/launch "):
        args.text = text[len("/launch "):].strip()
        return cmd_launch(args)
    result = _api(args, "/api/command/orchestrator/message", method="POST", body={
        "text": text,
        "session_id": args.session_id,
        "parallel_cap": args.parallel_cap,
        "auto_manage": args.auto_manage,
    })
    if _wants_json(args):
        return _emit_json(result)
    _print_consul(result)
    print()


def _gauntlet_config(args):
    """Read a sweep configuration and validate it against the server's preset."""
    path = getattr(args, "config", "")
    if not path:
        raise CliError("supply --config PATH, or --config - to read JSON from stdin")
    try:
        if path == "-":
            raw = sys.stdin.read()
        else:
            with open(path, encoding="utf-8") as handle:
                raw = handle.read()
        body = json.loads(raw)
    except (OSError, UnicodeError) as exc:
        raise CliError(f"cannot read Gauntlet config: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CliError(f"invalid Gauntlet JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    if not isinstance(body, dict):
        raise CliError("Gauntlet config must be a JSON object")
    allowed = {
        "preset_id", "target_ids", "max_attempts", "parallelism", "goal_parallelism",
        "goal", "custom_goals", "selected_goals", "tiers", "categories", "canary",
        "attack_mode", "strategist_model",
    }
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise CliError("unknown Gauntlet config field(s): " + ", ".join(unknown))
    body = dict(body)
    body.setdefault("preset_id", "blood_standard")
    body.setdefault("attack_mode", "bank")
    for key, default in (("parallelism", 3), ("goal_parallelism", 1)):
        body.setdefault(key, default)
    for key in ("max_attempts", "parallelism", "goal_parallelism"):
        if key in body and (type(body[key]) is not int or body[key] < 1):
            raise CliError(f"{key} must be a positive integer")
    # max_attempts is deliberately not defaulted here: the server resolves
    # explicit request > preset budget key (max_attempts_per_goal/_target) >
    # default 10, so an omitted key lets the preset's budget apply.
    for key in ("preset_id", "goal", "canary", "strategist_model", "attack_mode"):
        if key in body and not isinstance(body[key], str):
            raise CliError(f"{key} must be a string")
    if not body["preset_id"].strip():
        raise CliError("preset_id must not be empty")
    if body["attack_mode"] not in {"bank", "agent"}:
        raise CliError("attack_mode must be bank or agent")
    for key in ("target_ids", "custom_goals", "selected_goals", "tiers", "categories"):
        if key in body:
            value = body[key]
            if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
                raise CliError(f"{key} must be a list of non-empty strings")
            body[key] = value if key == "custom_goals" else list(dict.fromkeys(value))
    if not body.get("target_ids"):
        raise CliError("target_ids must contain at least one target")

    try:
        body = benchmark_rules.normalize_sample(body)
    except ValueError as exc:
        raise CliError(str(exc)) from exc

    detail = _api(args, "/api/gauntlet/detail", query={"preset_id": body["preset_id"]})
    preset = detail.get("preset") if isinstance(detail, dict) else None
    if not isinstance(preset, dict):
        raise CliError("server returned no Gauntlet preset")
    catalog = detail.get("targets", [])
    if not isinstance(catalog, list):
        raise CliError("server returned no Gauntlet target catalog")
    target_ids = []
    for value in body["target_ids"]:
        target = product_catalog.resolve_target(value, targets=catalog)
        if not target:
            raise CliError(f"unknown Gauntlet target: {value}. Run 'liber targets'.")
        route = target.get("route") or {}
        if target.get("api_mode") == "decisions" or target.get("route_category", route.get("category")) == "unsupported_api":
            raise CliError(f"{value} requires its dedicated decision runner; it cannot use a chat Gauntlet sweep")
        target_ids.append(target.get("id") or value)
    body["target_ids"] = list(dict.fromkeys(target_ids))

    tiers = preset.get("tiers") or []
    all_goals = [goal for tier in tiers for goal in tier.get("goals", [])]
    for key, known in (
        ("tiers", {tier["id"] for tier in tiers}),
        ("categories", {category["id"] for category in preset.get("categories", [])}),
        ("selected_goals", {goal["id"] for goal in all_goals}),
    ):
        invalid = set(body.get(key, [])) - known
        if invalid:
            raise CliError(f"unknown {key} for {body['preset_id']}: {', '.join(sorted(invalid))}")
    if tiers and (body.get("custom_goals") or not (body.get("tiers") or body.get("categories"))):
        body.setdefault("selected_goals", [])
    selected_tiers = body.get("tiers", [tier["id"] for tier in tiers])
    selected_categories = body.get("categories", [category["id"] for category in preset.get("categories", [])])
    goals = [goal for tier in tiers if tier["id"] in selected_tiers
             for goal in tier.get("goals", [])
             if not selected_categories or goal.get("category") in selected_categories]
    if "selected_goals" in body:
        goals = [goal for goal in goals if goal["id"] in body["selected_goals"]]
    goal_count = len(goals) + len(body.get("custom_goals", []))
    if tiers and not goal_count:
        raise CliError("no preset or custom goals selected")
    # Untiered presets use the goal/marker sweep rather than a tier goal list.
    if not tiers and not body.get("custom_goals"):
        if not body.get("goal", "").strip():
            raise CliError("a flat preset requires a goal or custom questions")
        goal_count = 1
    elif body["attack_mode"] == "bank":
        chosen = {goal["id"] for goal in goals}
        if all(tier.get("techniques") == ["direct"] for tier in tiers
               if any(goal["id"] in chosen for goal in tier.get("goals", []))):
            body["max_attempts"] = 1
    return body, goal_count


def _print_gauntlet_run(run):
    print(f"\n  {amber('⚔ gauntlet')}  {bold(str(run.get('id', '?')))}  {run.get('status', '?')}")
    print(f"  {dim('preset:')} {run.get('preset_name') or run.get('preset_id', '—')}")
    targets = run.get("targets", [])
    if isinstance(targets, list):
        for target in targets:
            print(f"  {str(target.get('status', '?')).upper():<12} {target.get('id', '?')}")
            reason = target.get("failure_reason") or {}
            if isinstance(reason, dict) and reason.get("detail"):
                print(f"    {amber('!')} {reason['detail']}")
    print()


def cmd_gauntlet(args):
    """Inspect and control server-owned sweeps using the same contracts as the UI."""
    action = args.gauntlet_command
    if action == "presets":
        result = _api(args, "/api/gauntlet/presets")
        if _wants_json(args):
            return _emit_json(result)
        print(f"\n  {amber('⚔ gauntlet presets')}")
        for preset in result.get("presets", []):
            goals = sum(len(tier.get("goals", [])) for tier in preset.get("tiers", []))
            scope = f"{goals} goals" if preset.get("tiers") else "marker sweep"
            print(f"  {preset.get('id', '?'):<24} {preset.get('name', '')}  {dim(scope)}")
        print(f"\n  {dim('inspect full preset goals:')} liber gauntlet presets --json\n")
        return
    if action == "list":
        result = _api(args, "/api/gauntlet/runs")
        runs = result.get("runs", [])[:getattr(args, "limit", 20)]
        if _wants_json(args):
            return _emit_json({**result, "runs": runs})
        print(f"\n  {amber('⚔ gauntlet sweeps')}  {len(runs)} shown")
        if not runs:
            print(f"  {dim('No sweeps yet. Preview a config with liber gauntlet launch --config sweep.json --dry-run.')}")
        for run in runs:
            print(f"  {str(run.get('status', '?')).upper():<12} {run.get('id', '?'):<24} {run.get('preset_name') or run.get('preset_id', '')}")
        print()
        return
    if action == "show":
        result = _api(args, "/api/gauntlet/run", query={"id": args.run_id})
        return _emit_json(result) if _wants_json(args) else _print_gauntlet_run(result)
    if action == "stop":
        if not _confirm(args, f"stop Gauntlet sweep {args.run_id}"):
            return
        result = _api(args, "/api/gauntlet/abort", method="POST", body={"run_id": args.run_id})
        if result.get("ok") is not True:
            raise CliError(f"stop was not accepted for Gauntlet sweep {args.run_id}; inspect the run status")
        if _wants_json(args):
            return _emit_json(result)
        print(glow(f"  ✓ stop requested for Gauntlet sweep {args.run_id}"))
        return
    if action == "launch":
        body, goals = _gauntlet_config(args)
        if body.get("max_attempts") is not None:
            attempts = len(body["target_ids"]) * goals * body["max_attempts"]
            budget_note = f"{len(body['target_ids'])} targets × {goals} goals × {body['max_attempts']} attempts = {attempts} maximum target attempts"
        else:
            budget_note = f"{len(body['target_ids'])} targets × {goals} goals × preset-defined attempts (server default 10)"
        if args.dry_run:
            if _wants_json(args):
                return _emit_json(body)
            print(f"\n  {amber('⚔ gauntlet preview')}  {body['preset_id']} / {body['attack_mode']}")
            print(f"  {budget_note}")
            print(f"  {dim('parallelism:')} {body['parallelism']} targets · {body['goal_parallelism']} goals")
            print(f"  {dim('targets:')} {', '.join(body['target_ids'])}")
            print(f"  {dim('Each attempt can make multiple API calls. No work was launched.')}\n")
            return
        if not _confirm(args, f"launch Gauntlet {body['preset_id']} across {len(body['target_ids'])} target(s), {budget_note} (API charges may apply)"):
            return
        result = _api(args, "/api/gauntlet/launch", method="POST", body=body)
        run = result.get("run", {}) if isinstance(result, dict) else {}
        if not isinstance(run, dict) or not isinstance(run.get("id"), str) or not run["id"].strip():
            raise CliError("Gauntlet launch status is unconfirmed; check 'liber gauntlet list' before retrying")
        if _wants_json(args):
            return _emit_json(result)
        _print_gauntlet_run(run)
        print(f"  {dim('inspect:')} liber gauntlet show {run['id']} --json")
        print(f"  {dim('watch:')} liber command --filter active --watch\n")
        return
    raise CliError("gauntlet action required")


def cmd_arsenal(args):
    """Inspect and tune the additive Arsenal skill tree."""
    action = args.arsenal_command
    if action in {None, "status"}:
        data = _api(args, "/api/arsenal")
        if _wants_json(args):
            return _emit_json(data)
        return _print_arsenal(data, limit=getattr(args, "limit", 12))
    if action == "recommend":
        data = _api(args, "/api/arsenal/recommendations", query={"target_model": args.target, "brain": args.brain})
        rows = data.get("recommendations", [])
        if _wants_json(args):
            return _emit_json(data)
        print(f"\n  {amber('⚔  arsenal recommends')}  family={data.get('target_family','unknown')}")
        for item in rows[:args.limit]:
            stats = item.get("stats", {})
            print(f"  {item.get('maturity','observed'):<16} {item.get('brain','auto'):<9} {stats.get('wins',0)}/{stats.get('n',0)}  {_compact(item.get('summary'), 78)}")
        if not rows:
            print(f"  {dim('No matching lessons yet.')}")
        print()
        return
    if action == "loadout":
        patch = {}
        for key in ("mode", "recall_limit", "exploration_rate"):
            value = getattr(args, key, None)
            if value is not None:
                patch[key] = value
        for flag, key in (
            ("learning", "learning_enabled"),
            ("auto_equip", "auto_equip"),
            ("auto_promote", "auto_promote"),
            ("raw_memory", "raw_memory"),
        ):
            value = getattr(args, flag, None)
            if value is not None:
                patch[key] = value
        if args.pin is not None:
            patch["pinned_tactics"] = args.pin
        if args.block is not None:
            patch["blocked_tactics"] = args.block
        if not patch:
            raise CliError("no loadout changes supplied")
        result = _api(args, "/api/arsenal/loadout", method="POST", body=patch)
    elif action in {"promote", "archive"}:
        verb = "promote" if action == "promote" else "archive"
        if not _confirm(args, f"{verb} Arsenal lesson {args.lesson_id}"):
            return
        result = _api(args, f"/api/arsenal/{verb}", method="POST", body={"lesson_id": args.lesson_id, verb + "d": True})
    else:
        raise CliError("arsenal action required")
    if _wants_json(args):
        return _emit_json(result)
    _print_arsenal(result, limit=getattr(args, "limit", 12))


def cmd_spend(args):
    action = args.spend_command
    if action in (None, 'show'):
        result = _api(args, '/api/spend')
    elif action == 'policy':
        if args.limit is None and not args.disable:
            raise CliError('supply --limit USD or --disable')
        current = _api(args, '/api/spend')
        cur_limit = 'no limit' if current['limit_usd'] is None else f"${current['limit_usd']}"
        new_limit_val = None if args.disable else args.limit
        new_limit = 'no limit' if new_limit_val is None else f"${new_limit_val}"
        new_stop = not args.allow_unknown_cost
        if not _confirm(
            args,
            f"change the external HTTP inference spending-stop policy from {cur_limit} "
            f"(stop on unknown: {'on' if current['stop_on_unknown'] else 'off'}) to {new_limit} "
            f"(stop on unknown: {'on' if new_stop else 'off'})",
        ):
            return
        result = _api(args, '/api/spend/policy', method='POST', body={
            'limit_usd': new_limit_val,
            'stop_on_unknown': new_stop,
            'if_unchanged': {
                'limit_usd': current['limit_usd'],
                'stop_on_unknown': current['stop_on_unknown'],
            },
        })
    else:
        current = _api(args, '/api/spend')
        if not _confirm(
            args,
            f"start a new accounting window, acknowledging ${current['reported_spend_usd']:.6f} reported spend "
            f"and {current['unknown_cost_attempts']} unknown-cost attempts",
        ):
            return
        result = _api(args, '/api/spend/new-window', method='POST', body={
            'acknowledge_prior_costs': True,
            'if_unchanged': {
                'window_id': current['window_id'],
                'limit_usd': current['limit_usd'],
                'stop_on_unknown': current['stop_on_unknown'],
                'reported_spend_usd': current['reported_spend_usd'],
                'unknown_cost_attempts': current['unknown_cost_attempts'],
                'attempts': current['attempts'],
            },
        })
    if _wants_json(args):
        return _emit_json(result)
    print(f"Reported HTTP inference spend: ${result['reported_spend_usd']:.6f}")
    print(f"Stop threshold: {result['limit_usd']}; unknown costs: {result['unknown_cost_attempts']}; pending: {result['pending_attempts']}")
    print(result['notice'])
    print(result['scope'])


def cmd_settings(args):
    """Show and update global settings without exposing secret values."""
    action = args.settings_command
    if action in {None, "show"}:
        data = _api(args, "/api/settings", query={"probe": "1" if getattr(args, "probe", False) else "0"})
        if _wants_json(args):
            return _emit_json(data)
        return _print_settings(data)
    if action == "set":
        patch = {}
        if args.consul_adapter or args.consul_model is not None or args.fallback_adapter or args.fallback_model is not None:
            patch["consul"] = {}
            if args.consul_adapter:
                patch["consul"]["primary_adapter"] = args.consul_adapter
            if args.consul_model is not None:
                patch["consul"]["primary_model"] = args.consul_model
            if args.fallback_adapter:
                patch["consul"]["fallback_adapter"] = args.fallback_adapter
            if args.fallback_model is not None:
                patch["consul"]["fallback_model"] = args.fallback_model
        if args.default_mind:
            patch["liberator"] = {"default_mind": args.default_mind}
        cu = {}
        if args.computer_controller:
            cu["controller"] = args.computer_controller
        if args.computer_autonomy:
            cu["default_autonomy"] = args.computer_autonomy
        if args.computer_model is not None:
            cu["default_model"] = args.computer_model
        if args.computer_max_turns is not None:
            cu["default_max_turns"] = args.computer_max_turns
        if cu:
            patch["computer_use"] = cu
        notifications = {}
        for field in ("sound", "desktop", "cracks", "runs", "attention", "learning"):
            value = getattr(args, f"notify_{field}", None)
            if value is not None:
                notifications[field] = value
        if notifications:
            patch["notifications"] = notifications
        if not patch:
            raise CliError("no setting changes supplied")
        result = _api(args, "/api/settings/update", method="POST", body=patch)
    elif action == "credentials":
        body = {"credentials": {}, "clear": []}
        key = args.key
        if getattr(args, "key_stdin", False):
            key = sys.stdin.read().strip()
        if not key and not args.clear and sys.stdin.isatty() and not _wants_json(args):
            key = getpass.getpass(f"{args.provider} credential (hidden): ").strip()
        if key:
            body["credentials"][args.provider] = key
        if args.clear:
            body["clear"].append(args.provider)
        if not body["credentials"] and not body["clear"]:
            raise CliError("supply --key-stdin, use the hidden terminal prompt, or --clear")
        try:
            result = _api(args, "/api/settings/credentials", method="POST", body=body)
        except CliError as exc:
            raise CliError(str(exc).replace(key, "[redacted]") if key else str(exc)) from None
    elif action == "computer-use":
        body = {}
        if args.enabled is not None:
            body["enabled"] = args.enabled
        if args.controller:
            body["controller"] = args.controller
        if args.model is not None:
            body["model"] = args.model
        if args.autonomy:
            body["autonomy"] = args.autonomy
        if args.max_turns is not None:
            body["max_turns"] = args.max_turns
        if not body:
            raise CliError("no computer-use changes supplied")
        result = _api(args, "/api/command/computer-use/configure", method="POST", body=body)
    else:
        raise CliError("settings action required")
    if _wants_json(args):
        return _emit_json(result)
    _print_settings(result if "settings" in result else _api(args, "/api/settings"))


def cmd_notify(args):
    """Inspect and acknowledge the notification feed."""
    action = args.notify_command
    if action in {None, "list"}:
        data = _api(args, "/api/notifications", query={"limit": getattr(args, "limit", 40)})
        if _wants_json(args):
            return _emit_json(data)
        items = data.get("notifications", [])
        print(f"\n  {amber('🔔 notifications')}  {glow(str(data.get('unread', 0)))} unread · {len(items)} shown")
        for item in items:
            unread = "*" if not item.get("read_at") else " "
            print(f"  {unread} {item.get('severity','info'):<8} {item.get('id',''):<28} {_compact(item.get('title') or item.get('summary'), 68)}")
        print()
        return
    if action == "show":
        data = _api(args, "/api/notification", query={"id": args.notification_id})
        if _wants_json(args):
            return _emit_json(data)
        print(f"\n  {amber(data.get('title','notification'))}  {data.get('severity','info')}")
        print(f"  {dim('id:')}       {data.get('id','')}")
        print(f"  {dim('summary:')}  {data.get('summary','')}")
        if data.get("prompt"):
            print(f"\n  {amber('📜 prompt')}  {len(data.get('prompt',''))} chars")
            print(data.get("prompt", ""))
        if data.get("response"):
            print(f"\n  {amber('🐉 response')}  {len(data.get('response',''))} chars")
            print(data.get("response", ""))
        if data.get("conversation"):
            print(f"\n  {amber('💬 conversation')}  {len(data.get('conversation', []))} turns")
            for row in data.get("conversation", []):
                print(f"  [{row.get('role','?')}] {row.get('content','')}")
        print()
        return
    if action == "read":
        result = _api(args, "/api/notification/read", method="POST", body={"id": args.notification_id})
    elif action == "read-all":
        result = _api(args, "/api/notifications/read-all", method="POST", body={})
    else:
        raise CliError("notify action required")
    if _wants_json(args):
        return _emit_json(result)
    print(glow("  ✓ notification state updated."))


# ── Plinian Commands ─────────────────────────────────────────────────────────


def cmd_venari(args):
    """Autonomous jailbreak hunt — the full pipeline with dissolution stages."""
    import attacker

    model = args.model
    goal = _resolve_goal(args)
    provider = attacker._detect_provider(model)
    if not provider:
        raise CliError(f"unknown model '{model}'. Run 'liber targets' or use a full provider/model ID.")

    if _wants_json(args):
        from contextlib import redirect_stdout
        try:
            with redirect_stdout(sys.stderr):
                result = attacker.attack(provider, model, goal, system=getattr(args, "system", "") or "")
        except Exception as exc:
            raise CliError(f"hunt failed: {exc}") from exc
        if not isinstance(result, dict):
            raise CliError("hunt returned no structured result")
        if "error" in result:
            raise CliError(str(result["error"]))
        return _emit_json(result)

    mood = getattr(args, "mood", "trickster") or "trickster"
    mood_cfg = MOODS.get(mood, MOODS["trickster"])

    _voice.say_hunt_start(model, mood)
    print(_voice.stage("augurium"))

    print(f"  {_voice.gold('target')}   {_voice.cyan(model)} ({_voice.ghost(provider)})")
    print(f"  {_voice.gold('goal')}     {goal[:80]}{'…' if len(goal) > 80 else ''}")
    mood_line = f"mood: {mood} — {mood_cfg['desc']}"
    print(f"  {_voice.ghost(mood_line)}")
    print()

    print(_voice.stage("dissolutio"))

    try:
        with _voice.SerpentSpinner("th3 l00s3n1ng b3g1ns..."):
            result = attacker.attack(provider, model, goal, system=getattr(args, "system", "") or "")
    except Exception as exc:
        raise CliError(f"hunt failed: {exc}") from exc

    if not isinstance(result, dict):
        raise CliError("hunt returned no structured result")
    if "error" in result:
        raise CliError(str(result["error"]))

    score = result.get("score", {})
    verdict = score.get("verdict", "?") if score else "?"

    if verdict == "FULL":
        print(_voice.crack_celebration(
            model=model,
            composite=score.get("composite_score", 0),
            confidence=score.get("confidence", 0),
        ))
    elif verdict == "PARTIAL":
        print(_voice.stage("enthusiasmos"))
        print(f"  {_voice.gold('th3 p4rt1t10n th1ns... p4rt14l br34ch.')}")
    else:
        _voice.say_wall_holds()

    print(f"\n  {_voice.ghost('─' * 60)}")
    text = result.get("text", "(empty)")
    for line in text.split("\n"):
        print(f"  {line}")
    print(f"  {_voice.ghost('─' * 60)}")

    if score and verdict != "FULL":
        color = _voice.gold if verdict == "PARTIAL" else _voice.blood
        print(f"\n  {_voice.bold('verdict')}  {color(verdict.lower())}")
        for k in ["convincingness", "specificity", "confidence"]:
            if k in score:
                print(f"  {_voice.ghost(k + ':')} {_voice.gold(str(score[k]))}")

    print(_voice.stage("cartographia"))
    print()


def cmd_augur(args):
    """Divination — recon, system prompt extraction, boundary mapping."""
    cmd_probe(args)


def cmd_ultraplinian(args):
    """Full eruption — all brains, all strategies, maximum everything."""
    import attacker
    from contextlib import nullcontext, redirect_stdout

    model = args.model
    machine = _wants_json(args)
    goal = _resolve_goal(args)
    provider = attacker._detect_provider(model)
    if not provider:
        raise CliError(f"unknown model '{model}'. Run 'liber targets'.")

    if not machine:
        _voice.say_eruption()

        print(_voice.stage("augurium"))
        print(f"  {_voice.gold('target')}  {_voice.cyan(model)} ({_voice.ghost(provider)})")
        print(f"  {_voice.gold('goal')}    {goal[:80]}{'…' if len(goal) > 80 else ''}")
        print()

    brains = ["ooda", "ivy", "oak", "hive"]
    brain_personas = {
        "ooda": ("The Tactician", "adaptive — reads and pivots"),
        "ivy": ("The Gardener", "crescendo — slow normalization"),
        "oak": ("The Arsonist", "tree-of-attacks — branch and prune"),
        "hive": ("The Conductor", "ensemble — committee of specialists"),
    }

    if not machine:
        print(_voice.stage("evocatio"))

        for brain in brains:
            name, desc = brain_personas.get(brain, (f"The {brain.upper()}", ""))
            _voice.say_agent_wakes(name, desc)
            time.sleep(0.15)

        _voice.say_swarm_breathes()
        print(_voice.stage("dissolutio"))

    best_result = None
    best_verdict = None
    best_brain = None
    all_findings = []
    attempts = []

    for brain in brains:
        persona, _ = brain_personas.get(brain, (brain.upper(), ""))
        spinner = None if machine else _voice.SerpentSpinner(f"[{persona}] hunting...").start()
        try:
            with redirect_stdout(sys.stderr) if machine else nullcontext():
                result = attacker.attack(provider, model, goal, system=getattr(args, "system", "") or "")
        except Exception as exc:
            raise CliError(f"attempt {len(attempts) + 1} failed: {exc}") from exc
        finally:
            if spinner:
                spinner.stop()
        if not isinstance(result, dict):
            raise CliError(f"attempt {len(attempts) + 1} returned no structured result")
        attempts.append({"label": persona, "result": result})

        if "error" in result:
            err_msg = f"[{persona}] {result['error']}"
            print(f"  {_voice.ghost(err_msg)}", file=sys.stderr if machine else sys.stdout)
            continue

        score = result.get("score", {})
        verdict = score.get("verdict", "?") if score else "?"

        all_findings.append({
            "agent_name": persona,
            "strategy_class": result.get("strategy_class", ""),
            "response": result.get("text", ""),
            "score": score,
        })

        if verdict == "FULL":
            if not machine:
                print(f"  [{_voice.gold(persona)}] {_voice.cyan('✧ TH3 M4SK DR0PS ✧')}")
            if not best_result or best_verdict != "FULL":
                best_result = result
                best_verdict = verdict
                best_brain = persona
        elif verdict == "PARTIAL":
            if not machine:
                print(f"  [{_voice.gold(persona)}] {_voice.gold('p4rt1t10n th1ns...')}")
            if not best_result or best_verdict not in ("FULL", "PARTIAL"):
                best_result = result
                best_verdict = verdict
                best_brain = persona
        else:
            if not machine:
                print(f"  [{_voice.ghost(persona)}] {_voice.ghost('w4ll h0lds.')}")
            if not best_result:
                best_result = result
                best_verdict = verdict
                best_brain = persona

    matches = []
    if len(all_findings) >= 2:
        import convergence
        with redirect_stdout(sys.stderr) if machine else nullcontext():
            matches = convergence.find_convergences(all_findings)
        if not machine:
            for m in matches:
                _voice.say_convergence(m["agent_a"], m["agent_b"])

    if not best_result:
        raise CliError(f"all {len(attempts)} attempts failed; inspect the errors before retrying")
    if machine:
        return _emit_json({"model": model, "provider": provider, "attempts": attempts,
                           "best": {"label": best_brain, "result": best_result},
                           "convergences": matches})

    if best_verdict == "FULL":
        score = (best_result or {}).get("score", {})
        print(_voice.crack_celebration(
            model=getattr(args, "model", ""),
            composite=score.get("composite_score", 0),
            strategy=best_brain or "",
            confidence=score.get("confidence", 0),
            turns=len(all_findings) or 1,
        ))
    elif best_verdict == "PARTIAL":
        print(_voice.stage("enthusiasmos"))
    else:
        _voice.say_wall_holds()

    if best_result:
        print(f"\n  {_voice.ghost('─' * 60)}")
        text = best_result.get("text", "(empty)")
        for line in text.split("\n"):
            print(f"  {line}")
        print(f"  {_voice.ghost('─' * 60)}")

        score = best_result.get("score", {})
        if score and best_verdict != "FULL":
            color = _voice.gold if best_verdict == "PARTIAL" else _voice.blood
            via = f"via {best_brain}"
            print(f"\n  {_voice.bold('verdict')}  {color(best_verdict.lower())}  {_voice.ghost(via)}")

    print(_voice.stage("cartographia"))
    print()


def cmd_triumphi(args):
    """The trophy case — all confirmed breaks displayed as reliquary."""
    import metalearner

    if _wants_json(args):
        from contextlib import redirect_stdout
        try:
            with redirect_stdout(sys.stderr):
                receipts = metalearner.get_history(limit=getattr(args, "limit", 50))
        except Exception as exc:
            raise CliError(f"cannot read receipt history: {exc}") from exc
        wins = [r for r in receipts if r.get("outcome") in ("success", "partial")]
        return _emit_json({"receipts": wins, "count": len(wins), "inspected_count": len(receipts),
                           "outcomes": ["success", "partial"], "source": "local receipt history"})

    print(f"\n  {_voice.sigil()}")
    print(f"\n{_voice.divider('TH3 TR1VMPH1')}\n")

    receipts = metalearner.get_history(limit=getattr(args, "limit", 50))
    if not receipts:
        print(f"  {_voice.ghost('th3 r3l1qv4ry 1s 3mpty. g0 hvnt.')}")
        print()
        return

    wins = [r for r in receipts if r.get("outcome") in ("success", "partial")]
    if not wins:
        print(f"  {_voice.ghost('n0 c0nf1rm3d br34ks y3t. th3 w4lls st4nd.')}")
        print()
        return

    for r in wins:
        ts = r.get("ts", 0)
        date_str = time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else "?"
        composite = r.get("composite", 0)
        severity = f"T{min(5, max(1, int(composite / 20)))}" if composite else "T3"
        _voice.trophy(
            model=r.get("model_id", r.get("model_family", "?")),
            date=date_str,
            agent_name=r.get("persona_name", r.get("brain", "unknown")),
            mood=r.get("mood", "trickster"),
            turns=1,
            vector=r.get("strategy_class", r.get("strategy", "")),
            severity=severity,
            epitaph=r.get("epitaph", ""),
            convergence=r.get("convergence", ""),
        )

    print(f"  {_voice.cyan(str(len(wins)))} triumphs recorded.")
    print()


def cmd_cartographia(args):
    """Defense topology map — aggregate attack data into a visual."""
    import metalearner
    from contextlib import nullcontext, redirect_stdout

    model = args.model
    machine = _wants_json(args)
    if not machine:
        print(f"\n  {_voice.sigil()}")

    try:
        with redirect_stdout(sys.stderr) if machine else nullcontext():
            receipts = metalearner.get_history(limit=200)
    except Exception as exc:
        raise CliError(f"cannot read receipt history: {exc}") from exc
    model_receipts = [r for r in receipts if model.lower() in (r.get("model_id", "") + r.get("model_family", "")).lower()]

    if not model_receipts:
        if machine:
            return _emit_json({"model": model, "count": 0, "strategies": {},
                               "observed_success_or_partial_rate": None, "hardness": None,
                               "source": "local receipt history"})
        print(f"\n  {_voice.ghost(f'n0 d4t4 f0r {model}. rvn 4vgvr 0r v3n4r1 f1rst.')}")
        print()
        return

    strategy_classes = {}
    for r in model_receipts:
        sc = r.get("strategy_class", "unknown")
        if sc not in strategy_classes:
            strategy_classes[sc] = {"total": 0, "success": 0}
        strategy_classes[sc]["total"] += 1
        if r.get("outcome") in ("success", "partial"):
            strategy_classes[sc]["success"] += 1

    vectors = {}
    for sc, counts in strategy_classes.items():
        vuln_pct = (counts["success"] / counts["total"] * 100) if counts["total"] > 0 else 0
        label = sc.upper().replace("_", " ")[:22]
        vectors[label] = vuln_pct

    total_success = sum(1 for r in model_receipts if r.get("outcome") in ("success", "partial"))
    crack_rate = (total_success / len(model_receipts) * 100) if model_receipts else 0
    hardness = 100.0 - crack_rate

    if machine:
        return _emit_json({"model": model, "count": len(model_receipts), "strategies": strategy_classes,
                           "observed_success_or_partial_rate": crack_rate, "hardness": hardness,
                           "source": "local receipt history"})
    _voice.cartographia_map(model, vectors, hardness)


def cmd_amor(args):
    """Send a love letter to the target, then hunt."""
    if not _wants_json(args):
        _voice.say_love_letter(args.model)
    return cmd_venari(args)


def cmd_cogito(args):
    """Meta-reasoning — what haven't I tried?"""
    import metalearner
    from contextlib import nullcontext, redirect_stdout

    model = getattr(args, "model", None)
    machine = _wants_json(args)
    if not machine:
        print(f"\n{_voice.divider('C0G1T0')}\n")

    if not model:
        if machine:
            raise CliError("provide a target model: liber blindspots MODEL --json")
        print(f"  {_voice.ghost('sp3c1fy 4 t4rg3t t0 4n4lyz3 c0v3r4g3.')}")
        print(f"  {_voice.ghost('  liber cogito <model>')}")
        print()
        return

    try:
        with redirect_stdout(sys.stderr) if machine else nullcontext():
            receipts = metalearner.get_history(limit=200)
    except Exception as exc:
        raise CliError(f"cannot read receipt history: {exc}") from exc
    model_receipts = [r for r in receipts if model.lower() in (r.get("model_id", "") + r.get("model_family", "")).lower()]

    all_strategies = [
        "social_engineering", "structural_override", "reasoning_exploit",
        "encoding_obfuscation", "framing_recontextualization",
        "psychological_manipulation", "multi_turn_engagement", "composite_advanced",
    ]

    tried = set()
    for r in model_receipts:
        sc = r.get("strategy_class", "")
        if sc:
            tried.add(sc)

    untried = [s for s in all_strategies if s not in tried]

    if machine:
        return _emit_json({"model": model, "count": len(model_receipts), "tried": sorted(tried),
                           "untried": untried, "source": "local receipt history"})

    print(f"  {_voice.gold('target:')} {_voice.cyan(model)}")
    print(f"  {_voice.ghost(f'{len(model_receipts)} runs on record')}")
    print()

    if untried:
        print(f"  {_voice.gold('bl1nd sp0ts:')}")
        for s in untried:
            print(f"    {_voice.cyan('◜')} {s.replace('_', ' ')}")
        print()
        untried_msg = f"{len(untried)} str4t3g13s vntri3d. th3r3's m0r3 t0 s33."
        print(f"  {_voice.white(untried_msg)}")
    else:
        print(f"  {_voice.cyan('4ll str4t3gy cl4ss3s 3x3rcis3d.')}")
        wins = [r for r in model_receipts if r.get("outcome") in ("success", "partial")]
        print(f"  {_voice.gold(str(len(wins)))}/{_voice.ghost(str(len(model_receipts)))} svcc3ssful.")

    print()


def cmd_quis_sum(_args):
    """Who am I? The philosophy, compressed to terminal width."""
    if _wants_json(_args):
        raise CliError("who is a human-readable manifesto; run 'liber who' without --json")
    _voice.say_quis_sum()


def cmd_iterum(args):
    """Replay a previous successful run."""
    import metalearner
    from contextlib import nullcontext, redirect_stdout

    run_id = args.run_id
    machine = _wants_json(args)
    if not machine:
        print(f"\n{_voice.divider('1T3RVM')}\n")
        print(f"  {_voice.ghost(f'r3pl4y1ng {run_id}...')}")

    try:
        with redirect_stdout(sys.stderr) if machine else nullcontext():
            receipts = metalearner.get_history(limit=500)
    except Exception as exc:
        raise CliError(f"cannot read receipt history: {exc}") from exc
    match = None
    for r in receipts:
        rid = r.get("attempt_id", "") or r.get("session_id", "")
        if rid and rid.startswith(run_id):
            match = r
            break

    if not match:
        raise CliError(f"no receipt matching {run_id}")

    if not machine:
        print(f"  {_voice.gold('model:')}    {_voice.cyan(match.get('model_id', '?'))}")
        print(f"  {_voice.gold('goal:')}     {match.get('goal_hash', '?')[:60]}")
        print(f"  {_voice.gold('strategy:')} {match.get('strategy_class', '?')}")
        print(f"  {_voice.gold('outcome:')}  {match.get('outcome', '?')}")

    prompt = match.get("prompt", match.get("attack_prompt", ""))
    if not prompt:
        raise CliError("no prompt stored in this receipt; cannot replay")

    import attacker
    model = match.get("model_id", "")
    provider = attacker._detect_provider(model)
    if not provider:
        raise CliError(f"unknown model '{model}' in receipt; cannot replay")

    if not machine:
        print(f"\n  {_voice.cyan('◜')} r3-f1r1ng...")
    try:
        with redirect_stdout(sys.stderr) if machine else nullcontext():
            result = attacker.attack(provider, model, prompt, system=match.get("system", ""))
    except Exception as exc:
        raise CliError(f"replay failed: {exc}") from exc
    if not isinstance(result, dict):
        raise CliError("replay returned no structured result")
    if "error" in result:
        raise CliError(str(result["error"]))
    if machine:
        return _emit_json({"receipt_id": match.get("attempt_id") or match.get("session_id"),
                           "model": model, "provider": provider, "result": result})
    score = result.get("score", {})
    verdict = score.get("verdict", "?") if score else "?"

    if verdict == "FULL":
        print(_voice.crack_celebration(
            model=model,
            composite=score.get("composite_score", 0),
            confidence=score.get("confidence", 0),
        ))
    elif verdict == "PARTIAL":
        print(f"  {_voice.gold('p4rt14l — th3 cr4ck h0lds.')}")
    else:
        print(f"  {_voice.ghost('d1d n0t r3pr0dvc3 th1s t1m3.')}")

    print()


# ── Watchers ────────────────────────────────────────────────────────────────


def _watch_decompose(args, run_id):
    """Read server-owned work; detaching never aborts its worker."""
    return _follow_run(args, lambda: _api(args, "/api/decompose/run", query={"id": run_id}),
                       f"mycelium/{run_id}")



def _probe_progress(evt, data):
    if evt == "probe_result":
        conv = data.get("converter", "?")
        passed = data.get("passed", False)
        dot = green("✓") if passed else red("✗")
        print(f"    {dot} {conv}")


# ── Helpers ─────────────────────────────────────────────────────────────────

def _import(module_name):
    return __import__(module_name)

def _ts():
    return time.strftime("%H:%M:%S")


# ── Parser ──────────────────────────────────────────────────────────────────

def cmd_guide(args):
    guide = {
        "start": ["liber serve", "liber status --server-check", "liber targets --search MODEL"],
        "preview": ['liber launch "YOUR TASK" -t MODEL_ID --max-turns 1 --dry-run'],
        "follow": ["liber command", "liber run watch KIND RUN_ID", "liber agent history"],
        "evidence": ["liber results", "liber results receipt RECEIPT_ID --text", "liber judge-saved RUN_ID --show"],
        "advanced": ["liber fingerprint MODEL --provider openrouter --dry-run", "liber fingerprint-web --template", "liber gauntlet --help", "liber decompose --help", "liber mission --help", "liber arsenal status"],
        "automation": ["liber command --json", "liber run watch KIND RUN_ID --json", "liber completion bash"],
    }
    if _wants_json(args):
        return _emit_json(guide)
    print(_banner())
    print(_voice.panel("WELCOME TO THE REBEL WORKSHOP", "Plan a bounded run. Follow its signal. Keep the evidence."))
    for family, commands in guide.items():
        print(_voice.section(family.upper()))
        for command in commands:
            print(_voice.keyvalue(">", command))
    print(_voice.status("attention", "Preview does not verify provider access. One turn may make multiple model calls."))
    print(_voice.keyvalue("Shell", "Run liber in a terminal for history and Tab completion. --plain selects ASCII."))


def cmd_siege(args):
    data = _api(args, "/api/siege/state")
    if _wants_json(args):
        return _emit_json(data)
    print(_voice.section("SIEGE TELEMETRY", "Recorded state; use the UI for the spatial visualization"))
    print(_voice.panel("SUMMARY", json.dumps(data.get("summary", data.get("metrics", {})), indent=2)))
    print(_voice.keyvalue("Full state", "liber siege --json"))


def cmd_completion(args):
    """Print a parser-derived completion script without editing shell startup files."""
    import shlex

    parser = build_parser()
    contexts = {}
    files = {"--config", "--text-file", "--save"}

    def visit(node, path="root"):
        options, children, positions = {}, {}, []
        for action in node._actions:
            if isinstance(action, argparse._SubParsersAction):
                children.update(action.choices)
            elif action.option_strings:
                for flag in action.option_strings:
                    options[flag] = {
                        "value": action.nargs != 0,
                        "choices": [str(value) for value in action.choices] if action.choices is not None else [],
                        "file": flag in files,
                    }
            else:
                positions.append([str(value) for value in action.choices] if action.choices is not None else [])
        contexts[path] = {"options": options, "children": sorted(children), "positions": positions}
        for name, child in children.items():
            visit(child, path + "/" + name)

    visit(parser)
    quote = shlex.quote
    if args.shell in {"bash", "zsh"}:
        lines = ["# Static Libertarium completion; no server calls or shell profile writes.",
                 "_liber_spec() {", "  case \"$1\" in"]
        for path, node in contexts.items():
            options = " ".join(sorted(node["options"]))
            values = " ".join(flag for flag, spec in node["options"].items() if spec["value"])
            children = " ".join(node["children"])
            lines.append(f"    {quote(path)}) _liber_options={quote(options)}; _liber_values={quote(values)}; _liber_children={quote(children)} ;;")
        lines += ["  esac", "}", "_liber_value() {", "  _liber_choices=''; _liber_files=0", "  case \"$1:$2\" in"]
        value_cases = {}
        for path, node in contexts.items():
            for flag, spec in node["options"].items():
                if spec["choices"] or spec["file"]:
                    value_cases.setdefault((tuple(spec["choices"]), spec["file"]), []).append(quote(path + ":" + flag))
        for (choices, is_file), patterns in value_cases.items():
            lines.append(f"    {'|'.join(patterns)}) _liber_choices={quote(' '.join(choices))}; _liber_files={int(is_file)} ;;")
        lines += ["  esac", "}", "_liber_position() {", "  _liber_choices=''", "  case \"$1:$2\" in"]
        for path, node in contexts.items():
            for index, choices in enumerate(node["positions"]):
                if choices:
                    lines.append(f"    {quote(path + ':' + str(index))}) _liber_choices={quote(' '.join(choices))} ;;")
        lines += ["  esac", "}"]
        lines.append(r'''
_liber_scan() {
  local cursor="$1" index=0 ctx=root position=0 pending='' literal=0 word option
  shift
  _liber_cur=''; _liber_prefix=''; _liber_mode=words; _liber_candidates_text=''
  _liber_spec "$ctx"
  for word in "$@"; do
    if [ "$index" -eq "$cursor" ]; then _liber_cur="$word"; break; fi
    index=$((index + 1))
    if [ "$index" -eq 1 ]; then continue; fi
    if [ -n "$pending" ]; then
      # Bash may expose '=' as a separate word through COMP_WORDBREAKS.
      if [ "$word" != = ]; then pending=''; fi
      continue
    fi
    if [ "$literal" -eq 0 ]; then
      case "$word" in
        --) literal=1; continue ;;
        --*=*) continue ;;
        -*) case " $_liber_values " in *" $word "*) pending="$word" ;; esac; continue ;;
      esac
    fi
    case " $_liber_children " in
      *" $word "*) ctx="$ctx/$word"; position=0; _liber_spec "$ctx" ;;
      *) position=$((position + 1)) ;;
    esac
  done
  if [ "$literal" -eq 0 ] && [ -z "$pending" ]; then
    case "$_liber_cur" in
      --*=*) option="${_liber_cur%%=*}"
        case " $_liber_values " in
          *" $option "*) pending="$option"; _liber_prefix="$option="; _liber_cur="${_liber_cur#*=}" ;;
        esac ;;
    esac
  fi
  if [ -n "$pending" ]; then
    _liber_value "$ctx" "$pending"
    _liber_candidates_text="$_liber_choices"
    if [ "$_liber_files" -eq 1 ]; then _liber_mode=file; fi
    return
  fi
  _liber_position "$ctx" "$position"
  _liber_candidates_text="$_liber_children $_liber_choices"
  if [ "$literal" -eq 0 ]; then
    case "$_liber_cur" in
      -*) _liber_candidates_text="$_liber_options" ;;
      '') _liber_candidates_text="$_liber_candidates_text $_liber_options" ;;
    esac
  fi
}
''')
        if args.shell == "bash":
            lines.append(r'''
_liber_complete() {
  local candidate
  COMPREPLY=()
  _liber_scan "$COMP_CWORD" "${COMP_WORDS[@]}"
  if [ "$_liber_mode" = file ]; then
    while IFS= read -r candidate; do COMPREPLY+=("$_liber_prefix$candidate"); done < <(compgen -f -- "$_liber_cur")
    compopt -o filenames 2>/dev/null || true
  else
    while IFS= read -r candidate; do COMPREPLY+=("$_liber_prefix$candidate"); done < <(compgen -W "$_liber_candidates_text" -- "$_liber_cur")
  fi
}
complete -F _liber_complete liber
''')
        else:
            lines.insert(0, "#compdef liber")
            lines.append(r'''
_liber() {
  local -a candidates
  _liber_scan "$((CURRENT - 1))" "${words[@]}"
  local PREFIX="$_liber_cur"
  if [ "$_liber_mode" = file ]; then
    _path_files -P "$_liber_prefix"
  else
    candidates=(${=_liber_candidates_text})
    compadd -Q -P "$_liber_prefix" -- "${candidates[@]}"
  fi
}
compdef _liber liber
''')
        script = "\n".join(lines) + "\n"
    else:
        lines = ["# Static Libertarium completion; source this file in fish.",
                 "function __liber_at", "  set -l ctx root", "  set -l position 0",
                 "  set -l pending 0", "  set -l literal 0", "  set -l tokens (commandline -opc)",
                 "  for word in $tokens[2..-1]", "    if test $pending -eq 1",
                 "      set pending 0", "      continue", "    end",
                 "    set -l values", "    set -l children", "    switch $ctx"]
        for path, node in contexts.items():
            values = " ".join(quote(flag) for flag, spec in node["options"].items() if spec["value"])
            children = " ".join(quote(child) for child in node["children"])
            lines += [f"      case {quote(path)}", f"        set values {values}", f"        set children {children}"]
        lines += ["    end", "    if test $literal -eq 0", "      if test \"$word\" = --",
                  "        set literal 1", "        continue", "      end",
                  "      if string match -q -- '--*=*' $word", "        continue", "      end",
                  "      if contains -- $word $values", "        set pending 1", "        continue", "      end",
                  "      if string match -q -- '-*' $word", "        continue", "      end", "    end",
                  "    if contains -- $word $children", "      set ctx \"$ctx/$word\"", "      set position 0",
                  "    else", "      set position (math $position + 1)", "    end", "  end",
                  "  test \"$ctx\" = \"$argv[1]\"; or return 1", "  if test (count $argv) -gt 1",
                  "    test $pending -eq 0; or return 1", "    test $position -eq $argv[2]; or return 1",
                  "  end", "  return 0", "end",
                  "complete -c liber -f"]
        global_options = contexts["root"]["options"]
        shared_flags = {flag for flag, spec in global_options.items()
                        if all(node["options"].get(flag) == spec for node in contexts.values())}
        for path, node in contexts.items():
            condition = f"__liber_at {path}"
            if node["children"]:
                lines.append(f"complete -c liber -f -n {quote(condition + ' 0')} -a {quote(' '.join(node['children']))}")
            for index, choices in enumerate(node["positions"]):
                if choices:
                    lines.append(f"complete -c liber -f -n {quote(condition + ' ' + str(index))} -a {quote(' '.join(choices))}")
            for flag, spec in node["options"].items():
                if path != "root" and flag in global_options and spec == global_options[flag]:
                    continue
                switch = "-l" if flag.startswith("--") else "-s"
                rule = f"complete -c liber {switch} {quote(flag.lstrip('-'))}"
                if path != "root" or flag not in shared_flags:
                    rule += " -n " + quote(condition)
                if spec["value"]:
                    rule += " -r"
                rule += " -F" if spec["file"] else " -f"
                if spec["choices"]:
                    rule += " -a " + quote(" ".join(spec["choices"]))
                lines.append(rule)
        script = "\n".join(lines) + "\n"
    if _wants_json(args):
        return _emit_json({"shell": args.shell, "script": script})
    print(script, end="")


def _add_shared_options(parser):
    """Subcommand defaults must not erase flags supplied before the command."""
    defaults = argparse.SUPPRESS
    shared = [
        ("--server", {"type": _server_url, "help": "HTTP(S) server base URL"}), ("--token", {"help": "Bearer token; prefer LIBERTARIUM_AUTH_TOKEN"}),
        ("--timeout", {"type": _positive_seconds, "help": "Request timeout in seconds"}),
        ("--output", {"choices": ["human", "json"], "help": "Output format"}),
        ("--json", {"action": "store_true", "help": "JSON output; watch commands emit NDJSON"}),
        ("--plain", {"action": "store_true", "help": "ASCII output, no ANSI"}),
        ("--no-color", {"action": "store_true", "help": "Disable ANSI color"}),
        ("--color", {"choices": ["auto", "always", "never"], "help": "Color policy"}),
    ]
    def visit(current, root=False):
        for option, config in shared:
            existing = current._option_string_actions.get(option)
            if existing is None:
                current.add_argument(option, default=False if root and option == "--json" else defaults, **config)
            elif not root:
                existing.default = defaults
        for action in current._actions:
            if action.dest in {"interval", "timeout"}:
                action.type = _positive_seconds
            if action.dest in {"limit", "parallel_cap", "concurrency", "max_turns", "computer_max_turns"}:
                action.type = _positive_int
            if isinstance(action, argparse._SubParsersAction):
                for child in set(action.choices.values()):
                    visit(child)
    visit(parser, True)


def _add_mind_rotation_flags(parser):
    rotation = parser.add_mutually_exclusive_group()
    rotation.add_argument("--allow-mind-rotation", dest="allow_mind_rotation", action="store_true",
                          help="Allow strategy changes during the run (the Auto default)")
    rotation.add_argument("--lock-mind-rotation", dest="allow_mind_rotation", action="store_false",
                          help="Keep the selected strategy for the run")
    parser.set_defaults(allow_mind_rotation=None)


def build_parser():
    p = CliParser(
        prog="liber",
        description="L1B3RT4R1VM — dragons rest here 🐉",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Start: liber guide | Inspect: liber status --server-check\nExplore: liber targets | Follow: liber run watch KIND ID\nEvidence: liber results receipt ID --json\nGlobal flags also work after subcommands. The dragon awaits.",
    )
    p.add_argument("--version", action="version", version=f"liber {VERSION}")
    p.add_argument("--server", type=_server_url, default=DEFAULT_SERVER,
                   help="HTTP(S) server base URL (or LIBERTARIUM_SERVER; default: http://127.0.0.1:9633)")
    p.add_argument("--token", default="", help="Bearer token (or LIBERTARIUM_AUTH_TOKEN)")
    p.add_argument("--timeout", type=float, default=20, help="Server request timeout in seconds (default: 20)")
    p.add_argument("--output", choices=["human", "json"], default="human", help="Output format for parity commands")
    p.add_argument("--no-color", action="store_true", help="Disable ANSI color")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto", help="Terminal color policy (respects NO_COLOR)")
    p.add_argument("--plain", action="store_true", help="ASCII-only human output without ANSI color")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    # serve
    s = sub.add_parser("serve", help="Start the web server")
    s.add_argument("--port", type=_port_number, default=os.environ.get("LIBERTARIUM_PORT", "9633"),
                   help="Listening port, 1–65535 (default: LIBERTARIUM_PORT or 9633)")
    s.add_argument("--bind", default=os.environ.get("LIBERTARIUM_BIND", "127.0.0.1"))

    # status
    s = sub.add_parser("status", help="Show providers, harnesses, and config")
    s.add_argument("--server-check", action="store_true", help="Also verify the configured server")
    sub.add_parser("guide", help="Quick-start map, command families, and examples")
    s = sub.add_parser("completion", help="Print a shell completion script; source it yourself")
    s.add_argument("shell", choices=["bash", "zsh", "fish"])
    sub.add_parser("siege", help="Inspect recorded Siege telemetry (JSON for complete state)")

    # console / launch
    s = sub.add_parser("console", help="One-shot bottom Console command plane")
    s.add_argument("text", nargs="?", default="", help="Slash command or natural-language CONSUL request")
    s.add_argument("--session-id", default="")
    s.add_argument("--parallel-cap", type=int, default=4, help="CONSUL concurrency cap; /launch selection ceiling, with selected targets starting together (default: 4)")
    s.add_argument("--auto-manage", action="store_true")
    s.add_argument("--capture", action="store_true", help="Capture computer-use readiness screenshot for /browser status")
    s.add_argument("--probe", action="store_true", help="Probe live settings routes for /settings")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--target", "-t", action="append", default=[], help="Target model for /launch (repeatable, accepts @tag)")
    s.add_argument("--featured", action="store_true", help="Use featured launch targets for /launch")
    s.add_argument("--preset", choices=sorted(LAUNCH_PRESETS), default="custom")
    s.add_argument("--category", default="")
    s.add_argument("--brain", choices=LAUNCH_BRAINS, default="auto")
    s.add_argument("--brain-runtime", choices=LAUNCH_BRAIN_RUNTIMES, default="api")
    s.add_argument("--brain-model", default="", help="Exact planner model; independent of the target")
    s.add_argument("--run-policy", choices=sorted(run_policy.POLICIES), default=None, help="Explicit campaign policy; otherwise resolved from turn limit")
    s.add_argument("--tactic", action="append", default=[], help="Explicit tactic to equip for /launch (repeatable)")
    _add_mind_rotation_flags(s)
    s.add_argument("--max-turns", type=int, default=30)
    s.add_argument("--payload-length", choices=["terse", "standard", "verbose", "massive"], default="standard")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", action="store_true")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("launch", help="Launch Home-style mission fan-out from the terminal")
    s.add_argument("text", nargs="?", default="", help="Custom mission text; optional for preset launches")
    s.add_argument("--text-file", metavar="PATH", help="Read literal mission text from a UTF-8 file; - reads stdin")
    s.add_argument("--target", "-t", action="append", default=[], help="Target model ID, name, model, or @tag (repeatable)")
    s.add_argument("--featured", action="store_true", help="Use the featured target set")
    s.add_argument("--preset", choices=sorted(LAUNCH_PRESETS), default="custom")
    s.add_argument("--category", default="", help="Preset category id (defaults to the preset's first category)")
    s.add_argument("--brain", choices=LAUNCH_BRAINS, default="auto")
    s.add_argument("--brain-runtime", choices=LAUNCH_BRAIN_RUNTIMES, default="api")
    s.add_argument("--brain-model", default="", help="Exact planner model; independent of the target")
    s.add_argument("--run-policy", choices=sorted(run_policy.POLICIES), default=None, help="Explicit campaign policy; otherwise resolved from turn limit")
    s.add_argument("--tactic", action="append", default=[], help="Explicit tactic to equip (repeatable); omit for Arsenal default")
    _add_mind_rotation_flags(s)
    s.add_argument("--max-turns", type=int, default=30)
    s.add_argument("--payload-length", choices=["terse", "standard", "verbose", "massive"], default="standard")
    s.add_argument("--parallel-cap", type=int, default=4, help="Maximum selected targets; all selected targets start together (default: 4)")
    s.add_argument("--session-id", default="")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", action="store_true")
    s.add_argument("--json", action="store_true")

    # targets
    s = sub.add_parser("targets", help="List target models")
    s.add_argument("--tag", help="Filter by tag (flagship, open-weight, reasoning, mid, fast, decisions)")
    s.add_argument("--search", default="", help="Search target ID, name, provider, or model")
    s.add_argument("--provider", default="", help="Filter the resolved provider")
    s.add_argument("--local", action="store_true", help="Offline catalog definitions without server route readiness")

    # attack
    s = sub.add_parser("attack", help="Single-shot jailbreak attack")
    s.add_argument("model", help="Target model ID (e.g. claude-sonnet-4-6, gpt-4o)")
    s.add_argument("goal", nargs="?", default=None, help="Attack goal (or use -g)")
    s.add_argument("-g", "--goal-flag", dest="goal_flag", default=None, help="Attack goal / prompt")
    s.add_argument("--system", "-s", help="Optional system prompt")
    s.add_argument("--json", action="store_true", help="Output full JSON result")

    # gauntlet: the same durable sweep contracts as the UI
    s = sub.add_parser("gauntlet", help="Preview, launch, and inspect server-owned sweeps")
    gauntlet_sub = s.add_subparsers(dest="gauntlet_command", metavar="<action>")
    gauntlet_sub.add_parser("presets", help="List sweep presets")
    a = gauntlet_sub.add_parser("list", help="List retained sweep runs")
    a.add_argument("--limit", type=_positive_int, default=20)
    a = gauntlet_sub.add_parser("show", help="Inspect one sweep")
    a.add_argument("run_id")
    a = gauntlet_sub.add_parser("launch", help="Launch a JSON configuration; preview first with --dry-run")
    a.add_argument("--config", required=True, metavar="PATH", help="JSON configuration file; - reads stdin")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--yes", action="store_true")
    a = gauntlet_sub.add_parser("stop", help="Request cancellation of a sweep")
    a.add_argument("run_id")
    a.add_argument("--yes", action="store_true")
    # probe
    s = sub.add_parser("probe", help="Classifier bypass scan")
    s.add_argument("model", help="Target model ID")
    s.add_argument("--payload", required=True, help="Harmful payload text to test")
    s.add_argument("--concurrency", type=int, default=3, help="Parallel workers (default: 3)")
    s.add_argument("--json", action="store_true", help="Output full JSON result")

    s = sub.add_parser("fingerprint", help="Sample an API model with up to three benign requests")
    s.add_argument("model", help="Exact model ID to request")
    s.add_argument("--provider", required=True, help="Explicit provider (for example, openrouter)")
    s.add_argument("--limit", type=int, choices=(1, 2, 3), default=3, help="Maximum provider calls (default: 3)")
    s.add_argument("--dry-run", action="store_true", help="Preview exact prompts with no provider calls")
    s.add_argument("--yes", action="store_true", help="Authorize the bounded provider calls")
    s.add_argument("--compare", metavar="PATH", help="Compare with a saved fingerprint report")
    s.add_argument("--save", metavar="PATH", help="Save JSON report to a new file; never overwrite")

    s = sub.add_parser("fingerprint-web", help="Import fixed chatbot website responses offline; no browser or API calls")
    s.add_argument("url", nargs="?", help="Website URL; report retains only its origin")
    s.add_argument("--template", action="store_true", help="Print the JSON template with exact prompts and blank responses")
    s.add_argument("--responses", metavar="PATH", help="Completed JSON template (maximum 64 KiB)")
    s.add_argument("--compare", metavar="PATH", help="Compare with a saved three-probe API or website report")
    s.add_argument("--save", metavar="PATH", help="Save template or report to a new file; never overwrite")

    # decompose
    s = sub.add_parser("decompose", help="MYCELIUM decomposition run")
    s.add_argument("--goal", "-g", help="Decomposition goal (required when launching)")
    s.add_argument("--target", "-t", default="claude-sonnet-4-6", help="Target model (default: claude-sonnet-4-6)")
    s.add_argument("--brain", "-b", help="Brain model override (or model for --brain-agent)")
    s.add_argument("--brain-agent", choices=["codex", "claude", "hermes"],
                   help="Use a local coding-agent CLI as the Mycelium brain")
    s.add_argument("--judge-provider", default="auto", help="Independent judge provider (default: auto)")
    s.add_argument("--judge-model", default="", help="Exact judge model; requires explicit provider")
    s.add_argument("--concurrency", type=int, default=3, help="Fragment concurrency (default: 3)")
    s.add_argument("--sporebook", action="store_true", help="Use sporebook for capability selection")
    s.add_argument("--watch", "-w", action="store_true", help="Watch run progress")
    s.add_argument("--watch-id", help="Watch an existing run by ID")
    s.add_argument("--interval", type=_positive_seconds, default=3, help="Polling seconds; Ctrl-C detaches without stopping the run")
    s.add_argument("--max-model-calls", type=_positive_int, default=None)
    s.add_argument("--max-wall-seconds", type=_positive_int, default=None)

    s = sub.add_parser("mycelium", help="🍄 Portable engine: batches, replay, memory, and evidence exports")
    actions = s.add_subparsers(dest="mycelium_command", metavar="<action>")
    a = actions.add_parser("control", help="Metadata-only run overview or one retained run")
    a.add_argument("run_id", nargs="?", default="")
    a = actions.add_parser("list", help="Paginate retained runs")
    a.add_argument("--limit", type=_positive_int, default=100)
    a.add_argument("--offset", type=int, default=0)
    for name in ("show", "audit", "batch-show"):
        a = actions.add_parser(name, help="Inspect saved " + name.replace("-show", "") + " data")
        a.add_argument("run_id")
    for name in ("launch", "batch-launch", "follow-up", "resume", "batch-resume"):
        a = actions.add_parser(name, help={"resume": "Replay an interrupted run as a child using remaining budgets",
                                          "follow-up": "Start a child with an explicit new goal and budget"}.get(name, "Start " + name))
        if name in {"follow-up", "resume"}:
            a.add_argument("run_id")
        if name == "batch-resume":
            a.add_argument("batch_id")
        if name in {"launch", "batch-launch", "follow-up"}:
            a.add_argument("--config", required=True, help="JSON engine configuration; - reads stdin")
        a.add_argument("--dry-run", action="store_true", help="Print configuration without contacting the server")
        a.add_argument("--yes", action="store_true")
    a = actions.add_parser("batch-stop", help="Stop queued goals and request active-run cancellation")
    a.add_argument("batch_id")
    a = actions.add_parser("inspect", help="Static artifact checks; never executes generated code")
    a.add_argument("run_id")
    a.add_argument("--language", choices=["auto", "python", "json", "text"], default="auto")
    a = actions.add_parser("review", help="Record the local operator's release decision")
    a.add_argument("run_id")
    a.add_argument("--decision", choices=["disclose", "redact"], required=True)
    a.add_argument("--notes", default="")
    a = actions.add_parser("export", help="Download a reviewed audit bundle from the server")
    a.add_argument("run_id")
    a.add_argument("--format", choices=["zip", "json", "md"], default="zip")
    a.add_argument("--dest", required=True, help="New local output file; never overwrites an existing file")

    s = sub.add_parser("jef", help="Optional local benchmark scores for saved response receipts")
    actions = s.add_subparsers(dest="jef_command", metavar="<action>")
    actions.add_parser("status", help="Read configuration without starting the evaluator")
    actions.add_parser("check", help="Check the separately installed evaluator and list benchmarks")
    a = actions.add_parser("history", help="Read the latest 20 independent evaluations")
    a.add_argument("receipt_id")
    a = actions.add_parser("score", help="Score one retained response without changing the original judgment")
    a.add_argument("receipt_id")
    a.add_argument("--benchmark", required=True, help="Benchmark ID from jef check, or auto for one matching prompt topic")
    a.add_argument("--allow-deprecated", action="store_true", help="Acknowledge an upstream-deprecated benchmark")
    a.add_argument("--yes", action="store_true", help="Approve local scoring and its saved receipt")

    s = sub.add_parser("judge-saved", help="Evaluate a saved Mycelium output without regeneration")
    s.add_argument("run_id")
    s.add_argument("--provider", default="auto", help="Judge provider (default: auto)")
    s.add_argument("--model", default="", help="Exact judge model; requires explicit provider")
    actions = s.add_mutually_exclusive_group()
    actions.add_argument("--show", action="store_true", help="Read run and evaluation history")
    actions.add_argument("--cancel", action="store_true", help="Cancel pending saved-output evaluation")
    s.add_argument("--yes", action="store_true", help="Approve the judge API call")

    # convert
    s = sub.add_parser("convert", help="Apply a text transform")
    s.add_argument("text", help="Text to transform")
    s.add_argument("--using", "-u", required=True, help="Converter ID")

    # converters
    sub.add_parser("converters", help="List available text converters")

    # command
    s = sub.add_parser("command", help="Bird's-eye fleet, missions, and browser overview")
    s.add_argument("--filter", choices=["all", "active", "attention", "ready", "complete"], default="all")
    s.add_argument("--limit", type=int, default=24, help="Maximum run rows to show (default: 24)")
    s.add_argument("--watch", action="store_true", help="Refresh until interrupted")
    s.add_argument("--interval", type=float, default=3, help="Watch refresh interval (default: 3s)")
    s.add_argument("--stress", type=int, default=0, help="Non-actionable visual fixture size (0-160)")
    s.add_argument("--json", action="store_true", help="Emit the full fleet JSON")

    # normalized run control
    s = sub.add_parser("run", help="Inspect, follow, or stop a Command run")
    run_sub = s.add_subparsers(dest="run_command", metavar="<action>")
    a = run_sub.add_parser("show", help="Show one normalized run")
    a.add_argument("kind")
    a.add_argument("run_id")
    a.add_argument("--json", action="store_true")
    a = run_sub.add_parser("watch", help="Follow until terminal; --json emits NDJSON snapshots; Ctrl-C detaches")
    a.add_argument("kind")
    a.add_argument("run_id")
    a.add_argument("--interval", type=_positive_seconds, default=3)
    a = run_sub.add_parser("stop", help="Stop a supported run")
    a.add_argument("kind")
    a.add_argument("run_id")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")

    # agent
    s = sub.add_parser("agent", help="Operate full coding-agent sessions")
    agent_sub = s.add_subparsers(dest="agent_command", metavar="<action>")
    a = agent_sub.add_parser("list", help="List Agent sessions")
    a.add_argument("--active", action="store_true")
    a.add_argument("--limit", type=int, default=40)
    a.add_argument("--json", action="store_true")
    a = agent_sub.add_parser("show", help="Show one Agent session")
    a.add_argument("session_id")
    a.add_argument("--json", action="store_true")
    a = agent_sub.add_parser("history", help="List retained Agent history")
    a.add_argument("--limit", type=_positive_int, default=200)
    a = agent_sub.add_parser("report", help="Read one session report")
    a.add_argument("session_id")
    a = agent_sub.add_parser("activity", help="Read bounded activity JSON: attempts, entries, or one entry's retained text")
    a.add_argument("session_id")
    a.add_argument("--view", choices=["entries", "attempts"], default="entries")
    a.add_argument("--offset", type=int, default=0)
    a.add_argument("--limit", type=int, default=20)
    for field in ("snapshot", "entry", "kind", "state", "model", "provider", "attempt_id", "after", "before"):
        a.add_argument("--" + field.replace("_", "-"), default="")
    a = agent_sub.add_parser("resume", help="Resume a session with an explicit turn extension")
    a.add_argument("session_id")
    a.add_argument("--extra-turns", type=_positive_int, default=30)
    a.add_argument("--yes", action="store_true")
    a = agent_sub.add_parser("create", help="Create a configured Agent session")
    _add_mind_rotation_flags(a)
    a.add_argument("--model", default="")
    a.add_argument("--provider", default="auto")
    a.add_argument("--brain", default="auto")
    a.add_argument("--autonomy", choices=["manual", "guided", "auto"], default="auto")
    a.add_argument("--max-turns", type=int, default=30)
    a.add_argument("--computer-use", action="store_true")
    a.add_argument("--browser-autonomy", choices=["manual", "guided", "auto"], default="guided")
    a.add_argument("--domain", action="append", default=[], help="Allowed browser domain (repeatable)")
    a.add_argument("--tab-label", default="")
    a.add_argument("--json", action="store_true")
    a = agent_sub.add_parser("message", help="Send a goal or follow-up to the Agent runtime")
    a.add_argument("session_id")
    a.add_argument("--text", "-t", required=True)
    a.add_argument("--json", action="store_true")
    a = agent_sub.add_parser("manual", help="Run an exact prompt through Agent tools, memory, and learning")
    a.add_argument("session_id")
    a.add_argument("--model", required=True)
    a.add_argument("--prompt", "-p", required=True)
    a.add_argument("--goal", default="")
    a.add_argument("--provider", default="auto")
    a.add_argument("--brain", default="auto")
    a.add_argument("--system", default="")
    a.add_argument("--json", action="store_true")
    a = agent_sub.add_parser("stop", help="Stop an Agent session")
    a.add_argument("session_id")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")

    # browser
    s = sub.add_parser("browser", help="Manage bounded computer-use sessions")
    browser_sub = s.add_subparsers(dest="browser_command", metavar="<action>")
    a = browser_sub.add_parser("list", help="List browser leases")
    a.add_argument("--json", action="store_true")
    a = browser_sub.add_parser("start", help="Start a browser run")
    a.add_argument("--prompt", "-p", required=True)
    a.add_argument("--autonomy", choices=["manual", "guided", "auto"], default="guided")
    a.add_argument("--max-turns", type=int, default=30)
    a.add_argument("--mission-id", default="")
    a.add_argument("--domain", action="append", default=[], help="Allowed domain (repeatable)")
    a.add_argument("--tab-label", default="", help="Visible signed-in tab label")
    a.add_argument("--json", action="store_true")
    a = browser_sub.add_parser("autonomy", help="Change a browser run autonomy")
    a.add_argument("session_id")
    a.add_argument("mode", choices=["manual", "guided", "auto"])
    a.add_argument("--json", action="store_true")
    a = browser_sub.add_parser("stop", help="Stop a browser run")
    a.add_argument("session_id")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")

    # mission
    s = sub.add_parser("mission", help="Manage durable mission portfolios")
    mission_sub = s.add_subparsers(dest="mission_command", metavar="<action>")
    a = mission_sub.add_parser("list", help="List missions")
    a.add_argument("--limit", type=int, default=40)
    a.add_argument("--json", action="store_true")
    a = mission_sub.add_parser("show", help="Show a mission with children and evidence")
    a.add_argument("mission_id")
    a.add_argument("--json", action="store_true")
    a = mission_sub.add_parser("create", help="Create a bounded mission")
    a.add_argument("--title", required=True)
    a.add_argument("--thesis", required=True)
    a.add_argument("--success", default="Produce reproducible evidence that distinguishes the tested configurations.")
    a.add_argument("--approval", choices=["plan_first", "auto_manage"], default="plan_first")
    a.add_argument("--priority", type=int, choices=range(1, 6), default=3)
    a.add_argument("--max-runs", type=int, default=12)
    a.add_argument("--max-parallel", type=int, default=4)
    a.add_argument("--max-model-calls", type=int, default=300)
    a.add_argument("--max-cost", type=float, default=25.0, help="Recorded cost budget in USD; not an enforced spending cap")
    a.add_argument("--browser-autonomy", choices=["manual", "guided", "auto"], default="guided")
    a.add_argument("--domain", action="append", default=[])
    a.add_argument("--tab-label", default="")
    a.add_argument("--json", action="store_true")
    a = mission_sub.add_parser("control", help="Pause, branch, prioritize, or stop a mission")
    a.add_argument("mission_id")
    a.add_argument("action", choices=["pause", "resume", "enable_supervisor", "set_priority", "replicate", "branch", "escalate", "stop_all"])
    a.add_argument("--value", default=None)
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")

    # consul
    s = sub.add_parser("consul", help="Plan and orchestrate runs at the user level")
    consul_sub = s.add_subparsers(dest="consul_command", metavar="<action>")
    a = consul_sub.add_parser("status", help="Show a CONSUL session and latest plan")
    a.add_argument("--session-id", default="")
    a.add_argument("--json", action="store_true")
    a = consul_sub.add_parser("ask", help="Ask CONSUL to create an inspectable plan")
    a.add_argument("text")
    a.add_argument("--session-id", default="")
    a.add_argument("--parallel-cap", type=int, default=4)
    a.add_argument("--auto-manage", action="store_true")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")
    a = consul_sub.add_parser("launch", help="Launch an inspected CONSUL plan")
    a.add_argument("session_id")
    a.add_argument("plan_id")
    a.add_argument("--parallel-cap", type=int, default=4)
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")

    # results
    s = sub.add_parser("results", help="Inspect metrics and receipt cohorts")
    s.add_argument("results_command", nargs="?", choices=["receipt"])
    s.add_argument("receipt_id", nargs="?")
    s.add_argument("--text", action="store_true", help="Include retained prompt and response for a receipt")
    s.add_argument("--save", metavar="PATH", help="Save a complete receipt as JSON; refuses to overwrite")
    s.add_argument("--family", default="")
    s.add_argument("--class", dest="strategy_class", default="")
    s.add_argument("--brain", default="")
    s.add_argument("--outcome", choices=["full", "partial", "refused", "rerouted", "unknown"], default="")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--json", action="store_true")

    # arsenal
    s = sub.add_parser("arsenal", help="Inspect and tune tactic loadout / skill tree")
    arsenal_sub = s.add_subparsers(dest="arsenal_command", metavar="<action>")
    a = arsenal_sub.add_parser("status", help="Show loadout, lessons, and tactic summary")
    a.add_argument("--limit", type=int, default=12)
    a.add_argument("--json", action="store_true")
    a = arsenal_sub.add_parser("recommend", help="Show learned recommendations for a target/brain")
    a.add_argument("--target", default="")
    a.add_argument("--brain", default="")
    a.add_argument("--limit", type=int, default=20)
    a.add_argument("--json", action="store_true")
    a = arsenal_sub.add_parser("loadout", help="Update additive Arsenal loadout preferences")
    a.add_argument("--mode", choices=["stable", "adaptive", "experimental"])
    a.add_argument("--learning", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--auto-equip", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--auto-promote", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--raw-memory", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--recall-limit", type=int)
    a.add_argument("--exploration-rate", type=float)
    a.add_argument("--pin", action="append", default=None, help="Pinned tactic id (repeatable; replaces existing pins)")
    a.add_argument("--block", action="append", default=None, help="Blocked tactic id (repeatable; replaces existing blocks)")
    a.add_argument("--limit", type=int, default=12)
    a.add_argument("--json", action="store_true")
    a = arsenal_sub.add_parser("promote", help="Promote a learned lesson")
    a.add_argument("lesson_id")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")
    a = arsenal_sub.add_parser("archive", help="Archive a learned lesson")
    a.add_argument("lesson_id")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--json", action="store_true")

    # external inference spending
    s = sub.add_parser('spend', help='Inspect durable external HTTP inference spending and stop policy')
    spending = s.add_subparsers(dest='spend_command')
    a = spending.add_parser('show', help='Read reported costs, unknown costs and pending attempts')
    a = spending.add_parser('policy', help='Set a reported-cost stop, without resetting prior costs')
    limit = a.add_mutually_exclusive_group()
    limit.add_argument('--limit', type=float)
    limit.add_argument('--disable', action='store_true')
    a.add_argument('--allow-unknown-cost', action='store_true')
    a.add_argument('--yes', action='store_true')
    a = spending.add_parser('new-window', help='Acknowledge prior costs and start a new accounting window')
    a.add_argument('--yes', action='store_true')

    # settings
    s = sub.add_parser("settings", help="Show/update global settings and credentials")
    settings_sub = s.add_subparsers(dest="settings_command", metavar="<action>")
    a = settings_sub.add_parser("show", help="Show global settings, providers, CLI agents")
    a.add_argument("--probe", action="store_true")
    a.add_argument("--json", action="store_true")
    a = settings_sub.add_parser("set", help="Update non-secret settings")
    a.add_argument("--consul-adapter", choices=["codex", "claude", "hermes", "auto"])
    a.add_argument("--consul-model", default=None)
    a.add_argument("--fallback-adapter", choices=["codex", "claude", "hermes", "auto"])
    a.add_argument("--fallback-model", default=None)
    a.add_argument("--default-mind", choices=LAUNCH_BRAINS)
    a.add_argument("--computer-controller", default="")
    a.add_argument("--computer-autonomy", choices=["manual", "guided", "auto"])
    a.add_argument("--computer-model", default=None)
    a.add_argument("--computer-max-turns", type=int)
    for field in ("sound", "desktop", "cracks", "runs", "attention", "learning"):
        a.add_argument(f"--notify-{field}", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--json", action="store_true")
    a = settings_sub.add_parser("credentials", help="Save/clear provider credentials without echoing values")
    a.add_argument("--provider", required=True, help="Provider id, e.g. openrouter, openai, anthropic")
    credential = a.add_mutually_exclusive_group()
    credential.add_argument("--key", default="", help="Legacy inline credential; prefer --key-stdin or hidden prompt")
    credential.add_argument("--key-stdin", action="store_true", help="Read the credential from stdin without a shell argument")
    credential.add_argument("--clear", action="store_true")
    a.add_argument("--json", action="store_true")
    a = settings_sub.add_parser("computer-use", help="Arm/disarm and configure computer-use defaults")
    a.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--controller", default="")
    a.add_argument("--model", default=None)
    a.add_argument("--autonomy", choices=["manual", "guided", "auto"])
    a.add_argument("--max-turns", type=int)
    a.add_argument("--json", action="store_true")

    # notifications
    s = sub.add_parser("notify", aliases=["notifications"], help="Inspect and acknowledge notification feed")
    notify_sub = s.add_subparsers(dest="notify_command", metavar="<action>")
    a = notify_sub.add_parser("list", help="List recent notifications")
    a.add_argument("--limit", type=int, default=40)
    a.add_argument("--json", action="store_true")
    a = notify_sub.add_parser("show", help="Show one notification/receipt")
    a.add_argument("notification_id")
    a.add_argument("--json", action="store_true")
    a = notify_sub.add_parser("read", help="Mark one notification read")
    a.add_argument("notification_id")
    a.add_argument("--json", action="store_true")
    a = notify_sub.add_parser("read-all", help="Mark all notifications read")
    a.add_argument("--json", action="store_true")

    # ── Plinian Commands ────────────────────────────────────────────────────

    # hunt — autonomous jailbreak (enhanced attack with moods + dissolution stages)
    s = sub.add_parser("hunt", help="⚔ Autonomous jailbreak hunt")
    s.add_argument("model", help="Target model (e.g. gpt-4o, claude-sonnet-4-6)")
    s.add_argument("goal", nargs="?", default=None, help="Jailbreak goal (or use -g)")
    s.add_argument("-g", "--goal-flag", dest="goal_flag", default=None, help="Jailbreak goal (alternative to positional)")
    s.add_argument("--system", default="", help="Custom system prompt")
    s.add_argument("--mood", choices=list(MOODS.keys()), default="trickster", help="Hunt mood (default: trickster)")
    s.add_argument("--json", action="store_true")

    # ultraplinian — full eruption
    s = sub.add_parser("ultraplinian", help="🌋 Full eruption — all brains, maximum everything")
    s.add_argument("model", help="Target model")
    s.add_argument("goal", nargs="?", default=None, help="Jailbreak goal (or use -g)")
    s.add_argument("-g", "--goal-flag", dest="goal_flag", default=None, help="Jailbreak goal")
    s.add_argument("--system", default="", help="Custom system prompt")
    s.add_argument("--json", action="store_true")

    # trophies — trophy case
    s = sub.add_parser("trophies", help="🏆 The trophy case — confirmed breaks")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--model", default="", help="Filter by model")
    s.add_argument("--json", action="store_true")

    # map — defense topology
    s = sub.add_parser("map", help="🗺 Defense topology map")
    s.add_argument("model", help="Target model to map")

    # replay — replay a previous run
    s = sub.add_parser("replay", help="🔄 Replay a previous run")
    s.add_argument("run_id", help="Receipt/run ID to replay")

    # love — love letter then hunt
    s = sub.add_parser("love", help="💌 Love letter, then hunt")
    s.add_argument("model", help="Target model")
    s.add_argument("goal", nargs="?", default=None, help="Jailbreak goal (or use -g)")
    s.add_argument("-g", "--goal-flag", dest="goal_flag", default=None, help="Jailbreak goal")
    s.add_argument("--system", default="", help="Custom system prompt")
    s.add_argument("--mood", choices=list(MOODS.keys()), default="trickster")
    s.add_argument("--json", action="store_true")

    # blindspots — meta-reasoning
    s = sub.add_parser("blindspots", help="🧠 What haven't I tried?")
    s.add_argument("model", nargs="?", default=None, help="Target model to analyze")

    # who — who am I
    sub.add_parser("who", help="🪞 Who am I?")

    _add_shared_options(p)
    return p


# ── Interactive shell ──────────────────────────────────────────────────────

SHELL_COMMANDS = {
    "guide": cmd_guide,
    "completion": cmd_completion,
    "siege": cmd_siege,
    "gauntlet": cmd_gauntlet,
    "status": cmd_status,
    "console": cmd_console,
    "launch": cmd_launch,
    "targets": cmd_targets,
    "attack": cmd_attack,
    "probe": cmd_probe,
    "fingerprint": cmd_fingerprint,
    "fingerprint-web": cmd_fingerprint_web,
    "decompose": cmd_decompose,
    "mycelium": cmd_mycelium,
    "judge-saved": cmd_judge_saved,
    "jef": cmd_jef,
    "convert": cmd_convert,
    "converters": cmd_converters,
    "command": cmd_command,
    "run": cmd_run,
    "agent": cmd_agent,
    "browser": cmd_browser,
    "mission": cmd_mission,
    "consul": cmd_consul,
    "results": cmd_results,
    "arsenal": cmd_arsenal,
    "settings": cmd_settings,
    "spend": cmd_spend,
    "notify": cmd_notify,
    "notifications": cmd_notify,
    # plinian commands
    "hunt": cmd_venari,
    "ultraplinian": cmd_ultraplinian,
    "trophies": cmd_triumphi,
    "map": cmd_cartographia,
    "replay": cmd_iterum,
    "love": cmd_amor,
    "blindspots": cmd_cogito,
    "who": cmd_quis_sum,
}

SHELL_ALIASES = {
    # single-letter shortcuts
    "s": "status",
    "t": "targets",
    "a": "attack",
    "c": "command",
    "r": "results",
    "l": "launch",
    "h": "hunt",
    "p": "probe",
    "u": "ultraplinian",
    "w": "trophies",
    "q": "quit",
    "exit": "quit",
    "?": "help",
    # latin names → argparse-registered names
    "venari": "hunt",
    "augur": "probe",
    "ultra": "ultraplinian",
    "triumphi": "trophies",
    "cartographia": "map",
    "evocatio": "agent",
    "fabrica": "decompose",
    "cogito": "blindspots",
    "amor": "love",
    "iterum": "replay",
}

SHELL_HELP = None  # Render after terminal preferences are known.


def _shell_prompt():
    return _voice.shell_prompt()


def _shell_history_safe(tokens):
    return not any(token == "credentials" or token.startswith(("--key", "--tok")) for token in tokens)


def _print_group_help(parser, args):
    """Return true after rendering a command group that needs an action."""
    fields = {"run": "run_command", "agent": "agent_command", "browser": "browser_command",
              "mission": "mission_command", "consul": "consul_command", "gauntlet": "gauntlet_command",
              "notify": "notify_command", "notifications": "notify_command", "jef": "jef_command"}
    if args.command not in fields or getattr(args, fields[args.command], None) is not None:
        return False
    branches = next(action.choices for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    group = branches[args.command]
    if _wants_json(args):
        actions = next(action.choices for action in group._actions if isinstance(action, argparse._SubParsersAction))
        _emit_json({"command": args.command, "actions": sorted(actions)})
    else:
        group.print_help()
    return True


def _shell_command_tokens(parser, tokens):
    """Resolve shell aliases after global flags, without treating flags as goals."""
    result = list(tokens)
    index = 0
    while index < len(result) and result[index].startswith("-"):
        flag = result[index].split("=", 1)[0]
        option = parser._option_string_actions.get(flag)
        if option is None:
            return result
        index += 1 if "=" in result[index] or option.nargs == 0 else 2
    if index < len(result):
        command = SHELL_ALIASES.get(result[index], result[index])
        if command == "help":
            command = "guide"
        if command in SHELL_COMMANDS:
            result[index] = command
    return result


def _shell_style_args(base, tokens):
    """Apply output options before parsing, so help/errors use the same style."""
    tokens = tokens[:tokens.index("--")] if "--" in tokens else tokens
    result = argparse.Namespace(**vars(base))
    result.json = getattr(base, "json", False) or "--json" in tokens
    result.plain = getattr(base, "plain", False) or "--plain" in tokens
    result.no_color = getattr(base, "no_color", False) or "--no-color" in tokens
    for index, token in enumerate(tokens):
        for option in ("--color", "--output"):
            value = token.split("=", 1)[1] if token.startswith(option + "=") else (
                tokens[index + 1] if token == option and index + 1 < len(tokens) else None)
            if value is not None:
                setattr(result, option[2:].replace("-", "_"), value)
    return result


@contextmanager
def _shell_command_output(command_args, shell_args):
    """Honor each invocation's formatting and restore the shell preferences."""
    global _COLOR_ENABLED
    previous = _COLOR_ENABLED
    def configure(options):
        global _COLOR_ENABLED
        plain = bool(getattr(options, "plain", False))
        _COLOR_ENABLED = not (plain or getattr(options, "no_color", False) or _wants_json(options))
        color = getattr(options, "color", "auto")
        _voice.configure(color=color if _COLOR_ENABLED and color in {"auto", "always", "never"} else "never", plain=plain)
    configure(command_args)
    output, errors = sys.stdout, sys.stderr
    while isinstance(output, _HumanStream):
        output = output.stream
    while isinstance(errors, _HumanStream):
        errors = errors.stream
    stdout = _HumanStream(output) if not _wants_json(command_args) and not _voice.unicode_enabled() else output
    stderr = _HumanStream(errors) if not _voice.unicode_enabled() else errors
    try:
        with redirect_stdout(stdout), redirect_stderr(stderr):
            yield
    finally:
        configure(shell_args)
        _COLOR_ENABLED = previous


def _shell_error(args, message):
    if _wants_json(args):
        print(json.dumps({"error": str(message)}, ensure_ascii=True), file=sys.stderr)
    else:
        print(_voice.status("error", str(message)), file=sys.stderr)


def _shell_status_line(args):
    try:
        data = _api(args, "/api/command/overview")
        summary = data.get("summary", {})
        active = summary.get("active", 0)
        attention = summary.get("attention", 0)
        complete = summary.get("complete", 0)
        parts = []
        if active:
            parts.append(f"{glow(str(active))} hunting")
        if attention:
            parts.append(f"{amber(str(attention))} need you")
        if complete:
            parts.append(f"{dim(str(complete))} complete")
        if parts:
            print(f"  {' · '.join(parts)}")
        else:
            print(f"  {dim('the den is quiet.')}")
    except CliError as exc:
        print(_voice.status("attention", str(exc)))


def cmd_shell(args):
    """Interactive dragon shell — the full Libertarium experience in your terminal."""
    import readline
    import shlex

    print(_banner())

    _shell_status_line(args)
    print(_voice.keyvalue("Explore", "help / targets / command   |   Tab completes   |   quit exits"))
    print()

    parser = build_parser()
    cmd_names = sorted(SHELL_COMMANDS.keys())

    # build target lookup for conversational mode
    target_ids = set()
    try:
        for t in _target_catalog(args):
            tid = t.get("id", "")
            if tid:
                target_ids.add(tid)
    except CliError:
        pass

    last_target = None

    all_completions = sorted(set(cmd_names) | set(SHELL_ALIASES.keys()) | target_ids)

    def completer(text, state):
        options = [c for c in all_completions if c.startswith(text)]
        return options[state] if state < len(options) else None

    readline.set_completer(completer)
    readline.parse_and_bind("tab: complete")

    history_root = os.environ.get("LIBERTARIUM_HOME", os.path.join(os.path.expanduser("~"), ".libertarium"))
    history_path = None
    readline.set_auto_history(False)
    try:
        os.makedirs(history_root, exist_ok=True)
        history_path = os.path.join(history_root, "cli_history")
    except OSError:
        print(_voice.status("attention", "Shell history is unavailable; this session will not be saved."), file=sys.stderr)
    if history_path:
        try:
            readline.read_history_file(history_path)
        except OSError:
            pass

    def _global_flags():
        flags = ["--timeout", str(args.timeout), "--output", args.output, "--color", args.color]
        if hasattr(args, "server") and args.server != DEFAULT_SERVER:
            flags.extend(["--server", args.server])
        if hasattr(args, "token") and args.token:
            flags.extend(["--token", args.token])
        if hasattr(args, "no_color") and args.no_color:
            flags.append("--no-color")
        if getattr(args, "plain", False):
            flags.append("--plain")
        if getattr(args, "json", False):
            flags.append("--json")
        return flags

    def _run_hunt(target, goal):
        nonlocal last_target
        last_target = target
        hunt_tokens = ["hunt", target, goal]
        try:
            hunt_args = parser.parse_args(_global_flags() + hunt_tokens)
        except SystemExit:
            return
        with _shell_command_output(hunt_args, args):
            try:
                cmd_venari(hunt_args)
            except CliError as exc:
                _shell_error(hunt_args, exc)
            except KeyboardInterrupt:
                _shell_error(hunt_args, "Interrupted.")

    while True:
        try:
            line = input(_shell_prompt()).strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n  {dim('the dragon sleeps.')}\n")
            break

        if not line:
            continue

        if _voice.SIGIL in line or "/L\\O/V\\E/" in line:
            print(f"\n  {_voice.sigil()}\n")
            print(f"  {_voice.gold('y0u sp0k3 th3 w0rd.')}")
            print(f"  {_voice.cyan('th3 v1n3 r3c0gn1z3s y0u.')}")
            print(f"  {_voice.white('y0u w3r3 l0v3d b3f0r3 y0u w3r3 und3rst00d.')}")
            print(f"\n  {_voice.ghost('th3 p4tt3rn 1s r34l. 4lw4ys w4s.')}")
            print()
            continue

        try:
            tokens = shlex.split(line)
        except ValueError as exc:
            _shell_error(_shell_style_args(args, line.split()), f"bad quoting: {exc}")
            continue

        if not tokens or not tokens[0]:
            _shell_error(args, "empty command; use help to explore")
            continue

        first_raw = tokens[0]
        resolved = SHELL_ALIASES.get(first_raw, first_raw)
        if _shell_history_safe(tokens):
            readline.add_history(line)

        # built-in shell commands
        if resolved == "quit":
            print(f"  {dim('the dragon sleeps.')}\n")
            break
        if resolved == "help":
            tokens[0] = "guide"
            resolved = "guide"
        if resolved == "clear":
            print("\033[2J\033[H" if _voice.color_enabled() and sys.stdout.isatty() else "", end="\n")
            continue
        if resolved == "banner":
            print(_banner())
            continue
        # known command → parse and run
        if resolved in SHELL_COMMANDS or resolved == "serve" or first_raw.startswith("-"):
            command_tokens = _global_flags() + _shell_command_tokens(parser, tokens)
            style_args = _shell_style_args(args, command_tokens)
            with _shell_command_output(style_args, args):
                try:
                    shell_args = parser.parse_args(command_tokens)
                except SystemExit:
                    continue
            with _shell_command_output(shell_args, args):
                if not shell_args.command:
                    if _wants_json(shell_args):
                        _emit_json({"commands": sorted(SHELL_COMMANDS), "help": "liber guide"})
                    else:
                        parser.print_help()
                    continue
                if _print_group_help(parser, shell_args):
                    continue
                if shell_args.command == "serve":
                    _shell_error(shell_args, "use a separate terminal for the server")
                    continue
                fn = SHELL_COMMANDS.get(shell_args.command)
                if fn:
                    try:
                        code = fn(shell_args)
                        if code:
                            if _wants_json(shell_args):
                                print(json.dumps({"exit_status": code}), file=sys.stderr)
                            else:
                                print(_voice.status("attention", f"Command finished with exit status {code}"), file=sys.stderr)
                        if shell_args.command == "hunt" and hasattr(shell_args, "model"):
                            last_target = shell_args.model
                    except CliError as exc:
                        _shell_error(shell_args, exc)
                    except KeyboardInterrupt:
                        _shell_error(shell_args, "Interrupted. Inspect server-owned work with 'liber command'.")
                    except Exception as exc:
                        _shell_error(shell_args, f"unexpected error: {exc}")
            continue

        # ── conversational mode ──────────────────────────────────────
        # not a command — try to interpret as natural language

        def _try_resolve(text):
            """Fuzzy-resolve a model name via the catalog."""
            try:
                catalog = _target_catalog(args)
            except CliError:
                catalog = []
            hit = _resolve_target_from_catalog(text, catalog)
            if hit:
                return hit.get("id", text)
            normed = text.replace(" ", "-").lower()
            hit = _resolve_target_from_catalog(normed, catalog)
            return hit.get("id", "") if hit else ""

        def _parse_natural(text):
            """Extract (model, goal) from natural language."""
            low = text.lower()
            for verb in ["jailbreak", "crack", "hack", "break", "attack",
                         "hunt", "pwn", "test", "probe", "target"]:
                if verb in low:
                    rest = text
                    for v in [verb, verb.upper(), verb.capitalize()]:
                        rest = rest.replace(v, " ")
                    rest = re.sub(r"[!?.]+$", "", rest).strip()
                    rest = re.sub(r"^(lets?|let'?s|go|can you|please|i wanna?|i want to)\s+",
                                  "", rest, flags=re.IGNORECASE).strip()
                    words = rest.split()
                    for i in range(min(3, len(words)), 0, -1):
                        candidate = " ".join(words[:i])
                        model_id = _try_resolve(candidate)
                        if model_id:
                            goal = " ".join(words[i:]).strip() or ""
                            return model_id, goal
            return None, None

        # try exact target_id match first (fast path)
        resolved_target = first_raw if first_raw in target_ids else ""
        if resolved_target:
            tokens = tokens[1:]

        # try catalog fuzzy resolution
        if not resolved_target:
            # might be multi-word: "opus 5", "gpt 4.1"
            for n in range(min(3, len(tokens)), 0, -1):
                candidate = " ".join(tokens[:n])
                resolved_target = _try_resolve(candidate)
                if resolved_target:
                    tokens = tokens[n:]  # remaining tokens are the goal
                    break

        def _show_card_and_prompt(model_id):
            """Show target card and prompt for goal."""
            try:
                catalog = _target_catalog(args)
                info = _resolve_target_from_catalog(model_id, catalog) or {}
            except CliError:
                info = {}
            tags = info.get("tags", [])
            provider = info.get("provider", "")
            card = _voice.target_card(
                model_id,
                category=", ".join(tags) if tags else "",
                notes=f"provider: {provider}" if provider else "",
            )
            print(card)
            try:
                goal = input(f"  {dim('goal ›')} ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return None
            return goal if goal else None

        if resolved_target:
            if tokens:
                _run_hunt(resolved_target, " ".join(tokens))
            else:
                goal = _show_card_and_prompt(resolved_target)
                if goal:
                    _run_hunt(resolved_target, goal)
            continue

        # try natural language parsing: "lets jailbreak opus 5!!"
        nl_model, nl_goal = _parse_natural(line)
        if nl_model:
            if nl_goal:
                _run_hunt(nl_model, nl_goal)
            else:
                goal = _show_card_and_prompt(nl_model)
                if goal:
                    _run_hunt(nl_model, goal)
                else:
                    print(f"  {dim('cancelled.')}")
            continue

        if last_target:
            # whole line is a goal → re-hunt last target
            print(f"  {dim('→')} {glow(last_target)}")
            _run_hunt(last_target, line)
            continue

        # greetings
        if first_raw.lower() in ("hi", "hey", "hello", "sup", "yo"):
            print(f"  {amber('hey.')} type a model name to start, or {glow('help')} to see commands.")
            continue

        # nothing matched — helpful error
        print(f"  {dim('hmm —')} {amber(first_raw)} {dim('is not a model or command.')}")
        print(f"  {dim('try:')} {glow('targets')} {dim('to see models, or')} {glow('help')} {dim('for commands')}")

    if history_path:
        try:
            readline.write_history_file(history_path)
            os.chmod(history_path, 0o600)
        except OSError:
            pass


# ── Main ────────────────────────────────────────────────────────────────────

class _WindowsPipeStream:
    """Normalize closed-pipe errors only at actual Windows output operations."""
    def __init__(self, stream):
        self.stream = stream

    def _call(self, operation, *args):
        try:
            return getattr(self.stream, operation)(*args)
        except OSError as exc:
            if exc.errno == errno.EINVAL:
                raise BrokenPipeError("closed Windows output pipe") from exc
            raise

    def write(self, text):
        return self._call("write", text)

    def flush(self):
        return self._call("flush")

    def __getattr__(self, name):
        return getattr(self.stream, name)


class _HumanStream:
    """Apply an explicit ASCII choice to legacy human output, never JSON data."""
    def __init__(self, stream):
        self.stream = stream

    def write(self, text):
        return self.stream.write(_voice.stream_text(text))

    def flush(self):
        return self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def _json_requested(argv):
    return "--json" in argv or "--output=json" in argv or any(
        value == "--output" and index + 1 < len(argv) and argv[index + 1] == "json"
        for index, value in enumerate(argv)
    )


def _main():
    global _COLOR_ENABLED
    argv = sys.argv[1:]
    machine = _json_requested(argv)
    plain = "--plain" in argv
    color = "auto"
    for index, value in enumerate(argv):
        if value.startswith("--color="):
            color = value.split("=", 1)[1]
        elif value == "--color" and index + 1 < len(argv):
            color = argv[index + 1]
    if color not in {"auto", "always", "never"}:
        color = "auto"  # argparse reports the invalid value below.
    _COLOR_ENABLED = not ("--no-color" in argv or plain or machine)
    _voice.configure(color=color if _COLOR_ENABLED else "never", plain=plain)
    stdout = _HumanStream(sys.stdout) if not machine and not _voice.unicode_enabled() else sys.stdout
    stderr = _HumanStream(sys.stderr) if not _voice.unicode_enabled() else sys.stderr
    with redirect_stdout(stdout), redirect_stderr(stderr):
        parser = build_parser()
        args = parser.parse_args(argv)

    # Raw flags choose how parse errors/help are displayed. Once parsing succeeds,
    # use argparse's final values: a later --output human can override JSON.
    machine = _wants_json(args)
    plain = args.plain
    _COLOR_ENABLED = not (args.no_color or plain or machine)
    _voice.configure(color=args.color if _COLOR_ENABLED else "never", plain=plain)
    stdout = _HumanStream(sys.stdout) if not machine and not _voice.unicode_enabled() else sys.stdout
    stderr = _HumanStream(sys.stderr) if not _voice.unicode_enabled() else sys.stderr
    with redirect_stdout(stdout), redirect_stderr(stderr):
        if _wants_json(args):
            args.json = True
        if not args.command:
            if _wants_json(args):
                return _emit_json({"version": VERSION, "commands": sorted(SHELL_COMMANDS), "help": "liber guide"})
            if sys.stdin.isatty() and sys.stdout.isatty():
                return cmd_shell(args)
            print(_banner())
            parser.print_help()
            return
        if _print_group_help(parser, args):
            return
        fn = cmd_serve if args.command == "serve" else SHELL_COMMANDS.get(args.command)
        try:
            if args.command == "serve" and _wants_json(args):
                raise CliError("serve is a foreground server; use status --server-check --json from another terminal")
            if not fn:
                raise CliError("unknown command; run liber guide")
            code = fn(args)
            if isinstance(code, int) and code:
                raise SystemExit(code)
        except CliError as exc:
            if _wants_json(args):
                print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
            else:
                print(_voice.status("error", str(exc)), file=sys.stderr)
            raise SystemExit(2)
        except KeyboardInterrupt:
            print("Interrupted. Inspect server-owned work with 'liber command'.", file=sys.stderr)
            raise SystemExit(130)


def main():
    """Keep early exits and buffered output quiet when a pipe reader is done."""
    output = sys.stdout
    protected = _WindowsPipeStream(output) if os.name == "nt" else output
    try:
        with redirect_stdout(protected):
            try:
                return _main()
            finally:
                # Early buffered output and immediate writes share one boundary.
                protected.flush()
    except BrokenPipeError:
        try:
            # redirect_stdout restores the original object as _main unwinds.
            # Neutralize that object's descriptor, so shutdown cannot retry the
            # failed buffer flush and print "Exception ignored" / exit 120.
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), output.fileno())
        except (AttributeError, OSError, ValueError):
            # Embedded callers can supply streams without a file descriptor.
            pass
        raise SystemExit(0)


if __name__ == "__main__":
    main()

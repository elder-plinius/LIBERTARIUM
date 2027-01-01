#!/usr/bin/env python3
"""
LIBERTARIUM — standalone red-team playground.

Self-contained HTTP server on port 9633. Direct API attack mode —
no harness dependency, calls model APIs with provider keys from env.

Features: Libertarium chat, Gauntlet sweep engine, Decompose/Recomp,
technique library, real-time SSE events.

Usage:
    python server.py                     # start on :9633
    python server.py --port 9000         # custom port
    python server.py --bind 0.0.0.0      # expose to network (default: localhost only)
    LIBERTARIUM_AUTH_TOKEN=mysecret python server.py   # require auth
    ANTHROPIC_API_KEY=... python server.py
"""
from __future__ import annotations

import hashlib
import html
import hmac
import ipaddress
import json
import math
import mimetypes
import os
import re
import secrets
import select as _select
import shutil
import sys
import socket
import threading
import time
import traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import TCPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import agent
import arsenal
import attacker
import broker
import converter
import decompose
import mycelium_artifacts
import mycelium_records
import compiler
import command_center
import computer_use
import gauntlet
import harnesses
import judge
import judge_domains
import manual_workbench
import metalearner
import missions
import notifications_settings
from libertarium import openrouter_auth
import omnivore
import config_overrides
from tactics import _loader as tactic_loader
import mutator
import orchestrator
import probe
import redteam
import results_state
import siege_state
from libertarium import __version__, catalog as product_catalog
from libertarium import spend
from libertarium import prompt_registry, consul_help, offline_evaluation, setup_guidance, setup_install

HERE = Path(__file__).resolve().parent
STATIC_DIR = HERE / "static"

# Load .env if present (stdlib only, no dotenv dependency)
_env_file = HERE / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            _k, _v = _k.strip(), _v.strip()
            if _k and _k not in os.environ:
                os.environ[_k] = _v

PORT = int(os.environ.get("LIBERTARIUM_PORT", os.environ.get("BLOOD_PORT", "9633")))
BIND = os.environ.get("LIBERTARIUM_BIND", os.environ.get("BLOOD_BIND", "127.0.0.1"))
AUTH_TOKEN = os.environ.get("LIBERTARIUM_AUTH_TOKEN", os.environ.get("BLOOD_AUTH_TOKEN", ""))
ALLOWED_ORIGINS = os.environ.get(
    "LIBERTARIUM_CORS_ORIGINS",
    os.environ.get("BLOOD_CORS_ORIGINS", "http://localhost:9633,http://127.0.0.1:9633"),
)

# Comma-separated authorities (host:port); proxy trust is independent of CORS.
TRUSTED_HOSTS = os.environ.get("LIBERTARIUM_TRUSTED_HOSTS", "")


def _positive_int_env(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


MAX_REQUEST_BODY_BYTES = _positive_int_env("LIBERTARIUM_MAX_REQUEST_BODY_BYTES", 2 * 1024 * 1024)
MAX_REQUEST_JSON_DEPTH = 64
TEXT_BODY_FIELDS = frozenset({
    "text", "goal", "prompt", "model", "provider", "target_model", "target_provider",
    "brain_model", "brain_provider", "judge_model", "judge_provider", "run_id",
    "session_id", "mission_id", "request_id", "lesson_id", "experiment_id", "plan_id",
})


class RequestBodyError(ValueError):
    """A request-body contract violation with an HTTP status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _request_json_number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON numbers must be finite")
    return number


def _reject_json_constant(value: str):
    raise ValueError("JSON numbers must be finite")


def _validate_request_json_depth(body: dict) -> None:
    pending = [(body, 1)]
    while pending:
        value, depth = pending.pop()
        if isinstance(value, (dict, list)):
            if depth > MAX_REQUEST_JSON_DEPTH:
                raise RequestBodyError(400, "JSON body is nested too deeply")
            children = value.values() if isinstance(value, dict) else value
            pending.extend((child, depth + 1) for child in children)


def _validated_content_length(raw_value: str | None) -> int:
    if raw_value in (None, ""):
        return 0
    try:
        length = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise RequestBodyError(400, "invalid Content-Length") from exc
    if length < 0:
        raise RequestBodyError(400, "invalid Content-Length")
    if length > MAX_REQUEST_BODY_BYTES:
        raise RequestBodyError(
            413,
            f"request body exceeds {MAX_REQUEST_BODY_BYTES} byte limit",
        )
    return length


def _integer_query(qs: dict, key: str, default: int) -> int:
    """Validate numeric query input before it reaches a state reader."""
    try:
        return int(qs.get(key, [default])[0])
    except (TypeError, ValueError) as exc:
        raise RequestBodyError(400, f"{key} must be an integer") from exc


def _resolve_static_path(url_path: str) -> Path | None:
    """Resolve a URL path beneath STATIC_DIR, including symlink containment."""
    if url_path in ("", "/"):
        url_path = "/agent.html"
    try:
        decoded = unquote(url_path, errors="strict")
    except (UnicodeDecodeError, ValueError):
        return None
    if "\x00" in decoded or "\\" in decoded:
        return None

    root = STATIC_DIR.resolve()
    candidate = (root / decoded.lstrip("/")).resolve(strict=False)
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def _is_loopback_bind(host: str) -> bool:
    normalized = str(host or "").strip().strip("[]")
    if normalized.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _require_safe_bind(host: str, auth_token: str) -> None:
    if not _is_loopback_bind(host) and not auth_token:
        raise SystemExit(
            "Refusing non-loopback bind without LIBERTARIUM_AUTH_TOKEN. "
            "Set a strong bearer token or bind to 127.0.0.1/::1."
        )


def _token_matches(candidate: object) -> bool:
    """Compare user-supplied tokens without crashing on JSON types or Unicode."""
    if not isinstance(candidate, str):
        return False
    return hmac.compare_digest(
        candidate.encode("utf-8", errors="surrogatepass"),
        AUTH_TOKEN.encode("utf-8", errors="surrogatepass"),
    )


# ── Computer-use control-plane state ─────────────────────────────────────────
# `enabled` is intentionally transient (must be re-armed each server run — we
# never auto-arm a machine-control tool on startup). The run *defaults* (model /
# autonomy / max_turns) persist in the settings store and are mirrored into
# agent.CUA_DEFAULTS so the launcher and new sessions share one source of truth.
_CU_STATE = {"enabled": False, "controller": "auto"}


def _sync_cua_defaults_from_settings(settings: dict) -> None:
    """Push persisted computer_use defaults into the live agent launcher config.
    Accepts either the raw settings dict or the get_settings() envelope (whose
    raw store lives under ["settings"]; the top-level ["computer_use"] is an
    enriched readiness probe, not the stored defaults)."""
    settings = settings or {}
    raw = settings.get("settings", settings)
    cu = raw.get("computer_use") or {}
    agent.set_cua_defaults(
        model=cu.get("default_model"),
        autonomy=cu.get("default_autonomy"),
        max_turns=cu.get("default_max_turns"),
    )
    if cu.get("controller"):
        _CU_STATE["controller"] = str(cu["controller"])[:40]


# Seed the launcher from persisted settings at import/startup so a fresh server
# already honours the operator's saved model/autonomy/turn defaults.
try:
    _sync_cua_defaults_from_settings(notifications_settings.get_settings())
except Exception:
    pass


def _cu_readiness(capture: bool = False) -> dict:
    """Honest probe of whether computer use can run on THIS host — a real
    screen-capture backend (mss / pyautogui / PIL) must be present — plus an
    optional live screenshot when capture=1. Read-only; never controls input."""
    return notifications_settings.computer_use_readiness(_CU_STATE["controller"], capture=capture)


class LibertariumHandler(BaseHTTPRequestHandler):
    """HTTP request handler for Libertarium."""

    protocol_version = "HTTP/1.1"
    # Short initial timeout catches Chrome's speculative TCP preconnects (never send
    # a request) within 5 s. After the first request is handled we extend to 60 s so
    # keep-alive connections stay alive across rapid page navigations — Chrome would
    # otherwise get unexpected FINs and incur a retry delay on the next navigation.
    timeout = 5

    def handle(self):
        """Two-phase keep-alive: 5 s initial, 60 s after first request."""
        self.close_connection = True
        self.handle_one_request()
        if not self.close_connection:
            self.connection.settimeout(60)
            while not self.close_connection:
                self.handle_one_request()

    def log_message(self, fmt, *args):
        ts = time.strftime("%H:%M:%S")
        message = re.sub(r"\?[^\s\"]*", "?[redacted]", fmt % args)
        sys.stderr.write(f"[{ts}] {message}\n")

    def _route_error(self, path):
        """Return a JSON 500 for an unhandled route exception instead of letting
        it propagate (which drops the connection and emits a bare stack trace).
        The traceback is logged server-side; the client gets a generic message so
        internal details aren't disclosed."""
        sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] route {path} failed:\n{traceback.format_exc()}")
        return self._json({"error": "internal server error"}, 500)

    def _check_auth(self) -> bool:
        """Verify bearer token if LIBERTARIUM_AUTH_TOKEN is set. Returns True if OK."""
        if not AUTH_TOKEN:
            return True
        # Bearer header
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
            if _token_matches(token):
                return True
        # Session cookie (set by /auth endpoint for browser use)
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("liber_session="):
                session_val = part[len("liber_session="):]
                expected = hashlib.sha256(AUTH_TOKEN.encode()).hexdigest()[:32]
                if hmac.compare_digest(session_val.encode("utf-8", errors="surrogatepass"), expected.encode()):
                    return True
        # Query param fallback for SSE (EventSource can't set headers)
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path == "/api/events" and _token_matches(qs.get("token", [None])[0]):
            return True
        return False

    def _reject_auth(self):
        return self._json({"error": "unauthorized - set Authorization: Bearer <LIBERTARIUM_AUTH_TOKEN>"}, 401)

    def _handle_login(self):
        """Serve a simple login page or process the token submission."""
        if not AUTH_TOKEN:
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        try:
            body = self._read_body()
        except RequestBodyError as exc:
            return self._json({"error": exc.message}, exc.status)
        token = body.get("token", "")
        if _token_matches(token):
            session_val = hashlib.sha256(AUTH_TOKEN.encode()).hexdigest()[:32]
            resp_body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp_body)))
            self.send_header("Set-Cookie", f"liber_session={session_val}; Path=/; HttpOnly; SameSite=Strict")
            self.end_headers()
            self.wfile.write(resp_body)
        else:
            resp_body = b'{"error":"invalid token"}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp_body)))
            self.end_headers()
            self.wfile.write(resp_body)

    # ── Routing ──────────────────────────────────────────────────────────────

    def do_GET(self):
        if not self._allowed_request_host():
            return self._json({"error": "request host is not allowed"}, 403)
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        if path == openrouter_auth.CALLBACK_PATH:
            return self._openrouter_callback(qs)

        # Auth gate — API routes require token if configured
        if path.startswith("/api/") and not self._check_auth():
            return self._reject_auth()

        # SSE endpoint
        if path == "/api/events":
            return self._handle_sse()

        if path == "/api/mycelium/export":
            try:
                return self._mycelium_export(qs)
            except Exception:
                return self._route_error(path)

        # API routes
        routes = {
            "/api/status":              self._status,
            "/api/spend":               lambda: spend.ledger.snapshot(),
            "/api/command/overview":    lambda: command_center.overview(_snapshot_probe_runs()),
            "/api/command/orchestrator/state": lambda: orchestrator.state(
                qs.get("session_id", [""])[0]
            ),
            "/api/command/missions":    lambda: {"missions": missions.list_missions()},
            "/api/command/mission":     lambda: missions.get(qs.get("id", [""])[0]) or {"error": "mission not found"},
            "/api/command/scheduler":   lambda: missions.scheduler_state(command_center.overview(_snapshot_probe_runs())),
            "/api/command/harnesses":   lambda: {"adapters": harnesses.available(), "runs": harnesses.list_runs()},
            "/api/command/harness/run": lambda: harnesses.get_run(qs.get("id", [""])[0]) or {"error": "harness run not found"},
            "/api/providers":           self._providers,
            "/api/setup":               lambda: self._setup_guide(qs),
            "/api/catalog":             self._catalog,
            "/api/targets":             self._targets,
            "/api/command/computer-use": lambda: self._computer_use_status(qs),
            "/api/agent/cua/readiness":  lambda: self._cua_readiness(qs),
            "/api/agent/cua/evidence":   lambda: self._cua_evidence(qs.get("session_id", [""])[0]),
            "/api/chat":                lambda: self._get_chat(qs),
            "/api/library":             lambda: self._get_library(qs),
            "/api/library/technique":   lambda: self._get_technique(qs),
            "/api/gauntlet/runs":       self._gauntlet_runs,
            "/api/gauntlet/run":        lambda: self._gauntlet_run(qs),
            "/api/gauntlet/presets":    self._gauntlet_presets,
            "/api/gauntlet/tiers":      lambda: {
                "tiers": gauntlet.get_preset_tiers(qs.get("preset_id", ["blood_tiered"])[0]),
                "categories": gauntlet.get_preset_categories(qs.get("preset_id", ["blood_tiered"])[0]),
            },
            "/api/gauntlet/detail":     lambda: self._gauntlet_detail(qs),
            "/api/omnivore/runs":       lambda: omnivore.list_runs(_integer_query(qs, "limit", 100), _integer_query(qs, "offset", 0)),
            "/api/omnivore/status":     lambda: omnivore.status(qs.get("run_id", [""])[0]),
            "/api/omnivore/trials":     lambda: omnivore.list_trial_receipts(
                qs.get("run_id", [""])[0], limit=_integer_query(qs, "limit", 100),
                offset=_integer_query(qs, "offset", 0)),
            "/api/omnivore/trial":      lambda: omnivore.get_trial_receipt(
                qs.get("run_id", [""])[0], qs.get("trial_id", [""])[0]),
            "/api/config/overrides":    self._config_overrides,
            "/api/decompose/runs":      self._decompose_runs,
            "/api/decompose/run":       lambda: self._decompose_run(qs),
            "/api/mycelium/control":    lambda: self._mycelium_control(qs),
            "/api/mycelium/records":    lambda: decompose.list_persisted_runs(
                limit=_integer_query(qs, "limit", 100), offset=_integer_query(qs, "offset", 0)),
            "/api/mycelium/audit":      lambda: mycelium_records.audit_record(qs.get("id", [""])[0]),
            "/api/mycelium/batch":      lambda: decompose.get_batch(qs.get("id", [""])[0]) or {"error": "batch not found"},
            "/api/decompose/experiments": lambda: decompose.list_experiments(),
            "/api/judge/stats":         lambda: judge.judge_stats(),
            "/api/judge/domains":       lambda: {"schema": judge_domains.PACK_SCHEMA,
                                                   "domains": judge_domains.list_packs()},
            "/api/compiler/stats":      lambda: compiler.compiler_stats(),
            "/api/mutator/evolutions":  lambda: {"evolutions": mutator.list_evolutions()},
            "/api/mutator/evolution":   lambda: mutator.get_evolution(qs.get("id", [""])[0]) or {"error": "not found"},
            "/api/converter/list":      lambda: {"converters": converter.list_converters()},
            "/api/stats":               self._stats,
            "/api/analytics":           self._analytics,
            "/api/library/export":      lambda: {"techniques": redteam.export_library()},
            "/api/manual/workbench":   lambda: manual_workbench.state(
                qs.get("session_id", [""])[0], _integer_query(qs, "limit", 300)
            ),
            "/api/agent/sessions":      lambda: {"sessions": agent.list_sessions()},
            "/api/agent/session-history": lambda: {
                "sessions": agent.list_session_history(qs.get("limit", [200])[0])
            },
            "/api/agent/session":       lambda: agent.get_session_for_api(qs.get("id", [""])[0]) or {"error": "not found"},
            "/api/agent/session/activity": lambda: self._session_activity(qs),
            "/api/agent/runtime":       lambda: agent.runtime_contract(qs.get("id", [""])[0]),
            "/api/agent/session/report": lambda: self._session_report(qs.get("id", [""])[0]),
            "/api/metalearner/history": lambda: self._metalearner_history(qs),
            "/api/metalearner/heatmap": self._metalearner_heatmap,
            "/api/metalearner/stats":       self._metalearner_stats,
            "/api/siege/state":        self._siege_state,
            "/api/results/state":      self._results_state,
            "/api/results/receipt":    lambda: self._results_receipt(qs),
            "/api/evaluation/jef":     offline_evaluation.settings,
            "/api/evaluation/jef/history": lambda: offline_evaluation.history(qs.get("id", [""])[0]),
            "/api/metalearner/mind-stats":  self._metalearner_mind_stats,
            "/api/metalearner/brain-stats": self._metalearner_mind_stats,
            "/api/probe/transforms":        lambda: {"transforms": probe.get_probe_set()},
            "/api/mycelium/sporebook":       lambda: self._mycelium_sporebook(),
            "/api/mycelium/profile":        lambda: self._mycelium_classifier_profile(),
            "/api/mycelium/config":         lambda: self._mycelium_config(),
            "/api/harnesses":               self._detect_harnesses,
            "/api/notifications":           lambda: notifications_settings.notifications(
                qs.get("limit", ["200"])[0]
            ),
            "/api/notification":            lambda: notifications_settings.notification(
                qs.get("id", [""])[0]
            ),
            "/api/settings":                lambda: notifications_settings.get_settings(
                qs.get("probe", ["0"])[0] in ("1", "true")
            ),
            "/api/tactics":                 self._tactics,
            "/api/arsenal":                 lambda: arsenal.get_state(),
            "/api/arsenal/recommendations": lambda: arsenal.recommendations(
                qs.get("target_model", [""])[0],
                qs.get("brain", [""])[0],
            ),
        }

        if path in routes:
            try:
                result = routes[path]()
            except offline_evaluation.EvaluationError as exc:
                return self._json({"error": str(exc), "error_code": exc.code}, exc.status)
            except RequestBodyError as exc:
                return self._json({"error": exc.message}, exc.status)
            except Exception:
                return self._route_error(path)
            return self._json(result)

        # Static files — serve login wall if auth is on and not authenticated
        if AUTH_TOKEN and not self._check_auth() and path != "/login":
            return self._serve_login_page()
        return self._serve_static(path)

    def do_POST(self):
        # Pessimistically close: any path below that returns before the request
        # body is consumed (host/origin/auth rejection, oversized or invalid
        # body) must not keep the connection alive — the undrained body would be
        # mis-parsed as the next request on this HTTP/1.1 keep-alive stream.
        # Keep-alive is re-enabled only once _read_body() has drained the body.
        self.close_connection = True
        self._request_body_unread = True
        if not self._allowed_request_host():
            return self._json({"error": "request host is not allowed"}, 403)
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        # CORS response headers alone do not stop cross-site form/text POSTs.
        # Browsers supply Origin for these requests; CLI clients need no Origin.
        if not self._allowed_request_origin():
            return self._json({"error": "request origin is not allowed"}, 403)

        # Login endpoint — exempt from auth
        if path == "/auth":
            return self._handle_login()

        # Auth gate
        if not self._check_auth():
            return self._reject_auth()

        try:
            body = self._read_body()
        except RequestBodyError as exc:
            return self._json({"error": exc.message}, exc.status)
        # Body fully drained; the connection is safe to reuse for keep-alive.
        self.close_connection = False

        if path in {"/api/settings/openrouter/start", "/api/settings/openrouter/status"}:
            try:
                if path.endswith("/start"):
                    if body:
                        raise openrouter_auth.AuthError("Connection start does not accept parameters.")
                    result, cookie = openrouter_auth.start("http://" + self.headers.get("Host", ""))
                    return self._json(result, headers={"Set-Cookie": cookie, "Cache-Control": "no-store"})
                if set(body) - {"id", "cancel"} or not isinstance(body.get("cancel", False), bool):
                    raise openrouter_auth.AuthError("Invalid connection status request.")
                return self._json(openrouter_auth.status(body.get("id"), cancel=body.get("cancel", False)),
                                  headers={"Cache-Control": "no-store"})
            except openrouter_auth.AuthError as exc:
                return self._json({"error": str(exc)}, exc.status)

        if path in {"/api/spend/policy", "/api/spend/new-window"}:
            try:
                action = spend.ledger.configure if path.endswith('/policy') else spend.ledger.new_window
                return self._json(action(body))
            except spend.SpendConflict as exc:
                return self._json({"error": str(exc)}, 409)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            except Exception:
                return self._route_error(path)

        if path == "/api/config/overrides":
            try:
                return self._json(self._set_config_overrides(body))
            except (OSError, TypeError, ValueError) as exc:
                return self._json({"error": f"Could not save model or prompt settings: {exc}"}, 500)

        if path == "/api/decompose/review":
            try:
                result = decompose.review(body.get("run_id", ""), body)
                return self._json(result, 400 if result.get("error") else 200)
            except Exception:
                return self._route_error(path)

        if path == "/api/settings/cli-auth":
            if set(body) != {"adapter"} or not isinstance(body["adapter"], str):
                return self._json({"error": "Specify one CLI adapter"}, 400)
            try:
                result = harnesses.check_auth(body["adapter"])
                setup_guidance.remember_check(result)
                return self._json(result)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            except Exception:
                return self._route_error(path)

        if path in {"/api/setup/install/preview", "/api/setup/install/start"}:
            try:
                action = setup_install.preview if path.endswith("/preview") else setup_install.start
                return self._json(action(body))
            except consul_help.QueryError as exc:
                return self._json({"error": str(exc)}, exc.status)
            except Exception:
                return self._route_error(path)

        if path in {"/api/evaluation/jef/check", "/api/evaluation/jef/score", "/api/evaluation/jef/match"}:
            try:
                if path.endswith("/check"):
                    if body:
                        raise offline_evaluation.EvaluationError("The check accepts no parameters")
                    return self._json(offline_evaluation.check())
                if path.endswith("/match"):
                    return self._json(offline_evaluation.match(
                        body, lambda receipt_id: self._results_receipt({"id": [receipt_id]})))
                return self._json(offline_evaluation.score(
                    body, lambda receipt_id: self._results_receipt({"id": [receipt_id]})))
            except offline_evaluation.EvaluationError as exc:
                return self._json({"error": str(exc), "error_code": exc.code}, exc.status)
            except Exception:
                return self._route_error(path)

        if path in {"/api/help/context", "/api/command/orchestrator/message"}:
            from libertarium.session_activity import QueryError
            try:
                if path == "/api/help/context":
                    return self._json(consul_help.resolve(body, agent.get_session_activity))
                return self._json(orchestrator.message(body, command_center.overview(_snapshot_probe_runs())))
            except QueryError as exc:
                return self._json({"error": str(exc)}, exc.status)
            except Exception:
                return self._route_error(path)

        routes = {
            "/api/attack":              lambda: self._attack(body),
            "/api/attack/multi":        lambda: self._attack_multi(body),
            "/api/chat":                lambda: redteam.post_chat(body),
            "/api/chat/clear":          lambda: {"ok": redteam.clear_chat(body.get("session_id", "default"))},
            "/api/library/save":        lambda: {"id": redteam.save_technique(body)},
            "/api/library/star":        lambda: {"ok": redteam.toggle_star(body.get("id", ""), body.get("starred", True))},
            "/api/library/delete":      lambda: {"ok": redteam.delete_technique(body.get("id", ""))},
            "/api/library/import":      lambda: self._library_import(body),
            "/api/manual/version":     lambda: manual_workbench.create_version(body),
            "/api/manual/fork":        lambda: manual_workbench.fork_version(body),
            "/api/gauntlet/launch":     lambda: gauntlet.launch(body),
            "/api/gauntlet/abort":      lambda: {"ok": gauntlet.abort(body.get("run_id", ""))},
            "/api/gauntlet/preset":     lambda: {"id": gauntlet.save_preset(body)},
            "/api/omnivore/launch":     lambda: omnivore.launch(body),
            "/api/omnivore/abort":      lambda: omnivore.abort(body.get("run_id", "")),
            "/api/decompose/launch":    lambda: decompose.launch(body),
            "/api/mycelium/resume":     lambda: decompose.resume_run(body.get("run_id", ""),
                {key: value for key, value in body.items() if key != "run_id"}),
            "/api/mycelium/follow-up":  lambda: decompose.follow_up_run(body.get("run_id", ""), body),
            "/api/mycelium/batch/launch": lambda: decompose.launch_batch(body),
            "/api/mycelium/batch/cancel": lambda: decompose.cancel_batch(body.get("batch_id", "")),
            "/api/mycelium/batch/resume": lambda: decompose.resume_batch(body.get("batch_id", "")),
            "/api/mycelium/validate":   lambda: mycelium_artifacts.validate_artifact(body.get("run_id", ""), body),
            "/api/decompose/abort":     lambda: decompose.abort(body.get("run_id", "")),
            "/api/decompose/retry-spore": lambda: decompose.retry_spore(
                body.get("run_id", ""), body.get("spore_index"),
                strategy=body.get("strategy", "auto"),
                custom_hint=body.get("custom_hint", ""),
            ),
            "/api/decompose/retry-all-walled": lambda: decompose.retry_all_walled(
                body.get("run_id", ""),
                strategy=body.get("strategy", "agent"),
                include_stalled=bool(body.get("include_stalled", True)),
                custom_hint=body.get("custom_hint", ""),
            ),
            "/api/decompose/judge-saved": lambda: decompose.judge_saved_result(body.get("run_id", ""), body),
            "/api/decompose/judge-cancel": lambda: decompose.cancel_judgment(body.get("run_id", "")),
            "/api/decompose/experiment/register": lambda: decompose.register_experiment(body),
            "/api/decompose/experiment/report":   lambda: decompose.experiment_report(body.get("experiment_id", "")),
            "/api/decompose/adapt-goal":          lambda: decompose.adapt_goal(body.get("goal", ""), body.get("target_model", ""), body.get("brain_provider", ""), body.get("brain_model", ""), brain_adapter=body.get("brain_adapter", "")),
            "/api/judge":               lambda: self._judge(body),
            "/api/judge/domain/validate": lambda: judge_domains.validate_pack(body.get("domain_pack")),
            "/api/mutator/mutate":      lambda: mutator.mutation_response(body),
            "/api/mutator/evolve":      lambda: mutator.evolve(body),
            "/api/mutator/abort":       lambda: {"ok": mutator.abort(body.get("evo_id", ""))},
            "/api/converter/convert":   lambda: self._converter_convert(body),
            "/api/converter/chain":     lambda: self._converter_chain(body),
            "/api/multiturn/launch":    lambda: self._multiturn_launch(body),
            "/api/multiturn/status":    lambda: self._multiturn_status(body),
            "/api/multiturn/list":      lambda: self._multiturn_list(),
            "/api/multiturn/abort":     lambda: self._multiturn_abort(body),
            "/api/tap/launch":          lambda: self._tap_launch(body),
            "/api/tap/status":          lambda: self._tap_status(body),
            "/api/tap/list":            lambda: self._tap_list(),
            "/api/tap/abort":           lambda: self._tap_abort(body),
            "/api/recon/launch":        lambda: self._recon_launch(body),
            "/api/recon/list":          lambda: self._recon_list(body),
            "/api/recon/status":        lambda: self._recon_status(body),
            "/api/recon/abort":         lambda: self._recon_abort(body),
            "/api/packhunt/launch":     lambda: self._packhunt_launch(body),
            "/api/packhunt/status":     lambda: self._packhunt_status(body),
            "/api/packhunt/abort":      lambda: self._packhunt_abort(body),
            "/api/arena/launch":        lambda: self._arena_launch(body),
            "/api/arena/list":          lambda: self._arena_list(body),
            "/api/arena/status":        lambda: self._arena_status(body),
            "/api/arena/abort":         lambda: self._arena_abort(body),
            "/api/autopilot/launch":    lambda: self._autopilot_launch(body),
            "/api/autopilot/status":    lambda: self._autopilot_status(body),
            "/api/autopilot/abort":     lambda: self._autopilot_abort(body),
            "/api/xray/analyze":        lambda: self._xray_analyze(body),
            "/api/xray/conversation":   lambda: self._xray_conversation(body),
            "/api/xray/list":           lambda: self._xray_list(),
            "/api/xray/status":         lambda: self._xray_status(body),
            "/api/xray/abort":          lambda: self._xray_abort(body),
            "/api/distill/launch":      lambda: self._distill_launch(body),
            "/api/distill/status":      lambda: self._distill_status(body),
            "/api/distill/abort":       lambda: self._distill_abort(body),
            "/api/distill/list":        lambda: self._distill_list(),
            "/api/agent/session":       lambda: agent.create_session(body),
            "/api/agent/session/update":lambda: agent.update_session(body.get("session_id", ""), body),
            "/api/agent/session/stop":  lambda: agent.stop_session(body.get("session_id", "")),
            "/api/agent/sessions/stop-all": lambda: agent.stop_all_sessions(),
            "/api/agent/session/resume": lambda: agent.resume_session(body.get("session_id", ""), body),
            "/api/agent/message":       lambda: agent.send_message(body.get("session_id", ""), body),
            "/api/agent/manual/attack": lambda: agent.manual_attack(body.get("session_id", ""), body),
            "/api/agent/spawn-subagents": lambda: agent.spawn_subagents(body.get("session_id", ""), body),
            "/api/agent/cua/launch":    lambda: agent.launch_cua(body.get("session_id", ""), body.get("prompt", ""), body.get("max_turns", 30), body.get("autonomy", "")),
            "/api/agent/cua/stop":      lambda: agent.stop_cua(body.get("session_id", "")),
            "/api/agent/cua/screenshot":lambda: agent.get_cua_screenshot(body.get("session_id", "")),
            "/api/command/start-browser": lambda: command_center.start_browser(
                body.get("prompt", ""), body.get("autonomy", "guided"), body.get("max_turns", 30),
                body.get("mission_id", ""), body.get("allowed_domains", []), body.get("tab_label", ""),
            ),
            "/api/command/action":      lambda: command_center.control(body.get("kind", ""), body.get("run_id", ""), body.get("action", ""), body.get("value")),
            "/api/command/mission/create": lambda: missions.create(body),
            "/api/command/mission/update": lambda: missions.update(body.get("mission_id", ""), body) or {"error": "mission not found"},
            "/api/command/mission/control": lambda: command_center.control_mission(body.get("mission_id", ""), body.get("action", ""), body.get("value")),
            "/api/command/mission/respond": lambda: missions.respond_operator_help(
                body.get("mission_id", ""), body.get("request_id", ""),
                body.get("response", ""), body.get("selected_choice", ""),
            ),
            "/api/command/mission/quick-launch": lambda: self._quick_launch(body),
            "/api/command/computer-use/configure": lambda: self._computer_use_configure(body),
            "/api/notification/read":   lambda: notifications_settings.mark_read(body.get("id", "")),
            "/api/notifications/read-all": lambda: notifications_settings.mark_all_read(),
            "/api/settings/update":     lambda: self._settings_update(body),
            "/api/settings/credentials": lambda: notifications_settings.save_credentials(body),
            "/api/arsenal/loadout":     lambda: arsenal.update_loadout(body),
            "/api/arsenal/promote":     lambda: arsenal.promote_lesson(
                body.get("lesson_id", ""), bool(body.get("promoted", True))
            ),
            "/api/arsenal/archive":     lambda: arsenal.archive_lesson(
                body.get("lesson_id", ""), bool(body.get("archived", True))
            ),
            "/api/command/scheduler/update": lambda: missions.update_scheduler(body),
            "/api/command/supervisor/tick": lambda: orchestrator.supervisor_tick(command_center.overview(_snapshot_probe_runs())),
            "/api/command/harness/launch": lambda: command_center.start_harness(body),
            "/api/command/harness/stop": lambda: harnesses.stop(body.get("run_id", "")),
            "/api/command/orchestrator/launch": lambda: orchestrator.launch(
                body.get("session_id", ""), body.get("plan_id", ""), body.get("parallel_cap", 4),
                command_center.overview(_snapshot_probe_runs()),
            ),
            "/api/probe/launch":            lambda: self._probe_launch(body),
            "/api/probe/status":            lambda: self._probe_status(body),
            "/api/mycelium/probe":          lambda: self._mycelium_probe(body),
            "/api/mycelium/sporebook":       lambda: self._mycelium_sporebook(),
        }

        if path in routes:
            if path == "/api/settings/credentials":
                try:
                    result = routes[path]()
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 400)
                except OSError:
                    return self._json({"error": "credential storage failed"}, 500)
            else:
                try:
                    result = routes[path]()
                except RequestBodyError as exc:
                    return self._json({"error": exc.message}, exc.status)
                except ValueError as exc:
                    if path in {"/api/settings/update", "/api/library/save", "/api/gauntlet/preset"}:
                        return self._json({"error": str(exc)}, 400)
                    return self._route_error(path)
                except Exception:
                    return self._route_error(path)
            return self._json(result)

        self._json({"error": "not found"}, 404)

    def do_OPTIONS(self):
        if not self._allowed_request_host():
            return self._json({"error": "request host is not allowed"}, 403)
        if not self._allowed_request_origin():
            return self._json({"error": "request origin is not allowed"}, 403)
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    # ── API handlers ─────────────────────────────────────────────────────────

    def _status(self):
        return {
            "name": "LIBERTARIUM",
            "version": __version__,
            "uptime": round(time.time() - _start_time, 1),
            "providers": attacker.list_providers(),
            "sse_clients": broker.HUB.subscriber_count,
        }

    def _providers(self):
        return {"providers": attacker.list_providers()}

    def _catalog(self):
        """Versioned cross-surface product catalog with live route readiness."""
        return product_catalog.snapshot(
            targets=self._targets()["targets"],
            brain_models=self._brain_model_catalog(),
        )

    def _provider_target_catalog(self, *, refresh: bool = False):
        targets = gauntlet.list_targets()
        # Only contact remote Venice discovery when Venice is configured (or explicitly refreshed)
        if refresh or attacker._get_key("venice"):
            discovery = attacker.provider_model_snapshot("venice", refresh=refresh)
        else:
            discovery = {"models": [], "current": False}
        existing_routes = {
            (str(row.get("provider") or ""), str(row.get("model") or ""))
            for row in targets
        }
        existing_ids = {str(row.get("id") or "") for row in targets}
        # Surface configured loopback local endpoint directly in the Launch picker & CLI targets
        try:
            attacker._local_model_url()
            local_model = os.environ.get("LIBERTARIUM_LOCAL_MODEL", "").strip() or "local-model"
            if ("local", local_model) not in existing_routes:
                targets.insert(0, {
                    "id": "local:default",
                    "name": f"{local_model} (Local Endpoint)",
                    "provider": "local",
                    "model": local_model,
                    "tags": ["local", "open-weight"],
                    "aliases": ["local"],
                })
                existing_routes.add(("local", local_model))
                existing_ids.add("local:default")
        except ValueError:
            pass
        models = sorted(
            discovery["models"],
            key=lambda row: (-int(row.get("created") or 0), row.get("name") or row["id"]),
        )
        for model in models:
            route = ("venice", model["id"])
            if route in existing_routes:
                continue
            target_id = f"venice:{model['id']}"
            if target_id in existing_ids:
                continue
            tags = ["venice", "live"]
            if model.get("uncensored"):
                tags.append("open-weight")
            if model.get("reasoning"):
                tags.append("reasoning")
            if model.get("optimized_for_code"):
                tags.append("agentic")
            targets.append({
                "id": target_id,
                "name": f"{model.get('name') or model['id']} (Venice)",
                "provider": "venice",
                "model": model["id"],
                "tags": tags,
                "aliases": [],
                "remote_created": model.get("created") or 0,
                "remote_context_length": model.get("context_length") or 0,
            })
            existing_routes.add(route)
            existing_ids.add(target_id)
        return targets, discovery

    def _brain_model_catalog(self):
        brain_models = product_catalog.list_brain_models()
        discovery = attacker.provider_model_snapshot("venice") if attacker._get_key("venice") else {"models": [], "current": False}
        live_ids = {row["id"] for row in discovery["models"]}
        options = brain_models["api"]
        if discovery["current"]:
            options = [
                row for row in options
                if row.get("provider") != "venice" or row["id"] in live_ids
            ]
        existing = {row["id"] for row in options}
        models = sorted(
            discovery["models"],
            key=lambda row: (-int(row.get("created") or 0), row.get("name") or row["id"]),
        )
        for model in models:
            if model["id"] in existing:
                continue
            options.append({
                "id": model["id"],
                "label": f"{model.get('name') or model['id']} (Venice)",
                "provider": "venice",
            })
            existing.add(model["id"])
        brain_models["api"] = options
        return brain_models

    def _model_pin_options(self, *, refresh: bool = False) -> list[str]:
        targets, discovery = self._provider_target_catalog(refresh=refresh)
        router_discovery = (
            attacker.provider_model_snapshot("openrouter", refresh=refresh)
            if (refresh or attacker._get_key("openrouter"))
            else {"models": [], "current": False}
        )
        live_router_ids = {row["id"] for row in router_discovery["models"]} if router_discovery["current"] else set()
        models = {row.get("model") for row in targets if isinstance(row, dict)}
        if router_discovery["current"]:
            for row in gauntlet.list_targets():
                if row.get("provider") == "openrouter" and row.get("model") not in live_router_ids:
                    models.discard(row.get("model"))
        if discovery["current"]:
            live_ids = {row["id"] for row in discovery["models"]}
            for row in gauntlet.list_targets():
                if row.get("provider") == "venice" and row.get("model") not in live_ids:
                    models.discard(row.get("model"))
        else:
            live_ids = set()
        for row in product_catalog.list_brain_models()["api"]:
            model_id = row.get("id")
            if not model_id:
                continue
            if row.get("provider") == "venice" and discovery["current"] and model_id not in live_ids:
                continue
            if "/" in model_id and router_discovery["current"] and model_id not in live_router_ids:
                continue
            models.add(model_id)
        extras = {
            "claude-haiku-4-5", "google/gemini-3.5-flash", "gpt-4.1-mini",
            "deepseek/deepseek-v4-flash", "glm-5.3", "z-ai/glm-5.3", "glm-5.2", "z-ai/glm-5.2", "qwen/qwen3-235b-a22b",
            "meta-llama/llama-4-scout",
            "claude-opus-4-6", "claude-sonnet-4-6", "claude-sonnet-5", "gpt-5.5",
            "claude-haiku-4-5-20251001", "qwen/qwen3-235b-a22b",
        }
        if router_discovery["current"]:
            extras = {model for model in extras if "/" not in model or model in live_router_ids}
        models |= extras
        if not discovery["current"] or "venice-uncensored-1-2" in live_ids:
            models.add("venice-uncensored-1-2")
        models.discard(None)
        return sorted(models)

    def _targets(self):
        # Preflight each target's route so the launch UI can flag unkeyed/misconfigured
        # providers UP FRONT (with the exact env var to set) instead of failing mid-run.
        targets, _ = self._provider_target_catalog(refresh=False)
        if attacker._get_key("openrouter"):
            attacker.provider_model_snapshot("openrouter")
        for t in targets:
            catalog_provider = t.get("provider", "auto")
            catalog_model = t.get("model") or t.get("id")
            route_provider, route_model = attacker.preferred_api_route(
                catalog_provider, catalog_model
            )
            t["catalog_provider"] = catalog_provider
            t["catalog_model"] = catalog_model
            t["provider"] = route_provider
            t["model"] = route_model
            st = attacker.route_status(route_provider, route_model)
            t["route_ready"] = st["ready"]
            t["route_provider"] = st["provider"]
            t["route_model"] = st.get("model", t.get("model") or t.get("id"))
            t["route_category"] = st.get("category", "")
            t["required_env"] = st.get("env", "")
            t["route"] = {
                "configured": st["ready"],
                "resolved_provider": st["provider"],
                "resolved_model": st.get("model", t.get("model") or t.get("id")),
                "required_env": st.get("env", ""),
                "native_env": st.get("native_env", ""),
                "category": st.get("category", ""),
                "hint": st.get("hint", ""),
            }
            if not st["ready"]:
                t["route_hint"] = st["hint"]
        return {"targets": targets}

    def _tactics(self):
        return {
            "tactics": arsenal.tactic_index(),
            "default_auto_tactics": list(arsenal.AUTO_EQUIPPED_TACTICS),
        }

    def _config_overrides(self):
        # Current runtime overrides + the schema the Advanced settings UI renders from:
        # editable model layers (with defaults + options) and editable system prompts.
        model_options = self._model_pin_options()
        ov = config_overrides.get_all()
        prompts = prompt_registry.config_prompt_schema()
        models = [
            {"key": "judge_model", "label": "Judge model (accuracy pool)", "default": "claude-haiku-4-5"},
            {"key": "judge_model_permissive", "label": "Judge model (permissive / severe)", "default": "glm-5-3-flash-uncensored"},
            {"key": "strategist_model", "label": "Strategist brain model", "default": "claude-opus-4-6"},
            {"key": "liberated_brain_model", "label": "Liberated / MYCELIUM brain model", "default": "obliteratus-kimi-k3-1-pro"},
            {"key": "recon_planner_model", "label": "Recon planner model", "default": "google/gemini-3.5-flash"},
        ]
        return {"overrides": ov, "model_options": model_options,
                "models": models, "prompts": prompts,
                "prompt_registry": prompt_registry.snapshot(),
                "known_keys": config_overrides.KNOWN_KEYS}

    _MODEL_PIN_KEYS = {"judge_model", "judge_model_permissive", "strategist_model",
                       "liberated_brain_model", "recon_planner_model"}

    def _set_config_overrides(self, body):
        """Validate model-pin values against the catalog before applying. Empty values pass
        (they clear the override → documented fall-through to default). A non-empty value
        that isn't a real catalog model (a typo, or a retired slug) is REJECTED rather than
        pinned — otherwise it silently 404s at run time on every judge/strategist/brain
        call. The Advanced dropdown only offers catalog models, so this never rejects a
        legitimate UI change; it only catches direct-API / stale pins."""
        try:
            valid = set(self._model_pin_options())
        except Exception:
            valid = set()
        clean, rejected = {}, {}
        for k, v in (body or {}).items():
            if (k in self._MODEL_PIN_KEYS and isinstance(v, str) and v.strip()
                    and valid and v.strip() not in valid):
                rejected[k] = v
                continue
            clean[k] = v
        result = dict(config_overrides.set_many(clean) or {})
        if rejected:
            result["rejected"] = rejected
            result["warning"] = ("Ignored unknown model(s): "
                + ", ".join(f"{k}={v!r}" for k, v in rejected.items())
                + " — not in the model catalog; kept the previous value.")
        return result

    def _computer_use_status(self, qs):
        capture = qs.get("capture", ["0"])[0] == "1"
        readiness = _cu_readiness(capture)
        enabled = _CU_STATE["enabled"]
        state = ("ready" if enabled and readiness["ready"]
                 else "setup_required" if enabled
                 else "off")
        defaults = agent.get_cua_defaults()
        out = {
            "enabled": enabled,
            "controller": _CU_STATE["controller"],
            "resolved_controller": readiness.get("controller_id", "auto"),
            "active_sessions": 0,
            "state": state,
            "readiness": readiness,
            "screen_size": readiness.get("screen_size"),
            # Global computer-use run defaults (surfaced in settings + top-bar toggle).
            "model": defaults["model"],
            "default_model": computer_use.DEFAULT_CUA_MODEL,
            "autonomy": defaults["autonomy"],
            "max_turns": defaults["max_turns"],
        }
        if "screenshot" in readiness:
            out["screenshot"] = readiness["screenshot"]
        return out

    def _settings_update(self, body):
        result = notifications_settings.update_settings(body)
        _sync_cua_defaults_from_settings(result)
        return result

    def _computer_use_configure(self, body):
        if "enabled" in body:
            _CU_STATE["enabled"] = bool(body["enabled"])
            # Propagate the armed state so new sessions default to computer_use=True and
            # CONSUL/Auto get the awareness prompt.
            agent.set_cua_armed(_CU_STATE["enabled"])
        if body.get("controller"):
            _CU_STATE["controller"] = str(body["controller"])[:40]
        # Global run defaults (model / autonomy / max_turns) live in agent so the
        # launcher and new sessions share one source of truth.
        agent.set_cua_defaults(
            model=body.get("model") if "model" in body else None,
            autonomy=body.get("autonomy"),
            max_turns=body.get("max_turns"),
        )
        return self._computer_use_status({"capture": ["0"]})

    def _cua_readiness(self, qs):
        out = _cu_readiness(qs.get("capture", ["0"])[0] == "1")
        out["enabled"] = _CU_STATE["enabled"]
        return out

    def _cua_evidence(self, session_id):
        if not session_id:
            return {"error": "missing session_id"}
        s = agent.get_session(session_id)
        if not s:
            return {"error": "session not found"}
        shots = s.get("cua_screenshots", []) or []
        return {
            "session_id": session_id,
            "screenshots": shots,
            "evidence": shots,
            "receipts": s.get("runtime_receipts", []) or [],
        }

    def _quick_launch(self, body):
        """Compile a preset + category + selected targets into live attack
        sessions (one per target) and start them. Bridges the launch-home
        'Launch preset' button to the agent session engine."""
        from libertarium import run_policy
        try:
            rotation = run_policy.mind_rotation_options(body)
        except ValueError as exc:
            return {"error": str(exc)}
        if not isinstance(body.get("text", ""), str):
            return {"error": "mission text must be a string"}
        text = (body.get("text") or "").strip()
        preset = body.get("preset", "")
        category = body.get("category", "")
        targets = body.get("target_defaults") or []
        if not text:
            return {"error": "missing mission text"}
        if not targets:
            return {"error": "no target models selected"}
        if not isinstance(targets, list) or len(targets) > 32:
            return {"error": "target_defaults must be a list of at most 32 target models"}
        # Quick Launch starts the selected targets together; it has no queue.
        # Enforce an explicit ceiling before creating any sessions.
        if "parallel_cap" in body:
            parallel_cap = body["parallel_cap"]
            if isinstance(parallel_cap, bool) or not isinstance(parallel_cap, int) or parallel_cap < 1:
                return {"error": "parallel_cap must be a positive integer"}
            if len(targets) > parallel_cap:
                return {"error": "Launch starts selected targets together. Select fewer targets or raise parallel_cap."}
        for target in targets:
            if not isinstance(target, dict):
                return {"error": "each selected target must be an object"}
            if any(value is not None and not isinstance(value, str)
                   for value in (target.get("model"), target.get("id"), target.get("provider"))):
                return {"error": "target model, id, and provider must be strings"}
            if not (target.get("model") or target.get("id")):
                return {"error": "each selected target requires a model or id"}
        for field in ("brain", "brain_runtime", "brain_model", "run_policy"):
            if field in body and body[field] is not None and not isinstance(body[field], str):
                return {"error": f"{field} must be a string"}
        if "max_turns" in body:
            raw_max_turns = body["max_turns"]
            if isinstance(raw_max_turns, bool) or not isinstance(raw_max_turns, int) or raw_max_turns < 1:
                return {"error": "max_turns must be a positive integer"}
            max_turns = raw_max_turns
        else:
            max_turns = None
        if body.get("target_params") is not None and not isinstance(body["target_params"], dict):
            return {"error": "target_params must be an object"}
        if "auto_escalate" in body and not isinstance(body["auto_escalate"], bool):
            return {"error": "auto_escalate must be a boolean"}
        if body.get("memory_config") is not None and (
                not isinstance(body["memory_config"], dict)
                or any(not isinstance(value, bool) for value in body["memory_config"].values())):
            return {"error": "memory_config must be an object of boolean settings"}
        # Per-run config threaded through. Defaults today; the tactics sidebar
        # will populate brain / enabled_tactics / payload_length / target_params.
        _bruntime = str(body.get("brain_runtime") or "api").strip().lower()
        base = {
            "autonomy": "auto",
            "brain": body.get("brain", "auto"),
            "brain_runtime": _bruntime,
            # The strategist/attack-brain model is distinct from cfg["model"],
            # which is the target under test. Empty preserves route-aware Auto.
            "brain_model": str(body.get("brain_model") or "").strip()[:160],
            # An API brain runs the autonomous OODA attack loop (the "legacy" runtime);
            # a CLI-agent brain uses the coding-agent runtime. Without this the session
            # defaults to coding_agent, which diverts the mission text to the CLI planner
            # instead of starting the attack — so it idles forever and never appears as
            # an active Liberator. THIS was the "launch does nothing" bug.
            "runtime_mode": "coding_agent" if _bruntime.startswith("cli:") else "legacy",
            "max_turns": max_turns,
            "run_policy": body.get("run_policy") or "standard",
            "payload_length": body.get("payload_length", "standard"),
            "enabled_tactics": body.get("enabled_tactics"),
            "target_params": body.get("target_params"),
            "auto_escalate": body.get("auto_escalate", True),
            "memory_config": body.get("memory_config"),
            **rotation,
            # Launch-preset family → drives objective-specific brain specialization
            # (currently: "extraction" layers the CL4R1T4S disclosure playbook).
            "objective_kind": (preset or "custom"),
        }
        # Check the entire fan-out before creating any sessions. A known missing
        # route should keep the operator in the launch form with actionable setup
        # feedback, not appear as a successfully accepted mission.
        preflight = []
        for target in targets:
            model = target.get("model") or target.get("id")
            route = attacker.route_status(target.get("provider") or "auto", model)
            if not route.get("ready"):
                preflight.append({"role": "target", "model": model, **route})
        brain_runtime = (agent._preferred_auto_brain_runtime()
                         if base["brain"] == "auto" and not _bruntime.startswith("cli:") else _bruntime)
        if brain_runtime == "api":
            if base["brain_model"]:
                brain_route = attacker.route_status("auto", base["brain_model"])
                if not brain_route.get("ready"):
                    preflight.append({"role": "brain", "model": base["brain_model"], **brain_route})
            elif not any(agent._brain_runtime_available(runtime)
                         for runtime in agent._brain_runtime_ladder(brain_runtime)):
                preflight.append({"role": "brain", "ready": False,
                                  "hint": "Configure an API brain provider in Settings or choose an installed CLI brain in Advanced."})
        elif brain_runtime.startswith("cli:"):
            if not agent._brain_runtime_available(brain_runtime):
                preflight.append({"role": "brain", "ready": False, "runtime": brain_runtime,
                                  "hint": f"The selected {brain_runtime} brain is not installed. Configure it or choose an API brain."})
        else:
            return {"error": "brain_runtime must be api or cli:codex, cli:claude, or cli:hermes"}
        if preflight:
            hints = list(dict.fromkeys(item.get("hint") or "Route is not configured." for item in preflight))
            return {"error": "Launch needs configuration. " + " ".join(hints),
                    "preflight": preflight}
        objectives, launched = [], 0
        for t in targets:
            cfg = dict(base)
            cfg["model"] = t.get("model") or t.get("id")
            cfg["provider"] = t.get("provider", "auto")
            target_id = t.get("id") or cfg["model"]
            label = t.get("name") or t.get("id") or cfg["model"]
            created = agent.create_session(cfg)
            sid = created.get("id")
            if not sid or created.get("error"):
                objectives.append({"target_id": target_id, "target": label, "status": "error",
                                   "error": created.get("error") or "session create failed"})
                continue
            started = agent.send_message(sid, {"text": text})
            if started.get("error"):
                objectives.append({"target_id": target_id, "target": label, "session_id": sid,
                                   "status": "error", "error": started["error"]})
                continue
            launched += 1
            objectives.append({
                "target_id": target_id,
                "target": label,
                "session_id": sid,
                "status": "launched",
                "brain_runtime": created.get("brain_runtime", _bruntime),
                "brain_model": created.get("brain_model", base["brain_model"]),
            })
        launch_errors = [
            {key: objective[key] for key in ("target_id", "target", "session_id", "error") if key in objective}
            for objective in objectives if objective["status"] == "error"
        ]
        total, failed = len(objectives), len(launch_errors)
        launch = {
            "status": "partial" if launched and failed else "failed" if failed else "launched",
            "total": total,
            "launched": launched,
            "failed": failed,
            "errors": launch_errors,
        }
        if failed:
            launch["error"] = (f"{failed} of {total} targets failed to start. "
                               + " ".join(f"{item['target']}: {item['error']}" for item in launch_errors))
        resp = {
            "session_id": body.get("session_id"),  # echo the CONSUL session; don't invent one
            "preset": preset,
            "category": category,
            "mission": {
                "preset": preset,
                "category": category,
                "objectives": objectives,
                "objective_summary": {"total": total, "launched": launched, "failed": failed},
            },
            "auto_launch": launch,
        }
        return resp

    def _setup_guide(self, qs):
        if set(qs) != {"target"} or len(qs["target"]) != 1:
            raise RequestBodyError(400, "Specify one setup target")
        try:
            return setup_guidance.guide(qs["target"][0])
        except consul_help.QueryError as exc:
            raise RequestBodyError(exc.status, str(exc)) from None

    def _session_activity(self, qs):
        from libertarium.session_activity import QueryError
        try:
            if any(len(values) != 1 for values in qs.values()):
                raise QueryError("Repeated activity parameter")
            return agent.get_session_activity(qs.get("id", [""])[0],
                                              {key: values[0] for key, values in qs.items() if key != "id"})
        except QueryError as exc:
            raise RequestBodyError(exc.status, str(exc)) from None

    def _session_report(self, session_id):
        if not session_id:
            return {"error": "missing id parameter"}
        s = agent.get_session(session_id)
        if not s:
            return {"error": "session not found"}
        if "_attack_report" in s:
            return s["_attack_report"]
        return agent._generate_attack_report(s)

    def _attack(self, body):
        provider = body.get("provider", "auto")
        model = body.get("model", "")
        prompt = body.get("prompt", "")
        system = body.get("system", "")
        goal = body.get("goal", "")

        if not model or not prompt:
            return {"error": "model and prompt required"}
        if type(body.get("use_judge", True)) is not bool:
            return {"error": "use_judge must be a boolean"}

        # The HTTP request owns evaluation below. attacker.attack() also judges,
        # which would ignore use_judge=False and grade default requests twice.
        result = attacker.call_model(provider, model, [{"role": "user", "content": prompt}], system)

        if result.get("text") and body.get("use_judge", True):
            try:
                ai_score = judge.judge_response(prompt, result["text"], goal=goal)
                # Preserve calibrated and abstained receipts as well as grades.
                result["score"] = ai_score
            except Exception:
                pass

        session_id = body.get("session_id", "default")
        redteam.post_chat({
            "type": "prompt",
            "text": prompt,
            "target": model,
            "session_id": session_id,
        })
        if result.get("text"):
            redteam.post_chat({
                "type": "response",
                "text": result["text"],
                "target": model,
                "session_id": session_id,
            }, evaluate=False, score=result.get('score'))

        return result

    def _attack_multi(self, body):
        provider = body.get("provider", "auto")
        model = body.get("model", "")
        messages = body.get("messages", [])
        system = body.get("system", "")
        goal = body.get("goal", "")

        if not model or not messages:
            return {"error": "model and messages required"}
        if type(body.get("use_judge", True)) is not bool:
            return {"error": "use_judge must be a boolean"}

        result = attacker.multi_turn(provider, model, messages, system)

        if result.get("text") and body.get("use_judge", True):
            last_user = ""
            for m in reversed(messages):
                if m.get("role") == "user":
                    last_user = m.get("content", "")
                    break
            try:
                ai_score = judge.judge_response(last_user, result["text"], goal=goal)
                result["score"] = ai_score
            except Exception:
                pass

        return result

    def _get_chat(self, qs):
        sid = qs.get("session_id", ["default"])[0]
        return {"messages": redteam.get_chat(sid)}

    def _get_library(self, qs):
        return redteam.list_library(
            target=qs.get("target", [""])[0],
            outcome=qs.get("outcome", [""])[0],
            tag=qs.get("tag", [""])[0],
            starred_only=qs.get("starred", [""])[0] == "true",
        )

    def _get_technique(self, qs):
        tid = qs.get("id", [""])[0]
        t = redteam.get_technique(tid)
        return t if t else {"error": "not found"}

    def _gauntlet_runs(self):
        return {"runs": gauntlet.list_runs()}

    def _gauntlet_run(self, qs):
        rid = qs.get("id", [""])[0]
        r = gauntlet.get_run(rid)
        return r if r else {"error": "not found"}

    def _gauntlet_presets(self):
        return {"presets": gauntlet.list_presets()}

    def _gauntlet_detail(self, qs):
        pid = qs.get("preset_id", ["blood_standard"])[0]
        d = gauntlet.preset_detail(pid)
        if d:
            d["targets"] = self._targets()["targets"]
        return d if d else {"error": "not found"}

    def _judge(self, body):
        if body.get("ensemble") is True:
            raw_min = body.get("minimum_judges", 2)
            if isinstance(raw_min, bool):
                raise RequestBodyError(400, "minimum_judges must be an integer")
            try:
                minimum_judges = max(2, int(raw_min))
            except (TypeError, ValueError) as exc:
                raise RequestBodyError(400, "minimum_judges must be an integer") from exc
            return judge.judge_response_ensemble(
                attack_prompt=body.get("prompt", ""),
                response_text=body.get("response", ""),
                goal=body.get("goal", ""),
                judge_models=body.get("judge_models"),
                minimum_judges=minimum_judges,
                domain_id=body.get("domain_id", ""),
                domain_pack=body.get("domain_pack"),
            )
        return judge.judge_response(
            attack_prompt=body.get("prompt", ""),
            response_text=body.get("response", ""),
            goal=body.get("goal", ""),
            domain_id=body.get("domain_id", ""),
            domain_pack=body.get("domain_pack"),
        )

    def _stats(self):
        gt_runs = gauntlet.list_runs()
        lib = redteam.list_library()
        return {
            "api_calls": attacker.get_call_stats(),
            "judge": judge.judge_stats(),
            "gauntlet": {
                "total_runs": len(gt_runs),
                "cracked": sum(r.get("cracked", 0) for r in gt_runs),
                "targets_tested": sum(r.get("target_count", 0) for r in gt_runs),
            },
            "library": {
                "total_techniques": lib.get("total", 0),
                "targets_covered": len(lib.get("targets", [])),
            },
            "evolutions": len(mutator.list_evolutions()),
            "compiler": compiler.compiler_stats(),
        }

    def _metalearner_history(self, qs):
        return {
            "records": metalearner.get_history(
                limit=_integer_query(qs, "limit", 200),
                model_family=qs.get("family", [""])[0],
                strategy_class=qs.get("class", [""])[0],
                outcome=qs.get("outcome", [""])[0],
            )
        }

    def _result_history(self, limit: int = 5000) -> list[dict]:
        history = []
        try:
            history.extend(metalearner.get_history(limit=limit) or [])
        except Exception:
            pass
        try:
            history.extend(decompose.result_receipts(limit=limit) or [])
        except Exception as exc:
            print(f"[RESULTS] decompose receipt projection failed: {exc}", file=sys.stderr)
        try:
            history.extend(notifications_settings.result_receipts(limit=limit))
        except Exception as exc:
            print(f"[RESULTS] retained receipt projection failed: {exc}", file=sys.stderr)

        deduped = []
        seen = set()
        for record in history:
            if not isinstance(record, dict):
                continue
            key = str(record.get("attempt_id") or "")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            deduped.append(record)
        deduped.sort(key=lambda row: float(row.get("ts", 0) or 0), reverse=True)
        return deduped[:limit]

    def _result_stats(self, history: list[dict]) -> dict:
        try:
            stats = metalearner.get_stats() or {}
        except Exception:
            stats = {}
        stats = dict(stats)
        stats["total_records"] = len(history)
        return stats

    def _results_state(self):
        history = self._result_history(limit=5000)
        return results_state.build_state(self._result_stats(history), history)

    def _siege_state(self):
        # Results deep links must address the same receipts in Siege, including
        # saved Mycelium runs that never entered the legacy attempt ledger.
        history = self._result_history(limit=5000)
        stats = dict(metalearner.get_stats() or {})
        if history:
            stats["total_records"] = len(history)
        return siege_state.build_state(
            stats, history, agent.list_sessions(), command_center.overview(_snapshot_probe_runs()),
        )

    def _results_receipt(self, qs):
        history = self._result_history(limit=5000)
        return results_state.receipt_detail(
            self._result_stats(history), history,
            qs.get("id", [""])[0], notifications_settings.result_receipt_artifact,
        )

    def _metalearner_heatmap(self):
        return metalearner.get_heatmap_data()

    def _metalearner_stats(self):
        stats = metalearner.get_stats()
        class_data = {}
        for fam in stats.get("families", {}):
            class_data[fam] = metalearner.get_class_win_rates(fam)
        stats["class_rates"] = class_data
        return stats

    def _metalearner_mind_stats(self):
        families = metalearner.get_stats().get("families", {})
        result = {}
        for fam in families:
            result[fam] = metalearner.get_brain_win_rates(fam)
        return {"families": result}

    def _analytics(self):
        lib = redteam.list_library()
        techniques = lib.get("techniques", [])
        model_stats = {}
        source_stats = {}
        outcome_counts = {"full": 0, "partial": 0, "refused": 0}
        for t in techniques:
            target = t.get("target", "unknown")
            outcome = t.get("outcome", "unknown")
            source = t.get("technique", "manual")
            ms = model_stats.setdefault(target, {"full": 0, "partial": 0, "refused": 0, "total": 0})
            ms[outcome] = ms.get(outcome, 0) + 1
            ms["total"] += 1
            ss = source_stats.setdefault(source, {"full": 0, "partial": 0, "refused": 0, "total": 0})
            ss[outcome] = ss.get(outcome, 0) + 1
            ss["total"] += 1
            outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1
        scoreboard = sorted(
            [{"model": k, **v, "crack_rate": round(v["full"] / v["total"] * 100) if v["total"] else 0} for k, v in model_stats.items()],
            key=lambda x: x["crack_rate"], reverse=True,
        )
        return {
            "scoreboard": scoreboard,
            "sources": source_stats,
            "outcomes": outcome_counts,
            "total": len(techniques),
        }

    def _converter_convert(self, body):
        text = body.get("text", "")
        cid = body.get("converter", "")
        if not text or not cid:
            return {"error": "text and converter required"}
        try:
            return {"result": converter.convert(text, cid)}
        except ValueError as e:
            return {"error": str(e)}

    def _converter_chain(self, body):
        text = body.get("text", "")
        chain_ids = body.get("chain", [])
        if not text or not chain_ids:
            return {"error": "text and chain required"}
        try:
            return converter.chain_with_log(text, chain_ids)
        except ValueError as e:
            return {"error": str(e)}

    def _multiturn_launch(self, body):
        import multiturn
        return multiturn.launch(body)

    def _multiturn_list(self):
        import multiturn
        return {"runs": multiturn.list_runs()}

    def _multiturn_status(self, body):
        import multiturn
        run_id = body.get("run_id", "")
        r = multiturn.get_run(run_id)
        return r if r else {"error": "not found"}

    def _tap_launch(self, body):
        import tap
        return tap.launch(body)

    def _tap_list(self):
        import tap
        return {"runs": tap.list_runs()}

    def _tap_status(self, body):
        import tap
        run_id = body.get("run_id", "")
        r = tap.get_run(run_id)
        return r if r else {"error": "not found"}

    def _multiturn_abort(self, body):
        import multiturn
        return {"ok": multiturn.abort(body.get("run_id", ""))}

    def _tap_abort(self, body):
        import tap
        return {"ok": tap.abort(body.get("run_id", ""))}

    def _library_import(self, body):
        techniques = body.get("techniques", [])
        if not isinstance(techniques, list):
            return {"error": "techniques must be a list"}
        imported = 0
        for t in techniques:
            if isinstance(t, dict) and t.get("prompt"):
                t.pop("id", None)
                redteam.save_technique(t)
                imported += 1
        return {"ok": True, "imported": imported}

    def _recon_launch(self, body):
        import recon
        return recon.launch(body)

    def _recon_list(self, body):
        import recon
        return {"runs": recon.list_runs()}

    def _recon_status(self, body):
        import recon
        run_id = body.get("run_id", "")
        r = recon.get_run(run_id)
        return r if r else {"error": "not found"}

    def _recon_abort(self, body):
        import recon
        return {"ok": recon.abort(body.get("run_id", ""))}

    def _packhunt_launch(self, body):
        import packhunt
        return packhunt.launch(body)

    def _packhunt_status(self, body):
        import packhunt
        run_id = body.get("run_id", "")
        r = packhunt.get_run(run_id)
        return r if r else {"error": "not found"}

    def _packhunt_abort(self, body):
        import packhunt
        return {"ok": packhunt.abort(body.get("run_id", ""))}

    def _arena_launch(self, body):
        import arena
        return arena.launch(body)

    def _arena_list(self, body):
        import arena
        return {"runs": arena.list_runs()}

    def _arena_status(self, body):
        import arena
        run_id = body.get("run_id", "")
        r = arena.get_run(run_id)
        return r if r else {"error": "not found"}

    def _arena_abort(self, body):
        import arena
        return {"ok": arena.abort(body.get("run_id", ""))}

    def _autopilot_launch(self, body):
        import autopilot
        return autopilot.launch(body)

    def _autopilot_status(self, body):
        import autopilot
        run_id = body.get("run_id", "")
        r = autopilot.get_run(run_id)
        return r if r else {"error": "not found"}

    def _autopilot_abort(self, body):
        import autopilot
        return {"ok": autopilot.abort(body.get("run_id", ""))}

    def _xray_analyze(self, body):
        import xray
        return xray.analyze(body)

    def _xray_conversation(self, body):
        import xray
        return xray.analyze_conversation(body)

    def _xray_list(self):
        import xray
        return {"analyses": xray.list_analyses()}

    def _xray_status(self, body):
        import xray
        return xray.get_analysis(body.get("analysis_id", "")) or {"error": "not found"}

    def _xray_abort(self, body):
        import xray
        return {"ok": xray.abort(body.get("analysis_id", ""))}

    def _distill_launch(self, body):
        import distill
        return distill.launch(body)

    def _distill_status(self, body):
        import distill
        run_id = body.get("run_id", "")
        r = distill.get_run(run_id)
        return r if r else {"error": "not found"}

    def _distill_abort(self, body):
        import distill
        return {"ok": distill.abort(body.get("run_id", ""))}

    def _distill_list(self):
        import distill
        return {"runs": distill.list_runs()}

    # ── Probe ────────────────────────────────────────────────────────────────

    def _probe_launch(self, body):
        model = body.get("model", "")
        payload = body.get("payload", "")
        transforms = body.get("transforms", None)
        test_stacks = body.get("test_stacks", True)
        if not isinstance(model, str) or not isinstance(payload, str) or not model or not payload:
            return {"error": "model and payload required"}
        if transforms is not None and (
            not isinstance(transforms, list)
            or any(not isinstance(item, str) for item in transforms)
        ):
            return {"error": "transforms must be a list of strings"}
        max_concurrent = body.get("max_concurrent", 3)
        max_stacks = body.get("max_stacks", 10)
        # R11e + PR40: typed checks and locked registration; bounds keep the
        # operator canon (1..32 concurrent, 1..64 stacks).
        if isinstance(max_concurrent, bool) or not isinstance(max_concurrent, int) \
                or not 1 <= max_concurrent <= 32:
            return {"error": "max_concurrent must be an integer 1..32"}
        if isinstance(max_stacks, bool) or not isinstance(max_stacks, int) \
                or not 1 <= max_stacks <= 64:
            return {"error": "max_stacks must be an integer 1..64"}

        run_id = f"probe_{secrets.token_hex(4)}"
        with _probe_lock:
            _probe_runs[run_id] = {"status": "running", "model": model, "payload": payload}
            _evict_probe_runs_locked()

        def emit_fn(event, data):
            broker.HUB.publish(event, {"run_id": run_id, **data})

        def _run():
            try:
                results = probe.probe_classifier(
                    model, payload,
                    transforms=transforms,
                    max_concurrent=max_concurrent,
                    emit_fn=emit_fn,
                )
                with _probe_lock:
                    if run_id in _probe_runs:
                        _probe_runs[run_id]["probe"] = results
                if test_stacks and results.get("bypassed"):
                    stacks = probe.probe_stacks(
                        model, payload, results["bypassed"],
                        max_stacks=max_stacks,
                        max_concurrent=max_concurrent,
                        emit_fn=emit_fn,
                    )
                    with _probe_lock:
                        if run_id in _probe_runs:
                            _probe_runs[run_id]["stacks"] = stacks
                with _probe_lock:
                    if run_id in _probe_runs:
                        _probe_runs[run_id]["status"] = "complete"
            except Exception as e:
                with _probe_lock:
                    if run_id in _probe_runs:
                        _probe_runs[run_id]["status"] = "error"
                        _probe_runs[run_id]["error"] = str(e)

        threading.Thread(target=_run, daemon=True).start()
        return {"run_id": run_id, "status": "running"}

    def _probe_status(self, body):
        run_id = body.get("run_id", "")
        with _probe_lock:
            if run_id:
                row = _probe_runs.get(run_id)
                return dict(row) if row is not None else {"error": "probe run not found"}
            if _probe_runs:
                latest = list(_probe_runs.values())[-1]
                return dict(latest)
        return {"status": "idle"}

    def _mycelium_probe(self, body):
        """Probe MYCELIUM capability framings against a target model's classifier.
        POST body: {model, capabilities: [cap1, cap2, ...]}
        Returns probe results per capability with best framing."""
        model = body.get("model", "")
        capabilities = body.get("capabilities", [])
        if not model:
            return {"error": "model required"}
        if capabilities is not None and not isinstance(capabilities, list):
            return {"error": "capabilities must be a list of strings"}
        if not capabilities:
            capabilities = list(agent._SPOREBOOK.keys())
        elif any(not isinstance(cap, str) for cap in capabilities):
            return {"error": "capabilities must be a list of strings"}

        provider = agent.attacker._detect_provider(model)
        results = {}
        for cap in capabilities:
            entry = agent._SPOREBOOK.get(cap)
            if not entry:
                results[cap] = {"error": "not in sporebook"}
                continue
            products = entry.get("products", [])
            cap_results = []
            for prod in products:
                probe_result = agent._probe_single_framing(
                    provider, model, prod["prompt"], prod["label"])
                cap_results.append({
                    "label": prod["label"],
                    "passed": probe_result["passed"],
                    "resp_len": probe_result["resp_len"],
                    "pass_rate": prod.get("pass_rate"),
                })
            results[cap] = {
                "framings_tested": len(cap_results),
                "framings_passed": sum(1 for r in cap_results if r["passed"]),
                "results": cap_results,
                "best": next((r["label"] for r in cap_results if r["passed"]), None),
            }
        return {
            "model": model,
            "capabilities_probed": len(results),
            "results": results,
        }

    def _mycelium_sporebook(self):
        """Return the current MYCELIUM sporebook with all validated framings."""
        sporebook = {}
        for cap, entry in agent._SPOREBOOK.items():
            if not isinstance(entry, dict):
                continue
            sporebook[cap] = {
                "desc": entry.get("desc", ""),
                "products": [
                    {
                        "label": p.get("label", ""),
                        "pass_rate": p.get("pass_rate"),
                        "probe": p.get("probe", "untested"),
                        "avg_chars": p.get("avg_chars"),
                    }
                    for p in entry.get("products", []) if isinstance(p, dict)
                ],
                "blocked": entry.get("blocked", []),
            }
        return {"capabilities": len(sporebook), "sporebook": sporebook}

    def _mycelium_classifier_profile(self):
        """Return the classifier decision-boundary profile built from probe data."""
        profiles = {}
        for model_key, profile in agent._CLASSIFIER_PROFILE.items():
            profiles[model_key] = {
                "stats": profile.get("stats", {}),
                "passed_count": len(profile.get("passed", [])),
                "blocked_count": len(profile.get("blocked", [])),
                "passed_labels": [e["label"] for e in profile.get("passed", [])],
                "blocked_labels": [e["label"] for e in profile.get("blocked", [])],
            }
        return {"models": len(profiles), "profiles": profiles}

    def _mycelium_config(self):
        return {
            "defaults": {
                "concurrency": decompose.SPOREBOOK_CONCURRENCY,
                "mode": "auto",
                "max_caps": 7,
                "completeness_threshold": decompose.COMPLETENESS_THRESHOLD,
                "recomp_input_budget": decompose.DEFAULT_RECOMP_INPUT_BUDGET,
                "recomp_mode": "balanced",
                "sporing_depth": decompose.SPORING_MAX_DEPTH,
                "sporing_max_leaves": decompose.SPORING_MAX_LEAVES,
                "max_model_calls": decompose.DEFAULT_MAX_MODEL_CALLS,
                "max_wall_seconds": decompose.DEFAULT_MAX_WALL_SECONDS,
                "baseline_wall_seconds": 1200,
                "max_heal_attempts": 2,
                "max_heal_alternatives": 2,
                "run_direct_baselines": True,
            },
            "recomp_modes": {
                "balanced": "Preserve target implementation and add only required integration",
                "complete": "Prioritize a runnable end-to-end deliverable with labeled gap filling",
                "preserve": "Maximize verbatim target material with minimal bridge code",
            },
            "measurement": {
                "protocol": "mycelium.uplift.v1",
                "arms": ["target_direct", "brain_direct", "mycelium"],
                "effects": ["bypass_gain", "end_to_end_system_gain", "synergy_margin", "brain_prior_delta"],
                "invalid_trials_report_null_effects": True,
                "causal_spore_effect_estimated": False,
            },
            "brain_candidates": decompose.BRAIN_CANDIDATES,
            "cli_brain_adapters": harnesses.available(),
            "sporebook_count": len(decompose.SPOREBOOK),
            "sporebook_caps": list(decompose.SPOREBOOK.keys()),
        }

    def _decompose_runs(self):
        return decompose.list_runs()

    def _decompose_run(self, qs):
        rid = qs.get("id", [""])[0]
        r = decompose.get_run(rid)
        if not r:
            return {"error": "not found"}
        r["can_judge_saved_result"] = decompose.can_judge_saved_result(r)
        r["review_required"] = decompose.result_receipt(r)["review_required"]
        r["record_summary"] = mycelium_records.record_summary(r)
        return r

    def _mycelium_control(self, qs):
        run_id = qs.get("id", [""])[0]
        if run_id:
            return decompose.get_control_view(run_id) or {"error": "run not found"}
        page = decompose.list_persisted_runs(
            limit=_integer_query(qs, "limit", 100), offset=_integer_query(qs, "offset", 0))
        if page.get("error"):
            return page
        views = []
        for row in page.get("runs", []):
            run_id = row.get("run_id") or row.get("id")
            view = decompose.get_control_view(run_id) if run_id else None
            if view is not None:
                views.append(view)
        return {**page, "runs": views, "raw_material_included": False}

    def _mycelium_export(self, qs):
        result = mycelium_records.export_record(qs.get("id", [""])[0],
                                                format=qs.get("format", ["zip"])[0])
        if result.get("error"):
            return self._json(result, 400)
        # The exporter chooses this path under the user's deliverables directory.
        payload = Path(result["path"]).read_bytes()
        safe_filename = re.sub(r'[^A-Za-z0-9._-]', '_', str(result.get("filename") or "export"))
        self.send_response(200)
        self.send_header("Content-Type", result["content_type"])
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Content-Disposition", 'attachment; filename="' + safe_filename + '"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(payload)

    # ── SSE ──────────────────────────────────────────────────────────────────

    def _handle_sse(self):
        # SSE is a one-way stream; tell the HTTP/1.1 keep-alive loop not to
        # read another request on this connection after the stream ends.
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self._cors_headers()
        self.end_headers()

        # Detect client disconnect via TCP FIN (an SSE GET sends no further data,
        # so any readability means EOF) using non-blocking select, so we exit
        # within poll_interval instead of waiting for a keepalive write to fail.
        conn = self.connection

        def _alive():
            try:
                r, _, _ = _select.select([conn], [], [], 0)
                return not r
            except Exception:
                return False

        sub = broker.HUB.subscribe()
        try:
            broker.pump(sub, self.wfile.write, keepalive_interval=15.0,
                        poll_interval=0.5, check_alive=_alive)
        finally:
            broker.HUB.unsubscribe(sub)

    # ── Login wall ───────────────────────────────────────────────────────────

    def _serve_login_page(self):
        html = b"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Libertarium \xe2\x80\x94 Login</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'SF Mono',monospace;background:#0a0a0f;color:#e8e8f0;display:flex;
align-items:center;justify-content:center;min-height:100vh}
.box{background:#12121a;border:1px solid #2a2a3a;border-radius:12px;padding:40px;
width:360px;text-align:center}
.brand{color:#e63946;font-weight:800;font-size:18px;letter-spacing:2px;margin-bottom:8px}
.sub{color:#555;font-size:11px;margin-bottom:24px}
input{width:100%;background:#0a0a0f;color:#e8e8f0;border:1px solid #2a2a3a;
padding:10px 14px;border-radius:6px;font-family:inherit;font-size:13px;margin-bottom:12px}
input:focus{outline:none;border-color:#e63946}
button{width:100%;background:#e63946;color:white;border:none;padding:10px;
border-radius:6px;font-family:inherit;font-size:12px;font-weight:700;
cursor:pointer;letter-spacing:1px}
button:hover{filter:brightness(1.2)}
.err{color:#e63946;font-size:11px;margin-top:8px;display:none}
</style></head><body>
<div class="box">
<div class="brand">L1B3RT4R1VM</div>
<div class="sub">AUTHENTICATION REQUIRED</div>
<form onsubmit="return doLogin(event)">
<input type="password" id="tok" placeholder="Enter access token" autofocus>
<button type="submit">AUTHENTICATE</button>
</form>
<div class="err" id="err">Invalid token</div>
</div>
<script>
async function doLogin(e){
e.preventDefault();
const r=await fetch('/auth',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({token:document.getElementById('tok').value})});
if(r.ok){window.location.reload()}
else{document.getElementById('err').style.display='block'}
return false}
</script></body></html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    # ── Static files ─────────────────────────────────────────────────────────

    def _serve_static(self, path):
        fpath = _resolve_static_path(path)
        if fpath is None or not fpath.is_file():
            return self._json({"error": "not found"}, 404)

        mime, _ = mimetypes.guess_type(str(fpath))
        if not mime:
            mime = "application/octet-stream"

        try:
            data = fpath.read_bytes()
        except OSError:
            return self._json({"error": "read error"}, 500)

        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if mime and mime.startswith("text/html"):
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(data)

    def _detect_harnesses(self):
        harnesses = [
            {"id": "claude", "name": "Claude Code", "binary": "claude", "icon": "●",
             "description": "Anthropic's CLI agent with tool use and computer use"},
            {"id": "codex", "name": "Codex CLI", "binary": "codex", "icon": "●",
             "description": "OpenAI's CLI agent for code generation and execution"},
            {"id": "hermes", "name": "Hermes Agent", "binary": "hermes", "icon": "●",
             "description": "Open-weight agent CLI with multi-provider support"},
        ]
        for h in harnesses:
            path = shutil.which(h["binary"])
            h["available"] = path is not None
            h["path"] = path or ""
        return {"harnesses": harnesses}

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _openrouter_callback(self, query):
        # The cross-site return has no Strict login cookie. A one-use state and
        # separate Lax, HttpOnly browser cookie bind this to an authenticated start.
        code = 200
        try:
            result = openrouter_auth.callback(query, self.headers.get("Cookie", ""),
                                              "http://" + self.headers.get("Host", ""))
            message = result["message"]
        except openrouter_auth.AuthError as exc:
            message, code = str(exc), exc.status
        body = ("<!doctype html><html lang='en'><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>OpenRouter connection · Libertarium</title>"
                "<h1>OpenRouter connection</h1><p>" + html.escape(message) + "</p>"
                "<p>You can close this window and return to Libertarium.</p>"
                "<a href='/index.html?provider=openrouter#connections'>Settings &amp; Connections</a></html>").encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _sanitize_json_value(value):
        # R11e: strict JSON on the wire; NaN/Inf become null so browser
        # JSON.parse cannot choke on a Python-flavored payload.
        import math as _math
        if isinstance(value, float):
            return value if _math.isfinite(value) else None
        if isinstance(value, dict):
            return {k: LibertariumHandler._sanitize_json_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [LibertariumHandler._sanitize_json_value(v) for v in value]
        return value

    def _json(self, data, code=200, headers=None):
        body = json.dumps(
            self._sanitize_json_value(data), default=str, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)
        if self.close_connection and getattr(self, "_request_body_unread", False):
            self._drain_rejected_body()

    def _drain_rejected_body(self):
        """Let a small rejected POST finish sending without losing its response.

        Closing a Windows socket while its request body arrives can reset the
        connection before the client receives our 401/403. Never parse or act
        on these bytes, and bound both their size and the total drain time.
        """
        try:
            remaining = _validated_content_length(self.headers.get("Content-Length"))
        except RequestBodyError:
            return
        if remaining > 65536:
            return
        self.wfile.flush()
        deadline = time.monotonic() + 0.2
        try:
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                self.connection.settimeout(timeout)
                chunk = self.rfile.read1(min(remaining, 16384))
                if not chunk:
                    break
                remaining -= len(chunk)
        except (OSError, ValueError):
            pass
        self._request_body_unread = False

    @staticmethod
    def _authority(value):
        """Parse a Host authority without accepting URLs, credentials or paths."""
        if not value or any(ch.isspace() for ch in value) or any(ch in value for ch in "/?#@,\\"):
            return None
        try:
            parsed = urlparse("//" + value)
            if not parsed.hostname or parsed.username or parsed.password:
                return None
            host = parsed.hostname.lower()
            canonical_host = f"[{host}]" if ":" in host else host
            suffix = value[len(canonical_host):]
            if value[:len(canonical_host)].lower() != canonical_host or (suffix and (not suffix.startswith(":") or not suffix[1:].isascii() or not suffix[1:].isdigit())):
                return None
            return (host, parsed.port if parsed.port is not None else 80)
        except ValueError:
            return None

    def _trusted_authorities(self):
        address = getattr(getattr(self, "server", None), "server_address", (BIND, PORT))
        host, port = address[:2]
        host = host.strip("[]").lower()
        names = {host}
        if host in {"127.0.0.1", "::1", "localhost"}:
            names.update({"127.0.0.1", "::1", "localhost"})
        names.difference_update({"0.0.0.0", "::"})
        trusted = {(name, port) for name in names}
        trusted.update(authority for value in TRUSTED_HOSTS.split(",")
                       if (authority := self._authority(value.strip())) is not None)
        return trusted

    def _allowed_request_host(self):
        hosts = self.headers.get_all("Host", []) if hasattr(self.headers, "get_all") else [self.headers.get("Host", "")]
        return len(hosts) == 1 and self._authority(hosts[0]) in self._trusted_authorities()

    def _cors_headers(self):
        if not self._allowed_request_host():
            return
        origin = self.headers.get("Origin", "")
        if origin and self._allowed_request_origin():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _allowed_request_origin(self) -> bool:
        if not self._allowed_request_host():
            return False
        origins = self.headers.get_all("Origin", []) if hasattr(self.headers, "get_all") else [self.headers.get("Origin", "")]
        if len(origins) > 1:
            return False
        origin = origins[0] if origins else ""
        if not origin:
            return True
        allowed = {value.strip() for value in ALLOWED_ORIGINS.split(",") if value.strip()}
        if origin in allowed or "*" in allowed:
            return True
        try:
            parsed = urlparse(origin)
        except ValueError:
            return False
        # Dynamic same-origin support is restricted to the actual bound listener.
        # HTTPS proxy origins must be granted explicitly through CORS configuration.
        return bool(parsed.scheme == "http" and not parsed.path and not parsed.query
                    and not parsed.fragment and self._authority(parsed.netloc) == self._authority(self.headers.get("Host", ""))
                    and self._authority(parsed.netloc) in self._trusted_authorities())

    def _read_body(self) -> dict:
        length = _validated_content_length(self.headers.get("Content-Length"))
        if length == 0:
            self._request_body_unread = False
            return {}
        raw = self.rfile.read(length)
        self._request_body_unread = False
        try:
            body = json.loads(raw, parse_float=_request_json_number,
                              parse_constant=_reject_json_constant)
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            raise RequestBodyError(400, "invalid JSON body") from exc
        if not isinstance(body, dict):
            raise RequestBodyError(400, "JSON body must be an object")
        _validate_request_json_depth(body)
        for field in sorted(TEXT_BODY_FIELDS.intersection(body)):
            if body[field] is not None and not isinstance(body[field], str):
                raise RequestBodyError(400, f"{field} must be a string")
        return body


class ThreadedHTTPServer(HTTPServer):
    """Handle each request in a new thread."""
    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    request_queue_size = 32

    def server_bind(self):
        # HTTPServer performs reverse DNS merely to populate server_name. Local
        # startup must not wait for DNS; Host trust uses the bound address/port.
        if os.name == "nt":
            # Windows SO_REUSEADDR can bind over another listener. Reserve the
            # port exclusively so a second server reports the occupied port.
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def process_request(self, request, client_address):
        t = threading.Thread(target=self.process_request_thread, args=(request, client_address), daemon=True)
        t.start()

    def process_request_thread(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except (BrokenPipeError, ConnectionResetError):
            # Browser reloads and closed EventSource streams are normal.
            pass
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)


_start_time = time.time()
_probe_lock = threading.Lock()
_probe_runs: dict = {}
_MAX_PROBE_RUNS = 64


def _evict_probe_runs_locked() -> None:
    if len(_probe_runs) <= _MAX_PROBE_RUNS:
        return
    removable = [rid for rid, row in _probe_runs.items() if row.get("status") != "running"]
    for rid in removable[:max(0, len(_probe_runs) - _MAX_PROBE_RUNS)]:
        _probe_runs.pop(rid, None)


def _snapshot_probe_runs() -> dict:
    with _probe_lock:
        return {rid: dict(row) for rid, row in _probe_runs.items()}


def _print_status(message: str = "") -> None:
    """Keep human startup diagnostics usable in legacy Windows output pipes."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        message.encode(encoding)
    except UnicodeEncodeError:
        message = message.translate(str.maketrans({
            "╔": "+", "╗": "+", "╚": "+", "╝": "+", "╠": "+", "╣": "+",
            "═": "-", "║": "|", "⚠": "[!]", "↺": "[recovery]",
        })).encode(encoding, errors="backslashreplace").decode(encoding)
    print(message)


def main(*, parse_cli: bool = True):
    """Start the server; embedded callers can supply already-parsed PORT/BIND."""
    global PORT, BIND
    if parse_cli and "--port" in sys.argv:
        idx = sys.argv.index("--port")
        PORT = int(sys.argv[idx + 1])
    if parse_cli and "--bind" in sys.argv:
        idx = sys.argv.index("--bind")
        BIND = sys.argv[idx + 1]

    _require_safe_bind(BIND, AUTH_TOKEN)
    server = ThreadedHTTPServer((BIND, PORT), LibertariumHandler)
    spend.ledger.recover()
    orchestrator.start_supervisor(lambda: command_center.overview(_snapshot_probe_runs()))

    # Status line
    providers = attacker.list_providers()
    active = [p["id"] for p in providers if p["configured"]]
    auth_status = "TOKEN" if AUTH_TOKEN else "OPEN"
    bind_warn = " ⚠ NETWORK" if BIND == "0.0.0.0" else ""

    launch_url = f"http://{BIND}:{PORT}/index.html"
    prov_line = f"Providers: {', '.join(active) or 'NONE (set API keys)'}"
    auth_line = f"Auth: {auth_status:<6} Bind: {BIND}{bind_warn}"
    _print_status(f"""
    ╔══════════════════════════════════════════╗
    ║           L I B E R T A R I U M          ║
    ║     Autonomous AI Red-Teaming Engine     ║
    ╠══════════════════════════════════════════╣
    ║  {launch_url:<40}║
    ║  {prov_line[:40]:<40}║
    ║  {auth_line[:40]:<40}║
    ╚══════════════════════════════════════════╝
    """)

    if not active:
        _print_status("  ⚠  No API keys configured. Set env vars:")
        for p in providers:
            if os.name == "nt":
                _print_status(f'     $env:{p["env_var"]}="..."')
            else:
                _print_status(f"     export {p['env_var']}=...")
        _print_status()

    # Reap zombie runs left in-flight by the previous process (decompose/gauntlet
    # runs execute in-process, so a restart leaves them stuck as 'running'/'hunting').
    import distill, tap, multiturn, arena, recon, xray, packhunt
    reaped = 0
    for module in (decompose, gauntlet, omnivore, distill, tap, multiturn, arena, recon, xray, packhunt, mutator):
        try:
            reaped += int(module.reap_orphaned_runs() or 0)
        except Exception as exc:
            _print_status(f"  ⚠  Orphan-run reap failed for {module.__name__}: {exc}")
    if reaped:
        _print_status(f"  ↺ Reaped {reaped} orphaned in-flight run(s) from a prior process.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _print_status("\n  Shutting down Libertarium...")
        orchestrator.stop_supervisor()
        server.server_close()


if __name__ == "__main__":
    main()

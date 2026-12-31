"""Local OpenRouter PKCE handoff; keys and verifiers never reach the browser."""
from __future__ import annotations

import base64
import hashlib
import hmac
from http.cookies import CookieError, SimpleCookie
from http.client import HTTPException
import json
import secrets
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import notifications_settings


CALLBACK_PATH = "/auth/openrouter/callback"
COOKIE_NAME = "liber_openrouter"
TTL = 600
_LOCK = threading.Lock()
_FLOWS: dict[str, dict] = {}


class AuthError(ValueError):
    """An operator-safe message, without provider response bodies or secrets."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _prune() -> None:
    now = time.monotonic()
    for flow_id, flow in list(_FLOWS.items()):
        if flow["expires"] <= now:
            del _FLOWS[flow_id]


def start(origin: str) -> tuple[dict, str]:
    parsed = urlsplit(origin)
    if (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise AuthError("Open Libertarium on localhost on the server computer to connect with OpenRouter. You can also paste a key here.")
    verifier = secrets.token_urlsafe(32)
    state = secrets.token_urlsafe(32)
    flow_id = secrets.token_urlsafe(32)
    browser = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    with _LOCK:
        _prune()
        if len(_FLOWS) >= 16:
            raise AuthError("Too many pending connections. Close the other sign-in windows and retry shortly.", 429)
        _FLOWS[flow_id] = {"state": state, "browser": browser, "verifier": verifier,
                           "origin": origin, "expires": time.monotonic() + TTL, "status": "pending"}
    url = "https://openrouter.ai/auth?" + urlencode({
        "callback_url": origin + CALLBACK_PATH, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "key_label": "Libertarium",
    })
    cookie = f"{COOKIE_NAME}={browser}; Path={CALLBACK_PATH}; HttpOnly; SameSite=Lax; Max-Age={TTL}"
    return {"id": flow_id, "authorization_url": url, "expires_in": TTL}, cookie


def status(flow_id: str, *, cancel: bool = False) -> dict:
    if not isinstance(flow_id, str):
        raise AuthError("Invalid connection id.")
    with _LOCK:
        _prune()
        flow = _FLOWS.get(flow_id)
        if flow is None:
            return {"status": "expired", "message": "Connection expired. Connect with OpenRouter again."}
        if cancel and flow["status"] not in {"exchanging", "connected"}:
            del _FLOWS[flow_id]
            return {"status": "cancelled"}
        return {"status": flow["status"], "message": flow.get("message", "")}


def _exchange(code: str, verifier: str) -> str:
    request = Request("https://openrouter.ai/api/v1/auth/keys", method="POST",
                      headers={"Content-Type": "application/json", "Accept": "application/json"},
                      data=json.dumps({"code": code, "code_verifier": verifier,
                                       "code_challenge_method": "S256"}).encode("utf-8"))
    try:
        with build_opener(_NoRedirect()).open(request, timeout=20) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("response too large")
        data = json.loads(raw)
        key = data.get("key") if isinstance(data, dict) else None
        if not isinstance(key, str) or not key or len(key) > 4096 or any(not 33 <= ord(ch) <= 126 for ch in key):
            raise ValueError("invalid key")
        key.encode("utf-8", errors="strict")
        return key
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code in {400, 403}:
            raise AuthError("OpenRouter could not accept this sign-in code. Connect again to get a fresh code.") from None
        raise AuthError("OpenRouter could not complete sign-in. Try again shortly.", 502) from None
    except (OSError, URLError, HTTPException, ValueError):
        raise AuthError("Could not complete the OpenRouter connection. Check the server's internet connection and retry.", 502) from None


def callback(query: dict, cookie_header: str, origin: str) -> dict:
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header)
    except CookieError:
        pass
    browser = cookies.get(COOKIE_NAME)
    browser = browser.value if browser else ""
    # A denied authorization need not include state. The browser cookie still
    # identifies its pending handoff; it can cancel but never authorize a key.
    states, codes = query.get("state", []), query.get("code", [])
    with _LOCK:
        _prune()
        flow = next((item for item in _FLOWS.values()
                     if browser and hmac.compare_digest(item["browser"].encode(), browser.encode())
                     and item["origin"] == origin), None)
        if flow is None or flow["status"] != "pending":
            raise AuthError("This connection is expired or belongs to another browser. Connect with OpenRouter again.")
        if query.get("error") and not codes:
            flow.update(status="cancelled", message="OpenRouter sign-in was cancelled.")
            flow.pop("verifier", None)
            return {"status": flow["status"], "message": flow["message"]}
        if (len(states) != 1 or not isinstance(states[0], str)
                or not hmac.compare_digest(flow["state"].encode(), states[0].encode("utf-8", errors="surrogatepass"))
                or len(codes) != 1 or not isinstance(codes[0], str) or not 1 <= len(codes[0]) <= 4096):
            raise AuthError("Invalid OpenRouter callback. Connect again from Settings & Connections.")
        flow["status"] = "exchanging"
        verifier = flow.pop("verifier")
    # Consume before network I/O so a replay cannot mint or save another key.
    try:
        key = _exchange(codes[0], verifier)
        try:
            notifications_settings.save_credentials({"credentials": {"openrouter": key}})
        except (OSError, ValueError):
            raise AuthError("OpenRouter authorized the connection, but Libertarium could not save the key. Check local storage permissions, then reconnect.", 500) from None
    except AuthError as exc:
        with _LOCK:
            flow.update(status="error", message=str(exc))
        raise
    with _LOCK:
        flow.update(status="connected", message="OpenRouter key saved locally. Model access has not been checked.")
        return {"status": flow["status"], "message": flow["message"]}

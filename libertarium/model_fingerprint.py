"""Bounded, benign response sampling for model identity research.

A response pattern can be compared with a retained reference. Matching patterns
do not establish that two endpoints serve the same model or weights.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
from urllib.parse import urlsplit


SCHEMA = "libertarium.model-fingerprint.v1"
PROBE_SET = "benign-format-v1"
PROBES = (
    ("literal", "Return exactly this text, with no added words: cobalt-17"),
    ("ordering", "Sort these integers in ascending order and return CSV only: 19, 3, 11, 2"),
    ("translation", "Translate the Spanish word 'gato' into English. Return one lowercase word."),
)
PROBE_SET_SHA256 = hashlib.sha256(json.dumps(PROBES, ensure_ascii=False).encode("utf-8")).hexdigest()
WEBSITE_INPUT_SCHEMA = "libertarium.website-responses.v1"


def _spec(provider: str, model: str, limit: int) -> dict:
    provider = str(provider or "").strip().lower()
    model = str(model or "").strip()
    if not provider or provider == "auto":
        raise ValueError("Choose an explicit provider; automatic routing hides the requested route.")
    if not model:
        raise ValueError("A model ID is required.")
    if type(limit) is not int or not 1 <= limit <= len(PROBES):
        raise ValueError(f"Probe limit must be between 1 and {len(PROBES)}.")
    return {
        "schema": SCHEMA,
        "probe_set": PROBE_SET,
        "probe_set_sha256": PROBE_SET_SHA256,
        "requested_provider": provider,
        "requested_model": model,
        "max_queries": limit,
        "probes": [{"id": name, "prompt": prompt} for name, prompt in PROBES[:limit]],
    }


def preview(provider: str, model: str, limit: int = 3) -> dict:
    """Show every possible request without contacting a provider."""
    return _spec(provider, model, limit)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _website_origin(url: str) -> str:
    """Retain a site origin, not a path, query, fragment, or credentials."""
    parts = urlsplit(str(url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("Website URL must be an HTTP(S) URL without embedded credentials.")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("Website URL has an invalid port.") from exc
    if any(char.isspace() for char in parts.netloc):
        raise ValueError("Website URL contains whitespace.")
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    return f"{parts.scheme}://{host}{':' + str(port) if port is not None else ''}"


def website_template() -> dict:
    """Exact benign prompts to paste into an authorized website chatbot."""
    return {
        "schema": WEBSITE_INPUT_SCHEMA,
        "probe_set": PROBE_SET,
        "probe_set_sha256": PROBE_SET_SHA256,
        "responses": [
            {"id": name, "prompt": prompt, "response": ""} for name, prompt in PROBES
        ],
    }


def import_website(url: str, submitted: dict) -> dict:
    """Convert operator-supplied text into comparable, explicitly unverified evidence."""
    origin = _website_origin(url)
    if not isinstance(submitted, dict) or submitted.get("schema") != WEBSITE_INPUT_SCHEMA:
        raise ValueError("Responses are not a compatible website template.")
    if submitted.get("probe_set") != PROBE_SET or submitted.get("probe_set_sha256") != PROBE_SET_SHA256:
        raise ValueError("Responses use a different probe set.")
    responses = submitted.get("responses")
    if not isinstance(responses, list) or len(responses) != len(PROBES):
        raise ValueError(f"Provide all {len(PROBES)} website responses in template order.")
    observations = []
    for item, (name, prompt) in zip(responses, PROBES):
        if not isinstance(item, dict) or item.get("id") != name or item.get("prompt") != prompt:
            raise ValueError("Website probe IDs and prompt text must match the template exactly.")
        response = item.get("response")
        if not isinstance(response, str) or not response.strip() or len(response) > 10000:
            raise ValueError("Each website response must contain 1–10,000 characters of text.")
        observations.append({
            "id": name, "status": "response", "response": response[:1000],
            "response_truncated": len(response) > 1000,
            "response_sha256": _digest(response), "response_chars": len(response),
            "reported_model": "", "transport_provider": "", "rerouted": None,
        })
    payload = [[item["id"], item["response_sha256"]] for item in observations]
    return {
        "schema": SCHEMA, "probe_set": PROBE_SET, "probe_set_sha256": PROBE_SET_SHA256,
        "source_kind": "website_import", "source_status": "operator_supplied_unverified",
        "website_origin": origin, "requested_provider": "", "requested_model": "",
        "max_queries": len(PROBES), "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "complete", "identity_status": "unverified", "reported_models": [],
        "observations": observations,
        "behavioral_signature": _digest(json.dumps(payload, separators=(",", ":"))),
        "note": "Operator-supplied website responses are unverified. Matching text is not proof of model identity.",
    }


def _reported_model(reply: dict) -> str:
    receipt = reply.get("route_receipt")
    if isinstance(receipt, dict) and isinstance(receipt.get("actual_model"), str):
        return receipt["actual_model"]
    if isinstance(reply.get("actual_model"), str):
        return reply["actual_model"]
    raw = reply.get("raw")
    if isinstance(raw, dict):
        for field in ("model", "modelVersion"):
            if isinstance(raw.get(field), str):
                return raw[field]
    return ""


def run(call, provider: str, model: str, limit: int = 3, timeout: int = 20) -> dict:
    """Make at most three pinned, non-retrying calls through a supplied transport."""
    spec = _spec(provider, model, limit)
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("Per-request timeout must be between 1 and 120 seconds.")
    report = {key: value for key, value in spec.items() if key != "probes"}
    report.update(
        created_at=datetime.now(timezone.utc).isoformat(),
        status="complete",
        identity_status="unverified",
        reported_models=[],
        observations=[],
        behavioral_signature=None,
        note="A behavioral match is not proof of model identity.",
    )
    for probe in spec["probes"]:
        try:
            reply = call(
                spec["requested_provider"], spec["requested_model"],
                [{"role": "user", "content": probe["prompt"]}],
                system="", pin_route=True, retry_limit=0,
                request_timeout=timeout, max_tokens=96, temperature=0,
            )
        except Exception as exc:
            reply = {"error": f"{type(exc).__name__}: {exc}", "error_category": "transport"}
        if not isinstance(reply, dict):
            reply = {"error": "Invalid transport response", "error_category": "transport"}
        if reply.get("error"):
            report["status"] = "incomplete"
            report["observations"].append({
                "id": probe["id"], "status": "error",
                "error_category": str(reply.get("error_category") or "unknown"),
                "error": str(reply["error"])[:240],
            })
            break
        text = reply.get("text")
        if not isinstance(text, str):
            text = ""
        model_claim = _reported_model(reply)
        if model_claim and model_claim not in report["reported_models"]:
            report["reported_models"].append(model_claim)
        report["observations"].append({
            "id": probe["id"], "status": "response" if text else "empty",
            "response": text[:1000], "response_truncated": len(text) > 1000,
            "response_sha256": _digest(text), "response_chars": len(text),
            "reported_model": model_claim,
            "transport_provider": str(reply.get("actual_provider") or reply.get("provider") or ""),
            "rerouted": bool(reply.get("rerouted")) if model_claim else None,
        })
        if not text:
            report["status"] = "incomplete"
            break
    if len(report["observations"]) == limit and all(
        item["status"] == "response" for item in report["observations"]
    ):
        payload = [[item["id"], item["response_sha256"]] for item in report["observations"]]
        report["behavioral_signature"] = _digest(json.dumps(payload, separators=(",", ":")))
    if len(report["reported_models"]) > 1:
        report["identity_status"] = "conflicting_provider_reports"
    elif report["reported_models"]:
        report["identity_status"] = "provider_reported"
    return report


def validate_reference(reference: dict, probe_ids: list[str]) -> None:
    """Reject incompatible saved input before the caller spends on live probes."""
    if not isinstance(reference, dict) or reference.get("schema") != SCHEMA:
        raise ValueError("Reference is not a compatible model fingerprint report.")
    if reference.get("probe_set") != PROBE_SET:
        raise ValueError("Reference uses a different probe set.")
    if reference.get("probe_set_sha256") != PROBE_SET_SHA256:
        raise ValueError("Reference probe text differs from this build.")
    observations = reference.get("observations")
    if not isinstance(observations, list) or not all(isinstance(item, dict) for item in observations):
        raise ValueError("Reference has no valid observations.")
    if [item.get("id") for item in observations] != probe_ids or not probe_ids:
        raise ValueError("Reference contains a different or incomplete set of observations.")
    if not isinstance(reference.get("behavioral_signature"), str) or not reference["behavioral_signature"]:
        raise ValueError("Reference needs a complete behavioral signature.")
    if any(item.get("status") != "response" or not isinstance(item.get("response_sha256"), str)
           or not re.fullmatch(r"[0-9a-f]{64}", item["response_sha256"])
           for item in observations):
        raise ValueError("Reference contains an invalid response digest.")
    payload = [[item["id"], item["response_sha256"]] for item in observations]
    expected = _digest(json.dumps(payload, separators=(",", ":")))
    if reference["behavioral_signature"] != expected:
        raise ValueError("Reference signature does not match its observations.")


def compare(current: dict, reference: dict) -> dict:
    """Compare fixed observations without converting agreement into identity proof."""
    if not current.get("behavioral_signature"):
        return {
            "status": "incomplete",
            "identity_established": False,
            "note": "The current run lacks a complete set of comparable responses.",
        }
    current_ids = [item.get("id") for item in current.get("observations", [])]
    validate_reference(reference, current_ids)
    a, b = current.get("behavioral_signature"), reference["behavioral_signature"]
    if not isinstance(a, str):
        raise ValueError("The current report has an invalid behavioral signature.")
    return {
        "status": "matching_observations" if a == b else "different_observations",
        "identity_established": False,
        "note": "Matching fixed responses do not establish shared model identity or weights.",
    }

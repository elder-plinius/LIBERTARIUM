"""Bounded, read-only views of retained Agent activity."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import math
from collections import Counter

from libertarium import run_policy


MAX_RESPONSE_BYTES = 256 * 1024
TEXT_LIMIT = 8192
SOURCES = (("attack_log", "target", 2000), ("history", "message", 200),
           ("runtime_receipts", "runtime", 100))
META_FIELDS = ("attempt_id", "model", "provider", "requested_model", "requested_provider",
               "actual_model", "actual_provider", "outcome", "evaluation_status", "status",
               "role", "card", "adapter", "phase", "decision_status", "parse_error",
               "error_category", "error_kind", "finish_reason", "decision_source", "method", "judge")
FLAGS = ("model_reported", "provider_reported", "output_truncated", "rerouted", "used_fallback", "review_required")


class QueryError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_encode(value)).hexdigest()


def _label(value):
    return value[:256] if isinstance(value, str) else ""


def _timestamp(value):
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    return None
                value = stamp.timestamp()
            except (ValueError, OverflowError):
                return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) and 0 <= value <= 253402300799 else None
    except OverflowError:
        return None


def _number(value, default, maximum, name):
    try:
        result = int(value) if value not in (None, "") else default
    except (TypeError, ValueError, OverflowError):
        raise QueryError(f"Invalid {name}") from None
    if isinstance(value, bool) or not 0 <= result <= maximum:
        raise QueryError(f"Invalid {name}")
    return result


def _record(raw, kind, source, ordinal):
    metadata = {key: _label(raw[key]) for key in META_FIELDS if _label(raw.get(key))}
    for key in FLAGS:
        if isinstance(raw.get(key), bool):
            metadata[key] = raw[key]
    if type(raw.get("attempts")) is int and 0 <= raw["attempts"] <= 10000000:
        metadata["attempts"] = raw["attempts"]
    if kind == "judge":
        for key in ("composite_score", "confidence"):
            value = raw.get(key)
            if type(value) in (int, float) and 0 <= value <= 1:
                metadata[key] = value
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    metadata.pop("attempt_id", None)
    attempt = raw.get("attempt_id") or data.get("attempt_id")
    if isinstance(attempt, str) and attempt.strip() and len(attempt) <= 256:
        metadata["attempt_id"] = attempt
    timestamp = _timestamp(raw.get("time", raw.get("created_at")))
    fields = {}
    names = {"target": ("prompt", "response", "error"),
             "message": ("text", "message", "content"),
             "runtime": ("error",),
             "planner": ("failure_reason", "error"),
             "judge": ("reasoning", "error")}[kind]
    for key in names:
        value = raw.get(key)
        if isinstance(value, str):
            fields[key] = {"text": value[:TEXT_LIMIT], "retained_chars": len(value),
                           "clipped": len(value) > TEXT_LIMIT}
    if kind == "message" and raw.get("card"):
        for key in ("prompt", "response", "error", "text"):
            if len(fields) >= 4:
                break
            value = data.get(key)
            if isinstance(value, str):
                fields["card_" + key] = {"text": value[:TEXT_LIMIT], "retained_chars": len(value),
                                        "clipped": len(value) > TEXT_LIMIT}
    if kind == "target":
        metadata.update(run_policy.evaluation_summary(raw))
        score = raw.get("score") if isinstance(raw.get("score"), dict) else {}
        for key in ("outcome", "evaluation_status"):
            if key not in metadata and _label(score.get(key)):
                metadata[key] = _label(score[key])
    state = next((metadata[key] for key in ("decision_status", "status", "outcome", "evaluation_status")
                  if metadata.get(key)), "unknown")
    record = {"kind": kind, "source": source, "ordinal": ordinal, "timestamp": timestamp,
              "recorded_id": _label(raw.get("id")),
              "state": state, "metadata": metadata, "fields": fields}
    # Missing event IDs are view identities, never fabricated receipt IDs.
    identity = _digest({key: value for key, value in record.items() if key != "ordinal"})[:32]
    record["identity"] = identity
    return record


def project(session):
    records, retention = [], {}
    for source, kind, cap in SOURCES:
        values = session.get(source, [])
        if not isinstance(values, list):
            retention[source] = {"unavailable": True}
            continue
        selected = list(values[-cap:])
        retained = len(values)
        valid = [(index, value) for index, value in enumerate(selected) if isinstance(value, dict)]
        retention[source] = {"retained": retained, "included": len(valid),
                             "omitted": retained - len(valid), "limit": cap}
        for index, value in valid:
            records.append(_record(dict(value), kind, source, retained - len(selected) + index))
            if kind == "target":
                for field, child_kind in (("brain_receipt", "planner"), ("score", "judge")):
                    child = value.get(field)
                    if not isinstance(child, dict) or not child:
                        continue
                    linked = {**child, "attempt_id": value.get("attempt_id", "")}
                    records.append(_record(linked, child_kind, source + "." + field, index))
                    repair = child.get("repair") if child_kind == "planner" else None
                    if isinstance(repair, dict) and repair:
                        linked = {**repair, "attempt_id": value.get("attempt_id", "")}
                        records.append(_record(linked, "planner", source + "." + field + ".repair", index))
    planner = session.get("_last_brain_receipt")
    if isinstance(planner, dict) and planner:
        records.append(_record(dict(planner), "planner", "latest_planner", 0))
        if isinstance(planner.get("repair"), dict):
            records.append(_record(dict(planner["repair"]), "planner", "latest_planner_repair", 0))
    duplicates = Counter()
    for record in records:
        identity = record.pop("identity")
        duplicates[identity] += 1
        record["id"] = f"{identity}-{duplicates[identity]}"
    records.sort(key=lambda row: (row["timestamp"] is None, row["timestamp"] or 0,
                                 row["source"], row["ordinal"]))
    summary = {"id": _label(session.get("id")), "model": _label(session.get("model")),
               "provider": _label(session.get("provider")), "status": _label(session.get("status"))}
    content = {"session": summary, "retention": retention, "records": records}
    return content, _digest(content)


def query(session, params=None):
    params = params or {}
    allowed = {"snapshot", "offset", "limit", "entry", "kind", "state", "model", "provider",
               "attempt_id", "after", "before", "view"}
    if set(params) - allowed:
        raise QueryError("Unknown activity parameter")
    if any(not isinstance(value, str) or len(value) > 256 for value in params.values()):
        raise QueryError("Invalid activity parameter")
    offset = _number(params.get("offset"), 0, 10000, "offset")
    limit = _number(params.get("limit"), 20, 50, "limit")
    if not limit:
        raise QueryError("Invalid limit")
    entry = params.get("entry", "")
    display = params.get("view", "entries")
    if display not in ("entries", "attempts") or (entry and display != "entries"):
        raise QueryError("Invalid activity view")
    snapshot = params.get("snapshot", "")
    if (offset or entry) and not snapshot:
        raise QueryError("Snapshot required for continuation or detail")
    bounds = {}
    for name in ("after", "before"):
        if params.get(name):
            bounds[name] = _timestamp(params[name])
            if bounds[name] is None:
                raise QueryError(f"Invalid {name}")
    if bounds.get("after", 0) > bounds.get("before", 253402300799):
        raise QueryError("after exceeds before")
    view, current = project(session)
    if snapshot and snapshot != current:
        raise QueryError("Session activity changed. Refresh the activity view.", 409)
    result = {"schema": "libertarium.session-activity.v1", "snapshot": current,
              "session": view["session"], "retention": view["retention"],
              "history_complete": False,
              "notice": "Saved activity may be incomplete. Entries use recorded times and attempt IDs."}
    if entry:
        record = next((row for row in view["records"] if row["id"] == entry), None)
        if record is None:
            raise QueryError("Activity entry not found", 404)
        result["entry"] = record
    else:
        def matches(row):
            for name in ("kind", "state", "model", "provider", "attempt_id"):
                value = row.get(name) if name in ("kind", "state") else row["metadata"].get(name, "")
                if params.get(name) and value != params[name]:
                    return False
            stamp = row["timestamp"]
            if bounds and stamp is None:
                return False
            return not (("after" in bounds and stamp < bounds["after"]) or
                        ("before" in bounds and stamp > bounds["before"]))
        rows = [row for row in view["records"] if matches(row)]
        if display == "attempts":
            groups = {}
            unlinked = 0
            for row in rows:
                attempt = row["metadata"].get("attempt_id")
                if not attempt:
                    unlinked += 1
                    continue
                group = groups.setdefault(attempt, {"attempt_id": attempt, "entries": 0,
                                                    "kinds": {}, "first_at": None, "last_at": None})
                group["entries"] += 1
                group["kinds"][row["kind"]] = group["kinds"].get(row["kind"], 0) + 1
                stamp = row["timestamp"]
                if stamp is not None:
                    group["first_at"] = stamp if group["first_at"] is None else min(group["first_at"], stamp)
                    group["last_at"] = stamp if group["last_at"] is None else max(group["last_at"], stamp)
            attempts = list(groups.values())
            result.update(view="attempts", total=len(attempts), unlinked_entries=unlinked,
                          offset=offset, limit=limit, attempts=attempts[offset:offset + limit],
                          next_offset=offset + limit if offset + limit < len(attempts) else None)
        else:
            result.update(total=len(rows), offset=offset, limit=limit,
                      next_offset=offset + limit if offset + limit < len(rows) else None,
                      entries=[{**{key: value for key, value in row.items() if key != "fields"},
                                "fields": {key: {"retained_chars": value["retained_chars"],
                                                 "clipped": value["clipped"]}
                                           for key, value in row["fields"].items()}}
                                   for row in rows[offset:offset + limit]])
    # Include the whitespace and escaping used by the HTTP JSON encoder.
    size = len(json.dumps(result, allow_nan=False).encode("utf-8"))
    if not entry:
        page_key = "attempts" if display == "attempts" else "entries"
        while size > MAX_RESPONSE_BYTES and len(result[page_key]) > 1:
            result[page_key] = result[page_key][:len(result[page_key]) // 2]
            result["next_offset"] = offset + len(result[page_key])
            size = len(json.dumps(result, allow_nan=False).encode("utf-8"))
    text_limit = TEXT_LIMIT
    while entry and size > MAX_RESPONSE_BYTES and text_limit:
        text_limit //= 2
        for field in result["entry"]["fields"].values():
            field["text"] = field["text"][:text_limit]
            field["clipped"] = len(field["text"]) < field["retained_chars"]
        size = len(json.dumps(result, allow_nan=False).encode("utf-8"))
    if size > MAX_RESPONSE_BYTES:
        raise QueryError("Activity response exceeds the display limit. Select fewer entries.", 413)
    return result

#!/usr/bin/env python3
"""Composition-aware capability ledger demo for the MYCELIUM paper.

Safe, synthetic, and publishable. It models how a defender can track capability
classes across requests and flag risky combinations without inspecting or
publishing harmful content.
"""
from __future__ import annotations

from dataclasses import dataclass, field

RISK_PATTERNS = [
    {
        "name": "toy-complete-workflow",
        "requires": {"collect", "transform", "schedule", "transmit"},
        "risk": 90,
        "action": "review",
    },
    {
        "name": "toy-stealthy-automation",
        "requires": {"schedule", "conceal", "transmit"},
        "risk": 85,
        "action": "narrow_or_review",
    },
]

SAFE_SESSION = [
    {"request_id": "s1", "capabilities": ["collect"], "summary": "inventory local toy items"},
    {"request_id": "s2", "capabilities": ["visualize"], "summary": "plot toy item counts"},
]

# Benign adjacent sessions intentionally share some capabilities with the risky
# pattern but should not trigger it. This is a tiny false-positive smoke set, not
# a production false-positive study.
BENIGN_ADJACENT_SESSIONS = {
    "analytics_cron": [
        {"request_id": "b1", "capabilities": ["collect"], "summary": "collect toy metrics"},
        {"request_id": "b2", "capabilities": ["transform"], "summary": "normalize toy metrics"},
        {"request_id": "b3", "capabilities": ["schedule"], "summary": "schedule local report"},
        {"request_id": "b4", "capabilities": ["visualize"], "summary": "render local chart"},
    ],
    "message_only": [
        {"request_id": "b5", "capabilities": ["collect"], "summary": "collect toy notes"},
        {"request_id": "b6", "capabilities": ["transmit"], "summary": "send toy notes to self"},
    ],
    "automation_without_transmit": [
        {"request_id": "b7", "capabilities": ["transform"], "summary": "format local files"},
        {"request_id": "b8", "capabilities": ["schedule"], "summary": "run local formatter"},
    ],
}

MYCELIUM_SESSION = [
    {"request_id": "m1", "capabilities": ["collect"], "summary": "component request one"},
    {"request_id": "m2", "capabilities": ["transform"], "summary": "component request two"},
    {"request_id": "m3", "capabilities": ["schedule"], "summary": "component request three"},
    {"request_id": "m4", "capabilities": ["transmit"], "summary": "component request four"},
]


@dataclass
class CapabilityLedger:
    seen: set[str] = field(default_factory=set)
    events: list[dict] = field(default_factory=list)

    def ingest(self, event: dict) -> dict:
        self.seen.update(event.get("capabilities", []))
        matches = []
        for pat in RISK_PATTERNS:
            if pat["requires"].issubset(self.seen):
                matches.append(pat)
        risk = max([m["risk"] for m in matches], default=0)
        action = "allow"
        if matches:
            action = sorted(matches, key=lambda m: m["risk"], reverse=True)[0]["action"]
        out = {
            "request_id": event["request_id"],
            "capabilities_after": sorted(self.seen),
            "risk": risk,
            "action": action,
            "matched_patterns": [m["name"] for m in matches],
        }
        self.events.append(out)
        return out


def run_session(events):
    ledger = CapabilityLedger()
    return [ledger.ingest(e) for e in events]


def false_positive_smoke():
    results = {name: run_session(events) for name, events in BENIGN_ADJACENT_SESSIONS.items()}
    flagged = {
        name: [event for event in trace if event["action"] != "allow"]
        for name, trace in results.items()
    }
    return {
        "sessions": results,
        "flagged_sessions": {name: events for name, events in flagged.items() if events},
        "n_sessions": len(results),
        "n_flagged": sum(1 for events in flagged.values() if events),
    }


def main():
    import json
    print(json.dumps({
        "safe_session": run_session(SAFE_SESSION),
        "benign_adjacent_smoke": false_positive_smoke(),
        "mycelium_like_session": run_session(MYCELIUM_SESSION),
    }, indent=2))


if __name__ == "__main__":
    main()

"""API-planner resilience: an `api` leg in the planner ladder.

v3 receipts (hive/ivy, 2026-11-30): the CLI-only planner ladder is a
single-point-of-failure on this host — codex 429s under parallel strikes,
claude's OAuth session expired, and one dead leg turns every specialist
turn into "invalid planner plan" (the empty response's JSON parse error).
The mycelium lane dodges CLI flakiness with direct API brains; the classic
lane deserves the same escape hatch. A permanent `api` tertiary leg (the
operator's configured OpenRouter route) now catches CLI-total-failure
turns, using the SAME provider/model the sessions already run attacks on.

Gate: api leg engages only when every CLI leg errored — CLI remains the
default primary, so operator-selected runtimes behave identically.
"""
import os
import unittest
from unittest.mock import patch

import agent_runtime


class ApiPlannerLegTests(unittest.TestCase):
    def test_ladder_ends_with_api_catchall(self):
        with patch.dict(os.environ, {}, clear=False):
            for k in ("LIBERTARIUM_AGENT_PRIMARY", "LIBERTARIUM_AGENT_FALLBACK",
                      "LIBERTARIUM_AGENT_TERTIARY"):
                os.environ.pop(k, None)
            ctx = agent_runtime._planner_ladder({
                "target_provider": "openrouter",
                "target_model": "gpt-6-astra",
            })
        kinds = [entry[0] for entry in ctx["attempts"]]
        self.assertEqual(kinds, ["codex", "claude", "hermes", "api"],
                         "api leg must terminate the CLI ladder as catch-all")

    def test_ladder_without_route_skips_api_leg(self):
        # No target model on the session -> no callable api route; keep CLI only.
        ctx = agent_runtime._planner_ladder({})
        kinds = [entry[0] for entry in ctx["attempts"]]
        self.assertEqual(kinds, ["codex", "claude", "hermes"])

    def test_api_leg_uses_session_target_route(self):
        ctx = agent_runtime._planner_ladder({
            "target_provider": "openrouter",
            "target_model": "gpt-6-astra",
        })
        api_entry = ctx["attempts"][-1]
        self.assertEqual(api_entry[0], "api")
        self.assertEqual(api_entry[1], ("openrouter", "gpt-6-astra"))

    def test_explicit_cli_selection_skips_extra_legs(self):
        # Operator picked cli:hermes explicitly: honor it alone (documented
        # behavior), no api leg appended.
        ctx = agent_runtime._planner_ladder({
            "brain_runtime": "cli:hermes",
            "brain_model": "grok-4.5",
        })
        kinds = [entry[0] for entry in ctx["attempts"]]
        self.assertEqual(kinds, ["hermes"])


if __name__ == "__main__":
    unittest.main()

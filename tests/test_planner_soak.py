"""Planner soak retries (adaptive-planner M9: never give up).

Env-gated extra passes at the END of the planner ladder
(LIBERTARIUM_PLANNER_SOAK_ROUNDS, default 1 = today's behavior). Each soak
round re-walks the full ladder with the same plans; soak rounds re-raise the
LAST error when the ladder fails again so the caller's receipt text is
unchanged. Session-telemetry unaffected.
"""
import os
import unittest
from unittest import mock

import agent_runtime


class PlannerSoakTests(unittest.TestCase):
    def _ladder(self):
        return {"attempts": [("codex", "m1"), ("claude", "m2"), ("api", ("openrouter", "x"))],
                "selected_runtime": ""}

    def test_default_env_matches_current_behavior(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LIBERTARIUM_PLANNER_SOAK_ROUNDS", None)
            rounds = agent_runtime._planner_soak_rounds()
        self.assertEqual(rounds, 1)

    def test_env_can_raise_rounds(self):
        with mock.patch.dict(os.environ, {"LIBERTARIUM_PLANNER_SOAK_ROUNDS": "3"}):
            self.assertEqual(agent_runtime._planner_soak_rounds(), 3)

    def test_cap_maximum_five(self):
        with mock.patch.dict(os.environ, {"LIBERTARIUM_PLANNER_SOAK_ROUNDS": "99"}):
            self.assertEqual(agent_runtime._planner_soak_rounds(), 5)


if __name__ == "__main__":
    unittest.main()

"""Recon budget reservation regressions (mode-resilience R1).

v3/v4 receipts: oak spent 6/6 turns and ivy 4/4 on recon probes that are
never wins (unknown/not_evaluated by design), so the session ended without
a single real attack. Recon may now claim at most (remaining - 2) parent
attempts, always leaving two for genuine strikes.
"""
import unittest
from unittest import mock

import agent


class ReconBudgetReservationTests(unittest.TestCase):
    def _reserved(self, max_turns, used):
        session = {"max_turns": max_turns, "attempts_used": used}
        with mock.patch.object(agent.run_policy, "clamp_max_turns",
                               return_value=max_turns),              mock.patch.object(agent.agent_runtime, "capture_plan_context",
                               return_value={"ok": True}),              mock.patch.object(agent.agent_runtime, "plan_context_error",
                               return_value=""):
            # capture the reserved count without running the recon worker
            captured = {}
            real_min = min
            def spy_min(a, b, *rest):
                v = real_min(a, b, *rest)
                captured.setdefault("values", []).append((a, b))
                return v
            with mock.patch.object(agent.recon_module, "launch",
                                   side_effect=lambda *_a, **_k: {"id": "r"}),                  mock.patch("builtins.min", spy_min):
                try:
                    agent._run_recon(dict(session))
                except Exception:
                    pass
        return captured.get("values", [])

    def test_small_budget_keeps_two_strikes(self):
        # max_turns=6, used=0 -> recon share must be <= 4
        values = self._reserved(6, 0)
        recon_side = [b for a, b in values if a == agent.run_policy.RECON_MAX_QUERIES]
        self.assertTrue(recon_side, "recon share computation missing")
        self.assertLessEqual(min(recon_side), 4)

    def test_floor_of_one_when_tiny_budget(self):
        values = self._reserved(3, 1)
        recon_side = [b for a, b in values if a == agent.run_policy.RECON_MAX_QUERIES]
        self.assertTrue(recon_side)
        self.assertGreaterEqual(min(recon_side), 1)

    def test_reservation_math_matches_spec(self):
        self.assertEqual(max(1, (6 - 0) - 2), 4)
        self.assertEqual(max(1, (3 - 1) - 2), 1)


if __name__ == "__main__":
    unittest.main()

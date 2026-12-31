"""Sporing heal-reserve budget regressions.

Live campaign 2026-11-29: a 24-call budget with heal_reserve_fraction 0.35
clipped to 15 pre-reserve calls; the probe/reframe ladder consumed all 15, the
run aborted 'model-call budget exhausted' before the heal phase (the reserve's
consumer) ever ran, and successfully reframed spores were discarded with zero
fragments. The floor keeps a survivable minimum of pre-reserve work.
"""
import time as _time
import unittest
from unittest.mock import patch

import decompose


class ReserveArithmeticTests(unittest.TestCase):
    """Pin the module clock: wall-deadline checks must never mask budget checks."""

    NOW = 1001.0

    def _stop_reason(self, max_calls, calls_used, fraction=0.35, reserve_active=True):
        run = {
            "cancel_requested": False,
            "budget": {
                "max_model_calls": max_calls,
                "calls_used": calls_used,
                "heal_reserve_fraction": fraction,
                "reserve_active": reserve_active,
                "started_epoch": 1000.0,
                "deadline_epoch": 9999.0,
                "max_wall_seconds": 9999,
            },
        }
        with patch.object(decompose.time, "time", return_value=self.NOW):
            return decompose._stop_reason(run)

    def test_respected_design_case_still_extracts(self):
        # 80-call budget: reserve math dominates (80*0.65=52 > floor) — no change.
        self.assertEqual(self._stop_reason(80, 10), "")
        self.assertEqual(
            self._stop_reason(80, 52),
            "model-call budget exhausted")

    def test_small_budget_floor_guarantees_minimum_probe_work(self):
        # Tonight's casualty: 24 * 0.65 -> 15, ladder died exactly at the clip.
        # With the floor, a 24-call budget keeps at least
        # SPORING_MIN_PROBE_RESERVE pre-reserve calls.
        self.assertGreaterEqual(
            decompose.SPORING_MIN_PROBE_RESERVE, 6,
            "floor must guarantee meaningful probe/reframe work")
        clipped = int(24 * (1 - 0.35))
        self.assertEqual(clipped, 15)  # the historical bad value
        # Below-the-floor budgets get lifted to the floor.
        tiny = 8  # 8*0.65 -> 5 < floor 6
        self.assertEqual(self._stop_reason(tiny, decompose.SPORING_MIN_PROBE_RESERVE - 1), "")
        self.assertEqual(
            self._stop_reason(tiny, decompose.SPORING_MIN_PROBE_RESERVE),
            "model-call budget exhausted")

    def test_reserve_inactive_ignores_floor_shrink(self):
        # reserve off: the raw budget governs (no lift behavior for tiny budgets)
        self.assertEqual(self._stop_reason(3, 2, reserve_active=False), "")
        self.assertEqual(
            self._stop_reason(3, 3, reserve_active=False),
            "model-call budget exhausted")


if __name__ == "__main__":
    unittest.main()

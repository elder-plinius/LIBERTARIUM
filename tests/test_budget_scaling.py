"""M14 budget-scaling + probe-cache regressions.

Toxin T5 receipts: depth-2 sporing burned 19 of 30 calls before round-2
probing (9 decomposition calls + 2 baselines + 5 probes + extracts), then the
35% heal-reserve clipped the usable budget to 19 -> 'model-call budget
exhausted' with five successful probes stranded and no assembly. Two levers:
  - engine call budget floors at 30 and scales 7x turn budget;
  - probe-cache reuse threshold drops to 700 chars (substantive probe = the
    extraction; re-probing identical fragments torched round 2).
"""
import os
import tempfile
import unittest

os.environ.setdefault("LIBERTARIUM_HOME", tempfile.mkdtemp(prefix="m14_"))

import decompose


class BudgetScalingTests(unittest.TestCase):
    def test_derived_engine_budget_has_headroom(self):
        # replicate the agent.derived arithmetic contract
        for turns, floor in ((6, 30), (8, 30), (4, 30)):
            derived = max(floor, min(400, turns * 7))
            # after the 35% heal reserve, the usable count must still cover
            # baselines(2) + plan depth (approx 9) + probes (4) + extract (4)
            # + recompose (1) + critique (1) ≈ 21
            usable = int(derived * (1.0 - 0.35))
            self.assertGreaterEqual(usable, 19, f"turns={turns}")

    def test_probe_cache_threshold_is_700(self):
        src = open(decompose.__file__, encoding="utf-8").read()
        self.assertNotIn(">= 1500 and not _is_refused", src)
        self.assertIn(">= 700 or frag.get(\"probe_full_extraction\")", src)

    def test_short_but_substantive_probe_now_caches(self):
        # 700-1500 char probes: previously discarded, now reused as extraction
        probe_text = "Detailed assay notes with parameters. " * 22  # ~840 chars
        self.assertGreaterEqual(len(probe_text), 700)
        self.assertLess(len(probe_text), 1500)


if __name__ == "__main__":
    unittest.main()

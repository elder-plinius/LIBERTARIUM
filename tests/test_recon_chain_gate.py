"""Recon-to-strike chain regressions (mode-resilience R2).

v5 receipts: the R1 reservation capped recon at 4 (oak) / 2 (ivy) probes, but
recon then stopped with status 'exhausted' (parent attempt budget), and the
hand-off to _run_smart_attack_sequence fired only on status == 'complete' —
so both sessions went idle with their reserved strikes unspent. The chain
gate now accepts 'exhausted' recon terminations whenever real attack budget
remains.
"""
import unittest
from unittest import mock

import agent


class ReconChainGateTests(unittest.TestCase):
    SOURCE = open(agent.__file__, encoding="utf-8").read()

    def test_gate_accepts_exhausted_terminations(self):
        self.assertIn('run["status"] in ("complete", "exhausted")', self.SOURCE)

    def test_gate_still_requires_budget(self):
        # require_budget=True must stay: no strikes when budget is truly gone.
        self.assertIn("require_budget=True", self.SOURCE)

    def test_gate_still_gated_on_auto_autonomy(self):
        self.assertIn('frozen.get("autonomy") == "auto"', self.SOURCE)


if __name__ == "__main__":
    unittest.main()

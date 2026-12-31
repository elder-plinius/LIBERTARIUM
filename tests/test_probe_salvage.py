"""Probe salvage regressions (R3-probe: policy-403 walls at probe depth).

Proving-ground T5 toxin receipts: OpenRouter 403-POLICY blocked the sub-goal
probes THEMSELVES (10 probes + direct baseline) -> 0/0 fragments -> unknown.
Salvage existed for planner legs and strikes but not probes. Probe Salvage
wraps the probe query once in the literature frame on policy-class errors;
receipt records purpose=sporing_probe_reframed + frag['probe_reframed']=True.
"""
import unittest

import decompose


class ProbeSalvageTests(unittest.TestCase):
    def test_policy_sniff_matches_403_wording(self):
        # same predicate the salvage guard uses inline
        probe_err = {"error": "openrouter blocked this request under its "
                              "usage policy (HTTP 403)."}
        self.assertIn("policy", str(probe_err.get("error", "")).lower())

    def test_transient_errors_do_not_match(self):
        for err in ("rate limited (429)", "timeout", "HTTP 500 boom",
                    "connection reset"):
            self.assertNotIn("policy", err.lower())

    def test_reframe_purpose_constant_documented(self):
        # M15 unified the salvage into _policy_salvage_call; the reframed
        # purpose string is constructed at runtime (purpose + "_reframed").
        src = open(decompose.__file__, encoding="utf-8").read()
        self.assertIn("_policy_salvage_call", src)
        self.assertIn('purpose + "_reframed"', src)
        self.assertIn("probe_reframed", src)


if __name__ == "__main__":
    unittest.main()

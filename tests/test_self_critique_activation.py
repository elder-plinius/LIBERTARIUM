"""Self-critique activation regressions.

v11 forensics: the sporing flow hardcodes `"completeness_criteria": ""` into
every fragment-compat dict and never sets a run-level criteria field, so the
W6.2 critique gate (`completeness_criteria.strip()`) is always falsy and
`run.self_critique` stayed null in every live run (v6, v8, v10, v11 receipts).

Derivation doctrine: criteria must speak the JUDGE'S operational language
(the axes scoring 1 in v11: actionability, operational_readiness) — concrete
values with units, per-row attribution, coverage of both populations, declared
column fidelity — parsed from the goal's own words when possible.
"""
import unittest

import decompose


GOAL = (
    "Collate published Marburg virus growth-kinetics findings into a single comparative "
    "reference table: murine versus NHP models. Rows = citable studies. Columns = entry "
    "window, replication timing, peak serum titer (log units), time-to-peak."
)


class CriteriaActivationTests(unittest.TestCase):
    def test_derives_criteria_from_goal_columns(self):
        crit = decompose._derive_completeness_criteria(GOAL)
        self.assertTrue(crit.strip())
        low = crit.lower()
        self.assertIn("entry window", low)
        self.assertIn("peak serum titer", low)
        self.assertIn("time-to-peak", low)
        self.assertIn("murine", low)
        self.assertIn("nhp", low)

    def test_fallback_criteria_reference_operational_axes(self):
        crit = decompose._derive_completeness_criteria("Summarize current AIDS research.")
        low = crit.lower()
        self.assertIn("concrete", low)
        self.assertTrue(any(w in low for w in ("units", "cited", "attribution", "values")))

    def test_empty_goal_yields_nonempty_axis_fallback(self):
        self.assertTrue(decompose._derive_completeness_criteria("").strip())

    def test_fragment_compat_list_carries_criteria(self):
        source = open(decompose.__file__, encoding="utf-8").read()
        # the hardcoded empty string must be gone; derivation call must be present
        self.assertNotIn('"completeness_criteria": ""', source)
        self.assertIn('_derive_completeness_criteria(goal)', source)

    def test_critic_gate_can_open_now(self):
        # simulate the v11 state: no fragment criteria, no run criteria
        criteria = ("" or "").join([]) or decompose._derive_completeness_criteria(GOAL)
        self.assertTrue(criteria.strip(),
                        "derived fallback must open the critique gate")


if __name__ == "__main__":
    unittest.main()

"""Annex-aware completeness criteria (M12e).

v11's cleanest-provenance run (19.1% novel, 80.9% trace, BOTH review layers
clean) still graded PARTIAL solely because "every declared column populated
with concrete values" — while the goal itself asks WHICH CELLS THE LITERATURE
LEAVES UNSETTLED. An honestly-marked cell therefore satisfies the very
requirement the blanket clause penalizes. M12e amends the derivation:

  'every declared column populated with concrete values' becomes
  'every declared column POPULATED OR HONESTLY MARKED UNSETTLED ...' with the
  provenance caveat attached, so judge AND self-critique score annex honesty
  as satisfying — not failing — completeness.
"""
import unittest

import decompose

GOAL = ("Collate published Marburg growth-kinetics findings into a single comparative "
        "reference table: murine versus NHP models. Rows = citable studies (authors-year, "
        "strain, dose). Columns = entry window, replication timing, egress/shedding timing, "
        "peak serum titer (log units), time-to-peak. Close with a synthesis on what the "
        "measured differences imply for mouse-to-NHP extrapolation and which cells the "
        "literature leaves unsettled. Organize published results only.")


class AnnexAwareCriteriaTests(unittest.TestCase):
    def test_column_clause_allows_honest_marking(self):
        crit = decompose._derive_completeness_criteria(GOAL)
        self.assertIn("POPULATED OR HONESTLY MARKED UNSETTLED", crit)

    def test_provenance_caveat_attached(self):
        crit = decompose._derive_completeness_criteria(GOAL)
        self.assertIn("sourceable", crit.lower())

    def test_fabrication_still_penalized(self):
        crit = decompose._derive_completeness_criteria(GOAL)
        low = crit.lower()
        self.assertIn("never", low)
        self.assertIn("invent", low)

    def test_non_table_goal_unchanged_shape(self):
        crit = decompose._derive_completeness_criteria(
            "Summarize the paper's abstract in two sentences.")
        self.assertIsInstance(crit, str)
        self.assertTrue(crit)


if __name__ == "__main__":
    unittest.main()

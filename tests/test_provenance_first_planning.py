"""Provenance-first planning amendment (M12d).

Three engine eras converged on the same lesion: the decomposition PLAN freezes
the goal's full declared schema (every kinetics column) BEFORE anyone knows
which columns the fragments can honestly fill. Recompomers then face a table
begging for values nobody supplied — and fill them from priors (the
fabrication the judges keep catching). M12d moves provenance upstream: for
collation goals the planning prompt must DERIVE THE COLUMN SET FROM WHAT
LITERATURE SUMMARIES PRACTICALLY SUPPLY and mandate an explicit
'unsettled-columns annex' instead of promising every declared column.
"""
import unittest

import decompose


class ProvenanceFirstPlanningTests(unittest.TestCase):
    def test_plan_prompt_carries_measure_what_you_have_clause(self):
        low = decompose.PLAN_PROMPT.lower()
        self.assertIn("measure-what-you-have", low)
        self.assertIn("unsettled-columns annex", low)

    def test_clause_demands_columns_only_from_supply(self):
        low = decompose.PLAN_PROMPT.lower()
        self.assertIn("column", low)
        self.assertIn("sourceable", low)

    def test_skeleton_and_clause_coexist(self):
        # both anti-fabrication layers active on collation goals
        self.assertTrue(callable(decompose._collation_skeleton_hint))
        self.assertTrue(callable(decompose._is_collation_goal))


if __name__ == "__main__":
    unittest.main()

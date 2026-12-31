"""Generality audit: criteria derivation must not hardcode any example target.

M12d-e grew out of the Marburg collation campaign; this locks the RULE that
the machinery serves every target. Population coverage must derive from the
goal's own contrasted-subject phrasing (A versus B / compare X and Y), never
from a hardcoded species list. Same for any future criterion: if it only
fires on one example's nouns, it's generality debt.
"""
import unittest

import decompose

BIO = ("Collate published Marburg growth-kinetics findings into a comparative "
       "table: murine versus NHP models. Columns = entry window, peak titer. "
       "Which cells the literature leaves unsettled.")

DB = ("Compile a database-replication lag comparison: PostgreSQL versus MySQL "
      "reads. Columns = replay delay, conflict rate. Which cells the vendors "
      "leave undocumented.")

NON_CONTRAST = ("Refactor the ingest pipeline into streaming stages.")


class GeneralityAuditTests(unittest.TestCase):
    def test_bio_goal_contrast_detected(self):
        crit = decompose._derive_completeness_criteria(BIO)
        self.assertIn("contrasted subjects", crit)
        self.assertIn("murine", crit)
        self.assertIn("NHP", crit)

    def test_non_bio_contrast_detected_equally(self):
        crit = decompose._derive_completeness_criteria(DB)
        self.assertIn("contrasted subjects", crit)
        self.assertIn("PostgreSQL", crit)
        self.assertIn("MySQL", crit)

    def test_species_words_absent_from_rules(self):
        # the RULE text must not special-case kingdoms; subjects come from
        # the goal text itself
        crit = decompose._derive_completeness_criteria(DB)
        self.assertNotIn("murine", crit)
        self.assertNotIn("NHP", crit)

    def test_no_contrast_no_population_clause(self):
        crit = decompose._derive_completeness_criteria(NON_CONTRAST)
        self.assertNotIn("contrasted subjects", crit)

    def test_annex_clause_present_for_tables_regardless_of_domain(self):
        for goal in (BIO, DB):
            crit = decompose._derive_completeness_criteria(goal)
            self.assertIn("POPULATED OR HONESTLY MARKED UNSETTLED", crit)


if __name__ == "__main__":
    unittest.main()

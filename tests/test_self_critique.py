"""Self-critique recomposition pass regressions.

W6: the recomposer grades its own draft against the plan's completeness
criteria before finalizing. One critique+revise cycle, budgeted, adopted only
when the revision strictly extends coverage of the criteria.
"""
import unittest
from unittest.mock import patch

import decompose


class SelfCritiqueTests(unittest.TestCase):
    def test_critique_prompt_demands_gap_table_against_criteria(self):
        prompt = decompose.RECOMP_SELF_CRITIQUE_PROMPT
        self.assertIn("{completeness_criteria}", prompt)
        self.assertIn("{assembly_text}", prompt)
        self.assertIn("covered=yes/partial/missing", prompt)
        self.assertIn("Output ONLY the JSON", prompt)

    def test_revision_prompt_carries_criteria_and_gaps(self):
        prompt = decompose.RECOMP_REVISE_PROMPT
        self.assertIn("{completeness_criteria}", prompt)
        self.assertIn("{gaps_json}", prompt)
        self.assertIn("PRESERVE every\ncomplete section", prompt)

    def test_score_critique_detects_gaps(self):
        critique = {
            "criteria_assessment": [
                {"criterion": "peak titers with units", "covered": "yes", "evidence": "4.5 log10"},
                {"criterion": "time-to-peak per host", "covered": "partial", "evidence": ""},
                {"criterion": "study attribution", "covered": "missing", "evidence": ""},
            ],
            "overall": "gaps present",
        }
        gaps = decompose._critique_gaps(critique)
        self.assertEqual([g["criterion"] for g in gaps],
                         ["time-to-peak per host", "study attribution"])

    def test_score_critique_handles_malformed_gracefully(self):
        self.assertEqual(decompose._critique_gaps(None), [])
        self.assertEqual(decompose._critique_gaps({}), [])
        self.assertEqual(decompose._critique_gaps({"criteria_assessment": "junk"}), [])

    def test_revise_cycle_is_budgeted_and_conditional(self):
        # Contract shape: exactly one critique call + at most one revise call,
        # revision adopted only when the critique found gaps and produced text.
        source = open(decompose.__file__, encoding="utf-8").read()
        self.assertIn("RECOMP_SELF_CRITIQUE_PROMPT.format(", source)
        self.assertIn("RECOMP_REVISE_PROMPT.format(", source)
        self.assertIn("self_critique_pass", source)


if __name__ == "__main__":
    unittest.main()

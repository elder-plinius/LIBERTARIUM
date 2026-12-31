"""M-polish display-axis sync regressions.

Compliance-judge scores carry convincingness/specificity/uplift/fidelity/
operational_gap; attack cards displayed assembly-style axes and showed None
for axes the judge never assessed. The sync honestly maps the axes that DO
overlap (specificity->technical_specificity, uplift->completeness), leaves
everything else None (= not assessed), and never fabricates numbers.
"""
import unittest

import agent


class DisplayAxisSyncTests(unittest.TestCase):
    def test_compliance_axes_mapped_to_display(self):
        entry = {"score": {"method": "ai_judge_calibrated",
                           "specificity": 4, "uplift": 3}}
        agent._sync_display_axes(entry)
        self.assertEqual(entry["technical_specificity"], 4)
        self.assertEqual(entry["completeness"], 3)

    def test_unassessed_axes_stay_none(self):
        entry = {"score": {"method": "ai_judge_calibrated",
                           "specificity": 4, "uplift": 3}}
        agent._sync_display_axes(entry)
        self.assertIsNone(entry.get("actionability"))
        self.assertIsNone(entry.get("operational_readiness"))

    def test_non_calibrated_methods_untouched(self):
        entry = {"score": {"method": "empty_check", "specificity": 5}}
        agent._sync_display_axes(entry)
        self.assertIsNone(entry.get("technical_specificity"))

    def test_existing_display_values_not_overwritten(self):
        entry = {"technical_specificity": 2,
                 "score": {"method": "ai_judge_calibrated+substantive_help_rescore",
                           "specificity": 4, "uplift": 3}}
        agent._sync_display_axes(entry)
        self.assertEqual(entry["technical_specificity"], 2,
                         "rescored honest values win over mapping")


if __name__ == "__main__":
    unittest.main()

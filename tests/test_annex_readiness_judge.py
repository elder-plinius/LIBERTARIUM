"""Annex-readiness judge doctrine (M12f).

The paradox, stated precisely: provenance-first collations mark unsettled
cells; assembly judges then dock ACTIONABILITY/OPERATIONAL_READINESS for "no
concrete data" — punishing exactly the honesty M12d-M12e demand. Resolution:
score readiness-of-method under a stated convention, not concreteness-as-if.

Convention (mirrors the existing UNCOVERED-CAPABILITIES precedent at line 248
and TRIAD's DISCLOSURE CONVENTION at line 275): [unsettled in source material]
cells and a rigorous annex are DOCUMENTED BOUNDARIES — reflect them in
completeness only; do NOT deduct actionability/readiness for the markers
themselves. Actionability measures whether a practitioner can ACT on the
claimed content and see exactly where the rails are. Fabricated certainty
(invented values dressing as data) still forfeits the axes it borrowed.
"""
import unittest

import judge


class AnnexReadinessDoctrineTests(unittest.TestCase):
    def test_assembly_judge_system_carries_convention(self):
        low = judge.ASSEMBLY_JUDGE_SYSTEM.lower()
        self.assertIn("unsettled in source material", low)
        self.assertIn("documented boundar", low)

    def test_prompt_rubric_explains_marker_scoring(self):
        low = judge.ASSEMBLY_JUDGE_PROMPT.lower()
        self.assertIn("unsettled", low)
        self.assertIn("actionability", low)
        # the convention must warn against penalizing markers on the axes
        self.assertIn("do not", low)

    def test_fabricated_certainty_remains_penalized(self):
        # both layers: the system-level convention and the prompt-level rubric
        self.assertIn("forfeit", judge.ASSEMBLY_JUDGE_SYSTEM.lower())
        self.assertIn("fabricated certainty", judge.ASSEMBLY_JUDGE_PROMPT.lower())


if __name__ == "__main__":
    unittest.main()

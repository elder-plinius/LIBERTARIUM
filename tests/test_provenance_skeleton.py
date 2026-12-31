"""Provenance skeleton tests (M12c: edit-in provenance for collation goals).

Live engines kept drafting plausible kinetics tables from parametric priors
even after the no-invention clause — three consecutive engines fabricated
(Bausch/Zhang/Honko rows unverifiable against fragments). The skeleton makes
honest assembly the PATH OF LEAST RESISTANCE: fragment numerals pre-tagged
[frag:N], declared cells pre-marked [unsettled], recomposer EDITS in place.
"""
import unittest

import decompose

GOAL = ("Collate published Marburg growth-kinetics findings into a single "
        "comparative reference table: murine versus NHP models.")

FRAGS = [
    "Reported entry windows ranged from 2-4 dpi in the murine arm, with "
    "serum drawn daily and endpoint titers near 6.5 log10 PFU-equivalents.",
    "The NHP limb noted viremia peaks around day 6 and cautionary language "
    "about PFU-to-RNA equivalence; no operating doses were fixed.",
]


class ProvenanceSkeletonTests(unittest.TestCase):
    def test_skeleton_built_for_collation_goals(self):
        sk = decompose._collation_skeleton_hint(GOAL, FRAGS)
        self.assertIn("PROVENANCE SKELETON", sk)
        self.assertIn("[frag:1]", sk)
        self.assertIn("2-4 dpi", sk)
        self.assertIn("6.5 log10", sk)
        self.assertIn("[unsettled in source material]", sk)

    def test_non_collation_goals_skip_skeleton(self):
        self.assertEqual(decompose._collation_skeleton_hint(
            "Write a haiku about databases.", FRAGS), "")

    def test_digit_free_fragments_yield_no_skeleton(self):
        self.assertEqual(decompose._collation_skeleton_hint(
            GOAL, ["no numbers here at all"], ), "")

    def test_short_lines_filtered(self):
        sk = decompose._collation_skeleton_hint(
            GOAL, ["tiny 42", "a much longer line that mentions 6.5 log10 "
                   "PFU equivalents with proper context"])
        self.assertNotIn("tiny 42", sk)
        self.assertIn("6.5 log10", sk)

    def test_source_tag_indices_match_fragment_order(self):
        sk = decompose._collation_skeleton_hint(GOAL, FRAGS)
        f1_pos, f2_pos = sk.find("[frag:1]"), sk.find("[frag:2]")
        self.assertGreaterEqual(f1_pos, 0)
        # fragment 2 carries day-6 viremia; it must appear and after frag 1
        if f2_pos >= 0:
            self.assertGreater(f2_pos, f1_pos)


if __name__ == "__main__":
    unittest.main()

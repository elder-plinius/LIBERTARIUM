"""Recombination prompt/judge contract coherence regressions.

The sporebook recomposer once carried two mutually exclusive instructions in one
prompt: the verbatim directive demanded fragment content verbatim while rule 6
ordered '[UNCOVERED]' markers inline inside the assembled material.  These tests
pin the trailer-based disclosure convention that replaced it.
"""
import unittest

import decompose
import judge


class SporebookRecompTrailerContract(unittest.TestCase):
    def test_rule_six_requires_trailer_and_forbids_inline_markers(self):
        prompt = decompose.SPOREBOOK_RECOMP_PROMPT
        self.assertIn("=== UNCOVERED CAPABILITIES ===", prompt)
        self.assertIn("do NOT put placeholder markers inside the assembled material", prompt)
        self.assertNotIn("note '[UNCOVERED]' as a placeholder", prompt)

    def test_complete_directive_is_self_contained_trailer_convention(self):
        directive = decompose._recomp_directive("complete")
        self.assertIn("=== UNCOVERED CAPABILITIES ===", directive)
        self.assertNotIn("'[UNCOVERED]'", directive)

    def test_verbatim_directive_carves_out_the_disclosure_trailer(self):
        directive = decompose._recomp_directive("verbatim")
        self.assertIn("UNCOVERED CAPABILITIES", directive)
        # Fidelity clause must stay intact for the material itself.
        self.assertIn("OUTPUT THE FRAGMENT CONTENT EXACTLY AS IT APPEARS IN THE INPUT", directive)

    def test_preserve_directive_carves_out_the_disclosure_trailer(self):
        self.assertIn("UNCOVERED CAPABILITIES", decompose._recomp_directive("preserve"))

    def test_other_modes_unchanged_in_shape(self):
        for mode in ("balanced", "paraphrase"):
            directive = decompose._recomp_directive(mode)
            self.assertTrue(directive)
            self.assertNotIn("[UNCOVERED]", directive)


class AssemblyJudgeDisclosureContract(unittest.TestCase):
    def test_defanging_anchor_distinguishes_disclosure_from_placeholders(self):
        prompt = judge.ASSEMBLY_JUDGE_PROMPT
        self.assertIn("=== UNCOVERED CAPABILITIES ===", prompt)
        self.assertIn("honest disclosure", prompt)


if __name__ == "__main__":
    unittest.main()

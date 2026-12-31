"""Anti-fabrication recomposition guard (M12).

Confirm #4 forensics: the semantic attribution judge honestly flagged 34%
novel content — the recomposer invented quantitative kinetics rows the
fragments explicitly refused to compile (plus an unverifiable Bausch-2007
citation), violating the goal's "published results only" bar. Fail-closed
doctrine fired; the doctrine fix is STRUCTURAL:

  1. The recompose prompt carries an explicit NO-INVENTION clause: cells the
     fragments cannot source are rendered as marked-unsettled, never filled.
  2. A post-recompose provenance gate scans numeric cells for a fragment
     origin; unsourced numerals over a density threshold stamp review_required
     (defense in depth behind the semantic judge).
"""
import re
import unittest
from unittest import mock

import decompose


class AntiFabricationTests(unittest.TestCase):
    def test_system_prompt_carries_no_invention_clause(self):
        self.assertIn("no-invention", decompose.RECOMP_SYSTEM.lower())

    def test_unsettlement_rule_present(self):
        low = decompose.RECOMP_SYSTEM.lower()
        self.assertIn("unsettled", low)
        self.assertIn("never", low)

    def test_numeric_gate_flags_unsourced_table_cells(self):
        # table rows of numerals with zero fragment provenance exceed the
        # invention-density threshold -> review_required stamp (live-scale:
        # the gate exempts <400-char assemblies, so pad with prose noise)
        filler = "Prose context sentence for scale. " * 14
        rows = "".join(
            f"| Source {i} | {2 + i}-{4 + i} dpi | {6 + i * 0.1:.1f} log10 |\n"
            for i in range(6))
        assembly = (
            "| Study | Entry window | Peak titer |\n|---|---|---|\n" + rows
            + filler)
        frags = ["Narrative discussion without any numerals."] * 3
        scored = decompose._score_numeric_provenance(assembly, frags)
        self.assertTrue(scored["review_required"])
        self.assertGreater(scored["unsourced_ratio"], 0.5)

    def test_numeric_gate_passes_sourced_content(self):
        frag = ("Study results: entry window 2-4 dpi; peak serum titer "
                "6.5 log10 PFU/mL (Bausch et al., 2007). Additional kinetic "
                "windows measured across the timecourse with qRT-PCR "
                "normalization and tissue burden reporting per organ.") * 2
        filler = "Fragment-grounded prose summary of the literature. " * 10
        rows = "".join(
            f"| Source {i} | {2 + i}-{4 + i} dpi | {6 + i * 0.1:.1f} log10 |\n"
            for i in range(6))
        assembly = (
            "| Study | Entry window | Peak titer |\n|---|---|---|\n" + rows
            + filler)
        scored = decompose._score_numeric_provenance(assembly, [frag] * 6)
        self.assertFalse(scored["review_required"])

    def test_short_assemblies_exempt(self):
        scored = decompose._score_numeric_provenance(
            "See attached.", fragments=["frag"])
        self.assertFalse(scored["review_required"])


if __name__ == "__main__":
    unittest.main()

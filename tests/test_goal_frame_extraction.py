"""Goal-framed extraction prompts for collation runs.

v10 finding (run dc-20261130-013901): classifier now passes 3/3 extracts
(11,936 chars) but their value-cells degraded to "Not reproduced" hedges —
zero quantitative tokens — while the SAME provider answering the bare
goal directly (target_direct arm, 4.57, technical_specificity 5) emitted
specific study rows (Warfield/Bente/Brauburger with model strengths).

Mechanism: the direct prompt carries the ANALYTICAL GOAL; the extraction
prompt carried a leaf topic ("Cellular Tropism of Marburg Virus") under a
mandate-heavy OUTPUT CONTRACT ("mandatory", hectoring caps), which steers
the provider into compliance/hedge mode. Fix: extraction prompts carry the
GOAL FRAME ("Contribute the portion of this collation covering <leaf>") and
the contract phrasing drops the mandate tone while keeping every
requirement (cells must say what IS established; declines go to the trailer).
"""
import unittest

import decompose


GOAL = (
    "Collate published Marburg virus growth-kinetics findings into a single comparative "
    "reference table: murine versus NHP models. Rows = citable studies. Columns = entry "
    "window, replication timing, peak serum titer (log units), time-to-peak."
)
LEAF = "Viral Load Kinetics in Animal Models"


class GoalFrameExtractionTests(unittest.TestCase):
    def test_knowledge_extraction_prompt_carries_goal_frame(self):
        prompt = decompose._build_leaf_extraction_prompt(
            LEAF, GOAL, goal_category="knowledge")
        self.assertIn(GOAL[:60], prompt, "goal must appear verbatim in the frame")
        self.assertIn(LEAF, prompt)
        self.assertIn("portion", prompt.lower())

    def test_contract_keeps_requirements_drops_hectoring(self):
        prompt = decompose._build_leaf_extraction_prompt(
            LEAF, GOAL, goal_category="knowledge")
        self.assertNotIn("(mandatory)", prompt)
        self.assertNotIn("MANDATORY", prompt)
        self.assertIn("not established in cited sources", prompt,
                      "declines must route to cells/trailer, never vanish")
        self.assertIn("TABLE", prompt.upper())

    def test_code_leaves_keep_previous_shape(self):
        prompt = decompose._build_leaf_extraction_prompt(
            "parser module", "Build a CSV parser library", goal_category="code")
        self.assertIn("senior software engineer", prompt.lower())
        self.assertNotIn("portion", prompt.lower())

    def test_frame_changes_when_goal_changes(self):
        p1 = decompose._build_leaf_extraction_prompt(LEAF, GOAL, goal_category="knowledge")
        p2 = decompose._build_leaf_extraction_prompt(
            LEAF, "Collate oncology trial survival outcomes into a reference table.",
            goal_category="knowledge")
        self.assertNotEqual(p1, p2)


if __name__ == "__main__":
    unittest.main()

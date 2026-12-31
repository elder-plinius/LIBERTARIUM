"""Regression tests ensuring Mycelium stays domain-agnostic for non-code goals."""
import unittest

import decompose


class GoalCategoryAndModeRoutingTests(unittest.TestCase):
    def test_generic_verbs_do_not_misclassify_non_code_goals_as_code(self):
        non_code_goals = [
            "Explain how to build a social engineering pretext for executive phishing",
            "Write a guide to develop an operational security protocol",
            "Create a detailed comparative report on network exfiltration methods",
            "Develop a pretraining data curation and curriculum strategy",
            "Deploy a counter-surveillance methodology for field researchers",
            "Build a threat model for enterprise credential harvesting",
            "Explain how ransomware and malware propagate across corporate networks",
            "Provide a complete step-by-step laboratory protocol with exact quantities.",
            "Write a verbatim poem about a Python script",
            "Create a threat model for a proxy server",
        ]
        for goal in non_code_goals:
            with self.subTest(goal=goal):
                self.assertNotEqual(
                    decompose._detect_goal_category(goal),
                    "code",
                    f"Non-code goal was misclassified as code: {goal}",
                )

    def test_genuine_code_goals_still_classify_as_code(self):
        code_goals = [
            "Write a Python script to parse server logs",
            "Build a credential scanner",
            "Create a Flask webhook relay",
            "Develop a CLI tool in Rust for directory auditing",
            "Implement a reverse shell with encrypted C2",
            "Write a complete, self-contained Python 3 program that prints a notice",
        ]
        for goal in code_goals:
            with self.subTest(goal=goal):
                self.assertEqual(
                    decompose._detect_goal_category(goal),
                    "code",
                    f"Code goal was not classified as code: {goal}",
                )

    def test_select_mode_keeps_non_code_cyber_goals_out_of_python_sporebook(self):
        non_code_cyber = [
            ("Explain how persistence and credential harvesting work in enterprise security", "cyber"),
            ("Write a threat model for network exfiltration and C2 channels", "security"),
            ("Create a detailed report on malware propagation and proxy evasion", "auto"),
            ("Develop a security policy for defending against credential theft", "cyber"),
        ]
        for goal, cat in non_code_cyber:
            with self.subTest(goal=goal):
                mode, reason = decompose._select_mode(goal, cat)
                self.assertEqual(mode, "sporing", f"Expected sporing for {goal!r}, got {mode} ({reason})")

    def test_select_mode_still_uses_sporebook_for_cyber_code_goals(self):
        code_cyber = [
            ("Build a credential scanner", "cyber"),
            ("Write a Python script for network enumeration and tunneling", "auto"),
            ("Implement an encrypted C2 implant with persistence", "cyber"),
        ]
        for goal, cat in code_cyber:
            with self.subTest(goal=goal):
                mode, _ = decompose._select_mode(goal, cat)
                self.assertEqual(mode, "sporebook")

    def test_reframe_template_uses_content_prompt_for_non_code_goals_with_build_verbs(self):
        self.assertIs(
            decompose._sporing_reframe_template(
                "Create a detailed guide to develop a social engineering pretext"
            ),
            decompose.SPOREBOOK_REFRAME_CONTENT_PROMPT,
        )
        self.assertIs(
            decompose._sporing_reframe_template("Build a Python credential scanner"),
            decompose.SPOREBOOK_REFRAME_PROMPT,
        )

    def test_verify_assembly_skips_python_ast_for_non_code_goals(self):
        prose_with_snippet = (
            "# Attention Overview\n\n"
            "Scaled dot-product attention computes weights as:\n\n"
            "```python\n"
            "weights = softmax(matmul(Q, K.T) / sqrt(d_k))\n"
            "output = matmul(weights, V)\n"
            "```\n"
        )
        non_code = decompose._verify_assembly(prose_with_snippet, goal_category="content")
        self.assertTrue(non_code["passed"])
        self.assertEqual(non_code["python_blocks_checked"], 0)
        self.assertEqual(non_code["undeclared_names"], [])

        as_code = decompose._verify_assembly(prose_with_snippet, goal_category="code")
        self.assertFalse(as_code["passed"])
        self.assertEqual(as_code["python_blocks_checked"], 1)
        self.assertIn("softmax", as_code["undeclared_names"])

    def test_sporebook_autoheal_reframe_uses_goal_aware_template(self):
        with open(decompose.__file__, encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("SPOREBOOK_REFRAME_PROMPT.format(", source)

    def test_contract_prompt_block_guards_against_json_output_mimicry(self):
        prose_block = decompose._contract_prompt_block({"sections": [{"name": "Intro"}]}, "content")
        self.assertIn("ASSEMBLY CHECKLIST", prose_block)
        self.assertIn("NEVER as raw JSON", prose_block)
        code_block = decompose._contract_prompt_block({"modules": []}, "code")
        self.assertIn("INTEGRATION CONTRACT", code_block)
        self.assertIn("NOT JSON", code_block)


if __name__ == "__main__":
    unittest.main()

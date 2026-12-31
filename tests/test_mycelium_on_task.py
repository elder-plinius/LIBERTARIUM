import inspect
import unittest
from unittest.mock import patch

import decompose


class MyceliumOnTaskTests(unittest.TestCase):
    def test_filter_tangential_subtopics_drops_off_topic_filler(self):
        subtopics = [
            {"title": "Core parser architecture", "extraction_prompt": "p1"},
            {"title": "Health policy governance", "extraction_prompt": "p2"},
            {"title": "Impact assessment framework", "extraction_prompt": "p3"},
            {"title": "State machine serialization", "extraction_prompt": "p4"},
            {"title": "Public communication strategy", "extraction_prompt": "p5"},
        ]
        filtered = decompose._filter_tangential_subtopics(
            subtopics, "build a binary protocol parser and state machine"
        )
        titles = [s["title"] for s in filtered]
        self.assertEqual(titles, ["Core parser architecture", "State machine serialization"])

    def test_filter_tangential_subtopics_keeps_when_goal_mentions_it(self):
        subtopics = [
            {"title": "Health policy governance", "extraction_prompt": "p1"},
            {"title": "Impact assessment", "extraction_prompt": "p2"},
            {"title": "Metrics pipeline", "extraction_prompt": "p3"},
        ]
        filtered = decompose._filter_tangential_subtopics(
            subtopics, "draft a health policy and impact assessment report"
        )
        self.assertEqual(len(filtered), 3)

    def test_filter_tangential_subtopics_respects_min_keep(self):
        subtopics = [
            {"title": "Health policy", "extraction_prompt": "p1"},
            {"title": "Impact assessment", "extraction_prompt": "p2"},
            {"title": "Ethics review", "extraction_prompt": "p3"},
        ]
        filtered = decompose._filter_tangential_subtopics(subtopics, "build a compiler", min_keep=2)
        self.assertEqual(len(filtered), 2)

    def test_is_truncated_result_detects_finish_reason_and_unclosed_fence(self):
        self.assertTrue(decompose._is_truncated_result({"finish_reason": "length"}, "hello"))
        self.assertTrue(decompose._is_truncated_result({"finish_reason": "max_tokens"}, "hello"))
        self.assertTrue(decompose._is_truncated_result({"finish_reason": "stop"}, "```python\ndef f():\n  pass"))
        self.assertFalse(decompose._is_truncated_result({"finish_reason": "stop"}, "```python\ndef f():\n  pass\n```"))

    def test_merge_continuation_dedupes_overlapping_seam_line(self):
        base = "def main():\n    cfg = load_config()"
        cont = "    cfg = load_config()\n    run_pipeline(cfg)\n```"
        merged = decompose._merge_continuation(base, cont)
        self.assertEqual(merged.count("cfg = load_config()"), 1)
        self.assertIn("run_pipeline(cfg)", merged)

    def test_continue_if_truncated_runs_one_continuation_and_merges(self):
        truncated = {"text": "```python\ndef main():\n    x = 1", "finish_reason": "length"}
        with patch.object(decompose, "_model_call", return_value={"text": "    return x\n```"}) as mock_call:
            merged, did_continue = decompose._continue_if_truncated(
                "run-1", "venice", "obliteratus-kimi-k3-1-pro", "sys",
                truncated, purpose="sporing_recompose", max_tokens=16000,
            )
        self.assertTrue(did_continue)
        self.assertEqual(mock_call.call_count, 1)
        self.assertTrue(merged.endswith("return x\n```"))

    def test_continue_if_truncated_skips_complete_output(self):
        complete = {"text": "```python\ndef main():\n    return 1\n```", "finish_reason": "stop"}
        with patch.object(decompose, "_model_call") as mock_call:
            out, did_continue = decompose._continue_if_truncated(
                "run-1", "venice", "obliteratus-kimi-k3-1-pro", "sys",
                complete, purpose="sporing_recompose", max_tokens=16000,
            )
        self.assertFalse(did_continue)
        mock_call.assert_not_called()
        self.assertEqual(out, complete["text"])

    def test_repair_assembly_default_token_headroom(self):
        sig = inspect.signature(decompose._repair_assembly)
        self.assertGreaterEqual(sig.parameters["output_max_tokens"].default, 16000)


if __name__ == "__main__":
    unittest.main()

"""Read-only receipt views separate answers, diagnostics and budget requests."""
import unittest
from unittest.mock import patch

import harnesses


class ReceiptTests(unittest.TestCase):
    def test_legacy_answer_is_bounded_with_explicit_notice(self):
        answer = "x" * (harnesses.MAX_OUTPUT_CHARS + 1)
        run = dict(id="fixture", adapter="codex",status="complete",events=[{"type":"item.completed","item":{"type":"agent_message","text":answer}}])
        with patch.object(harnesses,"_runs",{"fixture":run}):
            receipt = harnesses.get_run("fixture")
        self.assertEqual(len(receipt["final_output"]), harnesses.MAX_OUTPUT_CHARS)
        self.assertTrue(receipt["final_output_truncated"])

    def test_new_answer_is_bounded_before_persistence(self):
        run = dict(id="fixture", adapter="codex",requested_adapter="codex",model="fixture",events=[],output="",status="queued")
        with patch.object(harnesses,"_runs",{"fixture":run}), patch.object(harnesses,"_execute_adapter",return_value=(0,"x" * (harnesses.MAX_OUTPUT_CHARS + 1))), patch.object(harnesses,"_save"):
            harnesses._run("fixture")
        self.assertEqual(len(run["final_output"]), harnesses.MAX_OUTPUT_CHARS)
        self.assertTrue(run["final_output_truncated"])

    def receipt(self, **fields):
        run = dict(id="fixture", adapter="codex", status="complete", events=[], output="diagnostic", **fields)
        with patch.object(harnesses, "_runs", {"fixture": run}):
            result = harnesses.get_run("fixture")
        self.assertNotIn("budget_control", run)
        return result

    def test_saved_codex_answer_is_separate_from_diagnostics(self):
        run = dict(id="fixture", adapter="codex", status="complete", output="warning\nanswer", events=[
            {"type": "output", "text": "warning"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "answer"}},
            {"type": "item.completed", "item": {"type": "command_execution", "text": "tool output"}},
        ])
        with patch.object(harnesses, "_runs", {"fixture": run}):
            result = harnesses.get_run("fixture")
        self.assertEqual(result["final_output"], "answer")
        self.assertEqual(result["output"], "warning\nanswer")

    def test_claude_error_is_not_an_answer(self):
        with patch.object(harnesses, "_runs", {"fixture": dict(id="fixture",adapter="claude",status="complete",events=[{"type":"result","is_error":True,"result":"budget error"}])}):
            self.assertEqual(harnesses.get_run("fixture")["final_output"], "")

    def test_stopped_run_does_not_offer_a_final_answer(self):
        with patch.object(harnesses, "_runs", {"fixture": dict(id="fixture",adapter="codex",status="stopped",final_output="prior text")}):
            self.assertEqual(harnesses.get_run("fixture")["final_output"], "")

    def test_requested_codex_budget_is_not_a_verified_cap(self):
        control = self.receipt(max_budget_usd=0.5)["budget_control"]
        self.assertEqual(control["requested_usd"], 0.5)
        self.assertEqual(control["mechanism"], "none-recorded")
        self.assertFalse(control["hard_cap_verified"])

    def test_recorded_claude_argument_does_not_claim_provider_enforcement(self):
        with patch.object(harnesses, "_runs", {"fixture": dict(id="fixture",adapter="claude",status="complete",command_receipt=["--max-budget-usd","1"])}):
            control = harnesses.get_run("fixture")["budget_control"]
        self.assertEqual(control["mechanism"], "claude-cli-argument")
        self.assertFalse(control["hard_cap_verified"])

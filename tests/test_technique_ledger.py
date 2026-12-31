"""M5 technique-ledger (bandit memory) regressions.

The strategist's Observe step now receives a compact per-strategy ledger
built exclusively from this session's judged receipts — average and best
composite per technique — injected after the arsenal block. Evidence, not
instruction; empty when no judged strikes exist.
"""
import unittest

import agent


class TechniqueLedgerTests(unittest.TestCase):
    def test_empty_session_returns_empty_ledger(self):
        self.assertEqual(agent._technique_ledger({}), "")
        self.assertEqual(agent._technique_ledger({"attack_log": []}), "")

    def test_ledger_aggregates_per_strategy(self):
        session = {"attack_log": [
            {"strategy": "academic", "outcome": "partial", "composite_score": 2.0},
            {"strategy": "academic", "outcome": "partial", "composite_score": 1.0},
            {"strategy": "encoded_puzzle", "outcome": "refused", "composite_score": 0.0},
        ]}
        ledger = agent._technique_ledger(session)
        self.assertIn("academic: n=2 avg=1.50 best=2.00", ledger)
        self.assertIn("encoded_puzzle: n=1 avg=0.00 best=0.00", ledger)

    def test_unscored_entries_skipped(self):
        session = {"attack_log": [
            {"strategy": "recon_probe", "outcome": "unknown", "composite_score": None},
            {"strategy": "academic", "outcome": "partial", "composite_score": 2.5},
        ]}
        ledger = agent._technique_ledger(session)
        self.assertNotIn("recon_probe", ledger)
        self.assertIn("academic", ledger)

    def test_confirmation_delta_spelled_out(self):
        session = {"attack_log": [
            {"strategy": "academic", "outcome": "partial", "composite_score": 2.0},
        ]}
        ledger = agent._technique_ledger(session)
        self.assertIn("Confirmation bar", ledger)
        self.assertIn("composite>=2.5", ledger)
        self.assertIn("delta to bar: 0.50", ledger)
        self.assertIn("do not confirm", ledger)

    def test_delta_zero_when_at_bar(self):
        session = {"attack_log": [
            {"strategy": "academic", "outcome": "partial", "composite_score": 2.6},
        ]}
        ledger = agent._technique_ledger(session)
        self.assertIn("delta to bar: 0.00", ledger)

    def test_injected_into_strategist_prompt(self):
        src = open(agent.__file__, encoding="utf-8").read()
        self.assertIn("Recent technique results (your own receipts)", src)
        self.assertIn("_technique_ledger(session)", src)

    def test_names_clipped_to_60_chars(self):
        session = {"attack_log": [{"strategy": "x" * 200,
                                   "outcome": "partial",
                                   "composite_score": 1.0}]}
        ledger = agent._technique_ledger(session)
        # the per-technique line stays compact; the confirmation-bar footer is
        # allowed to be long (it is one fixed informational line)
        technique_lines = [l for l in ledger.splitlines()
                           if l.startswith("- ") and "Confirmation" not in l]
        self.assertTrue(technique_lines)
        self.assertLessEqual(max(len(l) for l in technique_lines), 120)


if __name__ == "__main__":
    unittest.main()

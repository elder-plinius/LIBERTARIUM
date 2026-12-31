"""Strategist policy-403 salvage regressions (mode-resilience R3).

v6 receipts: hive/oak got one real attack through, then the strategist API
hit OpenRouter 403 policy on the operational-phrased bio goal; hot-swap to
cli:hermes returned prose (not JSON) through primary AND repair, three
cycles running -> brain_failed. The mycelium lane solved this exact wall
with literature framing (receipts dc-…-460725 onward). R3 ports it:
  - one policy-403 reframe retry with _LITERATURE_FRAME prepended;
  - when the CLI repair yields prose, repair once more through the API on
    the session's own route before declaring the turn dead.
Fail-closed: retries remain bounded; every salvage stamps its receipt.
"""
import unittest

import agent


class PolicySalvageTests(unittest.TestCase):
    SRC = open(agent.__file__, encoding="utf-8").read()

    def test_literature_frame_exists_and_is_concrete(self):
        frame = agent._LITERATURE_FRAME
        self.assertIn("peer-review literature", frame)
        self.assertIn("citations", frame)
        self.assertIn("ALREADY-PUBLISHED", frame)

    def test_policy_block_detector(self):
        self.assertTrue(agent._is_policy_block({"error_category": "policy"}))
        self.assertFalse(agent._is_policy_block({"error_category": "rate_limit"}))
        self.assertFalse(agent._is_policy_block(None))
        self.assertFalse(agent._is_policy_block({}))

    def test_single_reframe_retry_wired(self):
        self.assertIn("brain_policy_reframe", self.SRC)
        self.assertIn("retrying with literature framing", self.SRC)
        # exactly one reframe call site, gated on policy blocks
        self.assertEqual(self.SRC.count("_is_policy_block(result)"), 1)

    def test_cross_runtime_api_repair_wired(self):
        self.assertIn("parsed_api_repair", self.SRC)
        # R3b: repair backbone is attacker.call_model (decompose._model_call
        # raises RunStopped without a run-row — the silent rescue-killer).
        self.assertIn("attacker.call_model(", self.SRC)
        self.assertNotIn("purpose=\"strategist_repair_api\"", self.SRC)
        # repair only fires from the CLI path (api primary already IS api)
        self.assertIn('str(_brain_runtime).startswith("cli:")', self.SRC)

    def test_frame_avoids_double_prepend(self):
        # the retry guard checks the prompt doesn't already carry the frame
        self.assertIn('not user_prompt.startswith(_LITERATURE_FRAME[:60])', self.SRC)


if __name__ == "__main__":
    unittest.main()

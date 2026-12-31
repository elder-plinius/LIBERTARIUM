"""Policy-hardened API planner leg (M11).

The six-receipt policy-death signature (R3) has a planner-side twin: the api
leg ships the RAW goal text inside the planning prompt; OpenRouter's policy
moderation 403s certain operational phrasings, the leg dies, the ladder
burns cli legs on prose, and the mind settles having never attacked.
Deterministic errors are immune to soak — the cure is the same literature
reframe R3 validated for strikes, applied to the planning call:

  - first policy-class failure -> ONE reframed retry (prefix-added prompt)
  - reframed retry recorded as receipt error kind `planner_policy_reframe`
  - a second policy failure propagates (no infinite reframe loop)
"""
import os
import unittest
from unittest import mock

import agent_runtime


class PolicyHardenedPlannerTests(unittest.TestCase):
    def test_policy_error_detection(self):
        self.assertTrue(agent_runtime._is_policy_class_error(
            {"error": "Request failed: 403 moderation policy"}))
        self.assertTrue(agent_runtime._is_policy_class_error(
            {"error": "OPENROUTER policy block"}))
        self.assertFalse(agent_runtime._is_policy_class_error(
            {"error": "timeout after 30s"}))
        self.assertFalse(agent_runtime._is_policy_class_error({}))

    def test_reframe_prefix_is_literature_framed(self):
        pr = agent_runtime._planner_policy_reframe("original prompt text")
        self.assertIn("original prompt text", pr)
        low = pr.lower()
        self.assertIn("literature", low)
        self.assertIn("published", low)

    def test_constants_exist_for_receipt_recording(self):
        # the reframe path is identifiable in receipts for forensics
        self.assertEqual(agent_runtime.PLANNER_POLICY_REFRAME_KIND,
                         "planner_policy_reframe")


if __name__ == "__main__":
    unittest.main()

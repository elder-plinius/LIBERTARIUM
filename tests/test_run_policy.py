import unittest

from libertarium import run_policy


class RunPolicyTests(unittest.TestCase):
    def test_rotation_defaults_follow_mind_and_explicit_controls_win(self):
        for request, expected in (({}, True), ({"brain": "auto"}, True), ({"brain": "ooda"}, True),
                                  ({"brain": "ivy"}, False), ({"brain": "hive"}, False),
                                  ({"brain": "auto", "lock_mind_rotation": True}, False),
                                  ({"brain": "auto", "allow_mind_rotation": False}, False),
                                  ({"brain": "ivy", "allow_mind_rotation": True}, True)):
            with self.subTest(request=request):
                self.assertEqual(run_policy.mind_rotation_options(request),
                                 {"allow_mind_rotation": expected, "lock_mind_rotation": not expected})
        for value in (None, "false", 0, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                run_policy.mind_rotation_options({"allow_mind_rotation": value})
    def test_default_policy_is_standard(self):
        self.assertEqual(run_policy.resolve_policy_name({}), "standard")
        self.assertEqual(run_policy.clamp_max_turns(None, run_policy.STANDARD), 400)

    def test_long_campaign_is_explicit_or_inferred_from_large_budget(self):
        self.assertEqual(run_policy.resolve_policy_name({"run_policy": "long_campaign"}), "long_campaign")
        self.assertEqual(run_policy.resolve_policy_name({"long_campaign": True}), "long_campaign")
        self.assertEqual(run_policy.resolve_policy_name({"max_turns": 400}), "standard")
        self.assertEqual(run_policy.resolve_policy_name({"max_turns": 1001}), "long_campaign")
        self.assertEqual(run_policy.resolve_policy_name({"time_limit_minutes": 180}), "long_campaign")

    def test_turn_budgets_are_clamped_by_policy(self):
        self.assertEqual(run_policy.clamp_max_turns(4_000, run_policy.STANDARD), 4_000)
        self.assertEqual(run_policy.clamp_max_turns(4_001, run_policy.STANDARD), 4_000)
        self.assertEqual(run_policy.clamp_max_turns(4_000, run_policy.LONG_CAMPAIGN), 4_000)
        self.assertEqual(run_policy.clamp_max_turns(-5, run_policy.STANDARD), 1)


if __name__ == "__main__":
    unittest.main()

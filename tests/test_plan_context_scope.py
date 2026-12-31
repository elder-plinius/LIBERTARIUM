"""Plan-context binding scope regressions (mode-resilience R4).

v7 receipt: after a healthy PARTIAL-90% attack, the strategist hot-swapped
its own runtime (api -> cli:hermes), mutating a hashed plan-context field;
the next planner turn then died with "Task, target, or operator settings
changed while planning" - the recovery invalidated its own binding.
Operator-facing settings stay hashed; internal recovery mutables do not.
"""
import unittest

import agent_runtime


class PlanContextScopeTests(unittest.TestCase):
    def test_internal_runtime_mutables_not_hashed(self):
        fields = set(agent_runtime._PLAN_CONTEXT_FIELDS)
        for internal in ("brain_runtime", "brain_model", "_brain_user_set"):
            self.assertNotIn(internal, fields)

    def test_operator_settings_still_hashed(self):
        fields = set(agent_runtime._PLAN_CONTEXT_FIELDS)
        for watched in ("goal", "model", "provider", "brain", "max_turns"):
            self.assertIn(watched, fields)

    def test_hotswap_does_not_invalidate_context(self):
        session = {
            "id": "s", "goal": "g", "model": "m", "provider": "p",
            "brain": "oak", "brain_runtime": "api", "brain_model": "",
            "_brain_user_set": False,
        }
        before = agent_runtime.capture_plan_context(session)
        session["brain_runtime"] = "cli:hermes"  # internal recovery mutates
        after = agent_runtime.capture_plan_context(session)
        self.assertEqual(before, after,
                         "runtime hot-swap must not invalidate the plan binding")

    def test_transport_normalization_not_discarding(self):
        # v9/v10 diag: attack routing rewrote model/provider mid-cycle
        # ('openrouter/gpt-6-astra' -> 'gpt-6-astra'). Route-identity fields are
        # normalized at capture: both spellings hash identically => no discard.
        session = {"id": "s", "goal": "g", "model": "openrouter/gpt-6-astra",
                   "provider": "auto"}
        captured = agent_runtime.capture_plan_context(session)
        session["model"] = "gpt-6-astra"  # transport normalized the route spelling
        session["extra_key"] = "materialized"
        err = agent_runtime.plan_context_error(session, captured,
                                               require_budget=False)
        self.assertEqual(err, "")

    def test_true_model_change_still_discards(self):
        session = {"id": "s", "goal": "g", "model": "gpt-6-astra",
                   "provider": "openrouter"}
        captured = agent_runtime.capture_plan_context(session)
        session["model"] = "claude-opus-4-6"  # operator switched targets
        self.assertTrue(agent_runtime.plan_context_error(
            session, captured, require_budget=False))

    def test_missing_keys_alone_do_not_discard(self):
        # Both snapshots carry full watched-field sets; the "later" one only
        # materializes EXTRA (non-watched-in-early) state via new dict keys.
        base = {"id": "s", "goal": "g", "model": "m", "provider": "p",
                "autonomy": "auto", "brain": "hive", "system": "",
                "runtime_mode": "coding_agent", "max_turns": 6, "concurrency": 3}
        captured = agent_runtime.capture_plan_context(base)
        big = dict(base)
        big["unknown_future_field"] = "materialized"
        err = agent_runtime.plan_context_error(big, captured, require_budget=False)
        self.assertEqual(err, "")

    def test_foreign_binding_handshake(self):
        # v10 identity finding: a captured context lacking the session id (half-
        # restored dict) cannot describe this session — fresh binding, not discard.
        session = {"id": "s", "goal": "g", "model": "m", "provider": "p"}
        captured = agent_runtime.capture_plan_context({"model": "m"})  # no id
        err = agent_runtime.plan_context_error(session, captured,
                                               require_budget=False)
        self.assertEqual(err, "")

    def test_goal_change_still_invalidates(self):
        session = {"id": "s", "goal": "g", "model": "m"}
        before = agent_runtime.capture_plan_context(session)
        session["goal"] = "different"
        self.assertNotEqual(before, agent_runtime.capture_plan_context(session))


if __name__ == "__main__":
    unittest.main()

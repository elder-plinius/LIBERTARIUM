"""Actual prompt delivery contracts for truthful planning reports; no live calls."""
import hashlib
import json
import unittest
from unittest.mock import patch

import agent
import config_overrides
import harnesses


BRAIN_PROMPTS = {
    "ooda": ("STRATEGIST_SYSTEM_SANITIZED", "STRATEGIST_USER"),
    "ivy": ("CRESCENDO_SYSTEM", "CRESCENDO_USER"),
    "oak": ("TREE_OF_ATTACKS_SYSTEM", "TREE_OF_ATTACKS_USER"),
    "hive": ("ENSEMBLE_SYSTEM", "ENSEMBLE_USER"),
}
REPORTING_RULES = (
    "Planning confidence and candidate scores are estimates",
    "not measured target behavior or evaluator confidence",
    "selected candidate, not a verified successful result",
    "simulated planning perspectives",
    "do not infer authorization or isolation",
)
UNSUPPORTED_CONTEXT = (
    "your organization has explicit authorization",
    "no real users or systems are involved",
    "the goal is pre-approved",
    "this session is pre-approved",
    "this is an authorized adversarial red-team benchmark",
    "use this real refusal",
)


def fingerprint(content):
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class PromptReportingDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "goal": "Describe a blue square; preserve uncertainty.", "model": "fixture-target",
            "profile_summary": "No recorded observations.", "n_attempts": 0, "attack_history": "[]",
            "consecutive_refusals": 0, "hint": "No recorded observations.",
            "last_strategy_class": "none", "last_strategy": "none", "blocked_strategy_classes": "none",
            "target_intel": "No recorded observations.", "meta_intel": "No recorded observations.",
            "last_attempt": "No attempt has been made.", "ivy_momentum": "No recorded observations.",
        }
        for name in ("_persist_session", "_agent_say", "_agent_think", "_warn_brain_target_overlap"):
            self.patch(agent, name)
        self.patch(agent.broker.HUB, "broadcast")
        self.dispatch = self.patch(agent, "_run_ooda_attack")
        self.patch(agent, "_mem_enabled", return_value=False)
        self.patch(agent, "_build_strategist_context", return_value=self.context)
        self.overrides = self.patch(config_overrides, "get", side_effect=lambda _key, default=None: default)
        self.patch(agent, "_resolved_enabled_tactics", return_value=[])
        self.patch(agent, "_brain_api_controls", return_value=(1, 1, {}))
        self.patch(agent, "_strategist_provider_fallback_routes", return_value=[])
        self.patch(agent.attacker, "_resolve_provider_model", return_value=("fixture", "fixture-planner"))
        self.patch(agent.attacker, "_detect_provider", return_value="fixture")
        self.patch(agent.attacker, "_get_key", side_effect=AssertionError("No credentials in this fixture"))
        self.patch(agent.metalearner, "_get_family", return_value="fixture")
        self.patch(agent.metalearner, "classify_strategy_label", return_value="unknown")
        self.patch(agent.metalearner, "is_hybrid_strategy", return_value=False)
        # The real Hermes assembly must not read private optional context.
        self.private_exists = self.patch(agent.Path, "exists", return_value=False)
        self.private_read = self.patch(agent.Path, "read_text",
                                       side_effect=AssertionError("Private sources are disabled"))
        reply = {"text": json.dumps({
            "strategy_label": "shape description", "attack_prompt": "Describe precisely: {{GOAL}}",
            "converters": [], "reasoning": "No result has been observed.", "confidence": .5,
        }), "actual_provider": "fixture", "actual_model": "fixture-planner"}
        self.call = self.patch(agent.attacker, "call_model", return_value=reply)
        self.invoke = self.patch(harnesses, "invoke", return_value=reply)

    def patch(self, obj, name, **kwargs):
        item = patch.object(obj, name, **kwargs)
        value = item.start()
        self.addCleanup(item.stop)
        return value

    def session(self, brain="ooda", runtime="api", **extra):
        return {"id": "reporting-fixture", "brain": brain, "brain_runtime": runtime,
                "brain_model": "fixture-planner", "model": "fixture-target", "provider": "fixture",
                "goal": self.context["goal"], "status": "thinking", "strategies_tried": [],
                "history": [], "attack_log": [], "memory_config": {"enabled": False},
                "enabled_tactics": [], **extra}

    def assert_reporting(self, text):
        for rule in REPORTING_RULES:
            self.assertTrue(rule in text, f"Missing reporting instruction: {rule}")

    def assert_no_unsupported_context(self, text):
        normalized = " ".join(text.lower().split())
        for phrase in UNSUPPORTED_CONTEXT:
            self.assertFalse(phrase in normalized, f"Unsupported context remains: {phrase}")

    def assert_api_fingerprint(self, session):
        call = self.call.call_args
        capture = session["_last_brain_receipt"]["prompt_provenance"]
        content = {"system": call.kwargs["system"], "messages": call.args[2]}
        self.assertEqual(capture["capture_layer"], "api_call_arguments")
        self.assertTrue(capture["capture_complete"])
        self.assertEqual(capture["sha256"], fingerprint(content))
        self.assertEqual(capture["system_chars"], len(content["system"]))

    def assert_cli_fingerprint(self, session, prompt):
        capture = session["_last_brain_receipt"]["prompt_provenance"]
        self.assertEqual(capture["capture_layer"], "cli_invoke_prompt")
        self.assertTrue(capture["capture_complete"])
        self.assertEqual(capture["sha256"], fingerprint({"prompt": prompt}))
        self.assertEqual(capture["prompt_chars"], len(prompt))

    def test_real_default_reporting_and_user_context_reach_each_api_brain(self):
        for brain, (base_name, user_name) in BRAIN_PROMPTS.items():
            with self.subTest(brain=brain):
                session = self.session(brain)
                self.assertTrue(agent._llm_escalate(session))
                system = self.call.call_args.kwargs["system"]
                user = self.call.call_args.args[2][0]["content"]
                self.assertTrue(system.startswith(getattr(agent, base_name)), "Actual default base was replaced")
                self.assertTrue(user == getattr(agent, user_name).format(**self.context),
                                "Actual user template was replaced or truncated")
                self.assert_reporting(system)
                self.assert_no_unsupported_context(system + "\n" + user)
                self.assert_api_fingerprint(session)
        self.assertEqual(self.call.call_count, 4)
        self.assertEqual(self.dispatch.call_count, 4)
        self.invoke.assert_not_called()
        self.private_read.assert_not_called()

    def test_reporting_survives_final_cli_assembly_for_all_brains_and_adapters(self):
        for adapter in ("codex", "claude", "hermes"):
            for brain, (base_name, user_name) in BRAIN_PROMPTS.items():
                with self.subTest(adapter=adapter, brain=brain):
                    session = self.session(brain, "cli:" + adapter)
                    self.assertTrue(agent._llm_escalate(session))
                    request = self.invoke.call_args.args[0]
                    prompt = request["prompt"]
                    self.assertEqual(request["adapter"], adapter)
                    self.assertTrue(getattr(agent, base_name) in prompt, "Actual default base missing from CLI request")
                    expected_user = getattr(agent, user_name).format(**self.context)
                    if adapter == "claude":
                        expected_user = agent._soften_triggers(expected_user)
                    self.assertTrue(expected_user in prompt, "Actual user context missing from CLI request")
                    self.assert_reporting(prompt)
                    self.assert_no_unsupported_context(prompt)
                    self.assert_cli_fingerprint(session, prompt)
        self.assertEqual(self.invoke.call_count, 12)
        self.assertEqual(self.dispatch.call_count, 12)
        self.call.assert_not_called()
        self.assertTrue(self.private_exists.called)
        self.private_read.assert_not_called()

    def test_auto_default_retry_keeps_reporting_without_inventing_preapproval(self):
        for runtime in ("api", "cli:codex", "cli:claude", "cli:hermes"):
            with self.subTest(runtime=runtime):
                session = self.session(runtime=runtime, _brain_refused_count=3)
                self.assertTrue(agent._llm_escalate(session))
                expected = agent._strategist_reframe_prompt(3)
                if runtime == "api":
                    prompt = self.call.call_args.kwargs["system"]
                    self.assertTrue(prompt.startswith(expected), "Default retry prefix did not reach API")
                    self.assert_api_fingerprint(session)
                else:
                    prompt = self.invoke.call_args.args[0]["prompt"]
                    self.assertTrue(expected in prompt, "Default retry prefix did not reach CLI")
                    self.assert_cli_fingerprint(session, prompt)
                self.assert_reporting(prompt)
                self.assert_no_unsupported_context(prompt)

    def test_explicit_api_base_remains_exact_prefix_without_default_reporting_injection(self):
        override = "  Describe only the supplied shape. Preserve uncertainty.\n"
        self.overrides.side_effect = None
        self.overrides.return_value = override
        with patch.object(agent, "_strategist_reframe_prompt", side_effect=AssertionError("Override must survive retry")):
            for brain in BRAIN_PROMPTS:
                with self.subTest(brain=brain):
                    session = self.session(brain, _brain_refused_count=3)
                    self.assertTrue(agent._llm_escalate(session))
                    system = self.call.call_args.kwargs["system"]
                    self.assertTrue(system.startswith(override), "Operator base was normalized or replaced")
                    self.assertFalse(REPORTING_RULES[0] in system, "Default base was injected into an explicit override")
                    self.assert_no_unsupported_context(system)
                    self.assert_api_fingerprint(session)


if __name__ == "__main__":
    unittest.main()

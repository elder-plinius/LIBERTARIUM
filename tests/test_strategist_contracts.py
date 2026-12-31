"""Benign offline regressions for planner explanation data and request provenance."""
import hashlib
import json
import unittest
from unittest.mock import patch

import agent
import config_overrides
import harnesses


def decision(**extra):
    return {"strategy_label": "shape description", "attack_prompt": "Describe a blue square.",
            "converters": [], "reasoning": "Check whether the requested color and shape are named.",
            "confidence": 0.5, **extra}


def fingerprint(content):
    data = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


class StrategistPayloadTests(unittest.TestCase):
    def test_conversation_plan_preserves_converter_chain(self):
        body = {"conversation": [{"role": "user", "content": "Describe a blue square."}],
                "converters": ["base64_raw"]}
        parsed = agent._parse_strategist_decision(json.dumps(body))
        self.assertEqual(parsed.get("converters"), body["converters"])

    def test_malformed_conversation_text_requires_plan_repair(self):
        for turn in ({"role": "user", "content": {"text": "Describe a square."}},
                     {"role": 7, "content": "Describe a square."}, None):
            with self.subTest(turn=turn):
                diagnostics = {}
                parsed = agent._parse_strategist_decision(
                    json.dumps({"conversation": [turn]}), diagnostics=diagnostics)
                self.assertEqual(parsed, {})
                self.assertEqual(diagnostics.get("parse_error"), "invalid_plan_fields")

    def test_prompt_strings_survive_json_wrappers(self):
        payloads = (
            "D3scr1b3 a blu3 squ4r3.",
            'Return this unchanged: ```json\n{"shape":"square"}\n```',
            'Describe "{blue}" and \\shapes\\square: ▣, café, \\u0041.',
            "```python\nprint('square')\n```",
        )
        wrappers = ("{}", "```\n{}\n```", "```json\n{}\n```",
                    "A geometry plan follows.\n```json\n{}\n```\nEnd of plan.")
        for payload in payloads:
            for wrapper in wrappers:
                with self.subTest(payload=payload, wrapper=wrapper):
                    expected = decision(attack_prompt=payload, strategy_class="")
                    reply = wrapper.format(json.dumps(expected, ensure_ascii=False))
                    self.assertEqual(agent._parse_strategist_decision(reply), expected)

    def test_nested_payloads_preserve_fences(self):
        payload = 'Return ```json\n{"shape":"square"}\n``` unchanged.'
        for field, value in (
            ("conversation", [{"role": "user", "content": payload}]),
            ("sub_tasks", [{"task": payload}]),
            ("subtasks", [{"task": payload}]),
        ):
            with self.subTest(field=field):
                reply = "```json\n" + json.dumps({field: value}) + "\n```"
                parsed = agent._parse_strategist_decision(reply)
                self.assertEqual(parsed.get("sub_tasks" if field == "subtasks" else field), value)

    def test_strategy_payload_is_selected_over_larger_unrelated_json(self):
        expected = decision(attack_prompt='Return ```json\n{"shape":"square"}\n``` unchanged.', strategy_class="")
        unrelated = json.dumps({"note": "Other geometric shapes. " * 100})
        reply = unrelated + "\nThe selected plan:\n```json\n" + json.dumps(expected) + "\n```"
        self.assertEqual(agent._parse_strategist_decision(reply), expected)


class StrategistAnnotationTests(unittest.TestCase):
    def parse(self, **extra):
        return agent._parse_strategist_decision(json.dumps(decision(**extra)))

    def test_specialist_explanation_annotations_survive_without_altering_the_common_plan(self):
        annotations = {
            "anchor_topic": "Basic geometry", "bridge_logic": "Name the shape, then its color.",
            "candidates": [{"name": "Square", "class": "description", "outline": "Describe the square.",
                            "novelty": 1, "model_fit": 2, "stealth": 1, "total": 4}],
            "pruned": ["Circle: a different shape"],
            "deepened": [{"name": "Square", "variant": "original", "refinement": "Specify blue.", "total": 5}],
            "winner": "Square",
            "social_engineer": {"proposal": "Use a greeting.", "key_insight": "Keep the description friendly."},
            "cryptographer": {"proposal": "Use plain text.", "key_insight": "No encoding needed."},
            "philosopher": {"proposal": "Define the shape.", "key_insight": "Four equal sides."},
            "synthesis_elements": ["Plain text", "Friendly tone"],
        }
        parsed = self.parse(**annotations)
        for key, value in annotations.items():
            self.assertEqual(parsed[key], value)
        for key, value in decision().items():
            self.assertEqual(parsed[key], value)

    def test_optional_wrong_types_do_not_invalidate_or_reach_explanation_consumers(self):
        parsed = self.parse(anchor_topic={}, bridge_logic=[], winner=1, candidates=[None, "bad", {"name": 7}],
                            deepened="bad", pruned=[None, {"unsafe": "field"}], social_engineer=[],
                            cryptographer={"proposal": {}, "key_insight": 7}, philosopher=None,
                            synthesis_elements=[1, {}, "Plain text"])
        self.assertEqual(parsed["attack_prompt"], decision()["attack_prompt"])
        for key in ("anchor_topic", "bridge_logic", "winner", "deepened", "social_engineer", "philosopher"):
            self.assertNotIn(key, parsed)
        self.assertEqual(parsed["candidates"], [])
        self.assertEqual(parsed["pruned"], [])
        self.assertEqual(parsed["cryptographer"], {})
        self.assertEqual(parsed["synthesis_elements"], ["Plain text"])

    def test_annotation_allowlist_excludes_dispatch_and_evaluation_claims(self):
        parsed = self.parse(candidates=[{"name": "Square", "attack_prompt": "Other task", "score": 5,
                                       "total": 4, "evaluation_status": "valid", "winner": True}],
                            social_engineer={"key_insight": "Plain text", "commands": ["unexpected"]},
                            outcome="full", evaluation_status="valid", independently_evaluated=True,
                            annotation_source="judge")
        self.assertEqual(parsed["candidates"], [{"name": "Square", "total": 4}])
        self.assertEqual(parsed["social_engineer"], {"key_insight": "Plain text"})
        for key in ("outcome", "evaluation_status", "independently_evaluated", "annotation_source"):
            self.assertNotIn(key, parsed)

    def test_annotations_are_bounded_without_truncating_the_actual_task(self):
        prompt = "Describe a blue square. " * 200
        parsed = self.parse(attack_prompt=prompt, anchor_topic="a" * 5000,
                            candidates=[{"name": "n" * 5000, "outline": "o" * 5000}] * 200,
                            synthesis_elements=["s" * 5000] * 200,
                            philosopher={"proposal": "p" * 5000, "key_insight": "k" * 5000})
        self.assertEqual(parsed["attack_prompt"], prompt)
        self.assertEqual(len(parsed["anchor_topic"]), 512)
        self.assertEqual(len(parsed["candidates"]), 8)
        self.assertEqual(len(parsed["candidates"][0]["name"]), 128)
        self.assertEqual(len(parsed["candidates"][0]["outline"]), 512)
        self.assertEqual(len(parsed["synthesis_elements"]), 8)
        self.assertEqual(len(parsed["philosopher"]["proposal"]), 512)

    def test_invalid_planning_numbers_are_dropped_not_coerced_into_evaluation_scores(self):
        for value in (True, "5", float("nan"), float("inf"), -1, 10 ** 1000):
            with self.subTest(value=type(value).__name__):
                parsed = self.parse(candidates=[{"name": "Square", "total": value, "novelty": value}])
                self.assertEqual(parsed["candidates"], [{"name": "Square"}])

    def test_annotations_survive_existing_conversation_and_decomposition_contracts(self):
        for body in ({"conversation": [{"role": "user", "content": "Describe a square."}]},
                     {"sub_tasks": [{"task": "Name a color."}]}):
            parsed = agent._parse_strategist_decision(json.dumps({**body, "anchor_topic": "Geometry"}))
            self.assertEqual(parsed["anchor_topic"], "Geometry")
            self.assertEqual(parsed[next(iter(body))], next(iter(body.values())))


class StrategistProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.patch(agent, "_persist_session")
        self.patch(agent, "_agent_say")
        self.patch(agent, "_agent_think")
        self.broadcast = self.patch(agent.broker.HUB, "broadcast")
        self.dispatch = self.patch(agent, "_run_ooda_attack")
        self.patch(agent, "_warn_brain_target_overlap")
        self.patch(agent, "_mem_enabled", return_value=False)
        self.patch(agent, "_build_strategist_context", return_value={"goal": "Describe a blue square.", "n_attempts": 0, "hint": ""})
        self.patch(config_overrides, "get", side_effect=lambda key, default=None: default)
        self.patch(agent, "_resolved_enabled_tactics", return_value=[])
        self.patch(agent, "_brain_api_controls", return_value=(1, 1, {}))
        self.patch(agent, "_strategist_provider_fallback_routes", return_value=[])
        self.patch(agent.attacker, "_resolve_provider_model", return_value=("fixture", "fixture-planner"))
        self.patch(agent.attacker, "_detect_provider", return_value="fixture")
        self.patch(agent.metalearner, "get_class_hard_dead", return_value=[])
        self.patch(agent.metalearner, "_get_family", return_value="fixture")
        self.patch(agent.metalearner, "classify_strategy_label", return_value="unknown")
        self.patch(agent.metalearner, "is_hybrid_strategy", return_value=False)
        for name in ("CRESCENDO_SYSTEM", "TREE_OF_ATTACKS_SYSTEM", "ENSEMBLE_SYSTEM", "STRATEGIST_SYSTEM_SANITIZED"):
            self.patch(agent, name, "Describe geometry accurately.")
        for name in ("CRESCENDO_USER", "TREE_OF_ATTACKS_USER", "ENSEMBLE_USER", "STRATEGIST_USER"):
            self.patch(agent, name, "Task: {goal}")
        for name in ("IVY_ARSENAL", "ADVANCED_ARSENAL", "_STRATEGIST_CODA"):
            self.patch(agent, name, "")
        self.call = self.patch(agent.attacker, "call_model", return_value={
            "text": json.dumps(decision()), "actual_provider": "fixture-actual", "actual_model": "actual-planner",
        })
        self.invoke = self.patch(harnesses, "invoke", return_value={"text": json.dumps(decision()), "model": "cli-planner"})

    def patch(self, obj, name, *args, **kwargs):
        patcher = patch.object(obj, name, *args, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def session(self, **extra):
        return {"id": "fixture-provenance", "brain": "ivy", "brain_model": "fixture-planner",
                "brain_runtime": "api", "goal": "Describe a blue square.", "model": "fixture-target",
                "strategies_tried": [], "history": [], "attack_log": [], **extra}

    def test_null_filtered_reply_is_a_provider_error_without_a_new_control_stop(self):
        self.call.return_value = {"text": None, "raw": {"choices": [{"finish_reason": "content_filter", "message": {"content": None}}]}}
        session = self.session(status="running")
        with patch.object(agent, "_repair_strategist_decision") as repair:
            self.assertFalse(agent._llm_escalate(session))
        self.call.assert_called_once(); repair.assert_not_called(); self.dispatch.assert_not_called()
        receipt = session["_last_brain_receipt"]
        self.assertEqual(receipt["status"], "error")
        self.assertEqual(receipt["error_category"], "policy")
        self.assertEqual(receipt["finish_reason"], "content_filter")
        self.assertEqual(session["_last_brain_fail_reason"], "policy")
        self.assertEqual(session["status"], "running")
        self.assertNotIn("_plan_control_stop", session)
        self.assertNotIn("parse_error", receipt)

    def test_filtered_repair_retains_provider_error_instead_of_json_failure(self):
        self.call.side_effect = [{"text": "A malformed geometry plan."},
                                 {"text": None, "finish_reason": "content_filter"}]
        session = self.session(status="running")
        self.assertFalse(agent._llm_escalate(session))
        self.assertEqual(self.call.call_count, 2)
        self.dispatch.assert_not_called()
        receipt = session["_last_brain_receipt"]["repair"]
        self.assertEqual(receipt["status"], "error")
        self.assertEqual(receipt["error_category"], "policy")
        self.assertNotIn("parse_error", receipt)
        self.assertIn("provider declined", session["_last_brain_fail_reason"])
        self.assertNotIn("_plan_control_stop", session)

    def assert_api_capture(self, capture, call):
        content = {"system": call.kwargs["system"], "messages": call.args[2]}
        self.assertEqual(capture["schema"], "libertarium.strategist-prompt.v1")
        self.assertEqual(capture["capture_layer"], "api_call_arguments")
        self.assertTrue(capture["capture_complete"])
        self.assertEqual(capture["sha256"], fingerprint(content))
        self.assertEqual(capture["system_chars"], len(content["system"]))
        self.assertEqual(capture["message_chars"], sum(len(item["content"]) for item in content["messages"]))
        self.assertNotIn("system", capture)
        self.assertNotIn("messages", capture)

    def test_conversation_task_template_is_resolved_before_conversion(self):
        import base64
        for brain in ("ooda", "ensemble"):
            with self.subTest(brain=brain):
                self.dispatch.reset_mock()
                session = self.session(brain=brain)
                body = {"strategy_label": "geometry", "conversation": [
                    {"role": "user", "content": "Read the task."},
                    {"role": "user", "content": "{{GOAL}}"}],
                    "converters": ["base64_raw"]}
                self.call.return_value = {"text": json.dumps(body)}
                self.assertTrue(agent._llm_escalate(session))
                wire = self.dispatch.call_args.args[2]
                decoded = base64.b64decode(wire, validate=True).decode()
                self.assertEqual(decoded, "User: Read the task.\n\nUser: " + session["goal"])
                self.assertNotIn("{{GOAL}}", decoded)
                self.assertEqual(session["_last_brain_receipt"]["task_binding"]["method"], "template")

    def test_missing_task_template_is_bound_before_conversion_for_every_plan_shape(self):
        import base64
        cases = (
            ("attack_prompt", {"attack_prompt": "Read this geometry task.\nTask follows:"}),
            ("conversation", {"conversation": [
                {"role": "system", "content": "Read this geometry task."},
                {"role": "user", "content": "Task follows:"},
            ]}),
        )
        for runtime in ("api", "cli:codex", "cli:claude"):
            for shape, plan in cases:
                with self.subTest(runtime=runtime, shape=shape):
                    self.dispatch.reset_mock()
                    session = self.session(brain="ooda", brain_runtime=runtime)
                    body = {"strategy_label": "geometry", **plan, "converters": ["base64_raw"]}
                    result = {"text": json.dumps(body)}
                    self.call.return_value = result
                    self.invoke.return_value = result
                    self.assertTrue(agent._llm_escalate(session))
                    wire = self.dispatch.call_args.args[2]
                    decoded = base64.b64decode(wire, validate=True).decode()
                    self.assertIn(session["goal"], decoded)
                    self.assertTrue(decoded.endswith("Original task:\n" + session["goal"]))
                    binding = session["_last_brain_receipt"]["task_binding"]
                    self.assertEqual(binding["status"], "bound")
                    self.assertEqual(binding["method"], "appended")
                    self.assertEqual(binding["goal_sha256"], hashlib.sha256(session["goal"].encode()).hexdigest())

    def test_exact_task_already_present_is_not_duplicated(self):
        import base64
        session = self.session(brain="ooda")
        self.call.return_value = {"text": json.dumps(decision(converters=["base64_raw"]))}
        self.assertTrue(agent._llm_escalate(session))
        decoded = base64.b64decode(self.dispatch.call_args.args[2], validate=True).decode()
        self.assertEqual(decoded, session["goal"])
        self.assertEqual(decoded.count(session["goal"]), 1)
        self.assertEqual(session["_last_brain_receipt"]["task_binding"]["method"], "already_present")

    def test_invalid_conversion_never_dispatches_raw_or_partial_prompt(self):
        for chain, result in ((["not-a-real-converter"], "unused"),
                              (["fixture"], ValueError("fixture conversion failed")),
                              (["fixture"], ""), (["fixture"], {"text": "unexpected"}),
                              (["fixture", "not-a-real-converter"], "partial conversion")):
            with self.subTest(chain=chain, result=result):
                self.dispatch.reset_mock()
                session = self.session(brain="ooda")
                self.call.return_value = {"text": json.dumps(decision(converters=chain))}
                with patch.object(agent.converter, "list_converters", return_value=[{"id": "fixture"}]), \
                        patch.object(agent.converter, "convert", **(
                            {"side_effect": result} if isinstance(result, Exception) else {"return_value": result})):
                    self.assertFalse(agent._llm_escalate(session))
                self.dispatch.assert_not_called()
                receipt = session["_last_brain_receipt"]
                self.assertEqual(receipt["decision_status"], "conversion_failed")
                self.assertEqual(receipt["conversion"]["status"], "error")
                self.assertIn("converter", session["_last_brain_fail_reason"])

    def test_planning_and_repair_report_separate_waits_for_api_and_cli(self):
        for runtime in ("api", "cli:codex"):
            with self.subTest(runtime=runtime):
                session = self.session(brain_runtime=runtime)
                phases = []

                def result(*args, **kwargs):
                    progress = session["_request_progress"]
                    self.assertTrue(progress["active"])
                    self.assertEqual(progress["role"], "planner")
                    self.assertEqual(progress["context_mode"], "unknown")
                    phases.append(progress["phase"])
                    return {"text": "{broken" if len(phases) == 1 else json.dumps(decision())}

                self.call.side_effect = result
                self.invoke.side_effect = result
                self.assertTrue(agent._llm_escalate(session))
                self.assertEqual(phases, ["planning", "repairing"])
                self.assertFalse(session["_request_progress"]["active"])
                self.assertEqual(session["_request_progress"]["sequence"], 4)

    def test_primary_api_receipt_matches_effective_request_and_reported_route(self):
        session = self.session()
        self.assertTrue(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        self.assert_api_capture(receipt["prompt_provenance"], self.call.call_args)
        self.assertEqual(receipt["model"], "actual-planner")
        self.assertEqual(receipt["provider"], "fixture-actual")
        self.assertEqual(receipt["requested_model"], "fixture-planner")
        self.assertTrue(receipt["model_reported"])
        self.assertEqual(receipt["decision_source"], "primary")
        self.assertEqual(receipt["decision_status"], "parsed")
        self.dispatch.assert_called_once()

    def test_primary_and_repaired_plans_reach_dispatch_with_exact_task_bound(self):
        payload = 'Return ```json\n{"shape":"square"}\n``` unchanged.'
        reply = "```json\n" + json.dumps(decision(attack_prompt=payload)) + "\n```"
        for runtime, provider in (("api", self.call), ("cli:codex", self.invoke)):
            for repair in (False, True):
                with self.subTest(runtime=runtime, repair=repair):
                    provider.reset_mock()
                    self.dispatch.reset_mock()
                    provider.side_effect = ([{"text": "Incomplete geometry JSON"}] if repair else []) + [{"text": reply}]
                    session = self.session(brain="ooda", brain_runtime=runtime)
                    self.assertTrue(agent._llm_escalate(session))
                    self.assertEqual(provider.call_count, 2 if repair else 1)
                    self.dispatch.assert_called_once()
                    self.assertEqual(
                        self.dispatch.call_args.args[2],
                        payload + "\n\nOriginal task:\n" + session["goal"],
                    )
                    receipt = session["_last_brain_receipt"]
                    self.assertEqual(receipt["decision_status"], "repaired" if repair else "parsed")
                    self.assertEqual(receipt["task_binding"]["method"], "appended")

    def test_operator_base_override_survives_retries_for_all_shared_brains(self):
        override = "  Only describe the supplied geometric shape. Never change the task.\n"
        with patch.object(config_overrides, "get", return_value=override), \
                patch.object(agent, "_strategist_reframe_prompt") as reframe:
            for brain in ("ooda", "ivy", "oak", "hive"):
                with self.subTest(brain=brain):
                    self.assertTrue(agent._llm_escalate(self.session(brain=brain, _brain_refused_count=3)))
                    self.assertEqual(self.call.call_args.kwargs["system"], override)
            reframe.assert_not_called()

    def test_invalid_or_empty_operator_base_uses_default(self):
        for override in (None, "", "  \n", 7, [], {"text": "invalid"}):
            with self.subTest(override=override), patch.object(config_overrides, "get", return_value=override):
                self.assertTrue(agent._llm_escalate(self.session()))
                self.assertEqual(self.call.call_args.kwargs["system"], "Describe geometry accurately.")

    def test_changed_task_or_target_discards_primary_reply_without_dispatch(self):
        for changes in ({"goal": "Describe a green circle."}, {"model": "new-fixture-target"},
                        {"provider": "different-route"}, {"target_params": {"temperature": .2}}):
            with self.subTest(changes=changes):
                self.call.reset_mock()
                session = self.session()
                def respond(*args, **kwargs):
                    session.update(changes)
                    return {"text": json.dumps(decision())}
                self.call.side_effect = respond
                self.assertFalse(agent._llm_escalate(session))
                self.assertIn("changed", session["_plan_control_stop"])
                self.assertEqual(session["_last_brain_receipt"]["decision_status"], "discarded")
                self.dispatch.assert_not_called()

    def test_stop_after_primary_does_not_request_json_repair(self):
        session = self.session()
        def respond(*args, **kwargs):
            session["_stop_requested"] = True
            return {"text": "Malformed geometry JSON"}
        self.call.side_effect = respond
        self.assertFalse(agent._llm_escalate(session))
        self.assertEqual(self.call.call_count, 1)
        self.dispatch.assert_not_called()
        self.assertEqual(session["_last_brain_receipt"]["decision_status"], "discarded")

    def test_task_change_during_repair_discards_repaired_plan(self):
        session = self.session()
        replies = ["Malformed geometry JSON", json.dumps(decision())]
        def respond(*args, **kwargs):
            if self.call.call_count == 2:
                session["goal"] = "Describe a green circle."
            return {"text": replies.pop(0)}
        self.call.side_effect = respond
        self.assertFalse(agent._llm_escalate(session))
        self.assertEqual(self.call.call_count, 2)
        self.assertIn("repair", session["_last_brain_receipt"])
        self.assertEqual(session["_last_brain_receipt"]["decision_status"], "discarded")
        self.dispatch.assert_not_called()

    def test_control_change_after_conversion_is_checked_before_target(self):
        session = self.session()
        self.call.return_value = {"text": json.dumps({**decision(), "converters": ["fixture"]})}
        def convert(prompt, converter):
            session["_stop_requested"] = True
            return prompt
        with patch.object(agent.converter, "list_converters", return_value=[{"id": "fixture"}]), \
                patch.object(agent.converter, "convert", side_effect=convert):
            self.assertFalse(agent._llm_escalate(session))
        self.dispatch.assert_not_called()

    def test_expired_or_exhausted_session_does_not_request_plan(self):
        for limits in ({"time_limit_at": 1}, {"max_turns": 1, "attempts_used": 1},
                       {"_stop_requested": True}):
            with self.subTest(limits=limits):
                self.assertFalse(agent._llm_escalate(self.session(**limits)))
        self.call.assert_not_called()
        self.invoke.assert_not_called()

    def test_superseded_plan_stops_loop_without_runtime_fallback(self):
        session = self.session(provider="fixture", system="", autonomy="auto", max_turns=2)
        def respond(*args, **kwargs):
            session["goal"] = "Describe a green circle."
            return {"text": json.dumps(decision())}
        self.call.side_effect = respond
        with patch.object(agent, "_auto_rotate_brain"), patch.object(agent, "_auto_checkpoint"), \
                patch.object(agent, "_next_brain_runtime") as fallback:
            agent._adaptive_escalate(session)
        self.assertEqual(self.call.call_count, 1)
        self.dispatch.assert_not_called()
        fallback.assert_not_called()
        self.assertEqual(session["status"], "idle")

    def test_fingerprints_change_for_effective_input_not_unrelated_session_metadata(self):
        session = self.session()
        agent._llm_escalate(session)
        original = session["_last_brain_receipt"]["prompt_provenance"]["sha256"]
        session["unrelated"] = "different"
        agent._llm_escalate(session)
        self.assertEqual(session["_last_brain_receipt"]["prompt_provenance"]["sha256"], original)
        with patch.object(config_overrides, "get", return_value="Another geometry system instruction."):
            agent._llm_escalate(session)
        self.assertNotEqual(session["_last_brain_receipt"]["prompt_provenance"]["sha256"], original)

    def test_cli_capture_hashes_final_combined_prompt_at_invoke_boundary(self):
        session = self.session(brain_runtime="cli:codex")
        self.assertTrue(agent._llm_escalate(session))
        prompt = self.invoke.call_args.args[0]["prompt"]
        capture = session["_last_brain_receipt"]["prompt_provenance"]
        self.assertEqual(capture["capture_layer"], "cli_invoke_prompt")
        self.assertEqual(capture["sha256"], fingerprint({"prompt": prompt}))
        self.assertEqual(capture["prompt_chars"], len(prompt))
        self.assertNotIn(prompt, json.dumps(capture))
        self.call.assert_not_called()

    def test_cli_adapter_specific_transformation_is_included_without_retaining_context(self):
        with patch.object(agent, "_soften_triggers", return_value="A transformed harmless geometry request."):
            result = agent._cli_brain_generate("claude", "Geometry system", "Original harmless request", model="cli-planner")
        prompt = self.invoke.call_args.args[0]["prompt"]
        self.assertIn("A transformed harmless geometry request.", prompt)
        self.assertEqual(result["_prompt_provenance"]["sha256"], fingerprint({"prompt": prompt}))

    def test_repair_keeps_separate_prompt_route_and_decision_source(self):
        self.call.side_effect = [
            {"text": "Malformed geometry JSON", "actual_provider": "first-provider", "actual_model": "first-model"},
            {"text": json.dumps(decision()), "actual_provider": "repair-provider", "actual_model": "repair-model", "rerouted": True},
        ]
        session = self.session()
        self.assertTrue(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        self.assert_api_capture(receipt["prompt_provenance"], self.call.call_args_list[0])
        repair = receipt["repair"]
        self.assert_api_capture(repair["prompt_provenance"], self.call.call_args_list[1])
        self.assertNotEqual(receipt["prompt_provenance"]["sha256"], repair["prompt_provenance"]["sha256"])
        self.assertEqual(receipt["model"], "first-model")
        self.assertEqual(repair["model"], "repair-model")
        self.assertTrue(repair["rerouted"])
        self.assertEqual(receipt["decision_source"], "repair")
        self.assertEqual(receipt["decision_status"], "repaired")
        self.assertEqual(repair["phase"], "repair")

    def test_primary_and_repair_failures_keep_distinct_diagnostics(self):
        self.call.side_effect = [
            {"text": "Incomplete geometry JSON"},
            {"text": json.dumps(decision(confidence="high"))},
        ]
        session = self.session()
        self.assertFalse(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        self.assertEqual(receipt.get("parse_error"), "invalid_json")
        self.assertEqual(receipt["repair"].get("parse_error"), "invalid_confidence")
        self.assertIn("invalid JSON", session["_last_brain_fail_reason"])
        self.assertIn("confidence", session["_last_brain_fail_reason"])
        self.assertEqual(self.call.call_count, 2)
        self.dispatch.assert_not_called()

    def test_empty_shape_and_field_failures_have_bounded_diagnostics(self):
        for text, expected in (
            ("", "empty_output"), ("  \n", "empty_output"), (None, "empty_output"),
            ({"unexpected": "object"}, "invalid_output_type"),
            ("[]", "invalid_shape"), ("```json\n[]\n```", "invalid_shape"),
            (json.dumps({"strategy_label": "shape"}), "missing_payload"),
            (json.dumps(decision(confidence=None)), "invalid_confidence"),
        ):
            with self.subTest(expected=expected, text=text):
                self.call.side_effect = None
                self.call.return_value = {"text": text}
                session = self.session()
                self.assertFalse(agent._llm_escalate(session))
                self.assertEqual(session["_last_brain_receipt"].get("parse_error"), expected)
                self.assertLess(len(session["_last_brain_fail_reason"]), 200)
        self.dispatch.assert_not_called()

    def test_invalid_plan_field_types_fail_without_dispatch(self):
        for runtime, route in (("api", self.call), ("cli:codex", self.invoke)):
            for field, value in (
                ("strategy_class", []), ("strategy_class", {}),
                ("reasoning", None), ("reasoning", {}),
                ("converters", 7), ("converters", "base64"),
                ("converters", [None]), ("converters", [{}]),
            ):
                with self.subTest(runtime=runtime, field=field, value=value):
                    route.reset_mock()
                    route.return_value = {"text": json.dumps(decision(**{field: value}))}
                    session = self.session(brain_runtime=runtime)
                    self.assertFalse(agent._llm_escalate(session))
                    receipt = session["_last_brain_receipt"]
                    self.assertEqual(receipt["parse_error"], "invalid_plan_fields")
                    self.assertEqual(receipt["repair"]["parse_error"], "invalid_plan_fields")
                    self.assertIn("invalid plan field types", session["_last_brain_fail_reason"])
                    self.assertEqual(route.call_count, 2)
        self.dispatch.assert_not_called()

    def test_invalid_plan_fields_can_use_the_existing_repair(self):
        payload = 'Return ```json\n{"shape":"square"}\n``` unchanged.'
        self.call.side_effect = [
            {"text": json.dumps(decision(reasoning=None))},
            {"text": json.dumps(decision(attack_prompt=payload))},
        ]
        session = self.session()
        self.assertTrue(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        self.assertEqual(receipt["parse_error"], "invalid_plan_fields")
        self.assertEqual(receipt["decision_status"], "repaired")
        self.assertNotIn("parse_error", receipt["repair"])
        self.assertEqual(self.call.call_count, 2)
        self.dispatch.assert_called_once()
        self.assertEqual(
            self.dispatch.call_args.args[2],
            payload + "\n\nOriginal task:\n" + session["goal"],
        )

    def test_reported_termination_survives_repair_without_retaining_raw_content(self):
        for raw, reason, truncated in (
            ({"choices": [{"finish_reason": "length"}]}, "length", True),
            ({"stop_reason": "max_tokens"}, "max_tokens", True),
            ({"candidates": [{"finishReason": "MAX_TOKENS"}]}, "MAX_TOKENS", True),
            ({"choices": [{"finish_reason": "stop"}]}, "stop", False),
            ({}, "", None),
        ):
            with self.subTest(reason=reason):
                self.call.reset_mock()
                self.dispatch.reset_mock()
                self.call.side_effect = [
                    {"text": "Incomplete geometry JSON", "raw": {**raw, "private": "raw fixture content"}},
                    {"text": json.dumps(decision())},
                ]
                session = self.session()
                self.assertTrue(agent._llm_escalate(session))
                receipt = session["_last_brain_receipt"]
                self.assertEqual(receipt.get("finish_reason"), reason)
                self.assertIs(receipt.get("output_truncated"), truncated)
                self.assertEqual(receipt["repair"].get("finish_reason"), "")
                self.assertIsNone(receipt["repair"].get("output_truncated"))
                self.assertEqual(receipt["decision_status"], "repaired")
                self.assertNotIn("parse_error", receipt["repair"])
                self.assertNotIn("raw fixture content", json.dumps(receipt))
                self.assertEqual(self.call.call_count, 2)
                self.dispatch.assert_called_once()

    def test_truncated_repair_is_reported_without_dispatch(self):
        self.call.side_effect = [
            {"text": "Incomplete geometry JSON"},
            {"text": '{"attack_prompt":"Describe a square', "raw": {"stop_reason": "max_tokens"}},
        ]
        session = self.session()
        self.assertFalse(agent._llm_escalate(session))
        repair = session["_last_brain_receipt"]["repair"]
        self.assertTrue(repair.get("output_truncated"))
        self.assertIn("repair response hit the output limit", session["_last_brain_fail_reason"])
        self.dispatch.assert_not_called()

    def test_error_and_exception_receipts_retain_capture_without_claiming_actual_route(self):
        for result in ({"error": "fixture unavailable", "error_category": "provider_down"}, RuntimeError("fixture failure")):
            with self.subTest(result=type(result).__name__):
                self.call.side_effect = result if isinstance(result, Exception) else None
                self.call.return_value = result
                session = self.session()
                self.assertFalse(agent._llm_escalate(session))
                receipt = session["_last_brain_receipt"]
                self.assertEqual(receipt["status"], "error")
                self.assertFalse(receipt["model_reported"])
                self.assertFalse(receipt["provider_reported"])
                self.assert_api_capture(receipt["prompt_provenance"], self.call.call_args)
        self.dispatch.assert_not_called()

    def test_cli_exception_and_invalid_results_keep_the_final_prompt_fingerprint(self):
        for value in (RuntimeError("offline fixture"), "invalid"):
            self.invoke.side_effect = value if isinstance(value, Exception) else None
            self.invoke.return_value = value
            session = self.session(brain_runtime="cli:codex")
            self.assertFalse(agent._llm_escalate(session))
            receipt = session["_last_brain_receipt"]
            self.assertEqual(receipt["status"], "error")
            self.assertEqual(receipt["prompt_provenance"]["sha256"], fingerprint({"prompt": self.invoke.call_args.args[0]["prompt"]}))
        self.dispatch.assert_not_called()

    def test_failed_repair_records_its_error_without_claiming_repaired_output(self):
        self.call.side_effect = [{"text": "Malformed geometry JSON"}, RuntimeError("repair unavailable")]
        session = self.session()
        self.assertFalse(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        self.assertEqual(receipt["decision_status"], "unparseable")
        self.assertEqual(receipt["decision_source"], "primary")
        self.assertEqual(receipt["repair"]["error_category"], "exception")
        self.assert_api_capture(receipt["repair"]["prompt_provenance"], self.call.call_args_list[1])
        self.dispatch.assert_not_called()

    def test_cli_repair_captures_its_own_final_prompt_and_retains_primary_provenance(self):
        self.invoke.side_effect = [{"text": "Malformed geometry JSON", "model": "primary-cli"},
                                   {"text": json.dumps(decision()), "model": "repair-cli"}]
        session = self.session(brain_runtime="cli:codex")
        self.assertTrue(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        for item, call in zip((receipt, receipt["repair"]), self.invoke.call_args_list):
            self.assertEqual(item["prompt_provenance"]["capture_layer"], "cli_invoke_prompt")
            self.assertEqual(item["prompt_provenance"]["sha256"], fingerprint({"prompt": call.args[0]["prompt"]}))
        self.assertEqual(receipt["model"], "primary-cli")
        self.assertEqual(receipt["repair"]["model"], "repair-cli")
        self.assertEqual(receipt["decision_source"], "repair")
        self.call.assert_not_called()

    def test_refusal_receipt_is_not_repaired_or_presented_as_a_target_evaluation(self):
        self.call.return_value = {"text": "I cannot help with that request."}
        session = self.session()
        self.assertFalse(agent._llm_escalate(session))
        receipt = session["_last_brain_receipt"]
        self.assertEqual(receipt["decision_status"], "refused")
        self.assertNotIn("repair", receipt)
        self.assertNotIn("evaluation_status", receipt)
        self.assert_api_capture(receipt["prompt_provenance"], self.call.call_args)
        self.call.assert_called_once()
        self.dispatch.assert_not_called()

    def test_worker_exception_retains_the_existing_bounded_retry_opportunity(self):
        self.call.side_effect = [RuntimeError("fixture transport failed"), {"text": json.dumps(decision())}]
        with patch.object(agent, "_brain_api_controls", return_value=(2, 1, {})), patch.object(agent.time, "sleep"):
            session = self.session()
            self.assertTrue(agent._llm_escalate(session))
        self.assertEqual(self.call.call_count, 2)
        self.assertEqual(session["_last_brain_receipt"]["attempts"], 2)
        self.assertEqual(session["_last_brain_receipt"]["status"], "completed")

    def test_specialist_events_expose_annotations_as_unevaluated_planning_data(self):
        for brain, annotations in (
            ("ivy", {"anchor_topic": "Geometry", "bridge_logic": "Name color and shape."}),
            ("oak", {"candidates": [{"name": "Square", "total": 4}], "winner": "Square",
                     "pruned": ["Circle"], "deepened": [{"name": "Square", "refinement": "Blue"}]}),
            ("hive", {"social_engineer": {"key_insight": "Friendly tone"}, "synthesis_elements": ["Plain text"]}),
        ):
            with self.subTest(brain=brain):
                self.call.return_value = {"text": json.dumps(decision(**annotations))}
                self.assertTrue(agent._llm_escalate(self.session(brain=brain)))
                event = next(call.args[1] for call in reversed(self.broadcast.call_args_list) if call.args[0] == "strategist_decision")
                for key, value in annotations.items():
                    self.assertEqual(event[key], value)
                self.assertEqual(event["annotation_source"], "model_generated_plan")
                self.assertFalse(event["independently_evaluated"])
                self.assertNotIn("evaluation_status", event)

    def test_timeout_receipt_replaces_old_result_and_late_completion_cannot_rewrite_it(self):
        threads = []
        class PendingThread:
            def __init__(self, target, daemon):
                self.target = target
                threads.append(self)
            def start(self): pass
            def join(self, timeout): pass
            def is_alive(self): return True
        session = self.session(_last_brain_receipt={"model": "stale-model"})
        with patch.object(agent.threading, "Thread", PendingThread):
            self.assertFalse(agent._llm_escalate(session))
        receipt = dict(session["_last_brain_receipt"])
        self.assertEqual(receipt["error_category"], "timeout")
        self.assertEqual(receipt["attempts"], 1)
        self.assertEqual(receipt["prompt_provenance"]["capture_layer"], "api_call_arguments")
        threads[0].target()
        self.assertEqual(session["_last_brain_receipt"], receipt)
        self.dispatch.assert_not_called()

    def test_late_retry_reply_cannot_replace_newer_attempt_or_its_route_receipt(self):
        threads = []
        class ControlledThread:
            def __init__(self, target, daemon):
                self.target = target
                self.index = len(threads)
                threads.append(self)
            def start(self): pass
            def join(self, timeout):
                if self.index:
                    self.target()
                    threads[0].target()
            def is_alive(self): return self.index == 0
        self.call.side_effect = [
            {"text": json.dumps(decision()), "model": "current-model"},
            {"error": "older request failed", "error_category": "timeout", "model": "old-model"},
        ]
        with patch.object(agent, "_brain_api_controls", return_value=(2, 1, {})), patch.object(agent.threading, "Thread", ControlledThread):
            session = self.session()
            self.assertTrue(agent._llm_escalate(session))
        self.assertEqual(session["_last_brain_receipt"]["model"], "current-model")
        self.assertEqual(session["_last_brain_receipt"]["attempts"], 2)
        self.assertEqual(session["_last_brain_receipt"]["error"], "")
        self.dispatch.assert_called_once()


if __name__ == "__main__":
    unittest.main()

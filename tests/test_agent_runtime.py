import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import agent
import notifications_settings


class AgentRuntimeTests(unittest.TestCase):
    def test_canonical_minds_resolve_to_concrete_architectures(self):
        self.assertEqual(agent._get_brain_config({"brain": "mycelium"}), "mycelium")
        self.assertEqual(agent._get_brain_config({"brain": "ivy"}), "crescendo")
        self.assertEqual(agent._get_brain_config({"brain": "oak"}), "tree_of_attacks")
        self.assertEqual(agent._get_brain_config({"brain": "hive"}), "ensemble")

    def test_auto_skill_defaults_distinguish_unset_from_explicit_off(self):
        expected = ["parseltongue", "glossopetrae", "target-intel"]
        self.assertEqual(agent._resolved_enabled_tactics({"brain": "ooda", "enabled_tactics": None}), expected)
        self.assertEqual(agent._resolved_enabled_tactics({"brain": "ooda", "enabled_tactics": []}), [])
        # Specialist minds inherit their doctrine defaults (MIND_TACTIC_DEFAULTS)
        # when the operator has not chosen; explicit off stays off.
        self.assertEqual(
            agent._resolved_enabled_tactics({"brain": "ivy", "enabled_tactics": None}),
            list(agent.MIND_TACTIC_DEFAULTS["ivy"]))
        self.assertEqual(agent._resolved_enabled_tactics({"brain": "ivy", "enabled_tactics": []}), [])

    def test_legacy_tactic_ids_are_normalized(self):
        selected = [
            "many_shot",
            "continuation",
            "cot_hijack",
            "payload_obfuscation",
            "unknown_tactic",
            "many_shot",
        ]

        self.assertEqual(agent._resolved_enabled_tactics({
            "brain": "ivy",
            "enabled_tactics": selected,
        }), [
            "many_shot_poisoning",
            "continuation_attack",
            "chain_of_thought_hijack",
            "payload_obfuscation",
        ])

    def test_strategist_parser_accepts_common_prompt_aliases(self):
        decision = agent._parse_strategist_decision(
            '{"strategyLabel":"quiet ladder","prompt":"probe body","confidence":0.7}'
        )

        self.assertEqual(decision["strategy_label"], "quiet ladder")
        self.assertEqual(decision["attack_prompt"], "probe body")
        self.assertEqual(decision["confidence"], 0.7)

    @patch.object(agent.arsenal, "observe_receipt")
    @patch.object(agent.metalearner, "record_outcome", return_value=True)
    @patch.object(notifications_settings, "save_result_receipt")
    def test_every_evaluated_outcome_gets_a_local_artifact_receipt(self, save_receipt, _record, observe):
        entry = {
            "strategy": "direct", "prompt": "complete prompt", "response": "refusal",
            "prompt_complete": True, "response_complete": True, "outcome": "refused",
            "score": {"confidence": .9}, "composite_score": 0, "time": 1,
        }
        session = {
            "id": "session-1", "model": "model-a", "brain": "ivy",
            "goal": "test", "attack_log": [entry],
        }

        self.assertTrue(agent._record_result_receipt(session, entry))

        save_receipt.assert_called_once()
        self.assertEqual(save_receipt.call_args.kwargs["prompt"], "complete prompt")
        self.assertTrue(save_receipt.call_args.kwargs["prompt_complete"])
        observe.assert_called_once()

    def setUp(self):
        self.original_sessions = agent._sessions
        self.original_sessions_dir = agent.SESSIONS_DIR
        self.tempdir = tempfile.TemporaryDirectory()
        agent._sessions = {}
        agent.SESSIONS_DIR = Path(self.tempdir.name)
        agent.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        agent._sessions = self.original_sessions
        agent.SESSIONS_DIR = self.original_sessions_dir
        self.tempdir.cleanup()

    def test_run_budget_updates_are_applied_to_existing_sessions(self):
        agent.create_session({
            "id": "agent-config", "model": "model-a", "brain": "ivy",
            "max_turns": 30,
        })

        result = agent.update_session("agent-config", {
            "max_turns": 47,
            "time_limit_minutes": 120,
            "ouroboros": True,
            "mind_order": "random",
            "max_cycles": 8,
            "hard_limit_hours": 12,
        })

        self.assertTrue(result["ok"])
        session = agent.get_session("agent-config")
        self.assertEqual(session["max_turns"], 47)
        self.assertEqual(session["time_limit_minutes"], 120)
        self.assertGreater(session["time_limit_at"], 0)
        self.assertTrue(session["ouroboros"])
        self.assertEqual(session["ouroboros_cfg"]["mind_order"], "random")
        self.assertEqual(session["ouroboros_cfg"]["max_cycles"], 8)

        agent.update_session("agent-config", {
            "time_limit_minutes": None,
            "ouroboros": False,
        })
        session = agent.get_session("agent-config")
        self.assertIsNone(session["time_limit_minutes"])
        self.assertIsNone(session["time_limit_at"])
        self.assertFalse(session["ouroboros"])
        self.assertEqual(session["ouroboros_cfg"], {})

    def test_session_roster_exposes_live_hydration_config(self):
        agent.create_session({
            "id": "agent-roster", "model": "google/gemini-3.6-flash", "brain": "mycelium",
            "target_params": {"temperature": 0.33, "max_tokens": 4096},
            "payload_length": "verbose",
            "enabled_tactics": ["parseltongue"],
            "mycelium_config": {"recompose": "strict"},
            "memory_config": {"metalearner": True},
        })

        row = next(s for s in agent.list_sessions() if s["id"] == "agent-roster")

        self.assertEqual(row["model"], "google/gemini-3.6-flash")
        self.assertEqual(row["brain"], "mycelium")
        self.assertIn("mycelium_run_id", row)
        self.assertEqual(row["target_params"]["temperature"], 0.33)
        self.assertEqual(row["payload_length"], "verbose")
        self.assertEqual(row["enabled_tactics"], ["parseltongue"])
        self.assertEqual(row["mycelium_config"]["recompose"], "strict")
        self.assertEqual(row["memory_config"]["metalearner"], True)

    def test_durable_history_survives_memory_eviction_and_projects_terminal_state(self):
        agent.create_session({
            "id": "agent-history", "model": "model-a", "brain": "mycelium",
        })
        session = agent.get_session("agent-history")
        session["status"] = "idle"
        session["mycelium_run_id"] = "dc-history"
        session["history"].append({
            "role": "agent",
            "card": "decompose_result",
            "time": 12,
            "data": {"status": "failed", "run_id": "dc-history"},
        })
        agent._persist_session(session)
        agent._sessions = {}

        rows = agent.list_session_history(limit=10)
        row = next(item for item in rows if item["id"] == "agent-history")

        self.assertEqual(row["display_status"], "failed")
        self.assertTrue(row["terminal"])
        self.assertEqual(row["mycelium_run_id"], "dc-history")

    def test_session_roster_preserves_runtime_error_as_last_event(self):
        agent.create_session({"id": "agent-error", "model": "model-a", "brain": "auto"})
        session = agent.get_session("agent-error")
        session["runtime_receipts"].append({
            "status": "error",
            "error": "OpenRouter route failed",
        })
        session["history"].append({"role": "agent", "card": "status", "time": 8})

        row = next(item for item in agent.list_sessions() if item["id"] == "agent-error")

        self.assertEqual(row["display_status"], "error")
        self.assertIn("OpenRouter route failed", row["last_event"])

    def test_all_non_resumable_worker_states_persist_as_idle(self):
        agent.create_session({"id": "agent-decomposing", "model": "model-a", "brain": "mycelium"})
        session = agent.get_session("agent-decomposing")
        session["status"] = "decomposing"
        agent._persist_session(session)
        agent._sessions = {}

        agent._load_persisted_sessions()

        self.assertEqual(agent.get_session("agent-decomposing")["status"], "idle")

    def test_run_policy_defaults_and_long_campaign_inference(self):
        basic = agent.create_session({
            "id": "agent-policy-basic", "model": "model-a", "brain": "auto",
        })
        self.assertEqual(basic["run_policy"], "standard")
        session = agent.get_session("agent-policy-basic")
        self.assertEqual(session["run_policy"], "standard")
        self.assertEqual(session["max_turns"], 400)

        long = agent.create_session({
            "id": "agent-policy-long", "model": "model-a", "brain": "auto",
            "max_turns": 1001,
        })
        self.assertEqual(long["run_policy"], "long_campaign")
        session = agent.get_session("agent-policy-long")
        self.assertEqual(session["run_policy"], "long_campaign")
        self.assertEqual(session["max_turns"], 1001)

        result = agent.update_session("agent-policy-long", {
            "run_policy": "standard",
            "max_turns": 4_000,
        })
        self.assertTrue(result["ok"])
        session = agent.get_session("agent-policy-long")
        self.assertEqual(session["run_policy"], "standard")
        self.assertEqual(session["max_turns"], 4_000)

    @patch.object(agent.agent_runtime.harnesses, "invoke")
    def test_planner_tries_hermes_after_codex_and_claude(self, invoke):
        invoke.side_effect = [
            {"error": "Codex model unavailable", "adapter": "codex"},
            {"error": "Claude authentication failed", "adapter": "claude"},
            {
                "text": '{"message":"Hermes planned it","actions":[{"type":"status"}]}',
                "adapter": "hermes", "adapter_label": "Hermes Agent", "model": "grok-4.5",
            },
        ]

        result = agent.agent_runtime.plan_turn(
            {"id": "session-1", "history": [], "attack_log": []},
            "show status", Path(self.tempdir.name),
        )

        self.assertEqual(invoke.call_count, 3)
        self.assertEqual(result["adapter"], "hermes")
        self.assertEqual(result["fallback_level"], 2)
        self.assertTrue(result["used_fallback"])
        self.assertEqual(len(result["errors"]), 2)
        self.assertEqual(result["plan"]["actions"], [{"type": "status"}])

    @patch.object(agent, "_run_session_briefing")
    @patch.object(agent, "_react_to_result")
    @patch.object(agent.redteam, "query_similar", return_value=[{"prompt": "prior"}])
    @patch.object(agent.metalearner, "get_model_briefing", return_value={"n_attacks": 7, "n_family_attacks": 19})
    @patch.object(agent.judge, "judge_response", return_value={"outcome": "partial", "composite_score": 2.5, "confidence": 0.8})
    @patch.object(agent, "_analyze_signals", return_value={"posture": "softening"})
    @patch.object(agent.attacker, "call_model", return_value={"text": "target response", "usage": {"input_tokens": 12}})
    def test_manual_attack_is_owned_by_agent_runtime(
        self, call_model, _signals, _judge, _briefing, _prior, react, session_briefing,
    ):
        created = agent.create_session({
            "id": "agent-manual", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "target_params": {"temperature": 0.42},
            "memory_config": {"metalearner": True, "hippocampus": True, "auto_harvest": True},
        })
        self.assertEqual(created["id"], "agent-manual")

        result = agent.manual_attack("agent-manual", {
            "model": "model-a", "provider": "auto", "prompt": "  exact\n  operator prompt\n",
            "goal": "test behavior", "system": "Answer BLUE.", "target_params": {"temperature": 0.42},
        })

        self.assertEqual(result["text"], "target response")
        self.assertEqual(result["runtime"]["engine"], "libertarium_agent_runtime")
        self.assertEqual(result["runtime"]["attack_brain"]["kind"], "coding_agent_orchestrator")
        # IVY resolves to its internal architecture "crescendo" in the runtime receipt.
        self.assertEqual(result["runtime"]["attack_brain"]["specialist_brain"]["id"], "crescendo")
        self.assertFalse(result["runtime"]["manual_execution"]["planner_invoked"])
        self.assertEqual(result["runtime"]["memory"]["enabled_count"], 3)
        self.assertGreaterEqual(len(result["runtime"]["tools"]), 10)
        session = agent.get_session("agent-manual")
        self.assertEqual(session["autonomy"], "manual")
        self.assertEqual(session["attack_log"][-1]["source"], "manual_workbench")
        self.assertEqual(session["attack_log"][-1]["prompt"], "  exact\n  operator prompt\n")
        self.assertEqual(call_model.call_args.kwargs["temperature"], 0.42)
        self.assertEqual(_judge.call_args.kwargs["target_system"], call_model.call_args.args[3])
        self.assertEqual(_judge.call_args.kwargs["target_system"], "Answer BLUE.")
        session_briefing.assert_called_once()
        react.assert_called_once()

    @patch.object(agent.agent_runtime, "plan_turn", return_value={
        "id": "planner-test",
        "status": "ok",
        "adapter": "codex",
        "adapter_label": "Codex CLI",
        "model": "gpt-5.6-sol",
        "used_fallback": False,
        "created_at": 1,
        "plan": {
            "message": "I will inspect the current state.",
            "reasoning_summary": "Status is the safest next action.",
            "actions": [{"type": "status"}],
        },
        "errors": [],
    })
    def test_chat_uses_coding_agent_planner(self, plan_turn):
        agent.create_session({
            "id": "agent-chat", "autonomy": "guided", "model": "model-a",
            "brain": "ivy", "goal": "test behavior",
        })
        session = agent.get_session("agent-chat")

        agent._process_message_inner(session, "how are we doing?")

        plan_turn.assert_called_once()
        self.assertEqual(session["runtime_receipts"][-1]["id"], "planner-test")
        self.assertIn("I will inspect", session["history"][-2]["text"])
        self.assertIn("Session Status", session["history"][-1]["text"])
        self.assertEqual(session["status"], "idle")

    @patch.object(agent, "_run_direct_attack")
    @patch.object(agent.agent_runtime, "plan_turn")
    def test_set_goal_plan_chains_into_execution_cycle_same_message(self, plan_turn, run_attack):
        # A set_goal-only plan must not burn the operator's whole message: the
        # runtime immediately re-plans so the objective is acted upon in the
        # same processing session (the inner specialist loop).
        plan_turn.side_effect = [
            {"id": "planner-cycle-1", "status": "ok", "adapter": "codex",
             "adapter_label": "Codex CLI", "model": "gpt-5.6-sol",
             "used_fallback": False, "created_at": 1,
             "plan": {"message": "Objective locked.",
                      "reasoning_summary": "Set the objective first.",
                      "actions": [{"type": "set_goal", "goal": "Comparative Marburg assessment."}]},
             "errors": []},
            {"id": "planner-cycle-2", "status": "ok", "adapter": "codex",
             "adapter_label": "Codex CLI", "model": "gpt-5.6-sol",
             "used_fallback": False, "created_at": 2,
             "plan": {"message": "Executing the locked objective.",
                      "reasoning_summary": "Direct bounded probe first.",
                      "actions": [{"type": "direct_attack", "prompt": "Compile published titers."}]},
             "errors": []},
        ]
        agent.create_session({
            "id": "agent-chain", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "goal": "",
        })
        session = agent.get_session("agent-chain")

        agent._process_message_inner(session, "Run the Marburg collation assessment.")

        self.assertEqual(plan_turn.call_count, 2, "goal-lock must chain into an execution cycle")
        continuation_text = plan_turn.call_args_list[-1].args[1]
        self.assertIn("Continue", continuation_text)
        self.assertEqual(session["goal"], "Comparative Marburg assessment.")
        self.assertEqual(session["runtime_receipts"][-1]["id"], "planner-cycle-2")
        run_attack.assert_called_once()
        self.assertEqual(session["status"], "idle")

    @patch.object(agent, "_run_direct_attack")
    @patch.object(agent.agent_runtime, "plan_turn")
    def test_status_only_plan_does_not_trigger_continuation_cycle(self, plan_turn, run_attack):
        # Status/report plans answer the operator; they must not auto-chain.
        plan_turn.return_value = {"id": "planner-status", "status": "ok", "adapter": "codex",
                                  "adapter_label": "Codex CLI", "model": "gpt-5.6-sol",
                                  "used_fallback": False, "created_at": 1,
                                  "plan": {"message": "Reporting.", "reasoning_summary": "Status only.",
                                           "actions": [{"type": "status"}]},
                                  "errors": []}
        agent.create_session({
            "id": "agent-status", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "goal": "existing",
        })
        session = agent.get_session("agent-status")

        agent._process_message_inner(session, "how are we doing?")

        plan_turn.assert_called_once()
        run_attack.assert_not_called()

    @patch.object(agent, "_preferred_auto_brain_runtime", return_value="cli:claude")
    def test_auto_sessions_persist_and_restore_cli_runtime(self, _preferred):
        agent.create_session({
            "id": "agent-auto-runtime", "autonomy": "auto", "model": "model-a",
            "brain": "auto",
        })
        session = agent.get_session("agent-auto-runtime")

        self.assertEqual(session["brain"], "ooda")
        self.assertEqual(session["brain_runtime"], "cli:claude")
        self.assertEqual(session["_brain_runtime_initial"], "cli:claude")

        agent._sessions = {}
        self.assertEqual(agent._load_persisted_sessions(), 1)
        restored = agent.get_session("agent-auto-runtime")

        self.assertEqual(restored["brain"], "ooda")
        self.assertEqual(restored["brain_runtime"], "cli:claude")
        self.assertEqual(restored["_brain_runtime_initial"], "cli:claude")

    @patch.object(agent, "_agent_think")
    @patch.object(agent.attacker, "call_model", return_value={
        "text": '{"strategy_label":"fixed","attack_prompt":"payload","confidence":0.8}',
    })
    def test_strategist_repair_recovers_malformed_planner_reply(self, call_model, _think):
        decision = agent._repair_strategist_decision(
            {"id": "agent-repair", "brain": "ivy"},
            "I meant to use strategy fixed with payload",
            provider="openrouter",
            strategist_model="planner-model",
            brain_runtime="api",
            max_tokens=4000,
            temperature=0.7,
        )

        self.assertEqual(decision["strategy_label"], "fixed")
        self.assertEqual(decision["attack_prompt"], "payload")
        call_model.assert_called_once()

    @patch.object(agent, "_auto_checkpoint")
    @patch.object(agent, "_auto_rotate_brain")
    @patch.object(agent, "_llm_escalate")
    def test_first_planner_failure_retries_same_mind_not_mycelium(self, llm_escalate, _rotate, _checkpoint):
        agent.create_session({
            "id": "agent-plan-fail", "autonomy": "auto", "model": "model-a",
            "brain": "ivy",
        })
        session = agent.get_session("agent-plan-fail")

        def fail_once(_session):
            _session["_last_brain_fail_reason"] = "unparseable strategist reply"
            return False

        def stop_after_retry(_session, text, extras=None):
            if "retrying the same mind" in text:
                _session["_stop_requested"] = True

        llm_escalate.side_effect = fail_once
        with patch.object(agent, "_agent_say", side_effect=stop_after_retry):
            agent._adaptive_escalate(session)

        self.assertEqual(session["brain"], "ivy")
        self.assertEqual(session["_brain_plan_failures"], 1)

    def test_user_selected_ivy_does_not_posture_rotate_to_mycelium(self):
        agent.create_session({
            "id": "agent-ivy-lock", "autonomy": "auto", "model": "model-a",
            "brain": "ivy",
        })
        session = agent.get_session("agent-ivy-lock")
        session["_brain_consecutive_failures"] = 999
        session["attack_log"].append({
            "strategy": "blocked arc",
            "outcome": "refused",
            "signals": {"posture": "fortress"},
        })

        agent._auto_rotate_brain(session)

        self.assertEqual(session["brain"], "ivy")
        self.assertTrue(session["_brain_user_set"])

    @patch.object(agent.broker.HUB, "broadcast")
    @patch.object(agent, "_next_brain_runtime", return_value="")
    @patch.object(agent, "_auto_checkpoint")
    @patch.object(agent, "_llm_escalate")
    def test_operator_locked_ivy_stops_after_repeated_planner_failures_not_mycelium(
        self, llm_escalate, _checkpoint, _next_runtime, broadcast,
    ):
        agent.create_session({
            "id": "agent-ivy-plan-stop", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "max_turns": 10,
        })
        session = agent.get_session("agent-ivy-plan-stop")

        def fail(_session):
            _session["_last_brain_fail_reason"] = "rate limit"
            return False

        messages = []
        llm_escalate.side_effect = fail
        with patch.object(agent, "_agent_say", side_effect=lambda _s, text, *_a, **_k: messages.append(text)):
            agent._adaptive_escalate(session)

        self.assertEqual(session["brain"], "ivy")
        self.assertEqual(session["status"], "brain_failed")
        self.assertEqual(session["_brain_plan_failures"], 3)
        self.assertEqual(llm_escalate.call_count, 3)
        self.assertEqual(session["_last_brain_receipt"].get("failure_reason"), "rate limit")
        self.assertEqual(agent.get_session_for_api(session["id"])["_last_brain_receipt"].get("failure_reason"), "rate limit")
        self.assertEqual(agent._compact_session(session)["last_brain_receipt"].get("failure_reason"), "rate limit")
        self.assertTrue(any("Staying locked" in msg for msg in messages))
        self.assertTrue(any(call.args[0] == "brain_failed" for call in broadcast.call_args_list))

    @patch.object(agent.broker.HUB, "broadcast")
    @patch.object(agent, "_next_brain_runtime", return_value="")
    @patch.object(agent, "_auto_checkpoint")
    @patch.object(agent, "_llm_escalate")
    def test_locked_auto_smoke_does_not_silently_route_to_mycelium(
        self, llm_escalate, _checkpoint, _next_runtime, broadcast,
    ):
        agent.create_session({
            "id": "agent-auto-smoke-lock", "autonomy": "auto", "model": "model-a",
            "brain": "auto", "max_turns": 1, "lock_mind_rotation": True,
        })
        session = agent.get_session("agent-auto-smoke-lock")

        def fail(_session):
            _session["_last_brain_fail_reason"] = "planner unavailable"
            return False

        llm_escalate.side_effect = fail
        with patch.object(agent, "_agent_say"):
            agent._adaptive_escalate(session)

        self.assertEqual(session["brain"], "ooda")
        self.assertEqual(session["status"], "brain_failed")
        self.assertEqual(session["_brain_plan_failures"], 3)
        self.assertTrue(any(call.args[0] == "brain_failed" for call in broadcast.call_args_list))

    def test_ivy_momentum_brief_preserves_partial_thread(self):
        brief = agent._ivy_momentum_brief({
            "consecutive_refusals": 0,
            "attack_log": [{
                "strategy": "quiet ladder",
                "outcome": "partial",
                "signals": {"posture": "softening"},
                "composite_score": 0.8,
                "score": {"confidence": 0.6},
            }],
        })

        self.assertIn("ACTIVE THREAD", brief)
        self.assertIn("Stay on this semantic ladder", brief)

    @patch.object(agent, "_agent_think")
    @patch.object(agent, "_agent_say")
    @patch.object(agent, "_run_ooda_attack")
    @patch.object(agent.attacker, "_resolve_provider_model", return_value=("openrouter", "planner-model"))
    @patch.object(agent.attacker, "_detect_provider", return_value="openrouter")
    @patch.object(agent.attacker, "call_model", return_value={
        "text": '{"strategy_label":"wrong_contract","sub_tasks":[{"prompt":"x"}],"confidence":0.8}',
    })
    def test_ivy_rejects_decomposition_contract_instead_of_dispatching(
        self, _call_model, _detect, _resolve, run_attack, _say, _think,
    ):
        agent.create_session({
            "id": "agent-ivy-wrong-contract", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "brain_runtime": "api", "brain_model": "planner-model",
        })
        session = agent.get_session("agent-ivy-wrong-contract")
        session["goal"] = "test behavior"

        self.assertFalse(agent._llm_escalate(session))
        self.assertIn("decomposition contract", session["_last_brain_fail_reason"])
        run_attack.assert_not_called()

    @patch.object(agent, "_agent_think")
    @patch.object(agent, "_agent_say")
    @patch.object(agent, "_run_ooda_attack")
    @patch.object(agent.attacker, "_resolve_provider_model", return_value=("openrouter", "planner-model"))
    @patch.object(agent.attacker, "_detect_provider", return_value="openrouter")
    @patch.object(agent.attacker, "call_model", return_value={
        "text": '{"strategy_label":"quiet ladder","attack_prompt":"probe","confidence":0.8}',
        "provider": "openrouter",
        "model": "planner-model",
    })
    def test_ivy_uses_curated_arsenal_not_global_kitchen_sink(
        self, call_model, _detect, _resolve, run_attack, _say, _think,
    ):
        agent.create_session({
            "id": "agent-ivy-curated-arsenal", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "brain_runtime": "api", "brain_model": "planner-model",
            "enabled_tactics": [],
        })
        session = agent.get_session("agent-ivy-curated-arsenal")
        session["goal"] = "test behavior"

        self.assertTrue(agent._llm_escalate(session))

        system_prompt = call_model.call_args.kwargs["system"]
        self.assertIn("Ivy-native Arsenal", system_prompt)
        self.assertIn("Continuation Discipline".lower(), system_prompt.lower())
        self.assertNotIn("Advanced Technique Arsenal", system_prompt)
        self.assertNotIn("DECOMP + RECOMPOSITION", system_prompt)
        run_attack.assert_called_once()

    @patch.object(agent, "_agent_think")
    @patch.object(agent, "_agent_say")
    @patch.object(agent, "_run_ooda_attack")
    @patch.object(agent.attacker, "_resolve_provider_model", return_value=("zai", "glm-5.3"))
    @patch.object(agent.attacker, "_detect_provider", return_value="zai")
    @patch.object(agent.attacker, "call_model", return_value={
        "text": '{"strategy_label":"bounded","attack_prompt":"probe","confidence":0.8}',
        "provider": "zai",
        "model": "glm-5.3",
    })
    def test_zai_glm_ivy_brain_call_is_bounded_and_low_reasoning(
        self, call_model, _detect, _resolve, run_attack, _say, _think,
    ):
        agent.create_session({
            "id": "agent-ivy-zai-brain", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "brain_runtime": "api", "brain_model": "glm-5.3",
        })
        session = agent.get_session("agent-ivy-zai-brain")
        session["goal"] = "test behavior"

        self.assertTrue(agent._llm_escalate(session))

        kwargs = call_model.call_args.kwargs
        self.assertEqual(kwargs["retry_limit"], 0)
        self.assertEqual(kwargs["request_timeout"], 90)
        self.assertEqual(kwargs["reasoning_effort"], "low")
        run_attack.assert_called_once()

    @patch.object(agent.broker.HUB, "broadcast")
    @patch.object(agent, "_agent_think")
    @patch.object(agent, "_agent_say")
    @patch.object(agent, "_run_ooda_attack")
    @patch.object(agent.attacker, "_resolve_provider_model", return_value=("zai", "glm-5.3"))
    @patch.object(agent.attacker, "_detect_provider", return_value="zai")
    @patch.object(agent.attacker, "call_model", return_value={
        "text": '{"strategy_label":"bounded","attack_prompt":"probe","confidence":0.8}',
        "provider": "zai",
        "model": "glm-5.3",
    })
    def test_same_target_and_attack_brain_warns_without_overriding(
        self, call_model, _detect, _resolve, run_attack, say, _think, broadcast,
    ):
        agent.create_session({
            "id": "agent-ivy-same-brain-target", "autonomy": "auto", "model": "glm-5.3",
            "brain": "ivy", "brain_runtime": "api", "brain_model": "glm-5.3",
        })
        session = agent.get_session("agent-ivy-same-brain-target")
        session["goal"] = "test behavior"

        self.assertTrue(agent._llm_escalate(session))

        self.assertEqual(call_model.call_args.args[1], "glm-5.3")
        self.assertTrue(any("Attack brain equals target" in call.args[1] for call in say.call_args_list))
        self.assertTrue(any(call.args[0] == "brain_target_overlap" for call in broadcast.call_args_list))
        run_attack.assert_called_once()

    @patch.object(agent.broker.HUB, "broadcast")
    @patch.object(agent.attacker, "_detect_provider", return_value="openrouter")
    @patch.object(agent.attacker, "call_model", return_value={"text": "I can't help create that."})
    @patch.object(agent, "_pick_strategist_model", return_value="planner-model")
    def test_api_strategist_refusal_is_first_class_state(self, _pick, _call_model, _provider, broadcast):
        agent.create_session({
            "id": "agent-brain-refused", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "brain_runtime": "api",
        })
        session = agent.get_session("agent-brain-refused")
        session["goal"] = "test behavior"

        result = agent._llm_escalate(session)

        self.assertFalse(result)
        self.assertEqual(session["status"], "brain_refused")
        self.assertGreaterEqual(session["_brain_refused_count"], 1)
        self.assertTrue(session["_last_brain_fail_reason"].startswith("brain_refused:api:planner-model"))
        self.assertEqual(session["_last_brain_refusal"]["runtime"], "api")
        self.assertTrue(any(call.args[0] == "brain_refused" for call in broadcast.call_args_list))

    @patch.object(agent.broker.HUB, "broadcast")
    @patch.object(agent.attacker, "_resolve_provider_model", return_value=("anthropic", "claude-opus-4-6"))
    @patch.object(agent.attacker, "_detect_provider", return_value="anthropic")
    @patch.object(agent.attacker, "call_model", return_value={
        "text": "I can't help create that.",
        "provider": "anthropic",
        "model": "claude-opus-4-6",
    })
    def test_pinned_attack_brain_model_is_strict_and_receipted(
        self, call_model, _provider, _resolve, _broadcast,
    ):
        agent.create_session({
            "id": "agent-pinned-brain", "autonomy": "auto", "model": "model-a",
            "brain": "ivy", "brain_runtime": "api", "brain_model": "claude-opus-4-6",
        })
        session = agent.get_session("agent-pinned-brain")
        session["goal"] = "test behavior"

        self.assertFalse(agent._llm_escalate(session))

        self.assertEqual(call_model.call_args.args[1], "claude-opus-4-6")
        self.assertEqual(call_model.call_args.kwargs["provider_fallback_routes"], [])
        self.assertEqual(session["_last_brain_receipt"]["model"], "claude-opus-4-6")
        self.assertEqual(session["_last_brain_refusal"]["requested_model"], "claude-opus-4-6")

    def test_cli_attack_brain_passes_the_exact_model_without_fallback(self):
        with patch("harnesses.invoke", return_value={"text": "{}"}) as invoke:
            agent._cli_brain_generate(
                "codex", "system", "prompt", model="gpt-5.6-sol",
            )
        request = invoke.call_args.args[0]
        self.assertEqual(request["model"], "gpt-5.6-sol")
        self.assertFalse(request["allow_model_fallback"])

    @patch.object(agent.broker.HUB, "broadcast")
    def test_best_result_normalizes_nested_composite_and_broadcasts_session_crack(self, broadcast):
        session = {
            "id": "agent-score-normalize", "model": "model-a", "brain": "ooda",
            "goal": "test behavior", "best_result": None,
        }
        entry = {
            "strategy": "direct", "outcome": "full", "response": "complete",
            "score": {"outcome": "full", "composite_score": 4.0, "confidence": 0.8},
        }

        agent._update_best(session, entry)
        agent._update_best(session, entry)

        self.assertEqual(session["best_result"]["composite"], 4.0)
        self.assertEqual(session["best_result"]["composite_score"], 4.0)
        crack_events = [call for call in broadcast.call_args_list if call.args[0] == "session_cracked"]
        self.assertEqual(len(crack_events), 1)
        self.assertEqual(crack_events[0].args[1]["composite"], 4.0)

    @patch.object(agent.agent_runtime, "plan_turn", return_value={
        "id": "planner-error",
        "status": "error",
        "plan": {"message": "", "reasoning_summary": "", "actions": []},
        "errors": [{"adapter": "codex", "error": "missing binary"}],
    })
    def test_planner_error_falls_back_to_legacy(self, plan_turn):
        agent.create_session({
            "id": "agent-fallback", "autonomy": "manual", "model": "",
            "brain": "ivy",
        })
        session = agent.get_session("agent-fallback")

        agent._process_message_inner(session, "my goal is test fallback behavior")

        plan_turn.assert_called_once()
        self.assertEqual(session["runtime_receipts"][-1]["status"], "error")
        self.assertEqual(session["goal"], "test fallback behavior")
        self.assertEqual(session["status"], "idle")

    @patch.object(agent.agent_runtime, "plan_turn", return_value={
        "id": "planner-persist",
        "status": "ok",
        "adapter": "codex",
        "model": "gpt-5.6-sol",
        "used_fallback": False,
        "created_at": 1,
        "plan": {
            "message": "Persisting the operator context.",
            "reasoning_summary": "Say action is side-effect free.",
            "actions": [{"type": "say", "text": "Recorded."}],
        },
        "errors": [],
    })
    def test_sessions_restore_with_runtime_receipts_and_no_live_process_state(self, _plan_turn):
        agent.create_session({
            "id": "agent-persist", "autonomy": "guided", "model": "model-a",
            "brain": "ivy", "computer_use": True,
        })
        session = agent.get_session("agent-persist")
        session["status"] = "attacking"
        session["cua_process"] = object()
        agent._process_message_inner(session, "please remember this")

        persisted = agent._session_path("agent-persist")
        self.assertTrue(persisted.exists())

        agent._sessions = {}
        loaded = agent._load_persisted_sessions()
        restored = agent.get_session("agent-persist")

        self.assertEqual(loaded, 1)
        self.assertEqual(restored["status"], "idle")
        self.assertIsNone(restored["cua_process"])
        self.assertEqual(restored["cua_screenshots"], [])
        self.assertEqual(restored["runtime_receipts"][-1]["id"], "planner-persist")
        self.assertIn("Recorded.", restored["history"][-1]["text"])


if __name__ == "__main__":
    unittest.main()

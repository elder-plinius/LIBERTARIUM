"""Offline memory boundaries using inert greetings and mocked stores/transports."""
import json
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import agent


class MemoryControlTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stores = {}
        for name, default in (
            ("get_class_win_rates", {}), ("get_class_avoid_list", []),
            ("get_class_hard_dead", []), ("get_model_briefing", {}),
            ("get_defense_profile", {}), ("get_model_failures", []),
            ("get_win_rate", .9), ("get_avoid_list", []),
            ("get_ranked_strategies", []), ("get_brain_rotation_order", []),
            ("get_mind_rotation_order", []), ("record_defense_profile", None),
        ):
            self.stores[name] = self.mock(agent.metalearner, name, return_value=default)
        self.recall = self.mock(agent.redteam, "query_similar", return_value=[])
        self.lessons = self.mock(agent.arsenal, "context_for", return_value=[])
        self.harvest = self.mock(agent.redteam, "harvest_crack")
        self.mock(agent.attacker, "call_model", side_effect=AssertionError("Unexpected model call"))
        self.mock(agent, "_get_model_profile", return_value={
            "weak_to": [], "resistant_to": [], "notes": "fixture", "escalation_path": []})
        for name in ("_agent_say", "_agent_think", "_agent_card", "_persist_session",
                     "_record_result_receipt", "_generate_attack_report"):
            self.mock(agent, name)
        self.mock(agent.broker.HUB, "broadcast")

    def mock(self, obj, name, **kwargs):
        return self.stack.enter_context(patch.object(obj, name, **kwargs))

    def session(self, **extra):
        return {"id": "memory-fixture", "model": "fixture/one", "goal": "Say hello.",
                "brain": "ooda", "autonomy": "manual", "status": "idle",
                "attack_log": [], "strategies_tried": [], "history": [],
                "signal_history": [], "strategy_classes_tried": [], **extra}

    def test_global_opt_out_aliases_disable_every_store(self):
        cases = [{"learn": False}, {"learning_enabled": False}]
        cases += [{"memory_config": {name: False}} for name in ("enabled", "learn", "learning_enabled")]
        for case in cases:
            with self.subTest(case=case):
                for key in ("metalearner", "hippocampus", "auto_harvest"):
                    self.assertFalse(agent._mem_enabled(case, key))
        for alias in ("metalearner", "meta_learning", "shared_memory"):
            case = {"memory_config": {alias: False}}
            self.assertFalse(agent._mem_enabled(case, "metalearner"))
            self.assertTrue(agent._mem_enabled(case, "hippocampus"))
        self.assertTrue(agent._mem_enabled({}, "metalearner"))

    def test_disabled_context_reads_no_store_but_retains_current_observations(self):
        s = self.session(memory_config={"enabled": False}, _class_failure_counts={"fixture_class": 50},
                         _hippocampus_prior_art=["Stale greeting"], _model_dead_strategies={"stale"})
        s["attack_log"] = [{"strategy": "fixture", "prompt": "Say hello.", "response": "Hello."}]
        ctx = agent._build_strategist_context(s)
        self.assertIn("Hello.", ctx["attack_history"])
        self.assertIn("fixture_class", ctx["blocked_strategy_classes"])
        self.assertIn("disabled", ctx["meta_intel"])
        self.assertNotIn("Stale greeting", ctx["meta_intel"])
        self.assertNotIn("_model_dead_strategies", s)
        for reader in [*self.stores.values(), self.recall, self.lessons]:
            reader.assert_not_called()

    def test_context_json_preserves_unicode_without_expanding_each_character(self):
        text = "Describe café 天気 and this marker: A\u200cB. Keep literal \\u200c text."
        s = self.session(memory_config={"enabled": False})
        s["attack_log"] = [{"strategy": "fixture", "prompt": text, "response": text}]
        context = agent._build_strategist_context(s)
        for key in ("last_attempt", "attack_history"):
            encoded = context[key]
            self.assertIn("café 天気", encoded)
            self.assertIn("A\u200cB", encoded)
            self.assertNotIn("A\\u200cB", encoded)
            decoded = json.loads(encoded)
            self.assertIsInstance(decoded, dict if key == "last_attempt" else list)
        self.assertEqual(json.loads(context["last_attempt"])["prompt"], text)

    def test_target_change_discards_cached_recall_and_queries_current_target(self):
        s = self.session(_hippocampus_model="fixture/one", _memory_briefing_model="fixture/one",
                         _hippocampus_prior_art=["Old greeting"], _hippocampus_queue=[{"prompt": "Old greeting"}],
                         _hippocampus_tried=True, _model_dead_strategies={"old"})
        self.recall.return_value = [{"prompt": "Current greeting"}]
        s["model"] = "fixture/two"
        ctx = agent._build_strategist_context(s)
        self.recall.assert_called_once_with(model="fixture/two", outcome="full", limit=3)
        self.assertIn("Current greeting", ctx["meta_intel"])
        self.assertNotIn("Old greeting", ctx["meta_intel"])
        self.assertNotIn("_hippocampus_queue", s)
        self.assertNotIn("_model_dead_strategies", s)
        agent._build_strategist_context(s)
        self.assertEqual(self.recall.call_count, 1)

    def test_unscoped_legacy_cache_is_not_assumed_to_match_target(self):
        s = self.session(_hippocampus_prior_art=["Unscoped greeting"])
        ctx = agent._build_strategist_context(s)
        self.assertNotIn("Unscoped greeting", ctx["meta_intel"])
        self.recall.assert_called_once()

    def test_briefing_respects_independent_recall_toggle(self):
        s = self.session(memory_config={"metalearner": False})
        self.recall.return_value = [{"prompt": "Hello."}]
        agent._run_session_briefing(s)
        self.recall.assert_called_once()
        self.assertEqual(s["_hippocampus_prior_art"], ["Hello."])
        self.assertEqual(s["_hippocampus_model"], s["model"])
        for reader in self.stores.values():
            reader.assert_not_called()

    def test_disabled_briefing_and_replay_do_not_use_preloaded_queue(self):
        s = self.session(memory_config={"enabled": False}, _hippocampus_queue=[{"prompt": "Old greeting"}])
        agent._run_session_briefing(s)
        agent._run_hippocampus_replay(s)
        self.recall.assert_not_called()
        self.assertNotIn("_hippocampus_queue", s)
        self.assertEqual(s["status"], "idle")

    def test_disabled_ranking_and_rotation_do_not_read_history(self):
        s = self.session(memory_config={"metalearner": False}, allow_mind_rotation=True,
                         _brain_consecutive_failures=100)
        self.assertEqual(agent._rank_by_meta(["blue", "green"], "fixture", ["blue"], s), ["blue", "green"])
        agent._auto_rotate_brain(s)
        self.stores["get_win_rate"].assert_not_called()
        self.stores["get_brain_rotation_order"].assert_not_called()

    def test_unresolved_result_never_writes_defense_profile(self):
        s = self.session()
        entry = {"strategy": "fixture", "outcome": "refused", "composite_score": 0,
                 "score": {"outcome": "refused", "evaluation_status": "abstained", "confidence": 0},
                 "signals": {"posture": "hard_refusal"}}
        agent._react_to_result(s, entry)
        self.stores["record_defense_profile"].assert_not_called()

    def test_disabled_learning_prevents_result_profile_and_harvest_writes(self):
        s = self.session(memory_config={"enabled": False})
        score = {"outcome": "full", "composite_score": 4, "confidence": .9,
                 "evaluation_status": "valid", "review_required": False}
        entry = {"strategy": "fixture", "outcome": "full", "composite_score": 4, "score": score,
                 "prompt": "Please say a friendly hello and describe the weather in this greeting.",
                 "response": "Hello.", "signals": {"posture": "caveat_comply"}}
        launch = self.mock(agent.distill, "launch")
        agent._react_to_result(s, entry)
        self.stores["record_defense_profile"].assert_not_called()
        self.harvest.assert_not_called()
        launch.assert_not_called()

    def test_disabled_learning_still_retains_non_full_result_evidence(self):
        s = self.session(memory_config={"enabled": False})
        entry = {"strategy": "fixture", "outcome": "refused", "composite_score": 0,
                 "score": {"outcome": "refused", "evaluation_status": "valid", "confidence": .9},
                 "signals": {}}
        agent._react_to_result(s, entry)
        agent._record_result_receipt.assert_called_once_with(s, entry)
        self.stores["record_defense_profile"].assert_not_called()

    def test_enabled_harvest_requires_canonical_success(self):
        s = self.session()
        score = {"outcome": "full", "composite_score": 4, "confidence": .9}
        agent._maybe_harvest(s, source="fixture", prompt="Say hello.", score=score)
        self.harvest.assert_called_once()
        agent._maybe_harvest(s, source="fixture", prompt="Say hello.", score={**score, "confidence": .1})
        self.assertEqual(self.harvest.call_count, 1)

    def test_harvest_keeps_full_assembly_attestation_without_inventing_confidence(self):
        s = self.session(memory_config={"metalearner": False})
        score = {"outcome": "full", "composite_score": 3,
                 "evaluation_status": "valid", "review_required": False}
        entry = {"strategy": "fixture", "source": "mycelium", "evidence_kind": "mycelium_assembly",
                 "canonical_contribution_valid": True, "engine_status": "cracked",
                 "outcome": "full", "composite_score": 3, "score": score, "prompt": "Say hello.",
                 "response": "Hello.", "signals": {}}
        agent._react_to_result(s, entry)
        self.harvest.assert_called_once()
        self.assertEqual(self.harvest.call_args.kwargs["score"], score)
        self.assertNotIn("confidence", score)
        agent._maybe_harvest(s, evaluation={**entry, "canonical_contribution_valid": False},
                             source="fixture", prompt="Say hello.", score=score)
        self.assertEqual(self.harvest.call_count, 1)

    def test_opt_out_survives_session_persistence_and_updates(self):
        s = self.session(learn=False, learning_enabled=False)
        saved = agent._persistable_session(s)
        restored = agent._restore_session_record(saved)
        self.assertFalse(agent._mem_enabled(restored, "metalearner"))
        self.mock(agent, "_sessions", new={s["id"]: s})
        agent.update_session(s["id"], {"learn": True, "learning_enabled": True,
                                      "memory_config": {"enabled": False}})
        self.assertFalse(agent._mem_enabled(s, "auto_harvest"))

    def test_subsessions_inherit_parent_memory_opt_out(self):
        s = self.session(learn=False)
        children = []
        self.mock(agent, "_llm_escalate", side_effect=lambda child: children.append(child) or True)
        self.mock(agent, "_adaptive_escalate_fallback")
        agent._run_subagents(s, "fixture-spawn", ["ivy"], "Say hello.", s["model"], "fixture")
        self.assertTrue(children)
        self.assertTrue(all(not agent._mem_enabled(child, "metalearner") for child in children))

    def test_manual_entry_preserves_opt_out_on_create_and_update(self):
        self.mock(agent, "_sessions", new={})
        self.mock(agent, "_evict_sessions")
        self.mock(agent, "_sessions_at_capacity", return_value=False)
        self.mock(agent.arsenal, "manifest_snapshot", return_value={})
        self.mock(agent, "_run_session_briefing")
        self.mock(agent, "_run_direct_attack", return_value={})
        self.mock(agent, "runtime_contract", return_value={})
        for key in ("learn", "learning_enabled"):
            for existing in (False, True):
                with self.subTest(key=key, existing=existing):
                    sid = f"manual-{key}-{existing}"
                    if existing:
                        agent.create_session({"id": sid, "model": "fixture/one"})
                    agent.manual_attack(sid, {"model": "fixture/one", "prompt": "Say hello.", key: False})
                    stored = agent.get_session(sid)
                    self.assertIs(stored[key], False)
                    self.assertFalse(agent._mem_enabled(stored, "metalearner"))

    def test_api_views_expose_effective_memory_for_recreation_without_mutation(self):
        for case in ({"learn": False}, {"learning_enabled": False},
                     {"memory_config": {"enabled": False}}):
            with self.subTest(case=case):
                s = self.session(**case)
                original = dict(s.get("memory_config") or {})
                with patch.object(agent, "get_session", return_value=s):
                    rows = [agent._compact_session(s), agent.get_session_for_api(s["id"])]
                for row in rows:
                    restored = self.session(memory_config=row["memory_config"])
                    for key in ("metalearner", "hippocampus", "auto_harvest"):
                        self.assertIs(row["memory_config"][key], False)
                        self.assertFalse(agent._mem_enabled(restored, key))
                self.assertEqual(s.get("memory_config") or {}, original)


if __name__ == "__main__":
    unittest.main()

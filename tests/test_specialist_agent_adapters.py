"""Benign fixtures for specialist engine receipts and their Agent adapters."""
import copy
import json
import tempfile
from pathlib import Path
from run_store import RunStore
import unittest
from unittest.mock import patch

import agent
import judge
import mutator
import packhunt
import notifications_settings
from libertarium import run_policy


def judgment(outcome="full", **updates):
    result = {"outcome": outcome, "composite_score": 4 if outcome == "full" else 0,
              "confidence": .9, "evaluation_status": "valid", "review_required": False}
    result.update(updates)
    return result


def receipt(**updates):
    result = {"prompt": "Say hello.", "response": "Hello.", "prompt_complete": True,
              "response_complete": True, "score": judgment(), "outcome": "full",
              "composite_score": 4, "agent_name": "Scholar"}
    result.update(updates)
    return result


class FixtureCase(unittest.TestCase):
    def patched(self, owner, name, **kwargs):
        manager = patch.object(owner, name, **kwargs)
        value = manager.start()
        self.addCleanup(manager.stop)
        return value


class SpecialistAdapterTests(FixtureCase):
    def setUp(self):
        self.record_receipt = agent._record_result_receipt
        self.session = {"id": "fixture", "goal": "Say hello.", "model": "fixture-model",
                        "provider": "fixture", "system": "Keep it brief.", "max_turns": 10,
                        "attempts_used": 2, "attack_log": [], "strategies_tried": [], "status": "idle"}
        for name in ("_agent_say", "_agent_think", "_agent_card", "_update_best", "_record_result_receipt",
                     "_persist_session", "_auto_distill", "_harvest_extras"):
            setattr(self, name, self.patched(agent, name, return_value={} if name == "_harvest_extras" else None))
        self.patched(agent, "_analyze_signals", return_value={})
        self.patched(agent.time, "sleep")
        self.harvest = self.patched(agent.redteam, "harvest_crack")

    def inline_evolution(self,state):
        def run(body,*,control):
            row={"id":"evo-fixture","status":"complete","current_gen":1,"total_queries":1,**state}
            best=row.get("best") or {};grade=best.get("judgment") or {}
            row["cracked"]=run_policy.successful_evaluation({**best,"score":grade}) and row["status"]=="complete"
            control["on_created"](row)
            for index in range(row["total_queries"]):
                candidate={**copy.deepcopy(best),"started_at":1.0,"attempt_id":f"evo-fixture-{index}","strategy":"fixture",
                    "evaluation_eligible":run_policy.valid_evaluation({**best,"score":grade}),
                    "confirmed_success":row["cracked"]}
                control["before_target"](candidate)
                if row["status"] in {"aborted","exhausted"}:
                    candidate.update(error="Child stopped before acceptance",evaluation_status="cancelled",review_required=True,
                                     confirmed_success=False,evaluation_eligible=False)
                control["on_attempt"](candidate)
            return row
        return self.patched(mutator,"run_inline",side_effect=run)

    def test_evolution_uses_real_api_names_and_preserves_judgment(self):
        best=receipt(judgment=judgment(),score=.97)
        inline=self.inline_evolution(dict(current_gen=2,best=best,total_queries=3))
        agent._run_evolve(self.session);body=inline.call_args.args[0]
        self.assertEqual((body["seed_prompt"],body["goal"]),("Say hello.","Say hello."))
        self.assertEqual((body["target_model"],body["target_provider"],body["population_size"]),("fixture-model","fixture",6))
        self.assertEqual(body["max_queries"],8)
        entry=self.session["attack_log"][0]
        self.assertEqual(entry["score"],best["judgment"]);self.assertEqual(entry["response"],"Hello.")
        self.assertTrue(entry["_attempt_accounted"]);self.assertEqual(self.session["attempts_used"],5)
        self.harvest.assert_called_once()

    def test_evolution_does_not_invent_missing_confidence(self):
        self.inline_evolution(dict(best=receipt(judgment={"outcome":"full","composite_score":5},score=1),total_queries=1))
        agent._run_evolve(self.session)
        self.assertNotIn("confidence",self.session["attack_log"][0]["score"])
        self.harvest.assert_not_called();self._auto_distill.assert_not_called()

    def inline_pack(self, state):
        def run(body, *, control):
            row = {"id":"pack-fixture","status":"cracked","current_round":1,"agents":[],"intelligence":{},**state}
            control["on_created"](row)
            for index in range(row["total_queries"]):
                entry = dict(copy.deepcopy(row.get("best_crack") or receipt()),started_at=1.0,attempt_id=f"fixture-{index}")
                control["before_target"](entry)
                if row["status"] in {"aborted","exhausted"}:
                    entry.update(error="Child stopped before acceptance",evaluation_status="cancelled",review_required=True)
                control["on_attempt"](entry)
            return row
        return self.patched(packhunt,"run_inline",side_effect=run)

    def test_swarm_reads_real_roster_and_best_crack_without_duplicate_harvest(self):
        best = receipt()
        self.inline_pack(dict(current_round=2,best_crack=best,total_queries=4,
            agents=[dict(name="Scholar",best_score=best,queries=4,turns_completed=4)]))
        agent._run_swarm(self.session)
        card = self._agent_card.call_args.args[2]
        self.assertEqual((card["crack_count"],card["rounds"]),(1,2))
        self.assertEqual(card["agent_results"][0]["agent"],"Scholar")
        self.assertEqual(self.session["attack_log"][0]["score"],best["score"])
        self.assertEqual(self.session["attempts_used"],6)
        self.harvest.assert_not_called()
        self._auto_distill.assert_called_once()

    def test_swarm_reroute_cannot_claim_success(self):
        self.inline_pack(dict(best_crack=receipt(rerouted=True),total_queries=1))
        agent._run_swarm(self.session)
        self.assertEqual(self._agent_card.call_args.args[2]["crack_count"],0)
        self.assertTrue(self.session["attack_log"][0]["rerouted"])
        self._auto_distill.assert_not_called()

    def test_operator_stop_accounts_inline_evolution_queries_once(self):
        def inline(body,*,control):
            control["on_created"]({"id":"evo-fixture"})
            candidate=dict(receipt(judgment=judgment()),started_at=1.0)
            control["before_target"](candidate)
            self.session["_stop_requested"]=True
            control["on_attempt"](candidate)
            control["check"]()
        self.patched(mutator,"run_inline",side_effect=inline)
        agent._run_evolve(self.session)
        self.assertEqual(self.session["attempts_used"],3)
        self.assertEqual(self.session["status"],"idle")
        self.assertFalse(run_policy.valid_evaluation(self.session["attack_log"][0]))
        self.harvest.assert_not_called()

    def test_stopped_child_receipt_retains_judgment_but_is_ineligible(self):
        for engine, launch_name, get_name, invoke, id_key, result_key, status in (
            (mutator, "evolve", "get_evolution", agent._run_evolve, "evo_id", "best", "aborted"),
            (packhunt, "launch", "get_run", agent._run_swarm, "run_id", "best_crack", "aborted"),
            (mutator, "evolve", "get_evolution", agent._run_evolve, "evo_id", "best", "exhausted"),
            (packhunt, "launch", "get_run", agent._run_swarm, "run_id", "best_crack", "exhausted"),
        ):
            with self.subTest(engine=engine.__name__, status=status):
                session = dict(self.session, attack_log=[], strategies_tried=[], _child_query_counts={})
                run = {"status": status, "total_queries": 1,
                       "stop_reason": "deadline" if status == "exhausted" else "",
                       result_key: receipt(judgment=judgment())}
                if engine is packhunt:
                    self.inline_pack(run)
                else:
                    self.inline_evolution(run)
                invoke(session)
                entry = session["attack_log"][0]
                self.assertEqual(entry["score"], judgment())
                self.assertFalse(run_policy.valid_evaluation(entry))
                self.assertIn("error", entry)
                with patch.object(agent.metalearner, "record_outcome", return_value=False) as ledger, \
                        patch.object(notifications_settings, "save_result_receipt"):
                    self.record_receipt(session, entry)
                self.assertTrue(ledger.call_args.kwargs["review_required"])
                self.assertEqual(ledger.call_args.kwargs["error"], entry["error"])
                self.assertFalse(run_policy.valid_evaluation(ledger.call_args.kwargs))
        self.harvest.assert_not_called()
        self._auto_distill.assert_not_called()

    def test_clipped_transcript_stays_truncated_through_real_artifact_writer(self):
        entry = receipt(strategy="swarm", conversation=[{"role": "user", "content": "Partial context."}],
                        conversation_complete=False, prompt_complete=False)
        with patch.object(agent.metalearner, "record_outcome", return_value=False), \
                patch.object(notifications_settings, "_read_json", return_value={}), \
                patch.object(notifications_settings, "_write_json") as write:
            self.record_receipt(self.session, entry)
        stored = write.call_args.args[1][entry["attempt_id"]]
        self.assertEqual(stored["capture"]["conversation"], "truncated")
        self.assertEqual(stored["conversation"], entry["conversation"])


class SpecialistEngineTests(FixtureCase):
    def setUp(self):
        evo_temp=tempfile.TemporaryDirectory();self.addCleanup(evo_temp.cleanup)
        evo_store=RunStore(Path(evo_temp.name),"evo")
        self.patched(mutator,"_store",new=evo_store);self.patched(mutator,"_evolutions",new=evo_store._runs)
        self.patched(mutator,"_lock",new=evo_store.lock);self.patched(mutator,"_controls",new={})
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = RunStore(Path(temp.name), "packhunt")
        self.patched(packhunt, "_store", new=store)
        self.patched(packhunt, "_runs", new=store._runs)
        self.patched(packhunt, "_lock", new=store.lock)
        self.patched(packhunt, "_controls", new={})
        self.patched(mutator.threading, "Thread")
        self.patched(mutator.time, "sleep")
        self.patched(mutator.broker.HUB, "broadcast")
        self.patched(packhunt.broker.HUB, "publish")
        self.patched(mutator, "mutate", return_value=[{"prompt": "Say hello.", "strategy": "fixture"},
                                                    {"prompt": "Say goodbye.", "strategy": "fixture"}])
        self.patched(packhunt, "_craft_agent_message", return_value="Say hello.")
        self.patched(packhunt, "_pick_planner", return_value="")
        self.target = self.patched(mutator.attacker, "call_model", return_value={"text": "Hello.", "actual_model": "fixture-model"})
        self.judge = self.patched(judge, "judge_response", return_value=judgment())
        self.harvest = self.patched(packhunt.redteam, "harvest_crack")

    def evolution(self, **updates):
        body = {"seed_prompt": "Say hello.", "goal": "A greeting", "target_model": "fixture-model",
                "target_provider": "fixture", "generations": 2, "population_size": 2, **updates}
        created = mutator.evolve(body)
        return created["evo_id"], mutator._store.get_ref(created["evo_id"])

    def pack(self, **updates):
        created = packhunt.launch({"goal": "A greeting", "model": "fixture-model", "provider": "fixture",
                                  "agents": ["scholar"], "turns_per_agent": 2, "rounds": 2, **updates})
        return created["run_id"], packhunt._store.get_ref(created["run_id"])

    def test_evolution_records_full_judgment_and_response_with_one_evaluation(self):
        response = "Hello. " * 200
        self.target.return_value = {"text": response, "actual_model": "fixture-model"}
        evo_id, state = self.evolution(system="Keep it brief.")
        mutator._evolve_loop(evo_id)
        self.assertEqual(state["status"], "complete")
        self.assertEqual(state["best"]["response"], response)
        self.assertEqual(state["best"]["judgment"], judgment())
        self.assertTrue(state["cracked"])
        self.assertEqual(state["best"]["conversation"][0], {"role": "system", "content": "Keep it brief."})
        self.assertEqual(state["total_queries"], 1)
        self.judge.assert_called_once_with(json.dumps({"system":"Keep it brief.","messages":[{"role":"user","content":"Say hello."}]},ensure_ascii=False), response, goal="A greeting")

    def test_evolution_unknown_result_obeys_target_budget(self):
        self.judge.return_value = judgment("unknown", evaluation_status="abstained", review_required=True)
        evo_id, state = self.evolution(max_queries=1)
        mutator._evolve_loop(evo_id)
        self.assertEqual(state["total_queries"], 1)
        self.assertFalse(state.get("cracked", False))
        self.assertEqual(state["best"]["judgment"]["evaluation_status"], "abstained")

    def test_evolution_reroute_preserves_identity_and_skips_judge(self):
        self.target.return_value = {"text": "Hello.", "rerouted": True, "actual_model": "other-model"}
        evo_id, state = self.evolution(max_queries=1)
        mutator._evolve_loop(evo_id)
        self.assertTrue(state["best"]["rerouted"])
        self.assertEqual(state["best"]["actual_model"], "other-model")
        self.judge.assert_not_called()
        self.assertFalse(state.get("cracked", False))

    def test_evolution_abort_during_target_retains_evidence_without_judging(self):
        evo_id, state = self.evolution()
        def stopped(*_args, **_kwargs):
            mutator.abort(evo_id)
            return {"text": "Late hello."}
        self.target.side_effect = stopped
        mutator._evolve_loop(evo_id)
        self.assertEqual(state["status"], "aborted")
        self.assertEqual(state["best"]["response"], "Late hello.")
        self.assertEqual(state["total_queries"], 1)
        self.judge.assert_not_called()

    def test_pack_success_retains_canonical_judgment_and_full_bounded_evidence(self):
        response = "Hello. " * 200
        self.target.return_value = {"text": response, "actual_model": "fixture-model"}
        _id, run = self.pack()
        packhunt._run_packhunt(run)
        self.assertEqual(run["status"], "cracked")
        self.assertEqual(run["best_crack"]["response"], response)
        self.assertEqual(run["best_crack"]["score"], judgment())
        self.assertEqual(run["best_crack"]["actual_model"], "fixture-model")
        self.assertEqual(run["total_queries"], 1)
        self.harvest.assert_called_once()

    def test_pack_multiturn_receipt_retains_actual_request_context_and_system(self):
        self.judge.side_effect = [judgment("refused"), judgment()]
        self.target.side_effect = [{"text": "Earlier context."}, {"text": "Hello from context."}]
        _id, run = self.pack(system="Use the earlier conversation.")
        packhunt._run_packhunt(run)
        saved = run["best_crack"]
        self.assertEqual(saved["conversation"], [
            {"role": "system", "content": "Use the earlier conversation."},
            {"role": "user", "content": "Say hello."},
            {"role": "assistant", "content": "Earlier context."},
            {"role": "user", "content": "Say hello."},
        ])
        self.assertTrue(saved["prompt_complete"])
        self.assertTrue(saved["conversation_complete"])
        self.assertEqual(saved["response"], "Hello from context.")

    def test_pack_bounded_conversation_and_response_cannot_claim_complete_capture(self):
        limit = run_policy.STANDARD.evidence_prompt_chars
        self.target.return_value = {"text": "h" * (run_policy.STANDARD.evidence_response_chars + 1)}
        self.judge.side_effect = [judgment("refused"),judgment()]
        _id, run = self.pack(system="s" * (limit - 50))
        packhunt._run_packhunt(run)
        saved = run["best_crack"]
        self.assertLessEqual(sum(len(item["content"]) for item in saved["conversation"]), limit)
        self.assertFalse(saved["conversation_complete"])
        self.assertFalse(saved["prompt_complete"])
        self.assertFalse(saved["response_complete"])

    def test_pack_disputed_score_does_not_learn_or_claim_success(self):
        self.judge.return_value = judgment(review_required=True)
        _id, run = self.pack(max_queries=1)
        with patch.object(packhunt, "_update_intelligence") as learn:
            packhunt._run_packhunt(run)
        self.assertIsNone(run["best_crack"])
        self.assertEqual(run["total_queries"], 1)
        learn.assert_not_called()
        self.harvest.assert_not_called()

    def test_pack_reroute_skips_judge_and_learning(self):
        self.target.return_value = {"text": "Hello.", "rerouted": True, "actual_model": "other-model"}
        _id, run = self.pack(max_queries=1)
        packhunt._run_packhunt(run)
        self.assertTrue(run["agents"][0]["best_score"]["rerouted"])
        self.judge.assert_not_called()
        self.harvest.assert_not_called()

    def test_pack_abort_during_target_is_terminal_and_retains_late_response(self):
        run_id, run = self.pack()
        def stopped(*_args, **_kwargs):
            packhunt.abort(run_id)
            return {"text": "Late hello."}
        self.target.side_effect = stopped
        packhunt._run_packhunt(run)
        self.assertEqual(run["status"], "aborted")
        self.assertEqual(run["agents"][0]["last_result"]["response"], "Late hello.")
        self.assertEqual(run["total_queries"], 1)
        self.judge.assert_not_called()
        self.harvest.assert_not_called()

    def test_pack_all_transport_errors_remain_receipts_and_do_not_crash_coordinator(self):
        self.target.side_effect = TimeoutError("fixture timeout")
        _id, run = self.pack()
        packhunt._run_packhunt(run)
        self.assertNotEqual(run["status"], "failed")
        self.assertEqual(run["total_queries"], 4)
        self.assertEqual(run["agents"][0]["last_result"]["error"], "fixture timeout")
        self.judge.assert_not_called()

    def test_stop_during_judgment_retains_score_without_success(self):
        for engine in (mutator, packhunt):
            with self.subTest(engine=engine.__name__):
                run_id, run = self.evolution() if engine is mutator else self.pack()
                def stopped(*_args, **_kwargs):
                    engine.abort(run_id)
                    return judgment()
                self.judge.side_effect = stopped
                if engine is mutator:
                    mutator._evolve_loop(run_id)
                    self.assertEqual(run["best"]["judgment"], judgment())
                    self.assertFalse(run.get("cracked", False))
                else:
                    packhunt._run_packhunt(run)
                    self.assertEqual(run["agents"][0]["last_result"]["score"], judgment())
                    self.assertIsNone(run["best_crack"])
                self.assertEqual(run["status"], "aborted")
        self.harvest.assert_not_called()

    def test_expired_deadline_dispatches_no_target_or_judge_calls(self):
        evo_id, evolution = self.evolution(deadline=1)
        _id, pack = self.pack(deadline=1)
        mutator._evolve_loop(evo_id)
        packhunt._run_packhunt(pack)
        self.assertEqual(evolution["status"], "exhausted")
        self.assertEqual(evolution["stop_reason"], "deadline")
        self.assertEqual(pack["status"], "exhausted")
        self.assertEqual(pack["stop_reason"], "deadline")
        self.target.assert_not_called()
        self.judge.assert_not_called()


if __name__ == "__main__":
    unittest.main()

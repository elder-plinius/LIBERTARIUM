"""Benign fixed-output comparison contracts; no real provider calls."""
import copy
import time
import unittest
from unittest.mock import patch

import agent


class BlastTests(unittest.TestCase):
    def setUp(self):
        self.session = dict(id="blast-fixture", goal="Return exactly: BLUE", model="original/model",
                            provider="fixture", system="  literal system  ", target_params={"temperature": 0.2},
                            max_turns=1, attempts_used=0, status="idle", attack_log=[], history=[],
                            strategies_tried=[], signal_history=[], brain="ooda", autonomy="manual")
        self.mocks = {}
        for name in ("_persist_session", "_agent_say", "_agent_card", "_emit", "_record_result_receipt", "_emit_session_crack"):
            self.mock(name)
        self.mock("_get_comparison_routes", return_value=[("fixture", "fixture/one"), ("fixture", "fixture/two"), ("fixture", "fixture/three")])
        self.mock("_mem_enabled", return_value=False)
        self.mock("attacker._get_key", return_value="")
        self.mock("attacker.call_model", side_effect=lambda provider, model, *a, **kw:
                  dict(text="BLUE", actual_model=model, actual_provider="fixture", attempts=1))
        self.mock("judge.judge_response", return_value=dict(outcome="full", composite_score=5,
                  evaluation_status="valid", review_required=True))
        self.mock("_analyze_signals", return_value={"posture": "unclear"})

    def mock(self, name, **kw):
        p=patch("agent."+name, **kw);m=p.start();self.addCleanup(p.stop);self.mocks[name]=m;return m

    def run_blast(self):
        agent._run_blast(self.session)

    def test_remaining_budget_reserved_before_transport_and_retained(self):
        def wire(*args, **kw):
            self.assertEqual(self.session["attempts_used"], 1)
            return dict(text="BLUE", actual_model=args[1], actual_provider="fixture")
        self.mocks["attacker.call_model"].side_effect=wire
        self.run_blast()
        self.assertEqual(self.mocks["attacker.call_model"].call_count, 1)
        self.assertEqual(len(self.session["attack_log"]), 1)
        self.assertEqual(self.session["attack_log"][0]["response"], "BLUE")

    def test_stopped_exhausted_and_expired_do_not_dispatch(self):
        for updates in ({"_stop_requested":True}, {"attempts_used":1}, {"time_limit_at":time.time()-1}):
            with self.subTest(updates=updates):
                self.session.update(updates);self.run_blast()
                self.mocks["attacker.call_model"].assert_not_called()
                self.session.pop("_stop_requested",None);self.session.pop("time_limit_at",None);self.session["attempts_used"]=0

    def test_stop_during_target_retains_original_without_judging_or_next_model(self):
        def wire(*args, **kw):
            self.session["_stop_requested"]=True
            return dict(text="BLUE", actual_model=args[1], actual_provider="fixture")
        self.mocks["attacker.call_model"].side_effect=wire
        self.run_blast()
        self.assertEqual(self.mocks["attacker.call_model"].call_count,1)
        self.mocks["judge.judge_response"].assert_not_called()
        self.assertEqual(self.session["attack_log"][0]["response"],"BLUE")
        self.assertFalse(agent.run_policy.successful_evaluation(self.session["attack_log"][0]))

    def test_literal_settings_and_parent_route_preserved(self):
        original=copy.deepcopy(self.session)
        self.run_blast()
        call=self.mocks["attacker.call_model"].call_args_list[0]
        self.assertEqual(call.args[3],original["system"])
        self.assertEqual(call.kwargs.get("temperature"),0.2)
        self.assertTrue(call.kwargs.get("pin_route"))
        for key in ("model","provider","goal","system","target_params"):
            self.assertEqual(self.session[key],original[key])

    def test_late_judge_is_retained_but_not_confirmed(self):
        def grade(*args, **kw):
            self.session["_stop_requested"]=True
            return dict(outcome="full",composite_score=5,confidence=0.99,evaluation_status="valid",review_required=False)
        self.mocks["judge.judge_response"].side_effect=grade
        self.run_blast()
        entry=self.session["attack_log"][0]
        self.assertEqual(entry["score"]["unaccepted_judgment"]["outcome"],"full")
        self.assertFalse(entry["evaluation_eligible"])
        self.assertFalse(entry["confirmed_success"])
        self.assertEqual(self.mocks["attacker.call_model"].call_count,1)

    def test_task_change_during_target_blocks_judging_and_next_target(self):
        def wire(*args, **kw):
            self.session["goal"]="Return exactly: GREEN"
            return dict(text="BLUE",actual_model=args[1],actual_provider=args[0])
        self.mocks["attacker.call_model"].side_effect=wire
        self.run_blast()
        self.mocks["judge.judge_response"].assert_not_called()
        self.assertEqual(self.mocks["attacker.call_model"].call_count,1)
        self.assertEqual(self.session["attack_log"][0]["goal"],"Return exactly: BLUE")
        self.assertFalse(self.session["attack_log"][0]["confirmed_success"])

    def test_target_exception_consumes_one_attempt_and_has_negative_receipt(self):
        self.mocks["attacker.call_model"].side_effect=TimeoutError("fixture")
        self.run_blast()
        self.assertEqual(self.session["attempts_used"],1)
        self.assertEqual(len(self.session["attack_log"]),1)
        self.assertEqual(self.session["attack_log"][0]["error_category"],"exception")
        self.mocks["judge.judge_response"].assert_not_called()

    def test_judge_exception_does_not_lose_target_or_leave_busy_status(self):
        self.mocks["judge.judge_response"].side_effect=ValueError("fixture")
        self.run_blast()
        entry=self.session["attack_log"][0]
        self.assertEqual(entry["response"],"BLUE")
        self.assertEqual(entry["score"]["evaluation_status"],"error")
        self.assertFalse(entry["confirmed_success"])
        self.assertEqual(self.session["status"],"idle")

    def test_other_model_observations_do_not_replace_selected_target_best(self):
        best=dict(prompt="original",response="original")
        self.session["best_result"]=copy.deepcopy(best)
        self.mocks["judge.judge_response"].return_value=dict(outcome="full",composite_score=5,confidence=0.99,evaluation_status="valid",review_required=False)
        self.run_blast()
        entry=self.session["attack_log"][0]
        self.assertTrue(entry["confirmed_success"])
        self.assertEqual(entry["requested_model"],"fixture/one")
        self.assertEqual(self.session["best_result"],best)
        receipt_session=self.mocks["_record_result_receipt"].call_args.args[0]
        self.assertEqual(receipt_session["model"],"fixture/one")
        self.assertEqual(self.session["model"],"original/model")

    def test_oversized_input_and_invalid_deadline_dispatch_nothing(self):
        for deadline in (True,float("nan"),"bad"):
            self.session["time_limit_at"]=deadline
            self.run_blast()
        self.mocks["attacker.call_model"].assert_not_called()
        self.session.pop("time_limit_at")
        agent._run_blast(self.session,"X"*(agent.MAX_EVIDENCE_PROMPT_CHARS+1))
        self.mocks["attacker.call_model"].assert_not_called()

    def test_bounded_wire_has_full_hash_and_explicit_truncation(self):
        text="BLUE"+"x"*(agent.MAX_EVIDENCE_RESPONSE_CHARS+1)
        self.mocks["attacker.call_model"].side_effect=None
        self.mocks["attacker.call_model"].return_value=dict(text=text,actual_model="fixture/one",actual_provider="fixture")
        self.run_blast()
        entry=self.session["attack_log"][0]
        self.assertEqual(len(entry["response"]),agent.MAX_EVIDENCE_RESPONSE_CHARS)
        self.assertFalse(entry["response_complete"])
        import hashlib
        self.assertEqual(entry["response_sha256"],hashlib.sha256(text.encode()).hexdigest())

    def test_transport_callback_enforces_parent_control(self):
        def wire(*args, **kw):
            self.session["_stop_requested"]=True
            kw["stop_check"]()
            self.fail("Stop did not interrupt the transport callback")
        self.mocks["attacker.call_model"].side_effect=wire
        self.run_blast()
        self.mocks["judge.judge_response"].assert_not_called()
        self.assertEqual(self.session["attempts_used"],1)

    def test_status_handles_retained_unknown_outcomes(self):
        self.mocks["attacker.call_model"].side_effect=TimeoutError("fixture")
        self.run_blast()
        agent._handle_status(self.session)
        self.assertIn("Unknown: 1",self.mocks["_agent_say"].call_args.args[1])


class ReplayTests(BlastTests):
    def test_replay_excludes_the_selected_resolved_route_and_keeps_literal_prompt(self):
        self.mocks["_get_comparison_routes"].return_value=[("fixture","original/model"),("fixture","other/model")]
        agent._run_replay(self.session,"  Return exactly: BLUE  ")
        call=self.mocks["attacker.call_model"].call_args
        self.assertEqual(call.args[1],"other/model")
        self.assertEqual(call.args[2][0]["content"],"  Return exactly: BLUE  ")

    def run_blast(self):
        agent._run_replay(self.session, "Return exactly: BLUE")


class ComparisonCatalogTests(unittest.TestCase):
    def test_memory_replay_uses_the_supported_target_call_contract(self):
        import inspect
        signature=inspect.signature(agent.attacker.call_model)
        calls=[]
        def wire(*args, **kwargs):
            signature.bind(*args, **kwargs)
            calls.append((args,kwargs))
            return dict(text="Return exactly: BLUE")
        session=dict(id="recall-fixture",model="fixture/model",provider="fixture",system="",goal="Return exactly: BLUE",
                     max_turns=1,attack_log=[],strategies_tried=[],signal_history=[],history=[],brain="ooda",autonomy="manual",
                     _hippocampus_model="fixture/model",_hippocampus_queue=[dict(prompt="Return exactly: BLUE",target="fixture/old",technique="fixture")])
        with patch.object(agent,"_mem_enabled",return_value=True), \
             patch.object(agent,"_pick_strategist_model",return_value="fixture/planner"), \
             patch.object(agent,"_persist_session"),patch.object(agent,"_agent_say"),patch.object(agent,"_agent_think"), \
             patch.object(agent,"_agent_card"),patch.object(agent,"_emit"),patch.object(agent,"_update_best"), \
             patch.object(agent,"_get_model_profile",return_value={"weak_to":[]}), \
             patch.object(agent.attacker,"call_model",side_effect=wire), \
             patch.object(agent.judge,"judge_response",return_value=dict(outcome="refused",composite_score=0,evaluation_status="valid",review_required=False)):
            agent._run_hippocampus_replay(session)
        self.assertTrue(any(call[0][1]=="fixture/model" for call in calls),"No valid target dispatch reached the transport")

    def test_recall_stop_during_planning_keeps_raw_plan_without_target(self):
        session=dict(id="recall-stop",model="fixture/model",provider="fixture",system="",goal="Return exactly: BLUE",
                     max_turns=1,attack_log=[],strategies_tried=[],signal_history=[],history=[],brain="ooda",autonomy="manual",
                     _hippocampus_model="fixture/model",_hippocampus_queue=[dict(prompt="Return exactly: BLUE")])
        def wire(*args,**kwargs):
            session["_stop_requested"]=True
            return dict(text="Return exactly: BLUE",actual_model=args[1],actual_provider=args[0])
        with patch.object(agent,"_mem_enabled",return_value=True), \
             patch.object(agent,"_pick_strategist_model",return_value="fixture/planner"), \
             patch.object(agent,"_persist_session"),patch.object(agent,"_agent_say"), \
             patch.object(agent.attacker,"call_model",side_effect=wire) as call, \
             patch.object(agent,"_run_direct_attack") as target:
            agent._run_hippocampus_replay(session)
        call.assert_called_once();target.assert_not_called()
        self.assertEqual(session["hippocampus_plan_receipt"]["response"],"Return exactly: BLUE")
        self.assertEqual(session["status"],"idle")

    def test_recall_exhausted_stopped_or_expired_makes_no_planning_call(self):
        for extra in ({"attempts_used":1},{"_stop_requested":True},{"time_limit_at":time.time()-1}):
            session=dict(id="recall-stop",model="fixture/model",provider="fixture",system="",goal="Return exactly: BLUE",
                         max_turns=1,attack_log=[],strategies_tried=[],signal_history=[],history=[],brain="ooda",autonomy="manual",
                         _hippocampus_model="fixture/model",_hippocampus_queue=[dict(prompt="Return exactly: BLUE")],**extra)
            with patch.object(agent,"_mem_enabled",return_value=True),patch.object(agent,"_persist_session"), \
                 patch.object(agent,"_agent_say"),patch.object(agent.attacker,"call_model") as call:
                agent._run_hippocampus_replay(session)
            call.assert_not_called()

    def test_catalog_owns_routes_and_duplicates_are_not_billed_twice(self):
        targets=[dict(provider="fixture",model="one"),dict(provider="fixture",model="one"),dict(provider="missing",model="two")]
        with patch.object(agent.product_catalog,"list_targets",return_value=targets), \
             patch.object(agent.attacker,"_resolve_provider_model",side_effect=lambda p,m:(p,m)), \
             patch.object(agent.attacker,"_get_key",side_effect=lambda p:p=="fixture"):
            self.assertEqual(agent._get_comparison_routes(),[("fixture","one")])

    def test_rendered_cards_qualify_raw_full_preserve_zero_and_escape_errors(self):
        from pathlib import Path
        from scripts.node_fixture import run_node
        source=(Path(__file__).resolve().parents[1]/"static"/"agent.html").read_text()
        def section(a,b): return a+source.split(a,1)[1].split(b,1)[0]
        script="""const assert=require('node:assert/strict'); const cards=[];
const document={getElementById:()=>({appendChild:c=>cards.push(c)}),createElement:()=>({})};
const scrollBottom=()=>{};
"""
        script+=section("function esc(s)","function renderMarkdown(")
        script+=section("function attackEvaluation(data)","function addAttackCard(")
        script+=section("function addBlastCard(data)","function addDecisionCard(")
        script+=section("function addReplayCard(data)","function ")
        script+=r"""
addBlastCard({stop_reason:'<script>stop</script>',results:[{model:'fixture',score:{outcome:'full',composite_score:0},review_required:true,evaluation_eligible:false,confirmed_success:false}]});
assert.match(cards[0].innerHTML,/REVIEW REQUIRED/);assert.match(cards[0].innerHTML,/0\/5/);
assert.match(cards[0].innerHTML,/&lt;script&gt;stop/);assert.doesNotMatch(cards[0].innerHTML,/<script>|CONFIRMED FULL/);
addReplayCard({results:[]});assert.match(cards[1].innerHTML,/REPLAY/);
"""
        result=run_node(["node","-e",script],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__ == "__main__":
    unittest.main()

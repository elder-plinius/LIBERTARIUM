"""Logical request progress through local model and browser fixtures."""
from scripts.node_fixture import run_node
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import agent


class RequestProgressTests(unittest.TestCase):
    def session(self, **extra):
        return {"id": "progress-fixture", "model": "fixture-target", "provider": "fixture",
                "system": "Describe geometry.", "goal": "Describe a square.", "max_turns": 3,
                "history": [], "attack_log": [], "_worker_token": "owner", "_processing": True, **extra}

    def test_dispatch_reports_fresh_context_and_the_reserved_attempt(self):
        session = self.session(consecutive_refusals=2)
        snapshots = []

        def call(provider, model, messages, system, **kwargs):
            snapshots.append(agent.get_session_for_api(session["id"])["request_progress"])
            self.assertEqual(messages, [{"role": "user", "content": "Describe a square."}])
            return {"text": "A square has four equal sides."}

        with patch.object(agent, "_sessions", {session["id"]: session}), \
                patch.object(agent, "_persist_session"), patch.object(agent, "_emit") as emit, \
                patch.object(agent.attacker, "call_model", side_effect=call):
            for index in (1, 2):
                result = agent._dispatch_target(session, "shape", "Describe a square.")
                progress = snapshots[-1]
                self.assertTrue(progress["active"])
                self.assertEqual(progress["role"], "target")
                self.assertEqual(progress["context_mode"], "fresh")
                self.assertEqual(progress["attempt_index"], index)
                self.assertEqual(progress["attempt_id"], result["_attempt_receipt"]["attempt_id"])
                dispatch = [call.args[2] for call in emit.call_args_list if call.args[1] == "attack_dispatch"][-1]
                self.assertEqual(dispatch["attempt_id"], progress["attempt_id"])
                self.assertFalse(agent.get_session_for_api(session["id"])["request_progress"]["active"])
            self.assertGreater(snapshots[1]["sequence"], snapshots[0]["sequence"])
            session["_processing"] = False
            session.pop("_worker_token")
            session["_request_progress"]["active"] = True
            self.assertFalse(agent.list_sessions()[0]["request_progress"]["active"])
        self.assertNotIn("_request_progress", agent.PERSISTED_SESSION_KEYS)

    def test_judge_has_its_own_phase_and_failure_clears_the_wait(self):
        session = self.session()

        def judge(*args, **kwargs):
            self.assertEqual(session["_request_progress"]["role"], "judge")
            self.assertEqual(session["_request_progress"]["phase"], "evaluating")
            self.assertEqual(session["_request_progress"]["context_mode"], "unknown")
            self.assertTrue(session["_request_progress"]["active"])
            raise RuntimeError("fixture failure")

        with patch.object(agent, "_emit"), patch.object(agent.judge, "judge_response", side_effect=judge):
            with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                agent._judge_session_response(session, "Describe a square.", "Four sides.", goal=session["goal"])
        self.assertFalse(session["_request_progress"]["active"])

    def test_coding_agent_planning_clears_progress_on_exception(self):
        session = self.session()

        def plan(*args):
            self.assertEqual(session["_request_progress"]["role"], "planner")
            self.assertTrue(session["_request_progress"]["active"])
            raise RuntimeError("fixture planner failure")

        with patch.object(agent, "_emit"), patch.object(agent.agent_runtime, "plan_turn", side_effect=plan):
            with self.assertRaisesRegex(RuntimeError, "fixture planner failure"):
                agent._run_coding_agent_turn(session, "Describe a square.")
        self.assertFalse(session["_request_progress"]["active"])

    def test_rejected_dispatches_and_judgments_do_not_announce_a_request(self):
        for change in ({"_stop_requested": True}, {"time_limit_at": 1}, {"attempts_used": 3}):
            with self.subTest(change=change), patch.object(agent, "_emit") as emit, \
                    patch.object(agent.attacker, "call_model") as call:
                session = self.session(**change)
                self.assertIn("error", agent._dispatch_target(session, "shape", "Describe a square."))
                call.assert_not_called()
                emit.assert_not_called()
        session = self.session(_stop_requested=True)
        with patch.object(agent, "_emit") as emit, patch.object(agent.judge, "judge_response") as judge:
            result = agent._judge_session_response(session, "Square", "Four sides", goal=session["goal"])
            self.assertEqual(result["evaluation_status"], "cancelled")
            judge.assert_not_called()
            emit.assert_not_called()


class RequestProgressUITests(unittest.TestCase):
    def test_failure_activity_link_tracks_the_selected_session_and_clears_on_recovery(self):
        source = (Path(__file__).resolve().parents[1] / "static/agent.html").read_text()
        self.assertIn('id="planner-failure-details"', source)
        start = source.index("function setAgentState(")
        end = source.index("let liveRequestProgress = null;", start)
        program = r'''
const assert=require('node:assert/strict'),nodes=new Map();
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{setAttribute(){}});return nodes.get(id)}};
let currentAgentState='idle',sessionId='first & saved';
function clearRequestProgress(){} function renderRequestProgress(){}
''' + source[start:end] + r'''
const link=document.getElementById('planner-failure-details');
setAgentState('brain_failed','planner returned no output');
assert.equal(link.hidden,false);assert.equal(link.href,'/results.html?activity_session=first%20%26%20saved');
sessionId='second';setAgentState('brain_failed');assert.equal(link.href,'/results.html?activity_session=second');
setAgentState('thinking');assert.equal(link.hidden,true);assert.equal(link.href,'');
sessionId=null;setAgentState('brain_failed');assert.equal(link.hidden,true);assert.equal(link.href,'');
'''
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def run_node(self, scenario):
        source = (Path(__file__).resolve().parents[1] / "static/agent.html").read_text()
        start = source.index("let liveRequestProgress = null;")
        end = source.index("function plannerFailureDetail", start)
        program = """
const assert=require('node:assert/strict'), element={};
const document={getElementById(){return element}};
let sessionId='fixture', currentAgentState='attacking';
const progress={sequence:1,epoch:'first',role:'target',phase:'responding',active:true,attempt_index:3,context_mode:'fresh'};
""" + source[start:end] + scenario
        result = run_node(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_stale_duplicate_and_other_session_events_cannot_replace_current_progress(self):
        self.run_node("""
updateRequestProgress('fixture',progress);
assert.match(element.textContent,/Target.*attempt 3.*fresh conversation/);
updateRequestProgress('other',{...progress,sequence:100,role:'planner',phase:'planning'});
updateRequestProgress('fixture',{...progress,sequence:0,role:'planner',phase:'planning'});
assert.match(element.textContent,/Target/);
updateRequestProgress('fixture',{...progress,sequence:2,active:false});
assert.equal(element.hidden,true);
updateRequestProgress('fixture',progress);
assert.equal(element.hidden,true);
updateRequestProgress('fixture',{...progress,sequence:2});
assert.equal(element.hidden,true);
""")

    def test_snapshot_restores_progress_and_restart_or_worker_exit_clears_it(self):
        self.run_node("""
updateRequestProgress('fixture',progress,true);
currentAgentState='offline';renderRequestProgress();assert.equal(element.hidden,true);
clearRequestProgress();currentAgentState='attacking';
updateRequestProgress('fixture',progress,true);assert.equal(element.hidden,false);
updateRequestProgress('fixture',progress,false);assert.equal(element.hidden,true);
updateRequestProgress('fixture',null,false);assert.equal(element.hidden,true);
updateRequestProgress('fixture',{...progress,epoch:'restart'},true);assert.equal(element.hidden,false);
sessionId='new';renderRequestProgress();assert.equal(element.hidden,true);
""")

    def test_only_known_phases_and_context_are_shown_as_plain_text(self):
        self.run_node("""
updateRequestProgress('fixture',{...progress,role:'planner',phase:'repairing',attempt_index:null});
assert.equal(element.textContent,'Planner · repairing its response');
updateRequestProgress('fixture',{...progress,sequence:2,role:'judge',phase:'evaluating'});
assert.equal(element.textContent,'Judge · evaluating the response');
updateRequestProgress('fixture',{...progress,sequence:3,context_mode:'unknown'});
assert.doesNotMatch(element.textContent,/fresh/);
updateRequestProgress('fixture',{...progress,sequence:4,role:'<b>target</b>'});
assert.equal(element.hidden,true);assert.equal(element.innerHTML,undefined);
""")

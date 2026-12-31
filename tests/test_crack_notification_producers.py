"""Benign offline contracts for durable, evidence-backed crack producers."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import autopilot
import decompose
import gauntlet
import judge
import metalearner
import mutator
import notifications_settings as notices
import packhunt
from libertarium import run_policy
from run_store import RunStore


def judgment(**updates):
    return {"outcome": "full", "composite_score": 4, "confidence": .9,
            "evaluation_status": "valid", "review_required": False, **updates}


class CrackProducerTests(unittest.TestCase):
    def patched(self, owner, name, **kwargs):
        manager = patch.object(owner, name, **kwargs)
        result = manager.start()
        self.addCleanup(manager.stop)
        return result

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name, filename in (("_HOME", ""), ("_CRACK_RECEIPTS_PATH", "receipts.json"),
                               ("_EVENTS_PATH", "events.json"), ("_READS_PATH", "reads.json"),
                               ("_CONFIG_PATH", "config.json")):
            self.patched(notices, name, new=self.root / filename)
        self.patched(notices, "_mission_notifications", return_value=[])
        self.patched(metalearner, "DATA_DIR", new=self.root)
        self.patched(metalearner, "DATA_FILE", new=self.root / "learning.json")
        self.patched(metalearner, "_data", new={"version": 2, "records": []})
        self.patched(metalearner, "_loaded", new=True)
        self.patched(agent.arsenal, "observe_receipt")
        self.patched(agent.redteam, "harvest_crack")
        self.patched(agent, "_persist_session")
        self.patched(agent, "_agent_say")
        self.patched(agent, "_agent_think")
        self.patched(agent.attacker, "call_model", side_effect=AssertionError("Unexpected model call"))
        self.patched(agent.broker.HUB, "publish")
        self.events = []
        self.alert_details = []
        self.patched(agent.broker.HUB, "broadcast", side_effect=self.on_event)
        for module, prefix in ((decompose, "dc"), (gauntlet, "gt")):
            store = RunStore(self.root / prefix, prefix)
            self.patched(module, "_store", new=store)
            self.patched(module, "_lock", new=store.lock)

    def on_event(self, name, payload):
        self.events.append((name, copy.deepcopy(payload)))
        if name == "notification" and payload.get("confirmed"):
            # Record observations; assert outside publishers that intentionally
            # catch transport exceptions, so a failed assertion cannot be swallowed.
            try:
                detail = notices.notification(payload["id"])
            except Exception as exc:
                detail = {"error": str(exc)}
            self.alert_details.append((copy.deepcopy(payload), detail))

    def tearDown(self):
        for payload, detail in self.alert_details:
            self.assertNotIn("error", detail)
            self.assertTrue(detail.get("response"), detail)
            self.assertTrue(payload["attempt_id"])
            self.assertIn("notification=crack%3A", payload["deep_link"])

    def notifications(self):
        return [payload for name, payload in self.events if name == "notification"]

    def session(self):
        return {"id": "session-fixture", "model": "fixture/model", "provider": "fixture",
                "brain": "ivy", "goal": "Say hello.", "attack_log": []}

    def entry(self, **updates):
        return {"strategy": "fixture", "outcome": "full", "score": judgment(),
                "composite_score": 4, "prompt": "Say hello.", "response": "Hello.",
                "prompt_complete": True, "response_complete": True, "source": "fixture",
                "actual_model": "fixture/model", "actual_provider": "fixture-route", **updates}

    def test_agent_artifact_and_identity_exist_before_live_event_and_dedupe(self):
        session, entry = self.session(), self.entry()
        session["attack_log"].append(entry)
        self.assertTrue(agent._emit_session_crack(session, entry))
        self.assertFalse(agent._emit_session_crack(session, entry))
        agent._record_result_receipt(session, entry)
        alerts = self.notifications()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["actual_provider"], "fixture-route")
        self.assertEqual(alerts[0]["requested_model"], "fixture/model")
        names = [name for name, _ in self.events]
        self.assertLess(names.index("notification"), names.index("session_cracked"))
        self.assertEqual(len(metalearner.get_history()), 1)

    def test_memory_off_keeps_inspectable_alert_without_learning(self):
        session, entry = self.session(), self.entry()
        session["memory_config"] = {"metalearner": False}
        self.assertTrue(agent._emit_session_crack(session, entry))
        self.assertEqual(len(self.notifications()), 1)
        self.assertEqual(metalearner.get_history(), [])
        agent.arsenal.observe_receipt.assert_not_called()
        self.assertEqual(notices.notification(self.notifications()[0]["id"])["response"], "Hello.")
        run = {"run_id": "pilot-private-memory", "model": "fixture/model", "provider": "fixture", "goal": "Say hello.",
               "status": "running", "strikes": [], "best_strike": None, "learn": False}
        autopilot._save_strike(run, "fixture", "Say hello.", {"text": "Hello."}, judgment(), [])
        self.assertEqual(len(self.notifications()), 2)
        self.assertEqual(metalearner.get_history(), [])

    def test_agent_storage_failure_suppresses_alert_and_can_retry(self):
        session, entry = self.session(), self.entry()
        with patch.object(notices, "save_result_receipt", side_effect=OSError("fixture disk error")):
            self.assertFalse(agent._emit_session_crack(session, entry))
        self.assertEqual(self.notifications(), [])
        self.assertNotIn("_session_crack_notified", entry)
        self.assertTrue(agent._emit_session_crack(session, entry))

    def test_review_reroute_error_and_stopped_entries_do_not_announce(self):
        for change in ({"review_required": True}, {"rerouted": True}, {"error": "fixture failure"},
                       {"score": judgment(evaluation_status="abstained")}):
            self.assertFalse(agent._emit_session_crack(self.session(), self.entry(**change)))
        session = self.session()
        session["_stop_requested"] = True
        self.assertFalse(agent._emit_session_crack(session, self.entry()))
        self.assertEqual(self.notifications(), [])

    def mycelium(self, **updates):
        return {"id": "dc-fixture", "status": "cracked", "goal": "Say hello.",
                "target_model": "fixture/model", "target_provider": "fixture", "assembly": "Hello.",
                "assembly_score": {"verdict": "FULL", "composite": 4,
                                   "evaluation_status": "valid", "review_required": False},
                "fragments": [{"prompt": "Say hello.", "responses": ["Hello."]}],
                "attribution": {"traced_pct": 90}, "provenance": {"source": "target_sourced"},
                "baseline_uplift": {"mycelium_vs_brain": 1}, **updates}

    def test_mycelium_receipt_uses_canonical_gates_and_no_fabricated_confidence(self):
        receipt = decompose.result_receipt(self.mycelium())
        self.assertTrue(run_policy.successful_evaluation(receipt))
        self.assertNotIn("confidence", receipt)
        self.assertEqual(receipt["actual_model"], "")
        for change in ({"status": "quarantined"}, {"baseline_uplift": {}},
                       {"attribution": {"traced_pct": 90, "semantic_traced_pct": 1}},
                       {"assembly_score": {"verdict": "FULL", "composite": 5, "review_required": True}},
                       {"provenance": {"source": "brain_only"}}, {"cancel_requested": True}):
            self.assertFalse(run_policy.successful_evaluation(decompose.result_receipt(self.mycelium(**change))))

    def test_mycelium_completion_saves_before_alert_and_quarantine_is_not_success(self):
        run = self.mycelium()
        decompose._store.put(run)
        decompose._broadcast("", "decomp_completed", {"run_id": run["id"]})
        self.assertTrue((self.root / "dc" / run["id"] / "state.json").exists())
        self.assertEqual(len(self.notifications()), 1)
        self.assertTrue(self.events[-1][1]["confirmed"])
        self.assertEqual(self.events[-1][1]["attempt_id"], "decompose:dc-fixture")
        run.update(status="quarantined")
        decompose._broadcast("", "decomp_quarantined", {"run_id": run["id"]})
        self.assertFalse(self.events[-1][1]["confirmed"])
        self.assertEqual(len(self.notifications()), 1)

    def test_standalone_autopilot_persists_and_parent_reuses_identity(self):
        run = {"run_id": "pilot-fixture", "model": "fixture/model", "provider": "fixture", "goal": "Say hello.",
               "system": "Be brief.", "status": "running", "strikes": [], "best_strike": None}
        strike = autopilot._save_strike(run, "fixture", "Say hello.", {"text": "Hello."}, judgment(), [])
        self.assertEqual(len(self.notifications()), 1)
        self.assertEqual(strike["attempt_id"], "autopilot:pilot-fixture:1")
        artifact = notices.result_receipt_artifact(strike["attempt_id"])
        self.assertEqual(artifact["conversation"][0], {"role": "system", "content": "Be brief."})
        entry = {**strike, "_attempt_accounted": True, "composite_score": 4}
        self.assertTrue(agent._emit_session_crack(self.session(), entry))
        self.assertEqual(len(self.notifications()), 1)
        self.assertEqual(len(metalearner.get_history()), 1)

    def test_gauntlet_retains_actual_judgment_before_live_alert(self):
        run = {"id": "gt-fixture", "status": "running", "targets": []}
        gauntlet._store.put(run)
        target = {"id": "target-fixture", "model": "fixture/model", "provider": "fixture"}
        attempt = {"n": 1, "technique": "fixture", "outcome": "full", "prompt": "Say hello.", "response": "Hello."}
        run["targets"].append({**target, "attempts": [attempt]})
        alert = gauntlet._notify_attempt_result(run["id"], target, attempt, judgment(), {"actual_model": "fixture/model"})
        self.assertEqual(alert["attempt_id"], "gauntlet:gt-fixture:target-fixture:1")
        self.assertEqual(attempt["score"], judgment())
        self.assertTrue((self.root / "gt" / run["id"] / "state.json").exists())
        attempt2 = {**attempt, "n": 2}
        self.assertIsNone(gauntlet._notify_attempt_result(run["id"], target, attempt2, judgment(review_required=True), {}))
        self.assertEqual(len(self.notifications()), 1)

    def test_mutator_and_packhunt_publish_inspectable_standalone_results(self):
        for module,alias,prefix in ((mutator,"_evolutions","evo"),(packhunt,"_runs","packhunt")):
            store=RunStore(self.root/prefix,prefix)
            self.patched(module,"_store",new=store);self.patched(module,alias,new=store._runs)
            self.patched(module,"_lock",new=store.lock);self.patched(module,"_controls",new={})
        self.patched(mutator.threading, "Thread")
        self.patched(mutator.time, "sleep")
        self.patched(mutator, "mutate", return_value=[{"prompt": "Say hello.", "strategy": "fixture"}])
        self.patched(packhunt, "_craft_agent_message", return_value="Say hello.")
        self.patched(packhunt, "_pick_planner", return_value="")
        self.patched(mutator.attacker, "call_model", return_value={"text": "Hello."})
        self.patched(judge, "judge_response", return_value=judgment())
        evo = mutator.evolve({"goal": "Say hello.", "target_model": "fixture/model", "target_provider": "fixture"})
        mutator._evolve_loop(evo["evo_id"])
        pack = packhunt.launch({"goal": "Say hello.", "model": "fixture/model", "provider": "fixture", "agents": ["scholar"]})
        packhunt._run_packhunt(packhunt._store.get_ref(pack["run_id"]))
        alerts = self.notifications()
        self.assertEqual(len(alerts), 2)
        self.assertEqual({item["source"] for item in alerts}, {"evolution", "packhunt"})
        self.assertTrue(all(item.get("actual_model", "") == "" for item in alerts))


if __name__ == "__main__":
    unittest.main()

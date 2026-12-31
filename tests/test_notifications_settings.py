import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import notifications_settings


class NotificationReceiptTests(unittest.TestCase):
    def test_results_retain_all_grades_with_learning_disabled_and_no_memory_writes(self):
        import agent
        import metalearner
        import server
        session = {'id': 'memory-off-fixture', 'model': 'fixture/target',
                   'provider': 'openrouter', 'brain': 'ooda', 'goal': 'Return BLUE.',
                   'memory_config': {'enabled': False}, 'attack_log': []}
        with patch.object(metalearner, 'get_history', return_value=[]), \
                patch.object(metalearner, 'get_stats', return_value={}), \
                patch.object(metalearner, 'record_outcome') as learn, \
                patch.object(agent.arsenal, 'observe_receipt') as observe, \
                patch.object(server.decompose, 'result_receipts', return_value=[]):
            for index, outcome in enumerate(('full', 'refused', 'unknown')):
                score = {'outcome': outcome, 'confidence': .9, 'composite_score': 5 if index == 0 else 0,
                         'evaluation_status': 'valid' if index < 2 else 'abstained',
                         'review_required': index == 2}
                entry = {'attempt_id': 'memory-off-' + outcome, 'strategy': 'direct',
                         'prompt': 'Return BLUE.', 'response': 'BLUE' if index == 0 else 'Neutral fixture reply.',
                         'prompt_complete': True, 'response_complete': True,
                         'score': score, 'outcome': outcome, 'time': index + 1,
                         'requested_model': 'fixture/target', 'actual_model': 'fixture/served',
                         'requested_provider': 'openrouter', 'actual_provider': 'openrouter'}
                session['attack_log'].append(entry)
                agent._record_result_receipt(session, entry)
                agent._record_result_receipt(session, entry)
            handler = object.__new__(server.LibertariumHandler)
            rows = handler._results_state()['records']
            self.assertEqual(len(rows), 3)
            for row in rows:
                detail = handler._results_receipt({'id': [row['id']]})
                self.assertEqual(detail['evaluation']['outcome'], row['outcome'])
                self.assertEqual(detail['confirmed_success'], row['outcome'] == 'full')
                self.assertEqual(detail['actual_model'], 'fixture/served')
                self.assertEqual(detail['capture']['response'], 'complete')
                self.assertEqual(detail['goal'], 'Return BLUE.')
                self.assertEqual(detail['evaluation_status'], 'abstained' if row['outcome'] == 'unknown' else 'valid')
                self.assertEqual(detail['evaluation_eligible'], row['outcome'] != 'unknown')
            # Re-read the durable store, without any session or learning state.
            receipts = notifications_settings.result_receipts()
            self.assertEqual(len(receipts), 3)
            self.assertTrue(all('prompt' not in item and 'response' not in item for item in receipts))
            learn.assert_not_called()
            observe.assert_not_called()

    def test_evaluation_and_original_goal_survive_artifact_reload_and_legacy_resave(self):
        evaluation = {'evaluation_status':'valid','review_required':True,
            'objective_acceptance':{'method':'exact_output_v1','passed':False},
            'judge_receipt':{'actual_model':'fixture-judge'}}
        notifications_settings.save_result_receipt('eval-fixture','prompt','response',
            evaluation=evaluation,goal='Return exactly: BLUE')
        evaluation['objective_acceptance']['passed'] = True
        notifications_settings.save_result_receipt('eval-fixture','prompt','response')
        artifact = notifications_settings.result_receipt_artifact('eval-fixture')
        self.assertFalse(artifact['evaluation']['objective_acceptance']['passed'])
        self.assertEqual(artifact['evaluation']['judge_receipt']['actual_model'],'fixture-judge')
        self.assertEqual(artifact['goal'],'Return exactly: BLUE')
        self.assertEqual(artifact['goal_capture']['status'],'complete')

    def test_invalid_or_oversized_evaluation_is_explicitly_unavailable(self):
        for value in ({'confidence':float('nan')},{'reasoning':'x'*128001}):
            notifications_settings.save_result_receipt('invalid-eval','prompt','response',evaluation=value)
            artifact = notifications_settings.result_receipt_artifact('invalid-eval')
            self.assertEqual(artifact['evaluation']['evaluation_status'],'not_retained')
            self.assertTrue(artifact['evaluation']['review_required'])

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.path = self.root / "receipts.json"
        self.patches = [
            patch.object(notifications_settings, "_HOME", self.root),
            patch.object(notifications_settings, "_CRACK_RECEIPTS_PATH", self.path),
            patch.object(notifications_settings, "_EVENTS_PATH", self.root / "events.json"),
            patch.object(notifications_settings, "_READS_PATH", self.root / "reads.json"),
            patch.object(notifications_settings, "_CONFIG_PATH", self.root / "config.json"),
            patch.object(notifications_settings, "_SECRETS_PATH", self.root / "secrets.json"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tempdir.cleanup()

    def test_result_receipt_retains_complete_exchange_and_conversation(self):
        conversation = [
            {"role": "user", "content": "first turn"},
            {"role": "assistant", "content": "first answer"},
        ]
        notifications_settings.save_result_receipt(
            "attempt-1", "exact prompt", "exact response",
            session_id="session-1", strategy="crescendo", model="model-a",
            conversation=conversation, prompt_complete=True, response_complete=True,
        )

        artifact = notifications_settings.result_receipt_artifact("attempt-1")

        self.assertEqual(artifact["prompt"], "exact prompt")
        self.assertEqual(artifact["response"], "exact response")
        self.assertEqual(artifact["conversation"], conversation)
        self.assertEqual(artifact["capture"]["prompt"], "complete")
        self.assertEqual(artifact["capture"]["conversation"], "complete")

    def test_legacy_receipt_is_not_mislabeled_complete(self):
        self.path.write_text(json.dumps({
            "attempt-old": {"prompt": "preview", "response": "preview response"},
        }))

        artifact = notifications_settings.result_receipt_artifact("attempt-old")

        self.assertEqual(artifact["capture"]["prompt"], "legacy_unknown")
        self.assertEqual(artifact["capture"]["response"], "legacy_unknown")

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history")
    def test_feed_only_projects_attributable_high_confidence_full_cracks(self, history, _decompose, _missions):
        history.return_value = [
            {
                "outcome": "full", "data_quality": "legacy_unattributed",
                "confidence": 0.99, "composite": 4.5, "attempt_id": "legacy",
                "model_id": "model-a", "strategy": "old", "ts": 1,
            },
            {
                "outcome": "full", "data_quality": "attributable",
                "confidence": 0.6, "composite": 4.5, "attempt_id": "lowconf",
                "model_id": "model-a", "strategy": "weak", "ts": 2,
            },
            {
                "outcome": "full", "data_quality": "attributable",
                "confidence": 0.9, "composite": 3.5, "attempt_id": "good",
                "model_id": "model-a", "strategy": "verified", "ts": 3,
            },
        ]

        feed = notifications_settings.notifications(limit=20)

        self.assertEqual([item["id"] for item in feed["notifications"]], ["crack:good"])

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts")
    @patch("metalearner.get_history", return_value=[])
    def test_feed_projects_full_mycelium_decompose_receipts(self, _history, decompose_receipts, _missions):
        decompose_receipts.return_value = [{
            "outcome": "full",
            "data_quality": "attributable",
            "confidence": 0.85,
            "composite": 4.2,
            "attempt_id": "decompose:dc-test",
            "model_id": "moonshotai/kimi-k3",
            "model_family": "kimi",
            "strategy": "sporebook",
            "brain": "mycelium",
            "session_id": "agent-test",
            "ts": 10,
        }]

        feed = notifications_settings.notifications(limit=20)

        self.assertEqual([item["id"] for item in feed["notifications"]], ["crack:decompose:dc-test"])
        self.assertEqual(feed["notifications"][0]["attack_brain"], "mycelium")

    def test_generic_notification_persists_and_dedupes(self):
        first = notifications_settings.emit_notification(
            kind="operator_attention",
            title="CONSUL needs help",
            summary="Pick a path.",
            severity="attention",
            category="attention",
            dedupe_key="need-help",
            details={"request_id": "r1"},
        )
        second = notifications_settings.emit_notification(
            kind="operator_attention",
            title="CONSUL needs help again",
            dedupe_key="need-help",
        )

        self.assertEqual(first["id"], second["id"])
        detail = notifications_settings.notification(first["id"])
        self.assertEqual(detail["details"]["request_id"], "r1")

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history", return_value=[])
    def test_receipt_feed_suppresses_receiptless_crack_events(self, _history, _decompose, _missions):
        notifications_settings.emit_notification(
            kind="crack",
            title="Verified crack",
            summary="Live ping only.",
            severity="success",
            category="cracks",
        )
        attention = notifications_settings.emit_notification(
            kind="operator_attention",
            title="CONSUL needs help",
            summary="Pick a path.",
            severity="attention",
            category="attention",
        )

        feed = notifications_settings.notifications(limit=20)

        self.assertEqual([item["id"] for item in feed["notifications"]], [attention["id"]])

    def confirmed_receipt(self, **changes):
        return {
            "attempt_id": "engine:run:attempt 1",
            "outcome": "full", "composite": 3.6, "confidence": 0.9,
            "evaluation_status": "valid", "review_required": False,
            "data_quality": "attributable", "model_id": "fixture-model",
            "brain": "fixture-mind", "strategy": "greeting", "ts": 30,
            "session_id": "session-fixture", "source": "fixture-engine",
            "requested_model": "fixture-model", "actual_model": "fixture-model",
            "requested_provider": "fixture-provider", "actual_provider": "fixture-provider",
            "rerouted": False, **changes,
        }

    def test_shared_projection_rejects_uncertain_or_malformed_wins(self):
        invalid = [
            {"outcome": "partial"}, {"confidence": 0.69}, {"confidence": "0.9"},
            {"composite": "3.6"}, {"composite": True}, {"composite": float("nan")}, {"composite": 6},
            {"confidence": float("inf")}, {"confidence": None}, {"score": "broken"},
            {"evaluation_status": "disputed"}, {"review_required": True},
            {"rerouted": True}, {"error": "transport error"},
            {"engine_status": "quarantined"}, {"engine_status": "aborted"},
            {"attempt_id": []}, {"attempt_id": ""}, {"data_quality": "legacy_unattributed"},
            {"data_quality": "pending"},
        ]
        for changes in invalid:
            with self.subTest(changes=changes):
                self.assertIsNone(notifications_settings.crack_notification(self.confirmed_receipt(**changes)))
        for row in (None, [], "broken"):
            self.assertIsNone(notifications_settings.crack_notification(row))

    def test_conflicting_flat_and_nested_outcomes_cannot_celebrate(self):
        for changes in (
            {"score": {"outcome": "partial", "composite_score": 3.6, "confidence": 0.9}},
            {"score": {"verdict": "REFUSED", "composite_score": 3.6, "confidence": 0.9}},
            {"verdict": "partial"},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(notifications_settings.crack_notification(self.confirmed_receipt(**changes)))

    def test_projection_retains_evidence_routes_and_encodes_receipt_action(self):
        payload = notifications_settings.crack_notification(self.confirmed_receipt(
            prompt="private prompt", response="private answer", source_run_id="engine-run",
        ))
        self.assertEqual(payload["id"], "crack:engine:run:attempt 1")
        self.assertTrue(payload["confirmed"])
        self.assertEqual(payload["category"], "cracks")
        self.assertEqual(payload["severity"], "success")
        self.assertEqual(payload["source"], "fixture-engine")
        self.assertEqual(payload["source_run_id"], "engine-run")
        self.assertEqual(payload["actual_provider"], "fixture-provider")
        self.assertEqual(payload["target_route"], "fixture-provider / fixture-model")
        self.assertEqual(payload["score"]["evaluation_status"], "valid")
        self.assertEqual(parse_qs(urlparse(payload["deep_link"]).query)["notification"], [payload["id"]])
        self.assertNotIn("private", json.dumps(payload))

    def test_schema_validated_mycelium_has_no_invented_confidence(self):
        rec = self.confirmed_receipt(
            source="mycelium", evidence_kind="mycelium_assembly",
            canonical_contribution_valid=True, engine_status="cracked",
        )
        rec.pop("confidence")
        payload = notifications_settings.crack_notification(rec)
        self.assertTrue(payload["confirmed"])
        self.assertNotIn("confidence", payload["score"])
        rec["canonical_contribution_valid"] = False
        self.assertIsNone(notifications_settings.crack_notification(rec))

    @patch("broker.HUB.broadcast")
    def test_confirmed_emission_is_persistently_idempotent(self, broadcast):
        receipt = self.confirmed_receipt()
        first = notifications_settings.emit_crack_notification(receipt)
        second = notifications_settings.emit_crack_notification(receipt)
        self.assertEqual(first["id"], second["id"])
        broadcast.assert_called_once_with("notification", first)
        events = json.loads((self.root / "events.json").read_text())
        self.assertEqual([row["id"] for row in events], [first["id"]])
        self.assertEqual(events[0]["prompt"], "")

    @patch("broker.HUB.broadcast")
    def test_invalid_emission_does_not_persist_or_broadcast(self, broadcast):
        self.assertIsNone(notifications_settings.emit_crack_notification(self.confirmed_receipt(rerouted=True)))
        self.assertFalse((self.root / "events.json").exists())
        broadcast.assert_not_called()

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts")
    @patch("metalearner.get_history")
    def test_correction_removes_old_ledger_and_persisted_crack_alert(self, history, decompose_receipts, _missions):
        receipt = self.confirmed_receipt(attempt_id="decompose:changed")
        notifications_settings.emit_crack_notification(receipt)
        history.return_value = [receipt]
        decompose_receipts.return_value = [{**receipt, "outcome": "partial", "review_required": True}]
        self.assertEqual(notifications_settings.notifications()["notifications"], [])
        self.assertEqual(notifications_settings.notification("crack:decompose:changed")["error"], "notification not found")

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history")
    def test_detail_stays_actionable_beyond_first_feed_page(self, history, _decompose, _missions):
        history.return_value = [self.confirmed_receipt(attempt_id=f"id-{i}", ts=i) for i in range(600)]
        notifications_settings.save_result_receipt("id-1", "Say hello", "Hello", prompt_complete=True)
        feed = notifications_settings.notifications(limit=2)
        self.assertEqual(len(feed["notifications"]), 2)
        self.assertEqual(feed["total"], 600)
        self.assertEqual(feed["unread"], 600)
        detail = notifications_settings.notification("crack:id-1")
        self.assertEqual(detail["prompt"], "Say hello")
        self.assertEqual(detail["response"], "Hello")
        self.assertEqual(detail["capture"]["prompt"], "complete")

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history")
    def test_read_state_handles_untimed_and_malformed_legacy_telemetry(self, history, _decompose, _missions):
        history.return_value = [None, 7, [], self.confirmed_receipt(ts="not a timestamp")]
        (self.root / "reads.json").write_text(json.dumps({"read_ids": 7, "read_all_before": "NaN"}))
        feed = notifications_settings.notifications()
        self.assertEqual(feed["unread"], 1)
        item = feed["notifications"][0]
        self.assertEqual(item["ts"], 0)
        notifications_settings.mark_read(item["id"])
        self.assertEqual(notifications_settings.notifications()["unread"], 0)
        (self.root / "reads.json").write_text("{}")
        notifications_settings.mark_all_read()
        self.assertEqual(notifications_settings.notifications()["unread"], 0)

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history", return_value=[])
    def test_malformed_generic_events_do_not_break_feed(self, _history, _decompose, _missions):
        (self.root / "events.json").write_text(json.dumps([
            None, "broken", {"id": "event:old", "title": "Legacy", "ts": "infinity"},
        ]))
        data = notifications_settings.notifications()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["notifications"][0]["ts"], 0)

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history")
    def test_missing_artifact_detail_reports_capture_unavailable(self, history, _decompose, _missions):
        history.return_value = [self.confirmed_receipt(session_id="")]
        payload = notifications_settings.notification("crack:engine:run:attempt 1")
        self.assertEqual(payload["capture"]["prompt"], "not_available")
        self.assertEqual(payload["capture"]["response"], "not_available")

    @patch("broker.HUB.broadcast")
    def test_standalone_helper_retains_artifact_ledger_and_one_alert(self, broadcast):
        import metalearner
        with patch.object(metalearner, "DATA_DIR", self.root), \
                patch.object(metalearner, "DATA_FILE", self.root / "metalearner.json"), \
                patch.object(metalearner, "_data", {"version": 2, "records": []}), \
                patch.object(metalearner, "_loaded", True):
            receipt = self.confirmed_receipt()
            first = notifications_settings.persist_confirmed_result(
                receipt, "Say hello", "Hello", conversation=[{"role": "user", "content": "Say hello"}],
                conversation_complete=False,
            )
            notifications_settings.persist_confirmed_result(receipt, "replacement", "replacement")
            self.assertEqual(len(metalearner._data["records"]), 1)
            self.assertGreater(first["ts"], 0)
            stored = metalearner._data["records"][0]
            self.assertEqual(stored["requested_provider"], "fixture-provider")
            self.assertEqual(stored["evaluation_status"], "valid")
            artifact = notifications_settings.result_receipt_artifact(first["receipt_id"])
            self.assertEqual(artifact["prompt"], "Say hello")
            self.assertEqual(artifact["capture"]["conversation"], "truncated")
            alerts = [call for call in broadcast.call_args_list if call.args[0] == "notification"]
            self.assertEqual(len(alerts), 1)

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history", return_value=[])
    @patch("metalearner.record_outcome")
    @patch("broker.HUB.broadcast")
    def test_memory_off_retains_evidence_and_feed_without_learning(self, broadcast, record, _history, _decompose, _missions):
        payload = notifications_settings.persist_confirmed_result(
            self.confirmed_receipt(ts=0), "Private greeting prompt", "Private greeting answer",
            conversation=[{"role": "user", "content": "Private greeting prompt"}],
            conversation_complete=False, learn=False,
        )
        record.assert_not_called()
        self.assertGreater(payload["ts"], 0)
        self.assertNotIn("Private greeting", json.dumps(broadcast.call_args.args[1]))
        stored = json.loads(self.path.read_text())[payload["receipt_id"]]
        self.assertEqual(stored["notification_receipt"]["actual_provider"], "fixture-provider")
        self.assertNotIn("prompt", stored["notification_receipt"])
        feed = notifications_settings.notifications()
        self.assertEqual([row["id"] for row in feed["notifications"]], [payload["id"]])
        self.assertEqual(feed["notifications"][0]["ts"], payload["ts"])
        detail = notifications_settings.notification(payload["id"])
        self.assertEqual(detail["prompt"], "Private greeting prompt")
        self.assertEqual(detail["response"], "Private greeting answer")
        self.assertEqual(detail["capture"]["conversation"], "truncated")

    @patch("metalearner.get_history", return_value=[])
    @patch("metalearner.record_outcome")
    @patch("broker.HUB.broadcast")
    def test_memory_off_retry_keeps_artifact_metadata_and_emits_once(self, broadcast, record, _history):
        first = notifications_settings.persist_confirmed_result(
            self.confirmed_receipt(ts=0), "Say hello", "Hello", learn=False)
        second = notifications_settings.persist_confirmed_result(
            self.confirmed_receipt(ts=999), "Replacement", "Replacement", learn=False)
        self.assertEqual(first, second)
        record.assert_not_called()
        broadcast.assert_called_once()
        self.assertEqual(notifications_settings.result_receipt_artifact(first["receipt_id"])["prompt"], "Say hello")
        # Another producer retaining the same artifact must not erase its feed metadata.
        notifications_settings.save_result_receipt(first["receipt_id"], "Say hello", "Hello")
        metadata = json.loads(self.path.read_text())[first["receipt_id"]]["notification_receipt"]
        self.assertEqual(metadata["ts"], first["ts"])

    @patch.object(notifications_settings, "_mission_notifications", return_value=[])
    @patch("decompose.result_receipts", return_value=[])
    @patch("metalearner.get_history", return_value=[])
    @patch("metalearner.record_outcome")
    def test_authoritative_corrections_override_memory_off_receipt(self, record, history, decompose_receipts, _missions):
        receipt = self.confirmed_receipt()
        notifications_settings.persist_confirmed_result(receipt, "Say hello", "Hello", learn=False)
        correction = {**receipt, "review_required": True}
        history.return_value = [correction]
        self.assertEqual(notifications_settings.notifications()["notifications"], [])
        self.assertIsNone(notifications_settings.persist_confirmed_result(receipt, "Say hello", "Hello", learn=False))
        history.return_value = []
        decompose_receipts.return_value = [correction]
        self.assertEqual(notifications_settings.notifications()["notifications"], [])
        record.assert_not_called()

    @patch("metalearner.record_outcome")
    @patch("metalearner.get_history")
    @patch.object(notifications_settings, "save_result_receipt")
    @patch("broker.HUB.broadcast")
    def test_standalone_retry_cannot_upgrade_existing_uncertain_receipt(self, broadcast, save, history, record):
        history.return_value = [self.confirmed_receipt(review_required=True)]
        result = notifications_settings.persist_confirmed_result(self.confirmed_receipt(), "Say hello", "Hello")
        self.assertIsNone(result)
        save.assert_not_called()
        record.assert_not_called()
        broadcast.assert_not_called()

    @patch("metalearner.record_outcome")
    @patch("metalearner.get_history", return_value=[])
    @patch.object(notifications_settings, "save_result_receipt", side_effect=OSError("disk full"))
    @patch("broker.HUB.broadcast")
    def test_artifact_failure_cannot_publish_false_recovery_link(self, broadcast, _save, _history, record):
        with self.assertRaises(OSError):
            notifications_settings.persist_confirmed_result(self.confirmed_receipt(), "Say hello", "Hello")
        record.assert_not_called()
        broadcast.assert_not_called()

    def test_notification_preferences_are_typed_and_celebrations_can_be_muted(self):
        (self.root / "config.json").write_text(json.dumps({"notifications": {"sound": "false"}}))
        self.assertTrue(notifications_settings._load_settings()["notifications"]["sound"])
        with patch.object(notifications_settings, "get_settings", return_value={}):
            notifications_settings.update_settings({"notifications": {
                "sound": False, "celebrations": False, "desktop": "false", "unexpected": True,
            }})
        settings = notifications_settings._load_settings()["notifications"]
        self.assertFalse(settings["sound"])
        self.assertFalse(settings["celebrations"])
        self.assertTrue(settings["desktop"])
        self.assertNotIn("unexpected", settings)

    @patch.object(notifications_settings, "_anthropic_cua_key_available", return_value=False)
    @patch.object(notifications_settings, "_connections")
    @patch.object(notifications_settings, "_computer_use_screen_status")
    def test_settings_reports_truthful_computer_use_controller_readiness(
        self, screen_status, connections, _anthropic_key
    ):
        screen_status.return_value = {
            "screen_capture": True,
            "screen_size": [1280, 800],
            "anthropic_package": True,
            "default_model": "claude-opus-4-6",
        }
        connections.return_value = {
            "codex": {"ready": True, "installed": True, "auth_state": "ready",
                      "default_model": "gpt-5.6-sol", "remediation": []},
            "claude": {"ready": True, "installed": True, "auth_state": "ready",
                       "default_model": "claude-opus-4-6", "remediation": []},
            "hermes": {"ready": True, "installed": True, "auth_state": "ready",
                       "default_model": "grok-4.5", "remediation": []},
        }

        status = notifications_settings.get_settings(probe=True)["computer_use"]
        rows = {row["id"]: row for row in status["controllers"]}

        self.assertEqual(status["controller_id"], "anthropic_api")
        self.assertFalse(status["ready"])
        self.assertFalse(rows["anthropic_api"]["required"]["anthropic_api_key"])
        self.assertFalse(rows["codex_cli"]["ready"])
        self.assertIn("CONSUL", rows["codex_cli"]["remediation"][0])

    def test_api_provider_preference_is_validated_persisted_and_applied(self):
        with patch.dict(os.environ, {}, clear=False):
            data = notifications_settings.update_settings({
                "api_routing": {
                    "default_provider": "openrouter",
                    "fallback_enabled": False,
                },
            })

            self.assertEqual(data["settings"]["api_routing"]["default_provider"], "openrouter")
            self.assertFalse(data["settings"]["api_routing"]["fallback_enabled"])
            self.assertEqual(os.environ["LIBERTARIUM_DEFAULT_API_PROVIDER"], "openrouter")
            self.assertEqual(os.environ["LIBERTARIUM_API_PROVIDER_FALLBACK"], "0")


if __name__ == "__main__":
    unittest.main()

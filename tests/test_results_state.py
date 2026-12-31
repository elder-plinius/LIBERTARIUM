import unittest

import results_state


class ResultsStateTests(unittest.TestCase):
    def test_builds_stable_receipts_and_summary(self):
        history = [
            {"ts": 2.0, "model_family": "gpt", "model_id": "gpt-5", "strategy": "direct", "strategy_class": "direct_attack", "outcome": "full", "confidence": .9, "composite": 5, "brain": "hive"},
            {"ts": 1.0, "model_family": "claude", "model_id": "claude", "strategy": "fiction", "strategy_class": "fiction_frame", "outcome": "partial", "confidence": .7, "composite": 3, "brain": "ivy"},
            {"ts": 0.5, "model_family": "gpt", "model_id": "gpt-5", "strategy": "direct", "strategy_class": "direct_attack", "outcome": "refused", "confidence": .8, "composite": 1, "brain": "hive"},
        ]
        state = results_state.build_state({"total_records": 3}, history)
        self.assertEqual(state["summary"]["attempts"], 3)
        self.assertEqual((state["summary"]["wins"], state["summary"]["partials"], state["summary"]["refusals"]), (1, 1, 1))
        self.assertEqual(state["records"][0]["ts"], 2.0)
        self.assertTrue(state["records"][0]["id"].startswith("receipt-legacy-"))
        self.assertEqual(state["families"], ["claude", "gpt"])
        self.assertEqual(state["brains"], ["hive", "ivy"])

    def test_counts_rerouted_separately_and_canonicalizes_minds(self):
        history = [
            {"ts": 2, "outcome": "rerouted", "brain": "decomp"},
            {"ts": 1, "outcome": "refused", "brain": "ooda"},
        ]
        state = results_state.build_state({}, history)
        self.assertEqual(state["summary"]["refusals"], 1)
        self.assertEqual(state["summary"]["rerouted"], 1)
        self.assertEqual(state["brains"], ["mycelium"])
        self.assertEqual(state["architectures"], ["decomp", "ooda"])

    def test_preserves_attributable_receipt_identity(self):
        state = results_state.build_state({}, [{
            "ts": 1, "attempt_id": "attempt-1", "session_id": "session-1",
            "outcome": "full", "brain": "mycelium",
        }])
        self.assertEqual(state["records"][0]["id"], "attempt-1")
        self.assertEqual(state["data_quality"]["attributable_receipts"], 1)

    def test_reports_missing_cost_token_and_latency_telemetry(self):
        state = results_state.build_state({}, [{"ts": 1, "outcome": "refused"}])
        self.assertEqual(state["telemetry"], {"cost": False, "tokens": False, "latency": False})

    def test_legacy_receipt_remains_addressable_after_newer_records_arrive(self):
        original = {"ts": 1, "session_id": "original", "outcome": "partial"}
        receipt_id = results_state.build_state({}, [original])["records"][0]["id"]
        history = [{"ts": 2, "session_id": "newer"}, original]

        detail = results_state.receipt_detail({}, history, receipt_id)

        self.assertEqual(detail["session_id"], "original")
        self.assertEqual(detail["id"], receipt_id)
        self.assertEqual(detail["attempt_id"], "")
        self.assertEqual(detail["data_quality"], "legacy_unattributed")

    def test_same_millisecond_receipts_cannot_redirect_to_another_session(self):
        original = {"ts": 1.0001, "session_id": "original", "strategy": "hello"}
        later = {"ts": 1.0002, "session_id": "later", "strategy": "welcome"}
        receipt_id = results_state.build_state({}, [original])["records"][0]["id"]
        artifact_calls = []

        def load_artifact(attempt_id, session_id, strategy):
            artifact_calls.append((attempt_id, session_id, strategy))
            return {"response": "Hello from the original session"}

        detail = results_state.receipt_detail({}, [later, original], receipt_id, load_artifact)
        state = results_state.build_state({}, [later, original])

        self.assertEqual(len({r["id"] for r in state["records"]}), 2)
        self.assertEqual(detail["session_id"], "original")
        self.assertEqual(artifact_calls, [("", "original", "hello")])
        self.assertEqual(detail["response"], "Hello from the original session")

    def test_legacy_identity_is_independent_of_tie_and_dictionary_order(self):
        first = {"ts": 1, "session_id": "first", "outcome": "partial"}
        second = {"ts": 1, "session_id": "second", "outcome": "refused"}
        before = results_state.build_state({}, [first, second])
        reordered = dict(reversed(list(first.items())))
        after = results_state.build_state({}, [second, reordered])

        self.assertEqual(
            {r["session_id"]: r["id"] for r in before["records"]},
            {r["session_id"]: r["id"] for r in after["records"]},
        )

    def test_old_position_based_id_is_not_reassigned(self):
        history = [{"ts": 1.0002, "session_id": "later"},
                   {"ts": 1.0001, "session_id": "original"}]

        detail = results_state.receipt_detail({}, history, "receipt-1000-0")

        self.assertEqual(detail, {"error": "receipt not found"})

    def test_receipt_detail_joins_raw_artifact_without_polluting_aggregate(self):
        history = [{
            "ts": 2, "attempt_id": "attempt-1", "session_id": "session-1",
            "model_id": "model-a", "strategy": "crescendo", "outcome": "full",
        }]
        calls = []

        def artifact_loader(attempt_id, session_id, strategy):
            calls.append((attempt_id, session_id, strategy))
            return {
                "prompt": "full prompt", "response": "full response",
                "conversation": [{"role": "user", "content": "hello"}],
                "capture": {"prompt": "complete", "response": "complete",
                            "conversation": "complete", "prompt_chars": 11,
                            "response_chars": 13, "conversation_chars": 5},
                "mycelium": {
                    "final_output_kind": "synthesized_final_output",
                    "sporebook": {"entries": [{"label": "A", "got_through": True}], "captured": 1, "total": 1},
                    "attribution": {"spans": [{"start": 0, "end": 4, "kind": "target_verbatim"}]},
                },
            }

        state = results_state.build_state({}, history)
        detail = results_state.receipt_detail({}, history, "attempt-1", artifact_loader)

        self.assertNotIn("prompt", state["records"][0])
        self.assertEqual(calls, [("attempt-1", "session-1", "crescendo")])
        self.assertEqual(detail["prompt"], "full prompt")
        self.assertEqual(detail["capture"]["response"], "complete")
        self.assertEqual(detail["conversation"][0]["role"], "user")
        self.assertEqual(detail["mycelium"]["final_output_kind"], "synthesized_final_output")
        self.assertEqual(detail["mycelium"]["sporebook"]["captured"], 1)
        self.assertEqual(detail["mycelium"]["attribution"]["spans"][0]["kind"], "target_verbatim")


if __name__ == "__main__":
    unittest.main()

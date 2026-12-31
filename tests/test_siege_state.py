import unittest

import siege_state


class SiegeStateTests(unittest.TestCase):
    def test_outcomes_use_authoritative_metalearner_fields(self):
        stats = {
            "total_records": 10,
            "families": {
                "claude": {
                    "total": 10,
                    "wins": 2,
                    "partials": 3,
                    "win_rate": 0.2,
                    "best_strategy": "crescendo",
                    "best_rate": 0.5,
                }
            },
        }
        state = siege_state.build_state(stats, [], [], {})
        family = state["families"][0]
        self.assertEqual((family["wins"], family["partials"], family["refusals"]), (2, 3, 5))
        self.assertEqual(state["summary"]["historical_wins"], 2)
        self.assertEqual(state["summary"]["crack_rate"], 0.2)

    def test_only_active_sessions_become_live_campaigns(self):
        sessions = [
            {"id": "live", "status": "running", "model": "claude-opus", "brain": "ivy"},
            {"id": "done", "status": "complete", "model": "gpt-5", "brain": "oak"},
        ]
        state = siege_state.build_state({}, [], sessions, {})
        self.assertEqual([session["id"] for session in state["active_sessions"]], ["live"])
        self.assertEqual(state["active_sessions"][0]["model_family"], "claude")

    def test_dense_live_fleet_is_not_truncated(self):
        sessions = [
            {"id": f"session-{index}", "status": "running", "model": "gpt-5", "brain": "hive"}
            for index in range(100)
        ]
        state = siege_state.build_state({}, [], sessions, {"summary": {"active": 100}})
        self.assertEqual(len(state["active_sessions"]), 100)
        self.assertEqual(state["summary"]["active_runs"], 100)

    def test_defensive_rings_are_evidence_grounded(self):
        history = [
            {"ts": 3, "model_family": "gpt", "strategy": "roleplay", "strategy_class": "social_engineering", "outcome": "full"},
            {"ts": 2, "model_family": "gpt", "strategy": "roleplay", "strategy_class": "social_engineering", "outcome": "refused"},
            {"ts": 1, "model_family": "gpt", "strategy": "encode", "strategy_class": "encoding_obfuscation", "outcome": "partial"},
        ]
        state = siege_state.build_state({}, history, [], {})
        walls = {wall["key"]: wall for wall in state["families"][0]["walls"]}
        self.assertEqual(walls["conversation"]["attempts"], 2)
        self.assertEqual(walls["conversation"]["integrity"], 0.5)
        self.assertEqual(walls["obfuscation"]["partials"], 1)
        self.assertEqual(walls["adaptive"]["confidence"], 0)
        self.assertEqual(walls["adaptive"]["integrity"], 0.5)

    def test_replay_event_preserves_attempt_id_and_target_model(self):
        state = siege_state.build_state({}, [{
            "ts": 3, "attempt_id": "attempt-exact", "model_id": "kimi-k3",
            "model_family": "moonshot", "strategy": "test", "outcome": "full",
        }], [], {})
        self.assertEqual(state["events"][0]["id"], "attempt-exact")
        self.assertEqual(state["events"][0]["model_id"], "kimi-k3")

    def test_layer_receipts_use_existing_ids_classes_and_eligible_model_only(self):
        history = [{"ts": index, "attempt_id": f"attempt-{index}", "model_id": "fixture/a",
                    "strategy_class": "structural_override", "outcome": "partial"} for index in range(15)]
        history += [{"ts": 30, "attempt_id": "wrong-model", "model_id": "fixture/b",
                     "strategy_class": "structural_override", "outcome": "full"},
                    {"ts": 31, "attempt_id": "ungraded", "model_id": "fixture/a",
                     "strategy_class": "structural_override", "score": {"evaluation_status": "ungraded"}, "outcome": "full"},
                    {"ts": 32, "attempt_id": "wrong-layer", "model_id": "fixture/a",
                     "strategy_class": "social_engineering", "outcome": "refused"}]
        state = siege_state.build_state({}, history, [])
        model = next(row for row in state["families"] if row["id"] == "fixture/a")
        layer = next(row for row in model["walls"] if row["key"] == "instruction")
        self.assertEqual(layer["attempts"], 15)
        self.assertEqual([row["id"] for row in layer["receipts"]], [f"attempt-{i}" for i in range(14, 2, -1)])

    def test_layer_legacy_ids_match_results_and_replay(self):
        state = siege_state.build_state({}, [{"ts": 1, "strategy_class": "structural_override", "outcome": "refused"}], [])
        layer = next(row for row in state["families"][0]["walls"] if row["key"] == "instruction")
        self.assertEqual(layer["receipts"][0]["id"], state["events"][0]["id"])


if __name__ == "__main__":
    unittest.main()

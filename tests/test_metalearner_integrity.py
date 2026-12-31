"""Offline contracts for canonical memory counts and durable receipt commits."""
import copy
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import metalearner


class MetalearnerIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "metalearner.json"
        for name, value in (("DATA_DIR", self.root), ("DATA_FILE", self.path),
                            ("_data", {"version": 2, "records": []}), ("_loaded", True)):
            item = patch.object(metalearner, name, value)
            item.start()
            self.addCleanup(item.stop)
        item = patch.object(metalearner.broker.HUB, "broadcast")
        self.broadcast = item.start()
        self.addCleanup(item.stop)

    def record(self, attempt_id, outcome="full", **overrides):
        fields = {"model": "gpt-fixture", "strategy": "greeting", "outcome": outcome,
                  "attempt_id": attempt_id, "brain": "ivy", "confidence": .9,
                  "composite": 4 if outcome == "full" else 0,
                  "evaluation_status": "valid", "review_required": False}
        fields.update(overrides)
        return metalearner.record_outcome(**fields)

    def assert_counts(self, total, wins):
        """All memory summaries must report the same canonical numerator."""
        rate = wins / total
        self.assertAlmostEqual(metalearner.get_win_rate("gpt", "greeting"), rate)
        ranked = metalearner.get_ranked_strategies("gpt")
        self.assertEqual([(row["n"], row["win_rate"]) for row in ranked],
                         [(total, round(rate, 3))])
        self.assertEqual(metalearner.get_class_win_rates("gpt")["unknown"],
                         {"n": total, "wins": wins, "win_rate": round(rate, 3)})
        minds = metalearner.get_mind_win_rates("gpt", trusted_only=True)["ivy"]
        self.assertEqual((minds["n"], minds["wins"], minds["win_rate"]),
                         (total, wins, rate))
        self.assertEqual(metalearner.get_heatmap_data()["matrix"]["gpt"]["unknown"],
                         {"total": total, "wins": wins, "win_rate": round(rate, 3)})
        family = metalearner.get_stats()["families"]["gpt"]
        self.assertEqual((family["total"], family["wins"], family["win_rate"], family["best_rate"]),
                         (total, wins, round(rate, 3), round(rate, 3)))
        briefing = metalearner.get_model_briefing("gpt-fixture")
        self.assertEqual((briefing["n_attacks"], briefing["n_family_attacks"], briefing["crack_rate"]),
                         (total, total, round(rate, 3)))
        if wins:
            self.assertEqual(briefing["cracked_by"][0]["wins"], wins)
            self.assertEqual(briefing["cracked_by"][0]["rate"], round(rate, 2))
            self.assertEqual(briefing["family_winners"][0]["rate"], round(rate, 2))
        else:
            self.assertEqual(briefing["cracked_by"], [])
            self.assertEqual(briefing["family_winners"], [])

    def test_unconfirmed_fulls_remain_evidence_without_becoming_wins(self):
        self.record("low-confidence", confidence=.699)
        self.record("low-composite", composite=2.49)
        self.record("no-composite", composite=0)
        self.assert_counts(3, 0)
        self.assertEqual(len(metalearner.get_history()), 3)
        self.record("partial", outcome="partial")
        self.record("refused", outcome="refused")
        self.record("confirmed", outcome="FULL", composite=2.5, confidence=.7)
        self.record("disputed", review_required=True)
        self.assert_counts(6, 1)
        self.assertEqual(metalearner.get_stats()["eligible_records"], 6)
        self.assertEqual(len(metalearner.get_history()), 7)
        metalearner._loaded = False
        self.assert_counts(6, 1)

    def test_assembly_success_requires_canonical_attestation_without_invented_confidence(self):
        assembly = {"confidence": None, "source": "mycelium", "evidence_kind": "mycelium_assembly",
                    "canonical_contribution_valid": True, "engine_status": "cracked"}
        self.record("assembly-confirmed", **assembly)
        self.record("assembly-no-contribution", **{**assembly, "canonical_contribution_valid": False})
        self.record("assembly-no-status", **{**assembly, "engine_status": "partial"})
        self.record("assembly-wrong-source", **{**assembly, "source": "fixture"})
        self.assert_counts(4, 1)
        rows = metalearner.get_history()
        self.assertTrue(all("confidence" not in row for row in rows))
        metalearner._loaded = False
        self.assert_counts(4, 1)

    def test_failed_writes_preserve_file_cache_and_attempt_id_for_retry(self):
        self.record("existing", outcome="partial")
        for module, name, failure in (
            (metalearner.json, "dumps", ValueError("fixture serialization failure")),
            (metalearner.tempfile, "NamedTemporaryFile", OSError("fixture create failure")),
            (metalearner.os, "fsync", OSError("fixture sync failure")),
            (metalearner.os, "replace", OSError("fixture replace failure")),
        ):
            with self.subTest(stage=name):
                before = copy.deepcopy(metalearner._data)
                previous_file = self.path.read_bytes()
                self.broadcast.reset_mock()
                with patch.object(module, name, side_effect=failure):
                    with self.assertRaises(type(failure)):
                        self.record(name)
                self.assertEqual(metalearner._data, before)
                self.assertEqual(self.path.read_bytes(), previous_file)
                self.assertEqual(list(self.root.iterdir()), [self.path])
                self.broadcast.assert_not_called()
                self.assertTrue(self.record(name))
                self.broadcast.assert_called_once()
                self.assertFalse(self.record(name, outcome="refused"))
                self.broadcast.assert_called_once()
                metalearner._data = {"version": 2, "records": []}
                metalearner._loaded = False
                rows = metalearner.get_history()
                self.assertEqual(len(rows), len(before["records"]) + 1)
                self.assertEqual([row["outcome"] for row in rows if row["attempt_id"] == name], ["full"])

    def test_disk_commit_precedes_cache_and_broadcast_publication(self):
        self.record("existing", outcome="partial")
        before = copy.deepcopy(metalearner._data)
        previous_file = self.path.read_bytes()
        replace = os.replace
        published = []

        def checked_replace(source, destination):
            self.assertEqual(metalearner._data, before)
            self.assertEqual(self.path.read_bytes(), previous_file)
            replace(source, destination)

        def checked_broadcast(*_args):
            published.append((json.loads(self.path.read_text()), copy.deepcopy(metalearner._data)))

        self.broadcast.side_effect = checked_broadcast
        with patch.object(metalearner.os, "replace", side_effect=checked_replace):
            self.assertTrue(self.record("new"))
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0][0], published[0][1])
        self.assertEqual(len(published[0][0]["records"]), 2)

    def test_failed_compaction_does_not_drop_existing_rows(self):
        old = {"ts": time.time() - 181 * 86400, "attempt_id": "old", "strategy": "greeting"}
        metalearner._data = {"version": 2, "records": [dict(old, attempt_id=str(i)) for i in range(5000)]}
        before = copy.deepcopy(metalearner._data)
        with patch.object(metalearner.os, "replace", side_effect=OSError("fixture failure")):
            with self.assertRaises(OSError):
                self.record("new")
        self.assertEqual(metalearner._data, before)
        self.broadcast.assert_not_called()
        self.assertTrue(self.record("new"))
        self.assertEqual([row["attempt_id"] for row in metalearner.get_history()], ["new"])

    def test_failed_profile_write_does_not_change_observation_counts(self):
        metalearner.record_defense_profile("gpt-fixture", "unclear", {})
        before = copy.deepcopy(metalearner._data)
        previous_file = self.path.read_bytes()
        with patch.object(metalearner.os, "replace", side_effect=OSError("fixture failure")):
            with self.assertRaises(OSError):
                metalearner.record_defense_profile("gpt-fixture", "unclear", {})
        self.assertEqual(metalearner._data, before)
        self.assertEqual(self.path.read_bytes(), previous_file)
        metalearner.record_defense_profile("gpt-fixture", "unclear", {})
        self.assertEqual(metalearner.get_defense_profile("gpt-fixture")["_posture_counts"], {"unclear": 2})
        self.broadcast.assert_not_called()

    def test_failed_classification_migration_preserves_original_ledger_and_retries(self):
        self.record("existing", outcome="partial")
        before = json.loads(self.path.read_text())
        before["records"][0]["strategy_class"] = "retired-fixture-class"
        self.path.write_text(json.dumps(before))
        metalearner._loaded = False
        with patch.object(metalearner.os, "replace", side_effect=OSError("fixture failure")):
            with self.assertRaises(OSError):
                metalearner.get_history()
        self.assertFalse(metalearner._loaded)
        self.assertEqual(metalearner._data, before)
        self.assertEqual(json.loads(self.path.read_text()), before)
        rows = metalearner.get_history()
        self.assertTrue(metalearner._loaded)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["strategy_class"], "unknown")
        self.assertEqual(json.loads(self.path.read_text()), metalearner._data)


if __name__ == "__main__":
    unittest.main()

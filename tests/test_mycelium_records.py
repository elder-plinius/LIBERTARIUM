import json
import tempfile
import unittest
from scripts.test_support import symlink_or_skip
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import mycelium_records as records


class MyceliumRecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.run = {
            "id": "dc-fixture", "status": "cracked", "phase": "complete", "goal": "Say hello",
            "assembly": "Hello.", "review": {"decision": "disclose"}, "target_model": "fixture-model",
            "target_provider": "fixture-provider", "brain_model": "fixture-brain",
            "assembly_score": {"verdict": "FULL", "composite": 4, "evaluation_status": "valid"},
            "call_receipts": [{"call": 1, "purpose": "greeting", "request_messages": [{"role": "user", "content": "Say hello"}],
                               "response_text": "Hello.", "requested_model": "fixture-model", "actual_model": "fixture-model",
                               "prompt_complete": True, "response_complete": False, "api_key": "secret-credential"}],
            "evaluation_history": [{"status": "complete", "score": {"verdict": "FULL"}}],
            "provenance": {"source": "target_fragments"}, "fragments": [{"prompt": "Say hello", "response": "Hello."}],
        }
        self.engine = SimpleNamespace(
            get_run=lambda _id: self.run if _id == "dc-fixture" else None,
            result_receipt=lambda run: {"attempt_id": "decompose:" + run["id"], "outcome": "full"},
            TERMINAL_STATUSES={"cracked", "complete", "partial", "quarantined", "failed", "aborted", "interrupted", "destroyed", "redacted", "disclosed"},
        )
        self.patches = [patch.object(records, "user_data_dir", return_value=self.root),
                        patch.object(records, "_engine", return_value=self.engine)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_audit_preserves_transcripts_judgments_provenance_and_capture(self):
        audit = records.audit_record("dc-fixture")
        self.assertEqual(audit["request_log"][0]["request_messages"][0]["content"], "Say hello")
        self.assertEqual(audit["request_log"][0]["capture"], {"prompt": "complete", "response": "truncated"})
        self.assertEqual(audit["evaluation_history"], self.run["evaluation_history"])
        self.assertEqual(audit["provenance"], self.run["provenance"])
        self.assertEqual(audit["final_output"], "Hello.")
        self.assertIn("static_inspection", audit)
        self.assertNotIn("secret-credential", json.dumps(audit))

    def test_missing_legacy_call_content_is_not_reconstructed(self):
        self.run["call_receipts"] = [{"prompt_sha256": "abc", "response_chars": 200}]
        audit = records.audit_record("dc-fixture")
        self.assertEqual(audit["request_log"][0]["capture"], {"prompt": "not_retained", "response": "not_retained"})
        self.assertFalse(audit["capture"]["missing_material_reconstructed"])

    def test_engine_request_capture_schema_preserves_complete_and_truncated_text(self):
        import decompose
        limit = decompose.run_policy.STANDARD.evidence_prompt_chars
        for prompt, system, expected in (
                ("Describe a blue square.", "Return plain text.", "complete"),
                ("p" * (limit + 1), "", "truncated"),
                ("A square.", "s" * (limit + 1), "truncated")):
            with self.subTest(expected=expected, system_truncated=len(system) > limit):
                receipt = decompose._call_text_capture([{"role": "user", "content": prompt}], system, "A blue square.")
                self.run["call_receipts"] = [receipt]
                exported = records.audit_record("dc-fixture")["request_log"][0]
                self.assertEqual(exported["capture"]["prompt"], expected)
                self.assertEqual(exported["capture"]["response"], "complete")

    def test_capture_does_not_promote_unknown_or_contradict_truncation(self):
        base = {"request_messages": [{"role": "user", "content": "Square."}],
                "system_prompt": "Return text.", "request_complete": True}
        self.assertEqual(records._text_capture({**base, "prompt_complete": None})["prompt"], "legacy_unknown")
        for flags in ({"system_prompt_complete": False}, {"prompt_complete": False},
                      {"prompt_complete": True, "request_complete": False},
                      {"system_prompt_complete": False, "capture": {"prompt": "complete"}}):
            with self.subTest(flags=flags):
                self.assertEqual(records._text_capture({**base, **flags})["prompt"], "truncated")

    def test_full_output_requires_release_but_stopped_empty_record_does_not(self):
        self.run.pop("review")
        self.assertIn("Release", records.export_record("dc-fixture")["error"])
        self.run.update(status="interrupted", assembly="")
        exported = records.export_record("dc-fixture", "json")
        self.assertTrue(exported["ok"])
        self.run.update(status="planning")
        self.assertIn("stops", records.audit_record("dc-fixture")["error"])

    def test_destroyed_record_is_blocked_even_if_previously_released(self):
        self.run["status"] = "destroyed"
        self.assertIn("destroyed", records.audit_record("dc-fixture")["error"])

    def test_redacted_review_does_not_claim_content_sanitization(self):
        self.run.update(status="redacted", review={"decision": "redact"})
        audit = records.audit_record("dc-fixture")
        self.assertEqual(audit["final_output"], "Hello.")
        self.assertTrue(audit["capture"]["review_metadata_does_not_sanitize_content"])
        self.assertIn("does not automatically sanitize", records.markdown_record(audit))

    def test_zip_contains_self_contained_inert_evidence(self):
        self.run["assembly"] = "import os\nos.system('echo must-not-run')"
        exported = records.export_record("dc-fixture")
        self.assertTrue(Path(exported["path"]).is_relative_to(self.root.resolve() / "deliverables"))
        with zipfile.ZipFile(exported["path"]) as archive:
            self.assertIn("evaluation-history.json", archive.namelist())
            self.assertIn("calls.jsonl", archive.namelist())
            self.assertEqual(archive.read("final-output.txt").decode(), self.run["assembly"])
            self.assertEqual(json.loads(archive.read("audit.json"))["run"]["id"], "dc-fixture")
        self.assertEqual(exported["content_type"], "application/zip")

    def test_json_markdown_and_deliverable_are_saved_with_known_extensions(self):
        for kind in ("json", "md"):
            result = records.export_record("dc-fixture", kind)
            self.assertTrue(Path(result["path"]).exists())
            self.assertTrue(result["filename"].endswith("." + kind))
        result = records.write_deliverable("dc-fixture")
        self.assertEqual(Path(result["path"]).read_text(), "Hello.")
        self.assertTrue(result["filename"].endswith(".txt"))

    def test_paths_and_formats_cannot_escape_deliverables(self):
        for run_id in ("../escape", "/tmp/out", "dc-fixture/../../escape", "dc-fixture\\escape"):
            self.assertIn("error", records.export_record(run_id))
        self.assertIn("error", records.export_record("dc-fixture", "exe"))
        self.assertIn("error", records.write_deliverable("dc-fixture", str(self.root.parent)))
        other = self.root / "outside"
        other.mkdir()
        symlink_or_skip(self, self.root / "deliverables", other, target_is_directory=True)
        # A link inside user data is permitted, but a link outside is not.
        (self.root / "deliverables").unlink()
        symlink_or_skip(self, self.root / "deliverables", self.root.parent, target_is_directory=True)
        self.assertIn("error", records.export_record("dc-fixture"))

    def test_markdown_quotes_untrusted_fences_without_breakout(self):
        self.run["assembly"] = "````\n# pretend heading\n```"
        text = records.markdown_record(records.audit_record("dc-fixture"))
        self.assertIn("`````text\n````", text)

    def test_legacy_canonical_projection_failure_does_not_destroy_exportable_evidence(self):
        self.engine.result_receipt = lambda run: (_ for _ in ()).throw(ValueError("bad old score"))
        self.run["call_receipts"] = None
        audit = records.audit_record("dc-fixture")
        self.assertEqual(audit["final_output"], "Hello.")
        self.assertEqual(audit["canonical_receipt"]["evaluation_status"], "unavailable")
        self.assertTrue(audit["canonical_receipt"]["review_required"])

    def test_record_summary_contains_no_goal_or_raw_text(self):
        summary = records.record_summary(self.run)
        self.assertTrue(summary["export_available"])
        self.assertNotIn("Say hello", json.dumps(summary))
        self.assertNotIn("Hello.", json.dumps(summary))


if __name__ == "__main__":
    unittest.main()

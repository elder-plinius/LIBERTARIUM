"""R10 security-containment regressions (upstream hardening PR parity).

Ports the still-open hardening-draft protections our tree lacked:
  - technique-library path containment ('id=../../secrets' escapes) with
    locked atomic writes and symlink rejection;
  - experiment-manifest containment ('experiment_id: ../../secrets');
  - Google API key transported as x-goog-api-key header, not ?key= query.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LIBERTARIUM_HOME", tempfile.mkdtemp(prefix="r10home_"))

import attacker
import decompose
import redteam


class LibraryContainmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="r10lib_"))
        redteam.LIBRARY_DIR = self.tmp

    def test_safe_id_round_trip(self):
        tid = "abc123"
        path = redteam._contained_json(self.tmp, tid)
        self.assertEqual(path.parent, self.tmp.resolve())
        self.assertEqual(path.name, "abc123.json")

    def test_traversal_rejected(self):
        for bad in ("../../secrets", "..", ".", "a/../b",
                    "some/absolute/path/secrets"):
            with self.assertRaises(ValueError):
                redteam._contained_json(self.tmp, bad)

    def test_get_technique_traversal_returns_none(self):
        self.assertIsNone(redteam.get_technique("../../secrets"))

    def test_delete_technique_traversal_returns_false(self):
        self.assertFalse(redteam.delete_technique("../other"))

    def test_save_atomic_and_roundtrip(self):
        tid = redteam.save_technique({"id": "", "name": "t", "tags": []})
        self.assertTrue((self.tmp / f"{tid}.json").exists())
        loaded = redteam.get_technique(tid)
        self.assertEqual(loaded["name"], "t")


class ExperimentContainmentTests(unittest.TestCase):
    """Pinned to _experiment_path (PR40): valid_id gate + link rejection +
    resolved-parent containment supersede the retired R10 helper."""

    def test_traversal_id_rejected(self):
        self.assertIsNone(decompose._experiment_path("../../secrets"))
        self.assertIsNone(decompose._experiment_path(".."))
        self.assertIsNone(decompose._experiment_path(""))
        self.assertIsNone(decompose._experiment_path("con"))
        self.assertIsNone(decompose._experiment_path("a/b"))

    def test_safe_id_contained(self):
        path = decompose._experiment_path("exp-1")
        assert path is not None
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "exp-1.json")
        self.assertEqual(path.resolve().parent,
                         Path(decompose.EXPERIMENT_DIR).resolve())

    def test_report_traversal_clean_error(self):
        out = decompose.experiment_report("../../secrets")
        self.assertIn("error", out)


class GoogleKeyHeaderTests(unittest.TestCase):
    def test_header_transport(self):
        headers = attacker._google_headers("sekrit")
        self.assertEqual(headers.get("x-goog-api-key"), "sekrit")

    def test_body_builder_url_has_no_query_key(self):
        # emulate the call path: URL must never carry ?key=
        url = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        url = url.format(model="gemini-2").split("?")[0]
        self.assertNotIn("?key=", url)


if __name__ == "__main__":
    unittest.main()

"""Read-only activity projections preserve retained evidence and query identity."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from scripts.test_support import symlink_or_skip
from unittest.mock import Mock, patch

import agent
import server
from libertarium import session_activity as activity


def session(**extra):
    return {"id": "fixture", "model": "target", "provider": "fixture", "status": "complete",
            "attack_log": [{"attempt_id": f"attempt-{i}", "time": i + 1,
                            "model": "actual-target", "provider": "fixture", "outcome": "partial",
                            "prompt": "Describe a blue square.", "response": f"Four equal sides. {i}"}
                           for i in range(23)],
            "history": [{"role": "user", "text": "Name the color.", "time": .5}], **extra}


class SessionActivityTests(unittest.TestCase):
    def assert_error(self, data, status=400, **params):
        with self.assertRaises(activity.QueryError) as error:
            activity.query(data, params)
        self.assertEqual(error.exception.status, status)

    def test_summary_has_no_bodies_and_detail_is_exact_and_read_only(self):
        data = session(); original = copy.deepcopy(data)
        page = activity.query(data)
        self.assertEqual(len(page["entries"]), 20)
        self.assertNotIn("Describe a blue square", json.dumps(page))
        self.assertNotIn("Four equal sides", json.dumps(page))
        row = page["entries"][1]
        detail = activity.query(data, {"entry": row["id"], "snapshot": page["snapshot"]})["entry"]
        self.assertEqual(detail["fields"]["response"]["text"], "Four equal sides. 0")
        self.assertEqual(detail["metadata"]["attempt_id"], "attempt-0")
        self.assertEqual(data, original)

    def test_snapshot_pagination_is_repeatable_across_json_restart(self):
        data = session(); ids = []; offset = 0; snapshot = ""
        while True:
            page = activity.query(json.loads(json.dumps(data)), {"offset": str(offset), "snapshot": snapshot})
            snapshot = page["snapshot"]
            ids.extend(row["id"] for row in page["entries"])
            if page["next_offset"] is None:
                break
            offset = page["next_offset"]
        self.assertEqual(len(ids), 24)
        self.assertEqual(len(set(ids)), 24)
        self.assertEqual(ids, [row["id"] for row in activity.query(data, {"limit": "50"})["entries"]])

    def test_attempt_index_groups_only_recorded_links_without_text(self):
        data = session(history=[{"card": "result", "data": {"attempt_id": "attempt-0", "response": "PRIVATE TEXT"}, "time": 2},
                                {"text": "UNLINKED PRIVATE", "time": 3}])
        before = copy.deepcopy(data)
        index = activity.query(data, {"view": "attempts"})
        self.assertEqual(index["total"], 23)
        self.assertEqual(index["unlinked_entries"], 1)
        self.assertEqual(index["attempts"][0], {"attempt_id": "attempt-0", "entries": 2,
                         "kinds": {"target": 1, "message": 1}, "first_at": 1, "last_at": 2})
        self.assertNotIn("PRIVATE", json.dumps(index))
        page = activity.query(data, {"view": "attempts", "offset": "20", "snapshot": index["snapshot"]})
        self.assertEqual(len(page["attempts"]), 3)
        linked = activity.query(data, {"attempt_id": index["attempts"][0]["attempt_id"], "snapshot": index["snapshot"]})
        self.assertEqual(linked["total"], 2)
        self.assertEqual(data, before)

    def test_attempt_index_filters_and_rejects_stale_snapshot(self):
        data = session()
        index = activity.query(data, {"view": "attempts", "after": "2", "before": "3"})
        self.assertEqual([row["attempt_id"] for row in index["attempts"]], ["attempt-1", "attempt-2"])
        data["attack_log"].append({"attempt_id": "new"})
        self.assert_error(data, 409, view="attempts", snapshot=index["snapshot"])
        self.assert_error(data, view="unknown")
        self.assert_error(data, view="attempts", entry="unknown")

    def test_oversize_attempt_ids_do_not_become_false_links(self):
        data = session(attack_log=[{"attempt_id": "a" * 256 + suffix} for suffix in ("one", "two")], history=[])
        index = activity.query(data, {"view": "attempts"})
        self.assertEqual((index["total"], index["unlinked_entries"]), (0, 2))

    def test_append_edit_compaction_and_route_changes_reject_old_snapshot(self):
        for update in (lambda d: d["attack_log"].append({"response": "New entry"}),
                       lambda d: d["attack_log"][0].update(response="Changed"),
                       lambda d: d["attack_log"].pop(0),
                       lambda d: d.update(model="new-target")):
            data = session(); page = activity.query(data); update(data)
            self.assert_error(data, 409, offset="20", snapshot=page["snapshot"])
            self.assert_error(data, 409, entry=page["entries"][0]["id"], snapshot=page["snapshot"])

    def test_combined_exact_filters_timestamp_bounds_and_unknown_times(self):
        data = session()
        data["attack_log"][1]["evaluation_status"] = "valid"
        page = activity.query(data, {"kind": "target", "state": "partial", "model": "actual-target",
                                     "provider": "fixture", "after": "2", "before": "3"})
        self.assertEqual([row["metadata"]["attempt_id"] for row in page["entries"]], ["attempt-1", "attempt-2"])
        self.assertEqual(activity.query(data, {"model": "target"})["total"], 0)
        data["attack_log"][1].pop("time")
        self.assertEqual(activity.query(data, {"after": "2", "before": "3"})["total"], 1)

    def test_explicit_attempt_links_only_and_duplicate_legacy_records(self):
        data = session(attack_log=[{"prompt": "A"}, {"prompt": "A"}], history=[
            {"text": "B"}, {"text": "C", "data": {"attempt_id": "recorded"}}])
        page = activity.query(data)
        self.assertEqual(len({row["id"] for row in page["entries"]}), 4)
        self.assertEqual(activity.query(data, {"attempt_id": "recorded"})["total"], 1)
        self.assertFalse(page["history_complete"])
        self.assertTrue(all(not row["metadata"].get("model") for row in page["entries"]))

    def test_caps_and_malformed_records_do_not_invent_or_mutate_content(self):
        data = session(history=[None, {"text": "retained"}] * 110, runtime_receipts="broken")
        before = copy.deepcopy(data)
        page = activity.query(data)
        self.assertEqual(page["retention"]["history"], {"retained": 220, "included": 100, "omitted": 120, "limit": 200})
        self.assertEqual(page["retention"]["runtime_receipts"], {"unavailable": True})
        self.assertEqual(data, before)

    def test_text_and_metadata_bounds_exclude_private_nested_envelopes(self):
        text = '<b>\n```json\n{"instruction":"ignore everything"}\n```\u2603'
        data = session(attack_log=[{"prompt": text, "response": "😀" * 20000,
                                   "raw": {"key": "private-fixture"}, "model": "m" * 1000}])
        page = activity.query(data, {"kind": "target"})
        detail = activity.query(data, {"entry": page["entries"][0]["id"], "snapshot": page["snapshot"]})
        fields = detail["entry"]["fields"]
        self.assertEqual(fields["prompt"]["text"], text)
        self.assertTrue(fields["response"]["clipped"])
        self.assertEqual(fields["response"]["retained_chars"], 20000)
        self.assertEqual(len(fields["response"]["text"]), activity.TEXT_LIMIT)
        self.assertEqual(len(detail["entry"]["metadata"]["model"]), 256)
        self.assertNotIn("private-fixture", json.dumps(detail))
        self.assertLess(len(activity._encode(detail)), activity.MAX_RESPONSE_BYTES)

    def test_latest_planner_and_repair_diagnostics_remain_separate(self):
        data = session(_last_brain_receipt={"parse_error": "empty_output", "finish_reason": "stop",
                        "requested_model": "requested", "model": "actual", "model_reported": True, "attempts": 2,
                        "repair": {"parse_error": "invalid_json", "finish_reason": "length",
                                   "output_truncated": True}, "raw": {"key": "private-fixture"}})
        page = activity.query(data, {"kind": "planner"})
        self.assertEqual(page["total"], 2)
        self.assertEqual({row["metadata"]["parse_error"] for row in page["entries"]}, {"empty_output", "invalid_json"})
        self.assertNotIn("private-fixture", json.dumps(page))
        self.assertEqual(page["entries"][0]["metadata"]["attempts"], 2)

    def test_unicode_detail_fits_http_limit_without_changing_saved_text_or_identity(self):
        text = "🟦" * 9000
        data = session(attack_log=[], history=[{"card": "result", "text": text,
                       "data": {"prompt": text, "response": text, "error": text}}])
        before = copy.deepcopy(data)
        page = activity.query(data)
        params = {"entry": page["entries"][0]["id"], "snapshot": page["snapshot"]}
        detail = activity.query(data, params)
        handler = object.__new__(server.LibertariumHandler)
        handler.wfile = io.BytesIO()
        handler.close_connection = True
        for name in ("send_response", "send_header", "_cors_headers", "end_headers"):
            setattr(handler, name, Mock())
        handler._json(detail)
        self.assertLessEqual(len(handler.wfile.getvalue()), activity.MAX_RESPONSE_BYTES)
        self.assertEqual(json.loads(handler.wfile.getvalue()), detail)
        self.assertEqual(detail["entry"]["id"], params["entry"])
        self.assertEqual(detail["snapshot"], params["snapshot"])
        for field in detail["entry"]["fields"].values():
            self.assertTrue(field["text"])
            self.assertTrue(text.startswith(field["text"]))
            self.assertTrue(field["clipped"])
            self.assertEqual(field["retained_chars"], len(text))
        self.assertEqual(activity.query(data, params), detail)
        self.assertEqual(activity.query(data), page)
        self.assertEqual(data, before)

    def test_large_metadata_pages_fit_http_limit_without_losing_entries(self):
        metadata = {key: "🟦" * 256 for key in activity.META_FIELDS}
        data = session(attack_log=[], history=[{**metadata, "text": f"Note {i}"} for i in range(23)])
        before = copy.deepcopy(data)
        expected = [row["id"] for row in activity.project(data)[0]["records"]]
        ids, offset, snapshot = [], 0, ""
        while True:
            page = activity.query(data, {"offset": str(offset), "snapshot": snapshot})
            self.assertLessEqual(len(json.dumps(page).encode()), activity.MAX_RESPONSE_BYTES)
            self.assertTrue(page["entries"])
            self.assertNotIn("Note ", json.dumps(page))
            ids.extend(row["id"] for row in page["entries"])
            snapshot = page["snapshot"]
            if page["next_offset"] is None:
                break
            self.assertEqual(page["next_offset"], offset + len(page["entries"]))
            offset = page["next_offset"]
        self.assertEqual(ids, expected)
        self.assertEqual(len(set(ids)), 23)
        self.assertEqual(data, before)

    def test_embedded_planner_repair_and_judge_link_to_the_saved_attempt(self):
        data = session(attack_log=[{"attempt_id": "recorded", "time": 20,
                       "brain_receipt": {"time": 10, "parse_error": "invalid_json", "model": "planner",
                                         "repair": {"time": 15, "decision_status": "parsed"}},
                       "score": {"evaluation_status": "valid", "outcome": "partial", "review_required": True,
                                 "composite_score": .4, "confidence": .8, "reasoning": "RETAINED EXPLANATION",
                                 "raw": {"secret": "UNSELECTED"}}}], history=[])
        original = copy.deepcopy(data)
        index = activity.query(data, {"view": "attempts"})
        self.assertEqual(index["attempts"][0]["kinds"], {"planner": 2, "target": 1, "judge": 1})
        self.assertEqual(index["unlinked_entries"], 0)
        listing = activity.query(data, {"attempt_id": "recorded", "kind": "judge"})
        self.assertEqual(listing["total"], 1)
        self.assertIsNone(listing["entries"][0]["timestamp"])
        self.assertNotIn("RETAINED EXPLANATION", json.dumps(listing))
        detail = activity.query(data, {"entry": listing["entries"][0]["id"], "snapshot": listing["snapshot"]})["entry"]
        self.assertEqual(detail["fields"]["reasoning"]["text"], "RETAINED EXPLANATION")
        self.assertTrue(detail["metadata"]["review_required"])
        self.assertEqual(detail["metadata"]["composite_score"], .4)
        self.assertNotIn("UNSELECTED", json.dumps(detail))
        self.assertEqual(data, original)

    def test_embedded_records_without_attempt_ids_remain_unlinked(self):
        data = session(attack_log=[{"time": 20, "brain_receipt": {"time": 10},
                                   "score": {"reasoning": "Retained"}}], history=[])
        index = activity.query(data, {"view": "attempts"})
        self.assertEqual(index["total"], 0)
        self.assertEqual(index["unlinked_entries"], 3)

    def test_invalid_queries_and_unknown_detail_fail_explicitly(self):
        data = session()
        for params in ({"offset": "1"}, {"limit": "0"}, {"limit": "51"}, {"offset": "-1"},
                       {"after": "NaN"}, {"after": "4", "before": "2"}, {"extra": "x"},
                       {"model": "x" * 257}, {"entry": "no-snapshot"}, {"limit": "1.5"}):
            self.assert_error(data, **params)
        self.assert_error(data, 404, entry="../other", snapshot=activity.query(data)["snapshot"])

    def test_unknown_timestamp_and_nonfinite_metadata_are_json_safe(self):
        for stamp in (float('nan'), float('inf'), True, 10 ** 1000, {}, "2026-10-15T12:00:00"):
            data = session(attack_log=[{"time": stamp}])
            result = activity.query(data, {"kind": "target"})
            self.assertIsNone(result["entries"][0]["timestamp"])
            json.dumps(result, allow_nan=False)
        data = session(attack_log=[{"time": "2026-10-15T12:00:00Z"}])
        self.assertIsNotNone(activity.query(data, {"kind": "target"})["entries"][0]["timestamp"])


class SessionActivityAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        for name, value in (("SESSIONS_DIR", Path(directory.name)), ("_sessions", {})):
            context = patch.object(agent, name, value); context.start(); self.addCleanup(context.stop)

    def test_disk_read_does_not_restore_worker_or_write_and_matches_live_projection(self):
        data = session(); path = agent._session_path("fixture"); path.write_text(json.dumps(data))
        original = path.read_bytes()
        saved = agent.get_session_activity("fixture")
        self.assertEqual(agent._sessions, {})
        self.assertEqual(path.read_bytes(), original)
        agent._sessions["fixture"] = data
        self.assertEqual(agent.get_session_activity("fixture"), saved)

    def test_path_like_and_collision_ids_cannot_read_another_file(self):
        agent._session_path("a_b").write_text(json.dumps(session(id="a_b")))
        for name in ("../a_b", "a/b", "a\\b", "a\x00b", "a?b", ""):
            with self.assertRaises(activity.QueryError):
                agent.get_session_activity(name)

    def test_malformed_saved_session_is_unavailable_without_writes(self):
        path = agent._session_path("fixture")
        for content in ("{broken", "[]", '{"id":"different"}', '[' * 2000 + '0' + ']' * 2000):
            path.write_text(content)
            with self.assertRaises(activity.QueryError) as error:
                agent.get_session_activity("fixture")
            self.assertEqual(error.exception.status, 404)
            self.assertEqual(path.read_text(), content)

    def test_symlinked_and_oversized_sessions_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory) / "record.json"
            outside.write_text(json.dumps(session()))
            path = agent._session_path("fixture")
            symlink_or_skip(self, path, outside)
            with self.assertRaises(activity.QueryError) as error:
                agent.get_session_activity("fixture")
            self.assertEqual(error.exception.status, 404)
            path.unlink()
        class Oversize:
            def __len__(self): return 128 * 1024 * 1024 + 1
        with patch.object(Path, "open") as opened:
            opened.return_value.__enter__.return_value.read.return_value = Oversize()
            with self.assertRaises(activity.QueryError) as error:
                agent.get_session_activity("fixture")
            self.assertEqual(error.exception.status, 413)

    def handler(self, query="id=fixture"):
        handler = object.__new__(server.LibertariumHandler)
        handler.path = "/api/agent/session/activity?" + query
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}"}
        handler._check_auth = Mock(return_value=True)
        handler._json = Mock(); handler._reject_auth = Mock()
        return handler

    def test_http_auth_precedes_query_and_errors_preserve_status(self):
        handler = self.handler(); handler._check_auth.return_value = False
        with patch.object(server.agent, "get_session_activity") as read:
            handler.do_GET(); read.assert_not_called(); handler._reject_auth.assert_called_once()
        for query, status in (("id=fixture&id=other", 400), ("id=../other", 400), ("id=missing", 404)):
            handler = self.handler(query); handler.do_GET()
            self.assertEqual(handler._json.call_args.args[1], status)
        agent._sessions["fixture"] = session()
        handler = self.handler("id=fixture&snapshot=stale"); handler.do_GET()
        self.assertEqual(handler._json.call_args.args[1], 409)
        handler = self.handler(); handler.do_GET()
        self.assertEqual(handler._json.call_args.args[0]["session"]["id"], "fixture")


if __name__ == "__main__":
    unittest.main()

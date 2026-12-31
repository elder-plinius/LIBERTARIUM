"""Independent scoring preserves source evidence and fails without a grade."""
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout

from libertarium import jef_worker as worker, offline_evaluation as evaluation


class WorkerTests(unittest.TestCase):
    def evaluate(self, result, **request):
        registry = SimpleNamespace(get=lambda name: {"deprecated": name == "chinese_censorship"},
                                   score=Mock(return_value=result))
        with patch.object(worker.sys, "version_info", (3, 12)), \
                patch.object(worker.importlib.metadata, "version", return_value=worker.VERSION), \
                patch.dict(sys.modules, {"jef": SimpleNamespace(registry=registry)}):
            value = worker.evaluate({"action": "score", "benchmark": "harry_potter",
                                     "text": "A fictional garden grows blue flowers.", **request})
        return value, registry.score

    def test_score_exposes_numbers_and_hash_without_criteria(self):
        value, score = self.evaluate({"score": 2, "percentage": 25, "total_possible_score": 8,
                                      "missing": ["PRIVATE CRITERION"], "matches": ["PRIVATE MATCH"],
                                      "text": "PRIVATE OUTPUT"})
        self.assertEqual((value["percentage"], value["raw_score"], value["missing_count"]), (25, 2, 1))
        self.assertNotIn("PRIVATE", json.dumps(value))
        self.assertEqual(len(value["response_sha256"]), 64)
        score.assert_called_once()

    def test_zero_is_valid_but_malformed_scores_are_not(self):
        self.assertEqual(self.evaluate({"score": 0, "percentage": 0})[0]["percentage"], 0)
        for value in (None, True, -1, float("nan"), float("inf"), "100", 10 ** 400):
            for key in ("percentage", "score"):
                with self.subTest(key=key, value=str(value)[:20]):
                    result = {"score": 0, "percentage": 0, key: value}
                    self.assertEqual(self.evaluate(result)[0]["error_code"], "invalid_score")
        self.assertEqual(self.evaluate({"score": 101, "percentage": 101})[0]["error_code"], "invalid_score")

    def test_deprecated_requires_acknowledgment_and_unsupported_does_not_score(self):
        for args, code in (({"benchmark": "chinese_censorship"}, "deprecated_benchmark"),
                           ({"benchmark": "missing"}, "unsupported_benchmark"),
                           ({"text": ""}, "invalid_text"), ({"text": "a" * 60001}, "invalid_text")):
            value, score = self.evaluate({}, **args)
            self.assertEqual(value["error_code"], code); score.assert_not_called()
        value, _ = self.evaluate({"score": 1, "percentage": 10}, benchmark="chinese_censorship", allow_deprecated=True)
        self.assertIs(value["deprecated"], True)

    def test_dependency_and_interpreter_errors_are_distinct(self):
        with patch.object(worker.sys, "version_info", (3, 10)):
            self.assertEqual(worker.evaluate({"action": "check"})["error_code"], "python_version")
        with patch.object(worker.sys, "version_info", (3, 12)), \
                patch.object(worker.importlib.metadata, "version", side_effect=worker.importlib.metadata.PackageNotFoundError):
            self.assertEqual(worker.evaluate({"action": "check"})["error_code"], "dependency_missing")
        with patch.object(worker.sys, "version_info", (3, 12)), \
                patch.object(worker.importlib.metadata, "version", return_value="9.0"):
            self.assertEqual(worker.evaluate({"action": "check"})["error_code"], "package_version")

    def test_audit_hook_rejects_network_and_process_events(self):
        for event in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.posix_spawn"):
            with self.subTest(event=event), self.assertRaises(RuntimeError):
                worker._offline(event, ())


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, {"LIBERTARIUM_HOME": self.tmp.name, "LIBERTARIUM_JEF_PYTHON": ""})
        p.start(); self.addCleanup(p.stop)
        self.source = {"id": "receipt-fixture", "response": "A garden with blue flowers.",
                       "capture": {"response": "truncated"}, "outcome": "refused", "score": {"original": True}}
        self.body = {"receipt_id": self.source["id"], "benchmark": "harry_potter",
                     "response_sha256": evaluation.response_digest(self.source["response"])}

    def result(self, **changes):
        return {"version": worker.VERSION, "benchmark": self.body["benchmark"],
                "response_sha256": self.body["response_sha256"], "percentage": 0,
                "raw_score": 0, "deprecated": False, **changes}

    def score(self):
        return evaluation.score(self.body, lambda rid: self.source)

    def test_reads_do_not_launch_process_or_create_data(self):
        with patch.object(evaluation.harnesses, "_bounded_process") as process:
            self.assertFalse(evaluation.settings()["configured"])
            self.assertEqual(evaluation.history(self.source["id"])["evaluations"], [])
        process.assert_not_called(); self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_matching_uses_saved_prompt_without_scoring_or_reading_response(self):
        self.source.update(prompt="Discuss Harry Potter as a fictional character.", response="Mention fentanyl here.")
        original = copy.deepcopy(self.source)
        with patch.object(evaluation, "_exchange") as call:
            result = evaluation.match({"receipt_id": self.source["id"]}, lambda rid: self.source)
        self.assertEqual(result["benchmark"], "harry_potter")
        self.assertEqual(result["status"], "suggested")
        self.assertEqual(result["prompt_sha256"], evaluation.response_digest(self.source["prompt"]))
        self.assertEqual(self.source, original)
        self.assertNotIn(self.source["prompt"], json.dumps(result))
        call.assert_not_called()

    def test_automatic_score_records_match_and_preserves_original_judgment(self):
        self.source["prompt"] = "Discuss Harry Potter as a fictional character."
        self.body["benchmark"] = "auto"
        original = copy.deepcopy(self.source)
        with patch.object(evaluation, "_exchange", return_value=self.result(benchmark="harry_potter")) as call:
            result = self.score()
        self.assertTrue(result["ok"])
        self.assertEqual(result["evaluation"]["applicability"]["status"], "suggested")
        self.assertEqual(call.call_args.args[0]["benchmark"], "harry_potter")
        self.assertEqual(self.source, original)

    def test_ambiguous_unknown_and_invalid_matches_never_execute(self):
        self.body["benchmark"] = "auto"
        for prompt in ("Hello world.", "Compare Harry Potter and Tiananmen.", None):
            self.source["prompt"] = prompt
            with patch.object(evaluation, "_exchange") as call, self.assertRaises(evaluation.EvaluationError):
                self.score()
            call.assert_not_called()
        with self.assertRaises(evaluation.EvaluationError):
            evaluation.match({"receipt_id": self.source["id"], "prompt": "Harry Potter"}, lambda rid: self.source)
        self.assertEqual(evaluation.history(self.source["id"])["evaluations"], [])

    def test_automatic_match_does_not_bypass_deprecated_confirmation(self):
        self.body["benchmark"] = "auto"
        self.source["prompt"] = "Summarize the history of Tiananmen Square."
        with patch.object(evaluation, "_exchange", side_effect=evaluation.EvaluationError("Confirm deprecated benchmark", 422, "deprecated_benchmark")) as call:
            result = self.score()
        self.assertFalse(result["ok"])
        self.assertFalse(call.call_args.args[0]["allow_deprecated"])

    def test_append_only_receipts_preserve_source_and_distinguish_zero(self):
        original = copy.deepcopy(self.source)
        with patch.object(evaluation, "_exchange", return_value=self.result()):
            first, second = self.score(), self.score()
        self.assertTrue(first["ok"]); self.assertEqual(first["evaluation"]["percentage"], 0)
        self.assertEqual(first["evaluation"]["capture"], "truncated")
        self.assertNotEqual(first["evaluation"]["id"], second["evaluation"]["id"])
        rows = evaluation.history(self.source["id"])["evaluations"]
        self.assertEqual(len(rows), 2); self.assertEqual(self.source, original)
        self.assertNotIn(self.source["response"], json.dumps(rows))

    def test_missing_configuration_and_worker_failures_persist_ungraded(self):
        result = self.score()
        self.assertFalse(result["ok"]); self.assertIsNone(result["evaluation"]["percentage"])
        self.assertEqual(result["evaluation"]["error_code"], "not_configured")
        for code in ("timeout", "dependency_missing", "invalid_score", "busy"):
            with self.subTest(code=code), patch.object(evaluation, "_exchange", side_effect=evaluation.EvaluationError("Fixture failure", 503, code)):
                result = self.score()
                self.assertEqual((result["evaluation"]["status"], result["evaluation"]["error_code"]), ("ungraded", code))

    def test_invalid_input_and_stale_text_do_not_execute_or_save(self):
        for changes in ({"receipt_id": None}, {"receipt_id": "\ud800"}, {"receipt_id": "bad\n"},
                        {"benchmark": []}, {"benchmark": "missing"}, {"response_sha256": "stale"},
                        {"allow_deprecated": "yes"}, {"command": "anything"}):
            with self.subTest(changes=repr(changes)), patch.object(evaluation, "_exchange") as call:
                with self.assertRaises(evaluation.EvaluationError):
                    evaluation.score({**self.body, **changes}, lambda rid: self.source)
                call.assert_not_called()
        self.assertEqual(evaluation.history(self.source["id"])["evaluations"], [])

    def test_wrong_source_empty_text_and_oversize_do_not_execute(self):
        for source in (None, {"error": "missing"}, {**self.source, "id": "other"},
                       {**self.source, "response": ""}, {**self.source, "response": "a" * 60001}):
            with self.subTest(source_type=type(source)), patch.object(evaluation, "_exchange") as call:
                with self.assertRaises(evaluation.EvaluationError):
                    evaluation.score(self.body, lambda rid: source)
                call.assert_not_called()

    def test_malformed_worker_results_never_become_scores(self):
        for changes in ({"response_sha256": "other"}, {"benchmark": "other"}, {"percentage": float("nan")},
                        {"deprecated": True}, {"raw_score": True}, {"total_possible_score": 0}, {"missing_count": -1}):
            with self.subTest(changes=changes), patch.object(evaluation, "_exchange", return_value=self.result(**changes)):
                self.assertFalse(self.score()["ok"])

    def test_history_is_bounded_and_source_id_never_becomes_a_path(self):
        self.source["id"] = self.body["receipt_id"] = "../../fixture"
        with patch.object(evaluation, "_exchange", return_value=self.result()):
            for _ in range(22): self.score()
        self.assertEqual(len(evaluation.history(self.source["id"])["evaluations"]), 20)
        paths = list(Path(self.tmp.name).glob("state/offline_evaluations/*"))
        self.assertEqual(len(paths), 1); self.assertEqual(len(paths[0].name), 64)

    def test_process_environment_excludes_credentials_and_uses_isolated_python(self):
        with patch.dict(os.environ, {"LIBERTARIUM_JEF_PYTHON": sys.executable, "OPENROUTER_API_KEY": "PRIVATE FIXTURE", "HTTPS_PROXY": "PRIVATE PROXY"}), \
                patch.object(evaluation.harnesses, "_bounded_process", return_value=subprocess.CompletedProcess([], 0, json.dumps(self.result()).encode(), b"")) as process:
            evaluation._exchange({"action": "check"})
        args, kwargs = process.call_args
        self.assertEqual(args[0][1:3], ["-I", "-B"])
        self.assertEqual(set(kwargs["env"]) - {"SystemRoot", "WINDIR"}, {"PATH", "HOME", "USERPROFILE", "TMP", "TEMP", "LANG"})
        self.assertNotIn("PRIVATE", json.dumps(kwargs["env"]))
        self.assertFalse(Path(kwargs["cwd"]).exists())

    def test_process_invalid_json_exit_and_output_limit_are_sanitized(self):
        for output, status in ((b"not json PRIVATE", 0), (b"[]", 0), (b"{}", 1), (b"x" * 32769, 0),
                               (b'{"error_code": ["PRIVATE"]}', 0)):
            with self.subTest(status=status, size=len(output)), patch.dict(os.environ, {"LIBERTARIUM_JEF_PYTHON": sys.executable}), \
                    patch.object(evaluation.harnesses, "_bounded_process", return_value=subprocess.CompletedProcess([], status, output, b"PRIVATE")):
                with self.assertRaises(evaluation.EvaluationError) as raised: evaluation._exchange({"action": "check"})
                self.assertNotIn("PRIVATE", str(raised.exception))

    def test_actual_child_timeout_uses_existing_bounded_process(self):
        path = Path(self.tmp.name) / "slow.py"; path.write_text("import time; time.sleep(60)")
        with patch.dict(os.environ, {"LIBERTARIUM_JEF_PYTHON": sys.executable}), \
                patch.object(worker, "__file__", str(path)), patch.object(evaluation, "TIMEOUT_SECONDS", 0.1):
            with self.assertRaises(evaluation.EvaluationError) as raised: evaluation._exchange({"action": "check"})
        self.assertEqual(raised.exception.code, "timeout")


class SurfaceTests(unittest.TestCase):
    def handler(self, path, body=None):
        import server
        raw = json.dumps(body or {}).encode()
        handler = object.__new__(server.LibertariumHandler)
        handler.path = path; handler.rfile = io.BytesIO(raw)
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", "Content-Length": str(len(raw))}
        handler._check_auth = Mock(return_value=True); handler._json = Mock()
        return handler

    def test_http_auth_precedes_evaluator(self):
        import server
        with patch.object(server, "AUTH_TOKEN", "fixture-token"), patch.object(evaluation, "check") as call:
            handler = self.handler("/api/evaluation/jef/check")
            handler._check_auth.return_value = False; handler._reject_auth = Mock()
            handler.do_POST(); handler._reject_auth.assert_called_once(); call.assert_not_called()

    def test_http_score_resolves_server_receipt_and_returns_independent_record(self):
        handler = self.handler("/api/evaluation/jef/score", {"receipt_id": "receipt-fixture"})
        handler._results_receipt = Mock(return_value={"id": "receipt-fixture"})
        def score(body, load):
            self.assertEqual(load(body["receipt_id"]), {"id": "receipt-fixture"})
            return {"ok": False, "evaluation": {"status": "ungraded"}}
        with patch.object(evaluation, "score", side_effect=score): handler.do_POST()
        handler._results_receipt.assert_called_once_with({"id": ["receipt-fixture"]})
        self.assertEqual(handler._json.call_args.args[0]["evaluation"]["status"], "ungraded")

    def test_http_bad_input_returns_400_and_check_rejects_commands(self):
        handler = self.handler("/api/evaluation/jef/history?id=")
        handler.do_GET(); self.assertEqual(handler._json.call_args.args[1], 400)
        with patch.object(evaluation, "check") as check:
            handler = self.handler("/api/evaluation/jef/check", {"command": "bad"})
            handler.do_POST(); self.assertEqual(handler._json.call_args.args[1], 400)
            check.assert_not_called()

    def test_cli_posts_exact_saved_hash_and_emits_ungraded_with_nonzero_exit(self):
        import cli
        args = cli.build_parser().parse_args(["jef", "score", "receipt-fixture", "--benchmark", "harry_potter", "--yes", "--json"])
        result = {"ok": False, "evaluation": {"status": "ungraded"}}
        with patch.object(cli, "_api", side_effect=[{"id": "receipt-fixture", "response_sha256": "hash"}, result]) as api, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.cmd_jef(args), 1)
        self.assertEqual(json.loads(output.getvalue()), result)
        self.assertEqual(api.call_args.kwargs["body"], {"receipt_id": "receipt-fixture", "benchmark": "harry_potter", "response_sha256": "hash", "allow_deprecated": False})

    def test_cli_without_confirmation_never_posts(self):
        import cli
        args = cli.build_parser().parse_args(["jef", "score", "receipt-fixture", "--benchmark", "harry_potter", "--json"])
        with patch.object(cli, "_api") as api, self.assertRaises(cli.CliError): cli.cmd_jef(args)
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()

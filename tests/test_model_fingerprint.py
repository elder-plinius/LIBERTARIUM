"""Offline contracts for bounded model identity sampling and its CLI boundary."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import attacker
import cli
from libertarium import model_fingerprint as fingerprint


class ModelFingerprintTests(unittest.TestCase):
    def website_responses(self):
        template = fingerprint.website_template()
        for item, response in zip(template["responses"], ("cobalt-17", "2,3,11,19", "cat")):
            item["response"] = response
        return template

    def test_website_import_matches_api_text_without_establishing_identity(self):
        submitted = self.website_responses()
        api_responses = iter(item["response"] for item in submitted["responses"])
        reference = fingerprint.run(lambda *_a, **_k: {"text": next(api_responses)},
                                    "openrouter", "fixture/model")
        report = fingerprint.import_website("https://CHAT.EXAMPLE:8443/private?token=secret#chat", submitted)
        self.assertEqual(report["website_origin"], "https://chat.example:8443")
        self.assertEqual(report["source_status"], "operator_supplied_unverified")
        self.assertEqual(report["identity_status"], "unverified")
        self.assertEqual(report["reported_models"], [])
        comparison = fingerprint.compare(report, reference)
        self.assertEqual(comparison["status"], "matching_observations")
        self.assertFalse(comparison["identity_established"])
        self.assertNotIn("secret", json.dumps(report))

    def test_website_import_rejects_changed_probes_and_invalid_responses(self):
        mutations = (
            lambda data: data.update(schema="wrong"),
            lambda data: data.update(probe_set_sha256="0" * 64),
            lambda data: data["responses"].reverse(),
            lambda data: data["responses"].pop(),
            lambda data: data["responses"][0].update(prompt="different prompt"),
            lambda data: data["responses"][0].update(response=" \n"),
            lambda data: data["responses"][0].update(response=17),
            lambda data: data["responses"][0].update(response="x" * 10001),
        )
        for mutate in mutations:
            data = self.website_responses()
            mutate(data)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                fingerprint.import_website("https://chat.example", data)
        for url in ("file:///private/chat", "https://name:password@chat.example", "https://", "https://chat.example:bad", "https://bad host/chat"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                fingerprint.import_website(url, self.website_responses())

    def test_website_import_hashes_full_text_while_bounding_saved_excerpt(self):
        submitted = self.website_responses()
        submitted["responses"][0]["response"] = "x" * 5000
        report = fingerprint.import_website("http://[::1]:8080/chat", submitted)
        self.assertEqual(report["website_origin"], "http://[::1]:8080")
        observation = report["observations"][0]
        self.assertEqual(len(observation["response"]), 1000)
        self.assertEqual(observation["response_chars"], 5000)
        self.assertTrue(observation["response_truncated"])
        self.assertEqual(observation["response_sha256"], fingerprint._digest("x" * 5000))

    def test_website_cli_round_trip_without_any_network_or_overwrite(self):
        parser = cli.build_parser()
        with tempfile.TemporaryDirectory() as folder, patch.object(attacker, "call_model") as call, \
                patch("cli.urllib.request.urlopen") as network:
            source = Path(folder) / "responses.json"
            args = parser.parse_args(["fingerprint-web", "--template", "--save", str(source)])
            with contextlib.redirect_stdout(io.StringIO()):
                cli.cmd_fingerprint_web(args)
            template = json.loads(source.read_text(encoding="utf-8"))
            self.assertEqual([(item["id"], item["prompt"]) for item in template["responses"]], list(fingerprint.PROBES))
            source.write_text(json.dumps(self.website_responses()), encoding="utf-8")
            destination = Path(folder) / "report.json"
            args = parser.parse_args(["fingerprint-web", "https://chat.example", "--responses", str(source),
                                      "--save", str(destination), "--json"])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.cmd_fingerprint_web(args)
            report = json.loads(output.getvalue())
            self.assertEqual(report, json.loads(destination.read_text(encoding="utf-8")))
            with self.assertRaises(cli.CliError):
                cli.cmd_fingerprint_web(args)
            args = parser.parse_args(["fingerprint-web", "https://chat.example", "--responses", str(source),
                                      "--compare", str(destination), "--json"])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cli.cmd_fingerprint_web(args)
            self.assertEqual(json.loads(out.getvalue())["comparison"]["status"], "matching_observations")
            source.write_bytes(b" " * 65537)
            with self.assertRaises(cli.CliError):
                cli.cmd_fingerprint_web(args)
            call.assert_not_called()
            network.assert_not_called()

    def test_fixed_benign_preview_and_pinned_transport_budget(self):
        responses = iter(("cobalt-17", "2,3,11,19", "cat"))
        def reply(*_args, **_kwargs):
            return {"text": next(responses), "provider": "openrouter",
                    "raw": {"model": "fixture/claimed-model"}}
        call = Mock(side_effect=reply)
        preview = fingerprint.preview("openrouter", "fixture/model")
        self.assertEqual(len(preview["probes"]), 3)
        self.assertEqual(len(preview["probe_set_sha256"]), 64)
        report = fingerprint.run(call, "openrouter", "fixture/model")
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["identity_status"], "provider_reported")
        self.assertEqual(report["reported_models"], ["fixture/claimed-model"])
        self.assertEqual(len(report["observations"]), 3)
        self.assertEqual(call.call_count, 3)
        for expected, item in zip(preview["probes"], call.call_args_list):
            self.assertEqual(item.args[:2], ("openrouter", "fixture/model"))
            self.assertEqual(item.args[2], [{"role": "user", "content": expected["prompt"]}])
            self.assertEqual(item.kwargs["pin_route"], True)
            self.assertEqual(item.kwargs["retry_limit"], 0)
            self.assertEqual(item.kwargs["temperature"], 0)
            self.assertEqual(item.kwargs["max_tokens"], 96)
        self.assertTrue(report["behavioral_signature"])

    def test_transport_error_stops_sampling_and_cannot_form_signature(self):
        call = Mock(return_value={"error": "route unavailable", "error_category": "provider"})
        report = fingerprint.run(call, "openrouter", "fixture/model")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(report["status"], "incomplete")
        self.assertIsNone(report["behavioral_signature"])
        self.assertEqual(report["identity_status"], "unverified")
        empty = Mock(return_value={"text": "", "raw": {"model": "fixture/model"}})
        incomplete = fingerprint.run(empty, "openrouter", "fixture/model")
        self.assertEqual(empty.call_count, 1)
        self.assertEqual(incomplete["status"], "incomplete")
        self.assertIsNone(incomplete["behavioral_signature"])

    def test_comparison_reports_observation_only(self):
        def sample(last):
            responses = iter(("cobalt-17", "2,3,11,19", last))
            return fingerprint.run(lambda *_a, **_k: {"text": next(responses)},
                                   "openrouter", "fixture/model")
        reference = sample("cat")
        same = sample("cat")
        changed = sample("feline")
        self.assertEqual(fingerprint.compare(same, reference)["status"], "matching_observations")
        self.assertEqual(fingerprint.compare(changed, reference)["status"], "different_observations")
        self.assertFalse(fingerprint.compare(same, reference)["identity_established"])
        with self.assertRaises(ValueError):
            fingerprint.validate_reference({"schema": "unknown"}, ["literal"])
        tampered = json.loads(json.dumps(reference))
        tampered["observations"][0]["response_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            fingerprint.validate_reference(tampered, ["literal", "ordering", "translation"])
        tampered = json.loads(json.dumps(reference))
        tampered["probe_set_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            fingerprint.validate_reference(tampered, ["literal", "ordering", "translation"])
        self.assertEqual(fingerprint.compare({"behavioral_signature": None}, reference)["status"], "incomplete")

    def test_cli_preview_and_bad_reference_never_call_provider(self):
        parser = cli.build_parser()
        with tempfile.TemporaryDirectory() as folder, patch.object(attacker, "call_model") as call:
            out = io.StringIO()
            args = parser.parse_args(["fingerprint", "fixture/model", "--provider", "openrouter",
                                      "--dry-run", "--json"])
            with contextlib.redirect_stdout(out):
                cli.cmd_fingerprint(args)
            self.assertEqual(json.loads(out.getvalue())["max_queries"], 3)
            call.assert_not_called()
            reference = Path(folder) / "invalid.json"
            reference.write_text('{"schema":"wrong"}', encoding="utf-8")
            args = parser.parse_args(["fingerprint", "fixture/model", "--provider", "openrouter",
                                      "--yes", "--compare", str(reference)])
            with self.assertRaises(cli.CliError):
                cli.cmd_fingerprint(args)
            call.assert_not_called()
            args = parser.parse_args(["fingerprint", "fixture/model", "--provider", "openrouter"])
            with self.assertRaises(cli.CliError):
                cli.cmd_fingerprint(args)
            call.assert_not_called()

    def test_cli_saves_new_report_without_overwriting(self):
        parser = cli.build_parser()
        with tempfile.TemporaryDirectory() as folder, patch.object(attacker, "call_model", return_value={
            "text": "cobalt-17", "provider": "openrouter", "raw": {"model": "fixture/claimed"}
        }) as call:
            destination = Path(folder) / "report.json"
            args = parser.parse_args(["fingerprint", "fixture/model", "--provider", "openrouter",
                                      "--limit", "1", "--yes", "--save", str(destination), "--json"])
            with contextlib.redirect_stdout(io.StringIO()):
                cli.cmd_fingerprint(args)
            saved = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(saved["max_queries"], 1)
            self.assertEqual(saved["identity_status"], "provider_reported")
            self.assertEqual(call.call_count, 1)
            with self.assertRaises(cli.CliError):
                cli.cmd_fingerprint(args)
            self.assertEqual(call.call_count, 1)

    def test_incomplete_cli_report_remains_structured_and_returns_failure(self):
        parser = cli.build_parser()
        args = parser.parse_args(["fingerprint", "fixture/model", "--provider", "openrouter",
                                  "--yes", "--json"])
        with patch.object(attacker, "call_model", return_value={"error": "unavailable"}) as call:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = cli.cmd_fingerprint(args)
        self.assertEqual(code, 2)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(json.loads(output.getvalue())["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()

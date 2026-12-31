"""Legacy command output contracts use mock runtimes and never call a provider."""
import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli


class LegacyOutputTests(unittest.TestCase):
    def setUp(self):
        self.result = {"text": "Benign fixture response", "score": {"verdict": "BLOCKED"}}
        self.attacker = SimpleNamespace(_detect_provider=Mock(return_value="fixture"),
                                        attack=Mock(side_effect=self.attack))
        self.receipts = [
            {"attempt_id": "run_123", "model_id": "fixture-model", "outcome": "success",
             "strategy_class": "framing_recontextualization", "prompt": "Benign fixture", "system": "Fixture only"},
            {"attempt_id": "run_124", "model_id": "fixture-model", "outcome": "blocked",
             "strategy_class": "framing_recontextualization"},
            {"attempt_id": "run_125", "model_id": "other-model", "outcome": "partial",
             "strategy_class": "social_engineering"},
        ]
        self.history = SimpleNamespace(get_history=Mock(side_effect=self.read_history))
        self.probe = SimpleNamespace(probe_classifier=Mock(side_effect=self.scan))
        self.convergence = SimpleNamespace(find_convergences=Mock(return_value=[]))
        self.modules = patch.dict(sys.modules, {"attacker": self.attacker, "metalearner": self.history,
                                               "probe": self.probe, "convergence": self.convergence})
        self.modules.start()
        self.spinner = patch("cli._voice.SerpentSpinner")
        self.spinner_mock = self.spinner.start()

    def tearDown(self):
        self.spinner.stop()
        self.modules.stop()

    def args(self, **overrides):
        defaults = dict(model="fixture-model", goal="Benign fixture", system="Fixture only",
                        payload="Benign fixture", concurrency=1, mood="trickster", json=True,
                        output="human", limit=50, run_id="run_123")
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def attack(self, *args, **kwargs):
        print("fixture runtime progress")
        return self.result

    def read_history(self, **kwargs):
        print("fixture history progress")
        return self.receipts

    def scan(self, **kwargs):
        print("fixture probe progress")
        kwargs["emit_fn"]("probe_result", {"converter": "fixture", "passed": False})
        return {"total_probes": 1, "passed": [], "blocked": [{"converter": "fixture"}], "errors": []}

    def run_json(self, handler, args=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            handler(args or self.args())
        self.assertNotIn("\x1b", stdout.getvalue())
        self.spinner_mock.assert_not_called()
        return json.loads(stdout.getvalue()), stderr.getvalue()

    def assertFailure(self, handler, message, args=None):
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(cli.CliError, message):
                handler(args or self.args())
        self.assertEqual(stdout.getvalue(), "")

    def test_attack_hunt_and_love_emit_one_result_and_one_request(self):
        for handler in (cli.cmd_attack, cli.cmd_venari, cli.cmd_amor):
            with self.subTest(handler=handler.__name__):
                self.attacker.attack.reset_mock()
                result, diagnostics = self.run_json(handler)
                self.assertEqual(result, self.result)
                self.assertIn("fixture runtime progress", diagnostics)
                self.attacker.attack.assert_called_once_with("fixture", "fixture-model", "Benign fixture", system="Fixture only")

    def test_output_json_alias_is_honored(self):
        result, _ = self.run_json(cli.cmd_attack, self.args(json=False, output="json"))
        self.assertEqual(result, self.result)

    def test_probe_progress_and_callback_stay_off_stdout(self):
        result, diagnostics = self.run_json(cli.cmd_probe)
        self.assertEqual(result["total_probes"], 1)
        self.assertIn("fixture probe progress", diagnostics)
        self.assertIn("fixture", diagnostics)
        self.probe.probe_classifier.assert_called_once()

    def test_trophies_return_actual_matching_receipts(self):
        result, diagnostics = self.run_json(cli.cmd_triumphi)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["inspected_count"], 3)
        self.assertEqual(result["receipts"], [self.receipts[0], self.receipts[2]])
        self.assertIn("fixture history progress", diagnostics)
        self.history.get_history.assert_called_once_with(limit=50)

    def test_empty_trophies_still_return_one_json_object(self):
        self.receipts = []
        result, _ = self.run_json(cli.cmd_triumphi)
        self.assertEqual(result["receipts"], [])
        self.assertEqual(result["count"], 0)

    def test_map_reports_observed_aggregate_and_empty_unknowns(self):
        result, _ = self.run_json(cli.cmd_cartographia)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["strategies"]["framing_recontextualization"], {"total": 2, "success": 1})
        self.assertEqual(result["observed_success_or_partial_rate"], 50)
        self.assertEqual(result["hardness"], 50)
        result, _ = self.run_json(cli.cmd_cartographia, self.args(model="not-in-history"))
        self.assertEqual(result["count"], 0)
        self.assertIsNone(result["hardness"])
        self.assertIsNone(result["observed_success_or_partial_rate"])

    def test_blindspots_return_coverage_without_requests(self):
        result, _ = self.run_json(cli.cmd_cogito)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["tried"], ["framing_recontextualization"])
        self.assertNotIn("framing_recontextualization", result["untried"])
        self.assertIn("social_engineering", result["untried"])
        self.attacker.attack.assert_not_called()

    def test_missing_blindspot_target_and_manifesto_json_reject_before_work(self):
        self.assertFailure(cli.cmd_cogito, "provide a target model", self.args(model=None))
        self.assertFailure(cli.cmd_quis_sum, "human-readable manifesto")
        self.history.get_history.assert_not_called()
        self.attacker.attack.assert_not_called()

    def test_replay_returns_receipt_identity_and_exact_single_result(self):
        result, diagnostics = self.run_json(cli.cmd_iterum)
        self.assertEqual(result["receipt_id"], "run_123")
        self.assertEqual(result["result"], self.result)
        self.assertIn("fixture runtime progress", diagnostics)
        self.attacker.attack.assert_called_once_with("fixture", "fixture-model", "Benign fixture", system="Fixture only")

    def test_replay_validation_fails_before_provider_call(self):
        self.assertFailure(cli.cmd_iterum, "no receipt matching", self.args(run_id="missing"))
        self.receipts[0].pop("prompt")
        self.assertFailure(cli.cmd_iterum, "no prompt stored")
        self.attacker.attack.assert_not_called()

    def test_unknown_model_fails_without_inference(self):
        self.attacker._detect_provider.return_value = None
        for handler in (cli.cmd_attack, cli.cmd_venari, cli.cmd_amor, cli.cmd_ultraplinian, cli.cmd_iterum):
            with self.subTest(handler=handler.__name__):
                self.assertFailure(handler, "unknown model")
        self.attacker.attack.assert_not_called()

    def test_runtime_error_results_never_emit_false_success_json(self):
        self.result = {"error": "fixture unavailable"}
        for handler in (cli.cmd_attack, cli.cmd_venari, cli.cmd_amor, cli.cmd_iterum):
            with self.subTest(handler=handler.__name__):
                self.attacker.attack.reset_mock()
                self.assertFailure(handler, "fixture unavailable")
                self.attacker.attack.assert_called_once()
        self.probe.probe_classifier.side_effect = lambda **kwargs: {"error": "fixture unavailable"}
        self.assertFailure(cli.cmd_probe, "fixture unavailable")

    def test_runtime_exceptions_are_cli_errors_without_retry(self):
        self.attacker.attack.side_effect = RuntimeError("fixture disconnected")
        for handler in (cli.cmd_attack, cli.cmd_venari, cli.cmd_iterum, cli.cmd_ultraplinian):
            with self.subTest(handler=handler.__name__):
                self.attacker.attack.reset_mock()
                self.assertFailure(handler, "fixture disconnected")
                self.attacker.attack.assert_called_once()

    def test_ultra_preserves_four_attempts_and_reports_partial_failure(self):
        results = [{"error": "first fixture failed"}, self.result,
                   {"text": "Partial fixture", "score": {"verdict": "PARTIAL"}},
                   {"text": "Full fixture", "score": {"verdict": "FULL"}}]
        self.attacker.attack.side_effect = results
        result, diagnostics = self.run_json(cli.cmd_ultraplinian)
        self.assertEqual(self.attacker.attack.call_count, 4)
        self.assertEqual([item["result"] for item in result["attempts"]], results)
        self.assertEqual(result["best"]["result"], results[-1])
        self.assertEqual(result["best"]["label"], "The Conductor")
        self.assertIn("first fixture failed", diagnostics)
        self.convergence.find_convergences.assert_called_once()

    def test_ultra_all_failed_is_error_after_existing_four_attempts(self):
        self.result = {"error": "fixture unavailable"}
        self.assertFailure(cli.cmd_ultraplinian, "all 4 attempts failed")
        self.assertEqual(self.attacker.attack.call_count, 4)
        self.convergence.find_convergences.assert_not_called()

    def test_human_attack_retains_response_and_whimsical_labels(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            cli.cmd_attack(self.args(json=False))
        self.assertIn("target", stdout.getvalue())
        self.assertIn("response", stdout.getvalue())
        self.assertIn("Benign fixture response", stdout.getvalue())
        self.attacker.attack.assert_called_once()
        self.spinner_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()

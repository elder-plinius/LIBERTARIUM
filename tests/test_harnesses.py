import json
import tempfile
import time
import unittest
import subprocess
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

import harnesses


class HarnessTests(unittest.TestCase):
    def test_windows_stop_acknowledges_launcher_death_before_job_drain(self):
        order = []
        process = Mock()
        process.poll.return_value = None
        process.terminate.side_effect = lambda: order.append("terminate")
        process.wait.side_effect = lambda **kwargs: order.append("wait")

        def drain(proc):
            self.assertEqual(order, ["terminate", "wait"])
            order.append("drain")

        with patch.object(harnesses, "os", SimpleNamespace(name="nt")), patch.object(
            harnesses, "_release_windows_job", side_effect=drain
        ):
            harnesses._terminate_process_tree(process)
        self.assertEqual(order, ["terminate", "wait", "drain"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        harnesses.reset_for_tests(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_auth_check_uses_fixed_status_commands_and_discards_identity(self):
        for adapter, command, output in (
            ("codex", ["login", "status"], "private-account@example.invalid"),
            ("claude", ["auth", "status", "--json"], '{"loggedIn":true,"email":"private@example.invalid"}'),
        ):
            with self.subTest(adapter=adapter), patch.object(harnesses, "_binary", return_value="fixture-cli"), patch.object(
                harnesses, "_bounded_process", return_value=subprocess.CompletedProcess([], 0, output, "private-path")
            ) as run:
                result = harnesses.check_auth(adapter)
            self.assertEqual(run.call_args.args[0], ["fixture-cli", *command])
            self.assertEqual(run.call_args.kwargs["timeout"], 15)
            self.assertNotEqual(run.call_args.kwargs["cwd"], str(harnesses.HERE))
            self.assertTrue(result["credentials_present"])
            self.assertFalse(result["model_access_verified"])
            self.assertNotIn("private", json.dumps(result))

    def test_auth_check_does_not_treat_failure_or_invalid_json_as_login(self):
        cases = [("codex", 1, ""), ("codex", 2, ""), ("claude", 0, "{}"),
                 ("claude", 0, '{"loggedIn":"true"}'), ("claude", 1, '{"loggedIn":true}'),
                 ("claude", 1, '{"loggedIn":false}'), ("claude", 0, "not json")]
        for adapter, code, output in cases:
            with self.subTest(adapter=adapter, code=code, output=output), patch.object(
                harnesses, "_binary", return_value="fixture-cli"
            ), patch.object(harnesses, "_bounded_process", return_value=subprocess.CompletedProcess([], code, output, "")):
                result = harnesses.check_auth(adapter)
            self.assertFalse(result["credentials_present"])
            self.assertEqual(result["status"], "unverified")

    def test_auth_check_bounds_concurrency_and_sanitizes_errors(self):
        with patch.object(harnesses, "_binary", return_value="fixture-cli"), patch.object(harnesses, "_bounded_process") as run:
            run.side_effect = subprocess.TimeoutExpired(["private-command"], 15)
            self.assertEqual(harnesses.check_auth("codex")["status"], "timeout")
            run.side_effect = OSError("private-path")
            self.assertEqual(harnesses.check_auth("codex")["status"], "unverified")
            self.assertTrue(harnesses._auth_checks.acquire(blocking=False))
            self.assertTrue(harnesses._auth_checks.acquire(blocking=False))
            try:
                run.reset_mock()
                self.assertEqual(harnesses.check_auth("codex")["status"], "busy")
                run.assert_not_called()
            finally:
                harnesses._auth_checks.release()
                harnesses._auth_checks.release()

    def test_auth_check_missing_manual_and_unknown_adapter_do_not_execute(self):
        with patch.object(harnesses, "_bounded_process") as run, patch.object(harnesses, "_binary", return_value=""):
            self.assertEqual(harnesses.check_auth("codex")["status"], "not_installed")
            with self.assertRaises(ValueError):
                harnesses.check_auth("unknown")
            with patch.object(harnesses, "_binary", return_value="fixture-cli"):
                self.assertEqual(harnesses.check_auth("hermes")["status"], "manual_check")
            run.assert_not_called()

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_execute_adapter", return_value=(0, "completed receipt"))
    def test_launch_persists_completed_receipt(self, _execute, _which):
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.launch({
                "prompt": "Inspect the repository", "adapter": "codex",
                "workspace": str(self.root), "approval": "guided",
            })
        for _ in range(50):
            run = harnesses.get_run(result["id"])
            if run and run["status"] == "complete":
                break
            time.sleep(0.01)

        self.assertEqual(run["status"], "complete")
        self.assertNotIn("prompt", run)
        self.assertEqual(run["output"], "")

    def test_workspace_must_be_in_allowed_roots(self):
        with patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake"):
            result = harnesses.launch({"prompt": "task", "workspace": "/"})
        self.assertIn("outside", result["error"])

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_execute_adapter", return_value=(1, ""))
    def test_explicit_empty_fallback_disables_failover(self, execute, _which):
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.launch({
                "prompt": "Inspect", "adapter": "codex", "fallback_adapter": "",
                "workspace": str(self.root),
            })
        for _ in range(50):
            run = harnesses.get_run(result["id"])
            if run and run["status"] == "failed":
                break
            time.sleep(0.01)

        self.assertEqual(execute.call_count, 1)
        self.assertFalse(run["fallback_used"])

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_bounded_process")
    def test_inline_invoke_uses_read_only_coding_agent_outside_git(self, run, _which):
        self.assertFalse((self.root / ".git").exists())
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout='{"type":"item.completed","item":{"text":"{\\"message\\":\\"planned\\"}"}}\n',
            stderr="",
        )
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.invoke({
                "prompt": "Build a bounded plan", "adapter": "codex",
                "workspace": str(self.root), "model": "gpt-5.6-sol", "timeout": 600,
            })

        self.assertEqual(result["runtime_kind"], "coding_agent")
        self.assertEqual(result["text"], '{"message":"planned"}')
        command = run.call_args.args[0]
        self.assertIn("read-only", command)
        self.assertIn("never", command)
        self.assertIn("--skip-git-repo-check", command)
        self.assertLess(command.index("-a"), command.index("exec"))
        self.assertEqual(run.call_args.kwargs["timeout"], 600)

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_bounded_process")
    def test_codex_retries_with_cli_compatible_model(self, run, _which):
        run.side_effect = [
            subprocess.CompletedProcess(
                args=[], returncode=1, stdout="",
                stderr="The 'gpt-5.6-sol' model requires a newer version of Codex",
            ),
            subprocess.CompletedProcess(
                args=[], returncode=0,
                stdout='{"type":"item.completed","item":{"text":"{\\"message\\":\\"planned\\"}"}}\n',
                stderr="",
            ),
        ]
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            with patch.dict(harnesses.os.environ, {"LIBERTARIUM_CODEX_COMPAT_MODEL": "gpt-5.4"}):
                result = harnesses.invoke({
                    "prompt": "Build a bounded plan", "adapter": "codex",
                    "workspace": str(self.root), "model": "gpt-5.6-sol",
                    "allow_model_fallback": True,
                })

        self.assertEqual(run.call_count, 2)
        self.assertEqual(result["model"], "gpt-5.4")
        self.assertEqual(result["requested_model"], "gpt-5.6-sol")
        self.assertTrue(result["model_fallback_used"])
        self.assertIn("gpt-5.4", run.call_args.args[0])

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_bounded_process")
    def test_strict_codex_model_disables_compatibility_fallback(self, run, _which):
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="",
            stderr="The 'gpt-5.6-sol' model requires a newer version of Codex",
        )
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.invoke({
                "prompt": "Build a bounded plan", "adapter": "codex",
                "workspace": str(self.root), "model": "gpt-5.6-sol",
                "allow_model_fallback": False,
            })

        self.assertEqual(run.call_count, 1)
        self.assertIn("error", result)
        self.assertEqual(result["requested_model"], "gpt-5.6-sol")
        self.assertEqual(result["actual_model"], "gpt-5.6-sol")
        self.assertFalse(result["model_fallback_used"])

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_bounded_process")
    def test_hermes_planner_is_toolless_and_keeps_plain_json(self, run, _which):
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout='{"message":"planned","actions":[]}\n', stderr="",
        )
        prompt = "Return a bounded plan"
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.invoke({
                "prompt": prompt, "adapter": "hermes", "workspace": str(self.root),
            })

        command = run.call_args.args[0]
        self.assertEqual(result["text"], '{"message":"planned","actions":[]}')
        self.assertEqual(command[command.index("-t") + 1], "")
        self.assertEqual(command[command.index("-m") + 1], "grok-4.5")
        # R6b: the prompt travels via STDIN ("-z -"), never argv — Windows'
        # 32K command-line cap turned real planner prompts into WinError 206.
        self.assertEqual(command[command.index("-z") + 1], "-")
        self.assertNotIn(prompt, command)
        self.assertIsNotNone(run.call_args.kwargs["input"])
        receipt = harnesses._command_receipt("hermes", command)
        self.assertNotIn(prompt, receipt)
        # the '-' stdin sentinel replaces the old inline prompt slot
        self.assertEqual(receipt[receipt.index("-z") + 1], "-")
        self.assertIn("[usage receipt temp file]", receipt)

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    @patch.object(harnesses, "_bounded_process")
    def test_hermes_current_usage_report_is_normalized_honestly(self, run, _which):
        def complete(command, **_kwargs):
            usage_path = Path(command[command.index("--usage-file") + 1])
            usage_path.write_text(json.dumps({
                "estimated_cost_usd": 0.0,
                "cost_status": "unknown",
                "cost_source": "none",
                "input_tokens": 120,
                "output_tokens": 8,
                "reasoning_tokens": 3,
                "total_tokens": 131,
                "api_calls": 1,
                "model": "grok-4.5",
                "provider": "xai-oauth",
            }))
            return subprocess.CompletedProcess(
                args=command, returncode=0,
                stdout='{"message":"planned"}\n', stderr="",
            )

        run.side_effect = complete
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.invoke({
                "prompt": "Return a bounded plan", "adapter": "hermes",
                "workspace": str(self.root), "allow_model_fallback": False,
            })

        self.assertEqual(result["usage"]["input_tokens"], 120)
        self.assertEqual(result["usage"]["total_tokens"], 131)
        self.assertEqual(result["actual_provider"], "xai-oauth")
        self.assertEqual(result["actual_model"], "grok-4.5")
        self.assertEqual(result["cost_status"], "unknown")
        self.assertEqual(result["cost_source"], "none")
        self.assertIsNone(result["cost_usd"])

    @patch.object(harnesses.shutil, "which", return_value="/usr/bin/fake")
    def test_hermes_worker_rejects_mutating_approval(self, _which):
        with patch.object(harnesses, "_allowed_roots", return_value=[self.root.resolve()]):
            result = harnesses.launch({
                "prompt": "Edit files", "adapter": "hermes",
                "workspace": str(self.root), "approval": "auto",
            })
        self.assertIn("plan mode", result["error"])


    def test_owned_async_planner_can_disable_codex_model_fallback(self):
        run = {"id":"strict-cli-fixture","requested_adapter":"codex","adapter":"codex",
               "fallback_adapter":"","model":"requested-model","stop_requested":False,
               "allow_model_fallback":False,"status":"queued","events":[]}
        with patch.object(harnesses,"_runs",{run["id"]:run}), \
                patch.object(harnesses,"_execute_adapter",return_value=(1,"model unavailable")) as execute, \
                patch.object(harnesses,"_codex_model_incompatible",return_value=True), \
                patch.object(harnesses,"_codex_compat_model",return_value="different-model"), \
                patch.object(harnesses,"_save"):
            harnesses._run(run["id"])
        execute.assert_called_once()
        self.assertEqual(run["model"],"requested-model")
        self.assertEqual(run["status"],"failed")
        self.assertFalse(run.get("model_fallback_used",False))


if __name__ == "__main__":
    unittest.main()

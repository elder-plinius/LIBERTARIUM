"""Exercise generated completion in real shells without launching Libertarium."""
import io
import json
import shlex
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cli
from scripts.shell_fixture import executable as shell_executable


class CliCompletionTests(unittest.TestCase):
    def script(self, shell, machine=False):
        output = io.StringIO()
        with patch("cli._api") as api, redirect_stdout(output):
            cli.cmd_completion(SimpleNamespace(shell=shell, json=machine))
        api.assert_not_called()
        return output.getvalue()

    def bash_matches(self, words, cwd=None):
        if not shell_executable("bash"):
            self.skipTest("bash unavailable")
        program = self.script("bash")
        program += "\nCOMP_WORDS=(" + " ".join(shlex.quote(word) for word in words) + ")\n"
        program += f"COMP_CWORD={len(words) - 1}\n_liber_complete\nprintf '%s\\0' \"${{COMPREPLY[@]}}\"\n"
        result = subprocess.run([shell_executable("bash"), "--noprofile", "--norc"], input=program.encode(), capture_output=True, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return [value.decode() for value in result.stdout.split(b"\0") if value]

    def test_each_available_shell_accepts_its_script(self):
        for shell in ("bash", "zsh", "fish"):
            with self.subTest(shell=shell):
                script = self.script(shell)
                self.assertTrue(script.strip())
                if not shell_executable(shell):
                    continue
                result = subprocess.run([shell_executable(shell), "-n"], input=script, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_json_returns_script_without_running_or_installing_it(self):
        for shell in ("bash", "zsh", "fish"):
            with self.subTest(shell=shell):
                payload = json.loads(self.script(shell, machine=True))
                self.assertEqual(payload["shell"], shell)
                self.assertEqual(payload["script"], self.script(shell))

    def test_root_and_nested_command_choices(self):
        self.assertIn("gauntlet", self.bash_matches(["liber", "g"]))
        self.assertIn("resume", self.bash_matches(["liber", "agent", "r"]))
        self.assertEqual(self.bash_matches(["liber", "settings", "cred"]), ["credentials"])
        self.assertNotIn("launch", self.bash_matches(["liber", "agent", ""]))

    def test_options_come_from_the_nested_parser(self):
        matches = self.bash_matches(["liber", "agent", "resume", "session_fixture", "--"])
        self.assertIn("--extra-turns", matches)
        self.assertIn("--yes", matches)
        self.assertIn("--server", matches)
        self.assertNotIn("--model", matches)
        self.assertIn("--config", self.bash_matches(["liber", "gauntlet", "launch", "--c"]))

    def test_global_value_before_command_does_not_become_a_subcommand(self):
        for prefix in (["--server", "agent"], ["--server=http://localhost:8777"],
                       ["--timeout", "4", "--output", "json"], ["--token", "gauntlet"]):
            with self.subTest(prefix=prefix):
                matches = self.bash_matches(["liber", *prefix, "agent", "resume", "id", "--e"])
                self.assertEqual(matches, ["--extra-turns"])

    def test_global_values_between_nested_commands_are_skipped(self):
        self.assertEqual(self.bash_matches(["liber", "agent", "--server", "resume", "re"]), ["report", "resume"])
        self.assertEqual(self.bash_matches(["liber", "gauntlet", "--output", "json", "launch", "--dry"]), ["--dry-run"])

    def test_value_choices_are_context_sensitive(self):
        self.assertEqual(self.bash_matches(["liber", "--color", "a"]), ["auto", "always"])
        self.assertEqual(self.bash_matches(["liber", "settings", "set", "--computer-autonomy", "g"]), ["guided"])
        self.assertEqual(self.bash_matches(["liber", "launch", "--brain-runtime", "cli:co"]), ["cli:codex"])
        self.assertEqual(self.bash_matches(["liber", "decompose", "--brain", "a"]), [])

    def test_equals_value_completion_preserves_the_option_prefix(self):
        self.assertEqual(self.bash_matches(["liber", "agent", "list", "--output=j"]), ["--output=json"])
        self.assertEqual(self.bash_matches(["liber", "--color=n"]), ["--color=never"])
        self.assertEqual(self.bash_matches(["liber", "--output", "=", "j"]), ["json"])
        self.assertEqual(self.bash_matches(["liber", "--server", "=", "agent", "agent", "re"]), ["report", "resume"])

    def test_pending_free_value_does_not_offer_commands_or_options(self):
        self.assertEqual(self.bash_matches(["liber", "--server", ""]), [])
        self.assertEqual(self.bash_matches(["liber", "launch", "-t", ""]), [])
        self.assertEqual(self.bash_matches(["liber", "agent", "message", "id", "--text", "--"]), [])

    def test_positional_choices_advance_instead_of_repeating(self):
        self.assertEqual(self.bash_matches(["liber", "completion", "z"]), ["zsh"])
        self.assertEqual(self.bash_matches(["liber", "results", "rec"]), ["receipt"])
        self.assertNotIn("receipt", self.bash_matches(["liber", "results", "receipt", ""]))
        self.assertIn("pause", self.bash_matches(["liber", "mission", "control", "mission_fixture", "p"]))
        self.assertNotIn("pause", self.bash_matches(["liber", "mission", "control", "mission_fixture", "pause", ""]))

    def test_file_options_complete_paths_and_preserve_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fixture one.json").write_text("{}")
            for words in (["liber", "gauntlet", "launch", "--config", "fixture"],
                          ["liber", "launch", "--text-file", "fixture"],
                          ["liber", "results", "receipt", "id", "--save", "fixture"]):
                with self.subTest(words=words):
                    self.assertEqual(self.bash_matches(words, cwd=tmp), ["fixture one.json"])
            self.assertEqual(self.bash_matches(["liber", "gauntlet", "launch", "--config=fixture"], cwd=tmp), ["--config=fixture one.json"])

    def test_end_of_options_does_not_offer_flags(self):
        self.assertEqual(self.bash_matches(["liber", "launch", "--", "--"]), [])

    def test_option_value_matching_command_name_is_never_reinterpreted(self):
        self.assertEqual(self.bash_matches(["liber", "--server", "settings", "gauntlet", "la"]), ["launch"])
        matches = self.bash_matches(["liber", "launch", "--text-file", "agent", "--bra"])
        self.assertIn("--brain", matches)
        self.assertIn("--brain-runtime", matches)
        self.assertNotIn("--model", matches)

    def test_zsh_scanner_resolves_nested_context_and_values(self):
        if not shutil.which("zsh"):
            self.skipTest("zsh unavailable")
        script = "compdef() { :; }\n" + self.script("zsh")
        script += "\n_liber_scan 6 liber --server agent agent resume fixture --extra\n"
        script += "printf '%s\\n' \"$_liber_candidates_text\"\n"
        script += "_liber_scan 3 liber agent list --output=j\n"
        script += "printf '%s|%s|%s\\n' \"$_liber_prefix\" \"$_liber_cur\" \"$_liber_candidates_text\"\n"
        result = subprocess.run(["zsh", "-f"], input=script, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertIn("--extra-turns", lines[0])
        self.assertNotIn("--model", lines[0])
        self.assertEqual(lines[1], "--output=|j|human json")

    def test_fish_contains_nested_arity_choices_and_file_rules(self):
        script = self.script("fish")
        self.assertIn("__liber_at root/agent/resume", script)
        self.assertIn("-l extra-turns", script)
        self.assertIn("-l config -n '__liber_at root/gauntlet/launch' -r -F", script)
        self.assertIn("-l output -r -f -a 'human json'", script)
        self.assertIn("-l version -n '__liber_at root' -f", script)
        self.assertIn("if contains -- $word $values", script)


if __name__ == "__main__":
    unittest.main()

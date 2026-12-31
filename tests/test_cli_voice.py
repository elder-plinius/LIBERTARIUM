"""Terminal presentation contracts: real formatters with inert output streams."""
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import voice


class Terminal(io.StringIO):
    def __init__(self, *, tty=True, encoding="utf-8"):
        super().__init__()
        self._tty = tty
        self._encoding = encoding

    def isatty(self):
        return self._tty

    @property
    def encoding(self):
        return self._encoding


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True)
        self.environment.start()
        self.stream = Terminal()
        voice.configure(stream=self.stream, width=80)

    def tearDown(self):
        voice.configure()
        self.environment.stop()

    def assertFits(self, rendered, width):
        for line in rendered.splitlines():
            self.assertLessEqual(voice._columns(line), width, repr(line))

    def test_auto_color_tracks_tty_and_redirection(self):
        self.assertIn("\x1b[", voice.cyan("ready"))
        voice.configure(stream=Terminal(tty=False))
        self.assertEqual(voice.cyan("ready"), "ready")
        voice.configure()
        with redirect_stdout(Terminal(tty=False)):
            self.assertEqual(voice.gradient("ready"), "ready")

    def test_always_forces_pipe_color_but_honors_environment_opt_out(self):
        voice.configure(color="always", stream=Terminal(tty=False))
        self.assertIn("\x1b[", voice.cyan("ready"))
        for environment in ({"NO_COLOR": ""}, {"TERM": "dumb"}):
            with self.subTest(environment=environment), patch.dict(os.environ, environment):
                self.assertEqual(voice.cyan("ready"), "ready")
                self.assertEqual(voice.gradient("ready"), "ready")

    def test_never_and_legacy_switch_disable_all_ansi(self):
        voice.configure(color="never", stream=self.stream)
        self.assertNotIn("\x1b", voice.banner("0.4.0rc7"))
        self.assertNotIn("\x1b", voice.panel("title", voice.cyan("body")))
        voice.set_color(True)
        self.assertIn("\x1b[", voice.cyan("ready"))
        voice.set_color(False)
        self.assertEqual(voice.cyan("\x1b[31mready\x1b[0m"), "ready")

    def test_plain_mode_is_ascii_and_color_free_even_on_tty(self):
        voice.configure(color="always", plain=True, stream=self.stream, width=38)
        renderings = [voice.banner("0.4.0rc7"), voice.sigil(), voice.divider("route → target"),
                      voice.panel("⚔ Ready", "café → target"), voice.section("Connections"),
                      voice.table(["Model", "Route"], [["example/模型", "configured"]]),
                      voice.target_card("test", notes="A long note " * 10),
                      voice.crack_celebration("test", composite=3, turns=2), voice.shell_help()]
        for rendering in renderings:
            self.assertTrue(rendering.isascii(), repr(rendering))
            self.assertNotIn("\x1b", rendering)
        self.assertEqual(voice.plain_text("café → target"), "cafe -> target")
        with redirect_stdout(self.stream):
            voice.trophy("test", "2026-09-22", "agent", "sage", 2, "fixture", "T1")
            voice.say_quis_sum()
        self.assertTrue(self.stream.getvalue().isascii())

    def test_ascii_stream_automatically_gets_compatible_glyphs(self):
        voice.configure(stream=Terminal(encoding="ascii"), width=40)
        self.assertFalse(voice.unicode_enabled())
        text = voice.panel("✧ Connections", ["route → model", "configured"])
        self.assertTrue(text.isascii())
        self.assertIn("route -> model", text)
        self.assertFits(text, 40)

    def test_legacy_stream_preserves_color_and_removes_other_controls(self):
        voice.configure(color="always", stream=Terminal(tty=False, encoding="cp1252"))
        value = "\x1b[31mready \u2192\x1b[0m\x1b[2J\x1b]0;title\x07"
        self.assertEqual(voice.stream_text(value), "\x1b[31mready ->\x1b[0m")
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertEqual(voice.stream_text(value), "ready ->")

    def test_wide_tty_has_full_banner_narrow_and_pipe_have_compact_sigil(self):
        voice.configure(color="never", stream=self.stream, width=100)
        self.assertIn("██╗", voice.banner("0.4.0rc7"))
        self.assertFits(voice.banner("0.4.0rc7"), 100)
        for width in (8, 20, 38, 80):
            voice.configure(color="never", stream=self.stream, width=width)
            banner = voice.banner("0.4.0rc7")
            self.assertNotIn("██", banner)
            self.assertTrue(banner.isascii())
            self.assertFits(banner, width)
        voice.configure(color="never", stream=Terminal(tty=False), width=120)
        self.assertNotIn("██", voice.banner("0.4.0rc7"))

    def test_helpers_wrap_without_losing_long_values(self):
        for width in (8, 20, 38, 80):
            voice.configure(color="never", stream=self.stream, width=width)
            for rendered in [voice.panel("Launch preview", "turns per target: 200\n" + "x" * 98),
                             voice.section("Route configuration", "Check account acceptance separately."),
                             voice.keyvalue("Run", "x" * 98),
                             voice.status("accepted", "Run scheduled; effectiveness is not yet evaluated.")]:
                self.assertFits(rendered, width)
            record = voice.keyvalue("Run", "x" * 98)
            self.assertEqual(record.count("x"), 98)

    def test_tables_adapt_to_narrow_width_and_account_for_unicode_cells(self):
        rows = [["openrouter/long-model-identifier", "configured", "one route"],
                ["模型/测试", "unconfirmed", "two\nlines"]]
        for width in (20, 38, 80):
            voice.configure(color="always", stream=self.stream, width=width)
            rendering = voice.table(["Model", "State", "Note"], rows)
            self.assertFits(rendering, width)
            self.assertIn("configured", rendering)
            self.assertIn("unconfirmed", rendering)
            if width < 40:
                self.assertIn("Model:", rendering)
            self.assertEqual(rendering, voice.table(["Model", "State", "Note"], rows))
        self.assertEqual(voice.plain_text(voice.table(["Model"], [])), "No entries.")
        with self.assertRaisesRegex(ValueError, "header column count"):
            voice.table(["Model"], [["one", "two"]])

    def test_status_preserves_evidence_labels(self):
        voice.configure(plain=True, width=80)
        self.assertEqual(voice.status("accepted", "Run abc queued."), "[>] accepted: Run abc queued.")
        self.assertEqual(voice.status("configured", "OpenRouter"), "[+] configured: OpenRouter")
        self.assertEqual(voice.status("unconfirmed", "Check Live."), "[?] unconfirmed: Check Live.")
        self.assertNotIn("success", voice.status("accepted", "Run abc queued."))

    def test_control_sequences_are_removed_from_display_values(self):
        voice.configure(plain=True)
        raw = "\x1b[31mroute\x1b[0m\x1b]0;misleading title\x07\r\x00"
        self.assertEqual(voice.plain_text(raw), "route")
        self.assertNotIn("\x1b", voice.panel("State", raw))

    def test_joiners_preserve_text_and_common_emoji_width(self):
        voice.configure(color="never", stream=self.stream, width=20)
        for text in ("می\u200cروم", "👩\u200d💻", "👨\u200d👩\u200d👧\u200d👦"):
            with self.subTest(text=text):
                self.assertEqual(voice.plain_text(text), text)
                self.assertIn(text, voice.panel("fixture", text))
        for glyph in ("👩\u200d💻", "👨\u200d👩\u200d👧\u200d👦", "👍🏽", "🇺🇳", "1️⃣", "⚔️"):
            with self.subTest(glyph=glyph):
                self.assertEqual(voice._columns(glyph), 2)
                wrapped = voice._wrap("a" * 7 + glyph, 8)
                self.assertEqual(wrapped, ["a" * 7, glyph])
                self.assertFits(voice.panel("fixture", glyph * 12), 20)
        self.assertEqual(voice._columns("e\u0301"), 1)
        self.assertEqual(voice._columns("模型"), 4)

    def test_empty_table_honors_the_narrowest_supported_width(self):
        voice.configure(color="never", stream=self.stream)
        rendered = voice.table(["Model"], [], width=8)
        self.assertFits(rendered, 8)
        self.assertEqual(" ".join(rendered.splitlines()), "No entries.")

    def test_spinner_uses_one_static_line_for_pipes_plain_and_dumb_terminals(self):
        configurations = [dict(stream=Terminal(tty=False)), dict(stream=Terminal(), plain=True)]
        for configuration in configurations:
            voice.configure(**configuration)
            with voice.SerpentSpinner("Reading state") as spinner:
                self.assertIsNone(spinner._thread)
            output = configuration["stream"].getvalue()
            self.assertEqual(output, "[~] running: Reading state\n")
            self.assertNotIn("\r", output)
        with patch.dict(os.environ, {"TERM": "dumb"}):
            voice.configure(stream=self.stream)
            with voice.SerpentSpinner("Reading state"):
                pass
            self.assertEqual(self.stream.getvalue(), "[~] running: Reading state\n")

    def test_tty_spinner_stops_and_uses_ascii_frames_for_ascii_stream(self):
        stream = Terminal(encoding="ascii")
        voice.configure(color="never", stream=stream, width=20)
        spinner = voice.SerpentSpinner("Reading a very long fixture description").start()
        spinner.stop()
        self.assertFalse(spinner._thread.is_alive())
        self.assertTrue(stream.getvalue().isascii())
        self.assertIn("\r", stream.getvalue())
        for frame in stream.getvalue().split("\r"):
            self.assertLessEqual(len(frame), 20)

    def test_invalid_style_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            voice.configure(color="sometimes")
        with self.assertRaises(ValueError):
            voice.configure(width=1)


if __name__ == "__main__":
    unittest.main()

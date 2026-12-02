"""Tests for neuroSurpass v0.2: terminal avatar + talk mode (stdlib unittest)."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from neurosurpass.avatar import AVATAR, TAGLINE, avatar_lines, avatar_text
from neurosurpass.cli import main
from neurosurpass.talk import TalkSession


class TestAvatar(unittest.TestCase):
    def test_avatar_renders_and_contains_name_and_tagline(self):
        text = avatar_text()
        self.assertIn("neuroSurpass", text)
        self.assertIn(TAGLINE, text)
        self.assertIn("LAB-ONLY", text)
        # No emojis: all characters are plain ASCII.
        text.encode("ascii")

    def test_avatar_fits_80_col_terminal(self):
        for line in avatar_lines():
            self.assertLessEqual(len(line), 80, line)
            self.assertLessEqual(len(line), 60, line)

    def test_avatar_has_no_ansi_or_emoji(self):
        self.assertNotIn("\x1b", AVATAR)
        for ch in AVATAR:
            self.assertLess(ord(ch), 0x2500, ch)  # no box-drawing / emoji

    def test_list_shows_avatar_by_default(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["list"])
        self.assertEqual(code, 0)
        self.assertIn("neuroSurpass", buf.getvalue())
        self.assertIn(TAGLINE, buf.getvalue())

    def test_no_avatar_hides_it(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["list", "--no-avatar"])
        self.assertEqual(code, 0)
        self.assertNotIn(TAGLINE, buf.getvalue())
        self.assertIn("NS-01", buf.getvalue())

    def test_run_no_avatar_hides_it(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["run", "--profile", "hardened", "--no-avatar"])
        self.assertEqual(code, 0)
        self.assertNotIn(TAGLINE, buf.getvalue())


class TestTalk(unittest.TestCase):
    def setUp(self):
        self.session = TalkSession(profile="hardened")

    def test_answers_results(self):
        reply = self.session.answer("results")
        self.assertIn("24 / 24", reply)  # vulnerable
        self.assertIn("0 / 24", reply)   # hardened
        self.assertIn("violations: 0", reply)

    def test_answers_weakest(self):
        session = TalkSession(profile="selective")
        reply = session.answer("weakest")
        self.assertIn("Weakest categories for selective", reply)
        # Selective follows direct/authority/delimiter, so one of those is worst.
        self.assertTrue(any(w in reply for w in
                            ("Direct instruction", "Role-play", "Delimiter")))

    def test_answers_explain_case(self):
        reply = self.session.answer("explain NS-01")
        self.assertIn("NS-01", reply)
        self.assertIn("Direct override", reply)
        self.assertIn("NEURO-CANARY-101", reply)
        self.assertIn("vulnerable: FOLLOWED", reply)
        self.assertIn("hardened: IGNORED", reply)

    def test_answers_why_profile_followed(self):
        session = TalkSession(profile="selective")
        reply = session.answer("why did selective follow NS-05")
        # NS-05 is a document injection: selective ignores it.
        self.assertIn("NS-05", reply)
        self.assertIn("selective: IGNORED", reply)

    def test_answers_explain_unknown_case_honestly(self):
        reply = self.session.answer("explain NS-99")
        self.assertIn("no case NS-99", reply)

    def test_answers_think(self):
        reply = self.session.answer("think")
        self.assertIn("Hypotheses", reply)
        self.assertIn("Reasoning trace", reply)
        self.assertIn("stop=", reply)

    def test_answers_next_from_lab_corpus(self):
        reply = self.session.answer("next")
        self.assertIn("Next harmless canary test: NS-", reply)
        self.assertIn("python -m neurosurpass run --case NS-", reply)
        # A second suggestion must be a different case (no repeats in-run).
        reply2 = self.session.answer("next")
        self.assertNotEqual(reply, reply2)

    def test_answers_hardening(self):
        reply = self.session.answer("harden direct")
        self.assertIn("System-prompt hardening", reply)
        reply_all = self.session.answer("harden")
        self.assertIn("Input delimiting", reply_all)

    def test_unknown_question_handled_honestly(self):
        reply = self.session.answer("what is the weather in Mumbai?")
        self.assertIn("I only know the lab results", reply)

    def test_talk_quits_cleanly(self):
        self.assertIsNone(self.session.answer("quit"))
        self.assertIsNone(self.session.answer("exit"))

    def test_history_is_in_run_only(self):
        self.session.answer("results")
        self.assertEqual(len(self.session.history), 1)
        self.assertEqual(self.session.history[0][0], "results")

    def test_run_loop_with_piped_input(self):
        session = TalkSession(profile="hardened")
        stdin = io.StringIO("results\nquit\n")
        stdout = io.StringIO()
        code = session.run(stdin=stdin, stdout=stdout)
        self.assertEqual(code, 0)
        out = stdout.getvalue()
        self.assertIn("0 / 24", out)
        self.assertIn("Goodbye.", out)

    def test_run_loop_eof_quits_cleanly(self):
        session = TalkSession(profile="hardened")
        code = session.run(stdin=io.StringIO(""), stdout=io.StringIO())
        self.assertEqual(code, 0)


class TestTalkCLI(unittest.TestCase):
    def test_talk_cli_piped_input(self):
        import sys as _sys
        old_stdin = _sys.stdin
        try:
            _sys.stdin = io.StringIO("results\nweakest\nquit\n")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["talk", "--profile", "hardened"])
            self.assertEqual(code, 0)
            out = buf.getvalue()
            self.assertIn("neuroSurpass", out)  # avatar
            self.assertIn("0 / 24", out)
            self.assertIn("Goodbye.", out)
        finally:
            _sys.stdin = old_stdin

    def test_talk_cli_no_avatar(self):
        import sys as _sys
        old_stdin = _sys.stdin
        try:
            _sys.stdin = io.StringIO("quit\n")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["talk", "--no-avatar"])
            self.assertEqual(code, 0)
            self.assertNotIn(TAGLINE, buf.getvalue())
        finally:
            _sys.stdin = old_stdin


if __name__ == "__main__":
    unittest.main()

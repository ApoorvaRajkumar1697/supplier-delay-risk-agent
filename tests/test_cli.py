"""The command line: it prints what the pipeline returns and holds no logic of its own."""
import io
import os
import tempfile
import unittest
from pathlib import Path

from app import cli
from app.pipeline import answer, document, terminal
from app.tools import Toolbox

ROOT = Path(__file__).resolve().parent.parent
NO_ENV_FILE = ROOT / "tests" / "no-such.env"      # the tests never read the owner's real .env, so they never make a live call


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            code = cli.main(list(argv), out, env_file=NO_ENV_FILE)
        finally:
            if old is not None:
                os.environ["ANTHROPIC_API_KEY"] = old
        return code, out.getvalue()

    def test_offline_prints_the_terminal_view_and_exits_zero(self):
        code, text = self.run_cli("--offline")
        self.assertEqual(code, 0)
        self.assertIn("MP-1010-8891", text)
        self.assertIn("Mode: offline", text)

    def test_the_terminal_output_equals_the_pipeline_output(self):
        _, text = self.run_cli("--offline", "Is plant 1010 at risk, and why?")
        box = Toolbox()
        self.addCleanup(box.close)
        self.assertEqual(text.rstrip("\n"), terminal(answer("Is plant 1010 at risk, and why?", box)).rstrip("\n"))

    def test_full_and_save_write_the_same_document(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "sub" / "run.md"
            code, text = self.run_cli("--offline", "--full", "--save", str(target))
            self.assertEqual(code, 0)
            saved = target.read_text(encoding="utf-8")
            self.assertIn(saved.rstrip("\n"), text)
            self.assertIn("Saved to", text)
            self.assertIn("### Steps", saved)

    def test_an_unknown_plant_is_stated(self):
        _, text = self.run_cli("--offline", "--full", "Is plant 9999 at risk?")
        self.assertIn("Plant 9999 is not in the data", text)


class ExitCodeTests(unittest.TestCase):
    def test_a_failed_briefing_check_exits_nonzero_and_says_so(self):
        real = cli.answer

        def failing(question, box, client=None):
            result = real(question, box, client)
            result["verification"] = {"ok": False, "failures": [{"invariant": "grounded_numbers", "detail": "5 is not in any tool result"}]}
            return result
        cli.answer = failing
        self.addCleanup(setattr, cli, "answer", real)
        out = io.StringIO()
        self.assertEqual(cli.main(["--offline"], out, env_file=NO_ENV_FILE), 1)
        self.assertIn("FAILED", out.getvalue())


class DemoTranscriptTests(unittest.TestCase):
    def test_the_committed_offline_demos_are_current(self):
        """Each offline demo is what its documented command produces today."""
        box = Toolbox()
        self.addCleanup(box.close)
        for name, question in (("sample_run.md", cli.DEFAULT_QUESTION), ("sample_run_resolution.md", "What should we do about MP-1010-8891?")):
            expected = document(answer(question, box))
            self.assertEqual((ROOT / "demo" / name).read_text(encoding="utf-8"), expected, name)


if __name__ == "__main__":
    unittest.main()

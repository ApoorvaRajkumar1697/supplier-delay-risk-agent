"""The live-evaluation script, run against a scripted stand-in for the model: how it judges tool choices and what it refuses to write."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import eval_live  # noqa: E402

from app.agent import Agent  # noqa: E402
from app.briefing import build, to_markdown  # noqa: E402
from app.tools import Toolbox  # noqa: E402
from test_agent import AT_RISK, PLAN, ScriptedModel, call, text, turn  # noqa: E402

KEY = "test-key-not-a-real-secret-123456"


def narration_for(box, question):
    """The briefing a model run with no tool call (after the scan) would be given to write: the template built from that run."""
    return to_markdown(build(Agent(box, ScriptedModel(turn(text("done")))).run(question), box))


class StubClient(ScriptedModel):
    """The scripted model with the few things main() asks a real client for."""
    api_key, model_ok = KEY, True


def ran_by_anyone(result, tool):
    return any(s["tool"] == tool and "result" in s for s in result["state"]["steps"])


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox()
        self.addCleanup(self.box.close)

    def result(self, *investigation):
        """A run in which the model makes these turns and then writes the briefing the template would write for that run."""
        state = Agent(self.box, ScriptedModel(*investigation)).run("q")
        return eval_live.answer("q", self.box, ScriptedModel(*investigation, turn(text(to_markdown(build(state, self.box))))))

    def test_a_needed_tool_the_model_chose_passes_and_an_unneeded_one_is_only_a_note(self):
        both = self.result(turn(call("scan_plants", {}, "s"), call("assess_risk", {"material_plant_id": AT_RISK}, "a"), call("check_plan", PLAN, "b")),
                           turn(text("done")))
        verdict, problems, notes = eval_live.judge(eval_live.CASES[0], both)
        self.assertEqual((verdict, problems), ("PASS", []))
        self.assertTrue(any("check_plan" in n for n in notes))

    def test_a_needed_tool_the_model_did_not_choose_fails(self):
        result = self.result(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("done")))
        verdict, problems, _ = eval_live.judge(eval_live.CASES[1], result)
        self.assertEqual(verdict, "FAIL")
        self.assertIn("check_plan", problems[0])

    def test_the_arguments_must_match_the_case(self):
        result = self.result(turn(call("assess_risk", {"material_plant_id": "MP-1020-8891"})), turn(text("done")))
        self.assertEqual(eval_live.judge(eval_live.CASES[0], result)[0], "FAIL")

    def test_a_fixed_rule_takeover_is_a_failure(self):
        calls = [turn(call("nope", {}, "a")), turn(call("nope", {}, "b")), turn(call("nope", {}, "c"))]
        state = Agent(self.box, ScriptedModel(*calls)).run("q")
        result = eval_live.answer("q", self.box, ScriptedModel(*calls, turn(text(to_markdown(build(state, self.box))))))
        verdict, problems, _ = eval_live.judge(eval_live.CASES[4], result)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("did not finish on its own" in p for p in problems))
        # the code ran the scan and the fixed rule assessed the case, but that is not the model's choice and must not be credited to it
        self.assertTrue(ran_by_anyone(result, "assess_risk"))
        verdict, problems, _ = eval_live.judge(eval_live.CASES[0], result)
        self.assertTrue(any("did not call scan_plants" in p for p in problems))

    def test_a_template_in_place_of_the_models_briefing_is_a_note_and_a_failed_check_is_a_failure(self):
        bad = "# Briefing\n777 EA at MP-9-9"
        replies = [turn(text("nothing needed")), turn(text(bad)), turn(text(bad))]
        template_used = eval_live.answer("q", self.box, ScriptedModel(*replies))
        self.assertEqual(template_used["narrator"], "template")
        verdict, problems, notes = eval_live.judge(eval_live.CASES[4], template_used)
        self.assertEqual((verdict, problems), ("PASS", []))
        self.assertTrue(any("replaced by the template" in n for n in notes))
        template_used["verification"] = {"ok": False, "failures": []}
        self.assertEqual(eval_live.judge(eval_live.CASES[4], template_used)[0], "FAIL")

    def test_the_report_shows_a_rejected_model_draft_so_a_replaced_briefing_can_be_diagnosed(self):
        bad = "# Briefing\nno headline, 777 EA short"
        result = eval_live.answer("q", self.box, ScriptedModel(turn(text("done")), turn(text(bad)), turn(text(bad))))
        row = {"n": 1, "case": eval_live.CASES[0], "result": result, "verdict": "PASS", "problems": [], "notes": []}
        report = eval_live.report([row])
        self.assertIn("Rejected model draft 1", report)
        self.assertIn("777 EA short", report)
        self.assertIn("Rejected model draft 2", report)

    def test_the_questions_are_the_documented_five_and_each_needs_something_different(self):
        self.assertEqual(len(eval_live.CASES), 5)
        needs = [tuple(t for t, _ in c["needs"]) for c in eval_live.CASES]
        self.assertEqual(len(set(needs)), 5, "no two questions need the same tools")


class MainTests(unittest.TestCase):
    def run_main(self, *argv, client=None):
        out, old_key = io.StringIO(), os.environ.pop("ANTHROPIC_API_KEY", None)
        original = eval_live.Client
        eval_live.Client = (lambda: client) if client else original
        try:
            code = eval_live.main(list(argv), out, env_file=Path(__file__).resolve().parent / "no-such.env")
        finally:
            eval_live.Client = original
            if old_key is not None:
                os.environ["ANTHROPIC_API_KEY"] = old_key
        return code, out.getvalue()

    def test_with_no_key_it_says_so_and_runs_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "eval.md"
            code, text_out = self.run_main("--save", str(target))
            self.assertEqual(code, 2)
            self.assertIn("No API key", text_out)
            self.assertFalse(target.exists())

    def test_a_model_setting_that_is_not_a_model_id_is_refused_before_anything_runs(self):
        class Odd(StubClient):
            available, model_ok = True, False
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "eval.md"
            code, text_out = self.run_main("--save", str(target), client=Odd())
            self.assertEqual(code, 2)
            self.assertIn("not a model id", text_out)
            self.assertFalse(target.exists())

    def test_an_unknown_question_number_is_refused(self):
        class Ready(StubClient):
            available = True
        for number in ("9", "0"):
            code, text_out = self.run_main("--only", number, client=Ready())
            self.assertEqual(code, 2)
            self.assertIn("no question number %s" % number, text_out)

    def test_a_report_that_would_contain_the_key_is_not_written(self):
        class Ready(StubClient):
            available = True
        original = eval_live.CASES
        eval_live.CASES = [dict(original[4], question="Is %s at risk?" % KEY)]
        self.addCleanup(setattr, eval_live, "CASES", original)
        box = Toolbox()
        self.addCleanup(box.close)
        template = narration_for(box, "Is %s at risk?" % KEY)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "eval.md"
            code, text_out = self.run_main("--save", str(target), client=Ready(turn(text("done")), turn(text(template))))
            self.assertEqual(code, 3)
            self.assertIn("not written", text_out)
            self.assertNotIn(KEY, text_out)
            self.assertFalse(target.exists())

    def test_a_good_run_is_saved_and_summarised_without_the_key(self):
        class Ready(StubClient):
            available = True
        box = Toolbox()
        self.addCleanup(box.close)
        template = narration_for(box, "Is plant 9999 at risk?")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "eval.md"
            code, text_out = self.run_main("--only", "5", "--save", str(target), client=Ready(turn(text("done")), turn(text(template))))
            self.assertEqual(code, 0)
            saved = target.read_text(encoding="utf-8")
            self.assertIn("| 5 | Is plant 9999 at risk? |", saved)
            self.assertNotIn(KEY, saved + text_out)
            self.assertIn("5. PASS", text_out)


if __name__ == "__main__":
    unittest.main()

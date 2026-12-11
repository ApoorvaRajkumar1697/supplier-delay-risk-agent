"""The pipeline: model narration is accepted only when it passes the verifier; otherwise one repair, then the template."""
import unittest

from app.briefing import to_markdown
from app.llm import LLMError
from app.pipeline import answer, closing_line, document, terminal
from app.tools import Toolbox
from test_agent import AT_RISK, PLAN, ScriptedModel, call, text, turn


class PipelineCase(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox()
        self.addCleanup(self.box.close)
        self.template = to_markdown(__import__("app.briefing", fromlist=["build"]).build(
            __import__("app.agent", fromlist=["Agent"]).Agent(self.box).run("q"), self.box))

    def investigate(self):
        return [turn(text("check it"), call("assess_risk", {"material_plant_id": AT_RISK}, "a"),
                     call("check_plan", PLAN, "b")), turn(text("done"))]

    def run_with(self, *narration, question="q"):
        model = ScriptedModel(*(self.investigate() + list(narration)))
        return answer(question, self.box, model), model


class OfflineTests(PipelineCase):
    def test_offline_uses_the_template_and_it_passes(self):
        result = answer("q", self.box, None)
        self.assertEqual((result["mode"], result["narrator"]), ("offline", "template"))
        self.assertTrue(result["verification"]["ok"])
        self.assertIn("Mode: offline: no model chose the steps. Narrator: template. Briefing check: passed all 13 checks.", closing_line(result))

    def test_the_question_does_not_change_the_offline_briefing(self):
        a, b = answer("Give me the full briefing.", self.box), answer("Tell me about the weather", self.box)
        self.assertEqual(a["markdown"].split("Question:")[1].split("\n", 1)[1], b["markdown"].split("Question:")[1].split("\n", 1)[1])


    def test_the_example_questions_give_different_verified_briefings_offline(self):
        """Four kinds of question, four different briefings. The overview and the question about plant 1010 name the same single open
        case in this data, so they may say the same thing; every other pair must differ."""
        questions = ["Is plant 1010 at risk, and why?", "What should we do about MP-1010-8891?",
                     "Which vendors are approved for material MAT-8891?", "When does a supplier count as unreliable?"]
        overview = answer("Which material-plants are at risk?", self.box)
        results = [answer(q, self.box) for q in questions]
        self.assertTrue(all(r["verification"]["ok"] for r in results + [overview]))
        bodies = [r["markdown"].split("Question:")[1].split("\n", 1)[1] for r in results]
        self.assertEqual(len(set(bodies)), len(questions))


class ModelNarrationTests(PipelineCase):
    def test_a_draft_that_passes_is_shown_as_the_models(self):
        result, model = self.run_with(turn(text(self.template)))
        self.assertEqual(result["narrator"], "model")
        self.assertEqual(result["markdown"], self.template.strip())
        self.assertEqual(result["mode"], "model")

    def test_a_draft_with_an_invented_number_gets_one_repair(self):
        bad = self.template.replace("Peak shortfall: 200 EA", "Peak shortfall: 777 EA")
        result, model = self.run_with(turn(text(bad)), turn(text(self.template)))
        self.assertEqual(result["narrator"], "model (repaired once)")
        self.assertEqual(result["markdown"], self.template.strip())
        repair = model.sent[-1]["messages"][-1]["content"]
        self.assertIn("grounded_numbers", repair)
        self.assertIn("777", repair)
        self.assertTrue(any("failed the check: figures found in the tool results (" in n and "one repair passed" in n.lower() for n in result["notes"]))

    def test_two_failures_fall_back_to_the_template_and_say_so(self):
        bad = "# Briefing\nno headline, 777 EA short at MP-9-9"
        result, _ = self.run_with(turn(text(bad)), turn(text(bad)))
        self.assertEqual(result["narrator"], "template")
        self.assertTrue(result["verification"]["ok"])
        self.assertNotIn("777", result["markdown"])
        note = next(n for n in result["notes"] if "failed the check twice" in n)
        self.assertIn("First draft: ", note)
        self.assertIn("figures found in the tool results (", note)       # the note names which checks failed and why, so a replaced briefing can be diagnosed
        self.assertTrue("Second draft: " in note or "failed the same way" in note)       # an identical second failure is not printed twice

    def test_rejected_drafts_are_kept_for_diagnosis_and_a_passing_draft_is_not(self):
        bad = "# Briefing\nno headline, 777 EA short at MP-9-9"
        failed, _ = self.run_with(turn(text(bad)), turn(text(bad)))
        self.assertEqual(failed["rejected_drafts"], [bad, bad])
        passed, _ = self.run_with(turn(text(bad)), turn(text(failed["markdown"])))
        self.assertEqual(passed["rejected_drafts"], [bad])
        self.assertEqual(passed["narrator"], "model (repaired once)")

    def narrator_system(self):
        from app.prompts import narrator_system
        return narrator_system(self.box.context.narrator_documents())

    def test_the_narrator_is_given_room_for_a_full_briefing_and_asked_to_be_concise(self):
        from app.pipeline import NARRATOR_MAX_TOKENS
        self.assertGreaterEqual(NARRATOR_MAX_TOKENS, 8192)
        self.assertIn("Be concise", self.narrator_system())

    def test_the_narrator_is_told_up_front_how_a_source_must_be_written(self):
        system = self.narrator_system()
        self.assertIn("one line with its id and quantity", system)
        self.assertIn("Do not number or count anything yourself", system)

    def test_the_narrator_gets_the_briefing_guide_and_the_planner_does_not(self):
        _, model = self.run_with(turn(text(self.template)))
        self.assertIn("briefing_guide.md", model.sent[-1]["system"])
        self.assertIn("Facts and judgment", model.sent[-1]["system"])
        for sent in model.sent[:-1]:
            self.assertNotIn("briefing_guide.md", sent["system"])

    def test_the_narrator_is_told_the_headline_stands_alone_and_quantities_carry_the_unit(self):
        _, model = self.run_with(turn(text(self.template)))
        system = model.sent[-1]["system"]
        self.assertIn("or to another section by its heading", system)
        self.assertIn("never with the word \"units\"", system)

    def test_a_model_error_while_writing_falls_back_to_the_template(self):
        result, _ = self.run_with(LLMError("boom", "http"))
        self.assertEqual(result["narrator"], "template")
        self.assertTrue(any("could not write the briefing (boom)" in n for n in result["notes"]))

    def test_a_model_error_during_the_repair_falls_back_to_the_template(self):
        bad = self.template.replace("200 EA", "201 EA", 1)
        result, _ = self.run_with(turn(text(bad)), LLMError("down", "network"))
        self.assertEqual(result["narrator"], "template")
        self.assertTrue(any("repair could not run (down)" in n for n in result["notes"]))

    def test_a_draft_dropping_the_unknown_plant_statement_is_caught(self):
        result, _ = self.run_with(turn(text(self.template)), turn(text(self.template)), question="Is plant 9999 at risk?")
        self.assertEqual(result["narrator"], "template")
        self.assertIn("Plant 9999 is not in the data", result["markdown"])

    def test_the_narrator_is_sent_only_tool_results(self):
        _, model = self.run_with(turn(text(self.template)))
        sent = model.sent[-1]
        self.assertIsNone(sent["tools"])
        self.assertIn("MREQ-7001", sent["messages"][0]["content"])


class NarrowQuestionTests(PipelineCase):
    """A model that investigates less gets a shorter briefing, and the check is as strict on it as on a long one."""

    def test_a_risk_only_run_is_narrated_without_a_plan_and_a_draft_with_one_is_refused(self):
        calls = [turn(text("only the risk"), call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("done"))]
        narrow = to_markdown(__import__("app.briefing", fromlist=["build"]).build(
            __import__("app.agent", fromlist=["Agent"]).Agent(self.box, ScriptedModel(*calls)).run("q"), self.box))
        self.assertNotIn("### Recommended resolution", narrow)
        result = answer("q", self.box, ScriptedModel(*calls, turn(text(narrow))))
        self.assertEqual((result["narrator"], result["state"]["plans"]), ("model", {}))
        result = answer("q", self.box, ScriptedModel(*calls, turn(text(self.template)), turn(text(self.template))))
        self.assertEqual(result["narrator"], "template")
        self.assertNotIn("### Recommended resolution", result["markdown"])
        self.assertTrue(result["verification"]["ok"])
        self.assertTrue(any("failed the check twice" in n for n in result["notes"]))


class DocumentTests(PipelineCase):
    def test_document_has_the_steps_and_notes_and_says_who_chose(self):
        result = answer("q", self.box)
        doc = document(result)
        for part in ("## How this was produced", "### Steps", "Code ran it first", "### Notes", "No model key is set"):
            self.assertIn(part, doc)

    def test_a_failed_check_is_shown_as_failed_never_hidden(self):
        result = answer("q", self.box)
        result["verification"] = {"ok": False, "failures": [{"invariant": "grounded_numbers", "detail": "5 is not in any tool result"}]}
        self.assertIn("FAILED: figures found in the tool results", closing_line(result))
        self.assertIn("FAILED", terminal(result))


if __name__ == "__main__":
    unittest.main()

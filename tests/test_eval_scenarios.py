"""The scenario evaluation: the expected outcomes are the customer's rules applied to the changed data, not what a model said.

Each scenario's expectation was worked out by hand (see scripts/eval_scenarios.py); here it is confirmed against the code's own
rule-following plan, and the judge is tested with scripted models that behave well and badly.
"""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eval_scenarios as scenarios  # noqa: E402
from app.briefing import build, to_markdown  # noqa: E402
from test_agent import ScriptedModel, call, text, turn  # noqa: E402

AT_RISK, SENDER = scenarios.AT_RISK, scenarios.SENDER


class ScenarioTestCase(unittest.TestCase):
    def box(self, n):
        folder = tempfile.mkdtemp()
        box = scenarios.build_box(scenarios.SCENARIOS[n], folder)
        self.addCleanup(box.close)
        return box

    def run_model(self, n, *turns):
        """A run on scenario n in which the model makes these turns, then writes the briefing the template would write."""
        from app.agent import Agent
        box = self.box(n)
        state = Agent(box, ScriptedModel(*turns)).run(scenarios.QUESTION)
        return scenarios.answer(scenarios.QUESTION, box, ScriptedModel(*turns, turn(text(to_markdown(build(state, box))))))


class ExpectationTests(ScenarioTestCase):
    def test_the_hand_worked_expectations_match_the_rule_following_plan(self):
        for n, scenario in enumerate(scenarios.SCENARIOS):
            plan = self.box(n).call("plan_resolution", {"material_plant_id": AT_RISK})["plan"]
            expect = scenario["expect"]
            self.assertEqual(plan["units_secured"], expect["secured"], scenario["name"])
            for option, key in (("transfer", "transfer"), ("alternate_supplier", "supplier")):
                if key in expect:
                    self.assertEqual(scenarios.units(plan, option), expect[key], scenario["name"])
            if "suppliers_in" in expect:
                self.assertIn(next(s["source_id"] for s in plan["steps"] if s["option"] == "alternate_supplier"), expect["suppliers_in"])

    def test_each_scenario_changes_the_data_it_says_it_changes(self):
        thin, unreliable, nothing, two = (self.box(i) for i in range(4))
        spare = lambda box: {t["source_id"]: t["available"] for t in box.call("find_options", {"material_plant_id": AT_RISK, "kind": "transfers"})["eligible"]}
        eligible = lambda box: {s["source_id"] for s in box.call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"})["eligible"]}
        self.assertEqual(spare(thin), {SENDER: 40})
        self.assertEqual(eligible(unreliable), set())
        self.assertEqual((spare(nothing), eligible(nothing)), ({}, set()))
        self.assertEqual(eligible(two), {"V-2002", "V-2003"})

    def test_no_fallback_when_every_other_source_is_ruled_out_is_stated_as_impossible_not_as_omitted(self):
        out = self.box(1).call("check_plan", {"material_plant_id": AT_RISK, "steps": [{"source_id": SENDER, "quantity": 160}]}, by_model=True)
        self.assertEqual(out["fallback_statement"], "no fallback: every other source is ruled out")
        self.assertEqual(out["deviations"], [])

    def test_a_plan_with_no_steps_is_described_as_no_plan_not_as_following_the_order(self):
        from app.briefing import describe_step
        result = self.box(2).call("check_plan", {"material_plant_id": AT_RISK, "steps": []}, by_model=True)
        line = describe_step({"tool": "check_plan", "result": result})
        self.assertIn("no plan is possible", line)
        self.assertNotIn("follows the stated order", line)

    def test_an_empty_plan_is_accepted_only_when_no_source_can_supply(self):
        refused = self.box(0).call("check_plan", {"material_plant_id": AT_RISK, "steps": []}, by_model=True)
        self.assertFalse(refused["valid"])
        self.assertIn("can still supply", refused["violations"][0])
        accepted = self.box(2).call("check_plan", {"material_plant_id": AT_RISK, "steps": []}, by_model=True)
        self.assertTrue(accepted["valid"])
        self.assertEqual((accepted["plan"]["units_secured"], accepted["plan"]["need_closed"], accepted["plan"]["steps"]), (0, False, []))
        self.assertEqual(accepted["last_resort_incumbent"][0]["source_id"], "V-2001")


def check(steps, fallback=None):
    arguments = {"material_plant_id": AT_RISK, "steps": steps}
    if fallback is not None:
        arguments["fallback"] = fallback
    return call("check_plan", arguments, "p")


def find():
    return [call("find_options", {"material_plant_id": AT_RISK, "kind": "transfers"}, "t"),
            call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"}, "s")]


class JudgeTests(ScenarioTestCase):
    def verdict(self, n, *turns):
        result = self.run_model(n, *turns)
        return scenarios.judge(scenarios.SCENARIOS[n], result)

    def test_the_rule_following_plan_passes_in_every_scenario(self):
        plans = [
            (0, [{"source_id": SENDER, "quantity": 40}, {"source_id": "V-2002", "quantity": 160}], [{"source_id": "V-2002", "quantity": 200}]),
            (1, [{"source_id": SENDER, "quantity": 160}], None),
            (2, [], None),
            (3, [{"source_id": SENDER, "quantity": 160}, {"source_id": "V-2003", "quantity": 40}], [{"source_id": "V-2002", "quantity": 200}]),
        ]
        for n, steps, fallback in plans:
            verdict, problems, _ = self.verdict(n, turn(*find(), check(steps, fallback)), turn(text("done")))
            self.assertEqual((verdict, problems), ("PASS", []), scenarios.SCENARIOS[n]["name"])

    def test_a_plan_that_secures_less_than_the_rules_allow_fails(self):
        verdict, problems, _ = self.verdict(0, turn(*find(), check([{"source_id": SENDER, "quantity": 40}])), turn(text("done")))
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("secures 40" in p and "200" in p for p in problems), problems)

    def test_a_departure_from_the_order_that_the_tool_flagged_is_a_note_not_a_failure(self):
        steps = [{"source_id": SENDER, "quantity": 20}, {"source_id": "V-2002", "quantity": 180}]
        verdict, problems, notes = self.verdict(0, turn(*find(), check(steps)), turn(text("done")))
        self.assertEqual((verdict, problems), ("PASS", []))
        self.assertTrue(any("flagged a departure" in n for n in notes), notes)

    def test_a_model_that_never_gets_a_plan_accepted_fails_where_one_is_possible(self):
        verdict, problems, _ = self.verdict(1, turn(*find()), turn(text("done")))
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("no plan from the model passed the check" in p for p in problems), problems)

    def test_a_rejected_proposal_is_not_a_plan(self):
        bad = check([{"source_id": "V-2002", "quantity": 200}])           # V-2002 is ruled out in scenario 2
        verdict, problems, _ = self.verdict(1, turn(*find(), bad), turn(text("done")))
        self.assertEqual(verdict, "FAIL")

    def test_the_fixed_rule_taking_over_is_not_credited_to_the_model(self):
        calls = [turn(call("nope", {}, "a")), turn(call("nope", {}, "b")), turn(call("nope", {}, "c"))]
        verdict, problems, _ = self.verdict(0, *calls)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("did not finish on its own" in p for p in problems), problems)
        self.assertTrue(any("fixed rule" in p for p in problems), problems)

    def test_the_report_names_each_scenario_and_what_changed(self):
        result = self.run_model(1, turn(*find(), check([{"source_id": SENDER, "quantity": 160}])), turn(text("done")))
        verdict, problems, notes = scenarios.judge(scenarios.SCENARIOS[1], result)
        rows = [{"n": 2, "scenario": scenarios.SCENARIOS[1], "result": result, "verdict": verdict, "problems": problems, "notes": notes,
                 "briefing": "BRIEFING TEXT"}]
        text_ = scenarios.report(rows)
        self.assertIn("## 2. no reliable supplier: PASS", text_)
        self.assertIn("below the 90% bar", text_)
        self.assertIn("BRIEFING TEXT", text_)


KEY = "test-key-not-a-real-secret-123456"


class StubClient(ScriptedModel):
    api_key, model_ok = KEY, True


class MainTests(unittest.TestCase):
    def run_main(self, *argv, client=None):
        out, old_key = io.StringIO(), os.environ.pop("ANTHROPIC_API_KEY", None)
        original = scenarios.Client
        scenarios.Client = (lambda: client) if client else original
        try:
            code = scenarios.main(list(argv), out, env_file=Path(__file__).resolve().parent / "no-such.env")
        finally:
            scenarios.Client = original
            if old_key is not None:
                os.environ["ANTHROPIC_API_KEY"] = old_key
        return code, out.getvalue()

    def test_with_no_key_it_says_so_and_runs_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "scenarios.md"
            code, out = self.run_main("--save", str(target))
            self.assertEqual(code, 2)
            self.assertIn("No API key", out)
            self.assertFalse(target.exists())

    def test_an_unknown_scenario_number_is_refused(self):
        for number in ("0", "9"):
            code, out = self.run_main("--only", number, client=StubClient())
            self.assertEqual(code, 2)
            self.assertIn("no scenario number %s" % number, out)

    def test_a_run_saves_the_report_and_the_exit_code_follows_the_verdicts(self):
        plan = [{"source_id": SENDER, "quantity": 160}]
        replies = [turn(*find(), check(plan)), turn(text("done")), turn(text("# Procurement risk briefing\n\n## Headline\n\nx"))]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "scenarios.md"
            code, out = self.run_main("--only", "2", "--save", str(target), client=StubClient(*replies, *replies))
            self.assertIn("2. ", out)
            self.assertIn("Saved to", out)
            self.assertIn("no reliable supplier", target.read_text(encoding="utf-8"))
            self.assertIn(code, (0, 1))

    def test_a_report_that_would_contain_the_key_is_not_written(self):
        original = scenarios.QUESTION
        scenarios.QUESTION = "What about %s? %s" % (AT_RISK, KEY)
        self.addCleanup(setattr, scenarios, "QUESTION", original)
        replies = [turn(text("nothing")), turn(text("# Procurement risk briefing\n\n## Headline\n\n" + KEY))]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "scenarios.md"
            code, out = self.run_main("--only", "3", "--save", str(target), client=StubClient(*replies, *replies))
            self.assertEqual(code, 3)
            self.assertIn("not written", out)
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()

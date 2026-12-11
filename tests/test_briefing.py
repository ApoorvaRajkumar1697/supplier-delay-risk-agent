"""The briefing builders: the template says what the tools returned, passes the verifier on any data, and every view shows the same facts."""
import re
import unittest

from app.agent import Agent
from app.briefing import audit_trail, build, describe_step, to_markdown, to_terminal
from app.tools import Toolbox
from app.verifier import CASE_SECTIONS, unknown_references, verify
from test_detection import AT_RISK, Scenario, records
from test_generated import SEEDS, mutated

import json
import tempfile
from pathlib import Path

from app.context import ContextStore
from app.data import Dataset


class SampleBriefingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()
        cls.state = Agent(cls.box).run("Give me the full briefing.")   # nothing the matcher recognises, so the fixed rule assesses and plans every open case
        cls.brief = build(cls.state, cls.box)
        cls.markdown = to_markdown(cls.brief)

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def test_an_id_typed_in_lower_case_is_the_same_id_and_does_not_crash(self):
        known = unknown_references("is mp-1010-8891 ok?", self.box.data)
        self.assertEqual(known, [])
        self.assertEqual(unknown_references("is mp-9999-1 ok?", self.box.data), ["MP-9999-1"])

    def test_it_says_what_the_hand_values_say(self):
        for text in ("Peak shortfall: 200 EA on 2026-09-18", "First short on 2026-09-16, 12 days after the as-of date",
                     "Short from 2026-09-16 until it is back above zero on 2026-09-25 (9 days)",
                     "- MREQ-7001: 60 of 180 EA uncovered, High priority, due 2026-09-16", "- MREQ-7002: 140 of 140 EA uncovered, High priority, due 2026-09-18",
                     "Event EVT-0006, recorded 2026-09-01T07:45:00Z", "from 2026-09-11 to 2026-09-25, 14 days later", "Vendor capacity constraint",
                     "With the old date 2026-09-11 the lowest projected balance would have been 120 EA",
                     "1. Transfer 160 EA from MP-1020-8891", "2. Order 40 EA from V-2002", "Expected arrival 2026-09-13, 3 days before it is needed",
                     "The plan secures 200 of the 200 EA needed", "lowest projected balance is 0 EA on 2026-09-18", "150 EA more would hold it",
                     "If MP-1020-8891 fails:", "1. Order 200 EA from V-2002", "V-2001 (Rheinmetall Components GmbH): it is the vendor whose delivery moved",
                     "on time 72% of the time, at or below the 90% reliability bar", "Checked 5 material-plants as of 2026-09-04: 1 open, 4 quiet"):
            self.assertIn(text, self.markdown)

    def test_every_case_has_every_section_in_the_documented_order(self):
        positions = [self.markdown.index("### %s" % name) for name in CASE_SECTIONS]
        self.assertEqual(positions, sorted(positions))

    def test_the_four_healthy_material_plants_are_listed_and_not_alarmed(self):
        quiet = self.markdown.split("## Healthy material-plants")[1]
        for mp in ("MP-1010-8892", "MP-1020-7400", "MP-1020-8891", "MP-1030-8892"):
            self.assertIn("%s (" % mp, quiet)
        self.assertNotIn("critical", quiet)
        self.assertNotIn("watch", quiet)

    def test_open_assumptions_name_who_can_settle_them(self):
        section = self.markdown.split("## Assumptions")[1].split("## Healthy")[0]
        self.assertIn("Open, Materials Planning Lead can answer", section)
        self.assertIn("Open, Procurement Operations Manager can answer", section)
        self.assertIn("Applied:", section)

    def test_the_template_passes_the_verifier_and_has_no_internal_codes(self):
        self.assertTrue(verify(self.markdown, self.state, self.box.data)["ok"])
        self.assertIsNone(re.search(r"\b(?:S[1-3]|Q[1-5]|BR-\d+|A\d{1,2}|P[1-7])\b", self.markdown))

    def test_the_terminal_view_says_why_it_happened_and_what_was_ruled_out(self):
        terminal = to_terminal(self.brief)
        for name in ("Why it happened:", "Ruled out:"):
            self.assertIn(name, terminal)
        self.assertIn("EVT-0006", terminal)

    def test_the_terminal_view_shows_the_same_facts_as_the_document(self):
        terminal = to_terminal(self.brief)
        document_lines = {l.strip().lstrip("- ").strip() for l in self.markdown.splitlines()}
        for line in terminal.splitlines():
            stripped = line.strip().lstrip("- ").strip()
            if not stripped or stripped.endswith(":") or stripped.isupper() or stripped.startswith(("Question:", "Healthy")):
                continue
            if stripped.endswith("is quiet"):
                self.assertTrue(any(stripped in l for l in document_lines), stripped)
                continue
            self.assertTrue(stripped in document_lines or stripped in " ".join(self.brief.headline), stripped)

    def test_the_audit_trail_follows_the_flow_from_scan_to_check(self):
        result = {"state": self.state, "narrator": "template", "verification": {"ok": True, "failures": [], "checked": ["a"] * 13}}
        lines = audit_trail(result)
        self.assertEqual(len(lines), 5)
        self.assertIn("Code ran it first:", lines[0])
        self.assertIn("Fixed rule asked:", lines[1])
        self.assertIn("MP-1010-8891: critical, committed demand 200 EA short", lines[1])
        self.assertIn("MP-1010-8891: need 200 EA, plan with 2 source(s) secures 200", lines[2])
        self.assertIn("Template wrote the briefing", lines[3])
        self.assertIn("all 13 checks passed", lines[4])

    def test_a_model_run_names_its_stop_its_writing_and_a_failed_check(self):
        state = dict(self.state, ended_by="model finished", planner_said="The scan already answers this.")
        bad = {"ok": False, "failures": [{"invariant": "grounded_ids", "detail": "V-9 is not in any tool result"}], "checked": ["a"]}
        text = " ".join(audit_trail({"state": state, "narrator": "model (repaired once)", "verification": bad}))
        for expected in ("Model stopped: enough evidence", "The scan already answers this.", "Model wrote the briefing", "Model rewrote it once",
                         "failed: ids found in the tool results (V-9 is not in any tool result)"):
            self.assertIn(expected, text)

    def test_a_reason_ending_in_a_period_does_not_double_it(self):
        state = {"steps": [{"n": 1, "tool": "scan_plants", "arguments": {}, "chosen_by": "model", "reason": "I will look.",
                            "result": {"counts": {"checked": 5, "open_cases": 1, "quiet": 4}}}]}
        self.assertNotIn("..", audit_trail({"state": state, "narrator": "template", "verification": {"ok": True, "failures": [], "checked": []}})[0])

    def test_an_explore_step_is_described_by_its_path_and_how_many_results_it_found(self):
        from app.tools import Toolbox as _Toolbox
        box = _Toolbox()
        self.addCleanup(box.close)
        result = box.call("explore", {"object_type": "MaterialPlant", "field": "material_id", "value": "MAT-8891", "follow": ["hasApprovedVendors"]})
        self.assertEqual(describe_step({"tool": "explore", "result": result}), "MaterialPlant > hasApprovedVendors: 5 result(s)")
        plain = box.call("explore", {"object_type": "Vendor"})
        self.assertEqual(describe_step({"tool": "explore", "result": plain}), "Vendor: 5 result(s)")

    def test_refused_and_missing_results_are_described_plainly(self):
        self.assertIn("refused: refused, nothing ran", describe_step({"tool": "x", "error": "refused, nothing ran: no tool"}))
        self.assertIn("not in the data", describe_step({"tool": "assess_risk", "result": {"found": False, "message": "MP-1 is not in the data; no figure can be given for it"}}))


class NoResolutionNeededTests(unittest.TestCase):
    """A plan result that says nothing is needed is described as such in each of the three plan sections."""

    def test_each_plan_section_says_so_plainly(self):
        from app.briefing import _fallback, _resolution, _ruled_out
        result = {"found": True, "material_plant_id": "MP-1", "resolution_needed": False, "message": "no plan is needed"}
        self.assertIn("No resolution is needed", _resolution(result, "EA")[0])
        self.assertEqual(_fallback(result, "EA"), ["No fallback is needed."])
        self.assertEqual(_ruled_out(result), ["Nothing was ruled out."])


class QuestionHandlingTests(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox()
        self.addCleanup(self.box.close)

    def brief(self, question, **kwargs):
        state = Agent(self.box, **kwargs).run(question)
        return state, to_markdown(build(state, self.box))

    def test_an_unknown_plant_or_id_is_stated_as_not_in_the_data(self):
        state, markdown = self.brief("Is plant 9999 at risk? And MP-9999-0001?")
        self.assertIn("Plant 9999 is not in the data", markdown)
        self.assertIn("MP-9999-0001 is not in the data", markdown)
        self.assertTrue(verify(markdown, state, self.box.data)["ok"])

    def test_known_plants_and_ids_are_not_flagged(self):
        _, markdown = self.brief("Is plant 1010 at risk? What about MP-1020-8891 and MAT-8891?")
        for named in ("Plant 1010", "MP-1020-8891", "MAT-8891"):
            self.assertNotIn("%s is not in the data" % named, markdown)

    def test_an_open_case_that_was_not_investigated_gets_one_line_and_still_passes(self):
        state, markdown = self.brief("q", max_steps=1)
        self.assertIn("## Also needs attention", markdown)
        self.assertIn("was not investigated in this run", markdown)
        self.assertNotIn("### Shortfall", markdown)
        self.assertTrue(verify(markdown, state, self.box.data)["ok"])


class OtherSituationTests(unittest.TestCase):
    def briefing(self, mutate, **edits):
        scenario = Scenario(self, mutate)
        state = Agent(scenario.box).run("q")
        markdown = to_markdown(build(state, scenario.box))
        return state, markdown, verify(markdown, state, scenario.box.data)

    def with_on_hand(self, quantity):
        def mutate(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = quantity
        return mutate

    def test_a_watch_case_without_a_shortfall_gets_a_plan_for_the_safety_stock_gap(self):
        _, markdown, result = self.briefing(self.with_on_hand(400))
        self.assertIn("(watch)", markdown)
        self.assertIn("No committed shortfall.", markdown)
        self.assertIn("Need: 70 EA to hold the safety stock by 2026-09-18", markdown)
        self.assertIn("1. Transfer 70 EA from MP-1020-8891", markdown)
        self.assertIn("Safety stock of 150 EA is held.", markdown)
        self.assertEqual(result["failures"], [])

    def test_when_everything_is_quiet_the_headline_says_so(self):
        _, markdown, result = self.briefing(self.with_on_hand(500))
        self.assertIn("Nothing needs action: every material-plant checked is quiet.", markdown)
        self.assertNotIn("### Shortfall", markdown)
        self.assertEqual(result["failures"], [])

    def test_no_source_at_all_is_said_plainly(self):
        def mutate(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2002":
                    r["onTimeDeliveryRate"] = 0.5
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == "MP-1020-8891":
                    r["onHandQuantity"] = 60
        _, markdown, result = self.briefing(mutate)
        self.assertIn("No source can supply any of the 200 EA needed.", markdown)
        self.assertIn("No plan: no transfer or supplier can cover the need.", markdown)
        self.assertEqual(result["failures"], [])


class GeneratedBriefingTests(unittest.TestCase):
    def test_the_template_passes_the_verifier_on_every_generated_dataset(self):
        """The template is written only from tool results, so whatever the data, what it prints must be grounded and complete."""
        for seed in SEEDS:
            folder = tempfile.mkdtemp()
            self.addCleanup(__import__("shutil").rmtree, folder, True)
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(mutated(seed)), encoding="utf-8")
            box = Toolbox(Dataset(path), ContextStore())
            self.addCleanup(box.close)
            for question in ("Is plant 1010 at risk, and why?", "What about plant 9999?"):
                state = Agent(box).run(question)
                result = verify(to_markdown(build(state, box)), state, box.data)
                self.assertEqual(result["failures"], [], (seed, question))


if __name__ == "__main__":
    unittest.main()

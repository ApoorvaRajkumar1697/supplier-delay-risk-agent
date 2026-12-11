"""The verifier rejects each kind of unsupported or incomplete briefing for the right reason, and accepts true text in its usual forms."""
import unittest

from app.agent import Agent
from app.briefing import build, to_markdown
from app.tools import Toolbox
from app.verifier import CASE_SECTIONS, Evidence, numbers_in, sections_for, unknown_references, verify

AT_RISK = "MP-1010-8891"


class VerifierTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()
        cls.state = Agent(cls.box).run("Give me the full briefing.")   # nothing the matcher recognises, so the fixed rule assesses and plans every open case
        cls.markdown = to_markdown(build(cls.state, cls.box))

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def check(self, markdown, state=None):
        return verify(markdown, state or self.state, self.box.data)

    def failed(self, markdown, state=None):
        return {f["invariant"] for f in self.check(markdown, state)["failures"]}

    def change(self, old, new, count=1):
        self.assertIn(old, self.markdown, old)
        return self.markdown.replace(old, new, count)


class NarrowRunTests(unittest.TestCase):
    """What a briefing must contain follows the tools that ran: no plan was asked for, so none is required, and none may appear."""

    def setUp(self):
        self.box = Toolbox()
        self.addCleanup(self.box.close)

    def run_tools(self, *calls):
        agent = Agent(self.box, max_steps=1)          # the scan only; the calls below are then run through the same path
        state = agent.run("q")
        agent.max_steps = 10
        for tool, arguments in calls:
            agent._execute(tool, arguments, "fixed rule", "test")
        return agent._finish(state["scan"])

    def test_sections_follow_the_tools_that_ran(self):
        self.assertEqual(sections_for(True, True), CASE_SECTIONS)
        self.assertEqual(sections_for(True, False), ["Shortfall", "Why it happened", "Evidence"])
        self.assertEqual(sections_for(False, True), ["Recommended resolution", "Fallback", "Ruled out", "Evidence"])
        self.assertEqual(sections_for(False, False), ["Evidence"])

    def test_an_assessment_only_briefing_has_no_plan_and_passes(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        self.assertIn("### Shortfall", markdown)
        self.assertIn("### Why it happened", markdown)
        self.assertNotIn("### Recommended resolution", markdown)
        self.assertNotIn("V-2002", markdown)
        self.assertEqual(verify(markdown, state, self.box.data)["failures"], [])

    def test_a_scan_only_run_supports_the_shortfall_and_why_but_not_a_resolution(self):
        state = self.run_tools()
        assessed = Agent(self.box).run("q")
        full = to_markdown(build(assessed, self.box))
        failures = verify(full, state, self.box.data)["failures"]
        unsupported = [f["detail"] for f in failures if f["invariant"] == "unrun_sections"]
        self.assertTrue(any("Recommended resolution" in d for d in unsupported), unsupported)
        self.assertFalse(any("Shortfall" in d or "Why it happened" in d for d in unsupported), unsupported)    # the scan's facts support these

    def test_the_shortfall_and_why_are_allowed_only_while_the_scan_has_facts(self):
        state = self.run_tools()
        markdown = to_markdown(build(self.run_tools(("assess_risk", {"material_plant_id": AT_RISK})), self.box))
        self.assertNotIn("unrun_sections", {f["invariant"] for f in verify(markdown, state, self.box.data)["failures"]})
        state["scan"] = dict(state["scan"], facts=[])
        self.assertIn("unrun_sections", {f["invariant"] for f in verify(markdown, state, self.box.data)["failures"]})

    def test_not_in_the_data_needs_a_tool_result_that_says_so(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        claim = markdown.replace("## Headline\n", "## Headline\n\nThe vendor's stated reason is not in the data.\n", 1)
        failed = {f["invariant"] for f in verify(claim, state, self.box.data)["failures"]}
        self.assertIn("absence_claims", failed)
        said = self.run_tools(("explore", {"object_type": "MaterialPlant", "field": "plant_id", "value": "9999"}))
        self.assertNotIn("absence_claims", {f["invariant"] for f in verify(claim, said, self.box.data)["failures"]})

    def test_a_plant_the_data_does_not_hold_may_be_called_absent_without_a_tool_saying_so(self):
        state = self.run_tools()
        state["question"] = "Is plant 9999 at risk?"
        text = "# Procurement risk briefing\n\n## Headline\n\nPlant 9999 is not in the data. %s is open.\n" % AT_RISK
        self.assertNotIn("absence_claims", {f["invariant"] for f in verify(text, state, self.box.data)["failures"]})

    def test_a_plan_the_tools_never_produced_is_rejected_as_ungrounded_and_missing_sections_are_too(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        full = to_markdown(build(Agent(self.box).run("q"), self.box))
        failed = {f["invariant"] for f in verify(full, state, self.box.data)["failures"]}
        self.assertIn("grounded_numbers", failed)          # the 160 EA transfer was never computed in this run
        self.assertIn("unrun_sections", failed)           # the plan's sections have no tool result behind them

    def test_a_plan_only_briefing_needs_the_plan_sections_and_not_the_shortfall_sections(self):
        state = self.run_tools(("plan_resolution", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        for name in ("Recommended resolution", "Fallback", "Ruled out", "Evidence"):
            self.assertIn("### %s" % name, markdown)
        self.assertNotIn("### Shortfall", markdown)
        self.assertEqual(verify(markdown, state, self.box.data)["failures"], [])
        without = markdown.replace("### Fallback", "### Something else")
        self.assertIn("case_sections", {f["invariant"] for f in verify(without, state, self.box.data)["failures"]})

    def test_the_recommendation_may_name_only_sources_the_checked_plan_uses(self):
        state = self.run_tools(("plan_resolution", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        self.assertNotIn("plan_matches", {f["invariant"] for f in verify(markdown, state, self.box.data)["failures"]})
        wrong = markdown.replace("### Fallback", "Instead, order 200 EA from V-2003 (Adriatic Castings d.o.o.), the cheapest.\n\n### Fallback", 1)
        failures = verify(wrong, state, self.box.data)["failures"]
        self.assertTrue(any(f["invariant"] == "plan_matches" and "V-2003" in f["detail"] for f in failures), failures)
        ruled_out_section = markdown.count("V-2003")            # the same source in 'Ruled out' is fine
        self.assertGreaterEqual(ruled_out_section, 1)

    def test_a_severity_that_contradicts_the_facts_is_rejected(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        self.assertNotIn("verdicts", {f["invariant"] for f in verify(markdown, state, self.box.data)["failures"]})
        lower = markdown.replace("at Frankfurt Assembly (critical)", "at Frankfurt Assembly (watch)", 1)
        self.assertNotEqual(lower, markdown)
        failures = verify(lower, state, self.box.data)["failures"]
        self.assertTrue(any(f["invariant"] == "verdicts" and "called watch" in f["detail"] and "critical" in f["detail"] for f in failures), failures)

    def test_a_quiet_material_plant_may_not_be_raised_as_a_case(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        raised = markdown.replace("## Assumptions", "## MP-1020-8891: Bearing Housing, Cast at Leipzig Distribution (watch)\n\nStock is low.\n\n## Assumptions", 1)
        failures = verify(raised, state, self.box.data)["failures"]
        self.assertTrue(any(f["invariant"] == "verdicts" and "MP-1020-8891" in f["detail"] and "no signal" in f["detail"] for f in failures), failures)

    def test_the_message_for_a_quiet_material_plant_with_its_own_section_says_where_it_belongs(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        raised = markdown.replace("## Assumptions", "## MP-1010-8892: Drive Shaft, Forged at Frankfurt Assembly (quiet)\n\nNothing to raise.\n\n## Assumptions", 1)
        detail = next(f["detail"] for f in verify(raised, state, self.box.data)["failures"] if f["invariant"] == "verdicts")
        self.assertIn("MP-1010-8892 has a case section labelled quiet", detail)
        self.assertIn("belongs under Healthy material-plants", detail)

    def test_an_open_case_may_not_be_listed_as_healthy(self):
        state = self.run_tools(("assess_risk", {"material_plant_id": AT_RISK}))
        markdown = to_markdown(build(state, self.box))
        listed = markdown + "- MP-1010-8891 (Frankfurt Assembly, Bearing Housing, Cast) is quiet.\n"
        failures = verify(listed, state, self.box.data)["failures"]
        self.assertTrue(any(f["invariant"] == "verdicts" and "healthy" in f["detail"] for f in failures), failures)

    def test_a_lookup_only_run_still_lists_every_open_case_and_nothing_is_required_of_it(self):
        state = self.run_tools(("explore", {"object_type": "MaterialPlant", "field": "material_plant_id", "value": AT_RISK, "follow": ["hasApprovedVendors"]}))
        markdown = to_markdown(build(state, self.box))
        self.assertIn("## Also needs attention", markdown)
        self.assertNotIn("### Shortfall", markdown)
        self.assertEqual(verify(markdown, state, self.box.data)["failures"], [])
        without = markdown.split("## Also needs attention")[0].replace(AT_RISK, "that material-plant")
        self.assertIn("open_cases", {f["invariant"] for f in verify(without + "\n## Headline", state, self.box.data)["failures"]})

    def test_vendor_rates_from_the_scan_are_grounded_for_a_reliability_answer(self):
        state = self.run_tools(("scan_plants", {}))
        text = ("# Procurement risk briefing\n\n## Headline\n\nV-2003 (81%) and V-2004 (90%) are at or below the 90% bar, "
                "as are V-2001 (72%) and V-2005 (88%).\n\n## Also needs attention\n\n- " + AT_RISK + " is open.\n")
        failed = {f["invariant"] for f in verify(text, state, self.box.data)["failures"]}
        self.assertNotIn("grounded_numbers", failed)
        self.assertNotIn("grounded_ids", failed)

    def test_a_model_sentence_built_from_a_lookup_is_grounded_and_an_invented_vendor_is_not(self):
        state = self.run_tools(("explore", {"object_type": "MaterialPlant", "field": "material_plant_id", "value": AT_RISK, "follow": ["hasApprovedVendors"]}))
        base = to_markdown(build(state, self.box))
        good = base + "\nV-2001, V-2002 and V-2003 are approved for MP-1010-8891."
        bad = base + "\nV-2999 is approved for MP-1010-8891."
        self.assertEqual(verify(good, state, self.box.data)["failures"], [])
        self.assertEqual({f["invariant"] for f in verify(bad, state, self.box.data)["failures"]}, {"grounded_ids"})


class AcceptTests(VerifierTestCase):
    def test_true_figures_in_their_usual_forms_pass(self):
        for extra in ("The vendor is on time 94% of the time.", "The bar is 90%.", "Peak shortfall 200 EA.", "Stock 0.72 of orders.",
                      "Recorded 2026-09-01T07:45:00Z, that is 2026-09-01 at 07:45.", "1. A numbered point with no figure.", "  2) Another.",
                      "Safety stock 150 EA and 350 EA in total."):
            self.assertEqual(self.failed(self.markdown + "\n" + extra), set(), extra)

    def test_numbers_are_read_the_way_people_write_them(self):
        self.assertEqual(numbers_in("1,200 units and 3.5 days and 7%"), [(1200.0, False), (3.5, False), (7.0, True)])
        self.assertEqual(numbers_in("PDOC-4500001234-10 at 2026-09-01T07:45:00Z, 07:45"), [])
        self.assertEqual(numbers_in("1. First\n2) Second\n- 3. Third"), [])
        self.assertEqual(numbers_in("200."), [(200.0, False)])


class RejectTests(VerifierTestCase):
    def test_a_changed_number(self):
        self.assertIn("grounded_numbers", self.failed(self.change("Peak shortfall: 200 EA", "Peak shortfall: 201 EA")))

    def test_a_percentage_that_is_not_a_rate_in_the_evidence(self):
        self.assertIn("grounded_numbers", self.failed(self.markdown + "\nOn time 95% of the time."))

    def test_an_invented_figure_in_a_sentence(self):
        self.assertIn("grounded_numbers", self.failed(self.markdown + "\nAbout 17 pallets are affected."))

    def test_a_changed_or_invented_id(self):
        self.assertIn("grounded_ids", self.failed(self.change("V-2002", "V-2009")))
        self.assertIn("grounded_ids", self.failed(self.markdown + "\nAlso see PDOC-4500009999-10."))

    def test_an_id_the_data_holds_but_no_tool_returned(self):
        evidence = Evidence([s["result"] for s in self.state["steps"] if "result" in s], self.state["question"])
        missing = sorted(i for i in self.box.data.all_ids() - evidence.ids if i.startswith(("V-", "MREQ-", "PDOC-")))
        self.assertTrue(missing, "the sample has ids no tool result mentions")
        self.assertIn("grounded_ids", self.failed(self.markdown + "\nAlso %s is relevant." % missing[0]))

    def test_a_changed_date_or_time(self):
        self.assertIn("grounded_dates", self.failed(self.change("2026-09-13", "2026-09-14")))
        self.assertIn("grounded_dates", self.failed(self.change("07:45:00Z", "08:45:00Z")))

    def test_internal_codes_in_prose(self):
        for code in ("signal S1", "condition Q3", "rule BR-05", "assumption A10", "policy P2"):
            self.assertIn("no_codes", self.failed(self.markdown + "\nThis is because of %s." % code), code)

    def test_a_missing_headline(self):
        self.assertIn("headline", self.failed(self.change("## Headline", "## Summary")))

    def test_an_open_case_left_out(self):
        self.assertIn("open_cases", self.failed("# Procurement risk briefing\n\n## Headline\n\nAll is well.\n"))

    def test_a_case_section_left_out(self):
        for name in ("Shortfall", "Why it happened", "Recommended resolution", "Fallback", "Ruled out", "Evidence"):
            self.assertIn("case_sections", self.failed(self.change("### %s" % name, "### Other")), name)

    def test_an_investigated_case_without_a_section_of_its_own(self):
        text = "\n".join(l for l in self.markdown.splitlines() if not l.startswith("## MP-1010-8891"))
        self.assertIn("case_sections", self.failed(text))

    def test_a_source_not_next_to_its_quantity(self):
        self.assertIn("plan_sources", self.failed(self.change("1. Transfer 160 EA from MP-1020-8891", "1. Transfer from MP-1020-8891")))

    def test_a_quantity_elsewhere_on_the_line_does_not_count(self):
        """The right number appears on the line, but not in the sentence that names the source."""
        text = self.change("1. Transfer 160 EA from MP-1020-8891", "1. Transfer 150 EA from MP-1020-8891")
        self.assertIn("plan_sources", self.failed(text))

    def test_a_supplier_without_its_arrival_date(self):
        text = "\n".join(l.replace("2026-09-13", "2026-09-15") if l.startswith("2. Order 40 EA") else l for l in self.markdown.splitlines())
        self.assertIn("plan_sources", self.failed(text))

    def test_a_source_missing_from_the_fallback(self):
        text = "\n".join(l.replace("V-2002", "the supplier") if l.startswith("1. Order 200 EA") else l for l in self.markdown.splitlines())
        self.assertIn("plan_sources", self.failed(text))

    def test_the_verifier_reports_each_problem_once_and_does_not_change_the_text(self):
        text = self.markdown + "\nAbout 17 and 17 pallets."
        before = text
        result = self.check(text)
        self.assertEqual(text, before)
        self.assertEqual([f["detail"] for f in result["failures"]].count("17 is not in any tool result"), 1)


class UnknownReferenceTests(VerifierTestCase):
    def state_for(self, question):
        return Agent(self.box).run(question)

    def test_ids_and_plants_the_data_does_not_hold(self):
        self.assertEqual(unknown_references("Is plant 9999 at risk? What about MP-9999-0001 and V-2099, and plant 1010, MAT-8891?", self.box.data),
                         ["plant 9999", "MP-9999-0001", "V-2099"])
        self.assertEqual(unknown_references("", self.box.data), [])
        self.assertEqual(unknown_references("What does safety stock mean?", self.box.data), [])

    def test_the_briefing_must_say_an_unknown_id_is_not_in_the_data(self):
        state = self.state_for("Is plant 9999 at risk?")
        self.assertIn("unknown_ids", {f["invariant"] for f in verify(self.markdown, state, self.box.data)["failures"]})
        good = self.markdown.replace("## Headline\n", "## Headline\n\nPlant 9999 is not in the data; the answer covers what exists.\n")
        self.assertNotIn("unknown_ids", {f["invariant"] for f in verify(good, state, self.box.data)["failures"]})

    def test_the_statement_must_be_on_the_same_line_as_the_id(self):
        state = self.state_for("Is plant 9999 at risk?")
        split = self.markdown.replace("## Headline\n", "## Headline\n\nPlant 9999 was looked at.\nSomething is not in the data.\n")
        self.assertIn("unknown_ids", {f["invariant"] for f in verify(split, state, self.box.data)["failures"]})

    def test_numbers_the_question_gives_may_be_repeated(self):
        state = self.state_for("Is 4242 units too many?")
        self.assertNotIn("grounded_numbers", {f["invariant"] for f in verify(self.markdown + "\nYou asked about 4242 units.", state, self.box.data)["failures"]})


class EvidenceTests(unittest.TestCase):
    def test_numbers_inside_tool_strings_count_as_evidence(self):
        evidence = Evidence([{"caption": "on hand 120 + inbound 400", "rate": 0.94}], "")
        for value, percent in ((120.0, False), (400.0, False), (0.94, False), (94.0, True)):
            self.assertTrue(evidence.has_number(value, percent), value)
        self.assertFalse(evidence.has_number(94.0, False))
        self.assertFalse(evidence.has_number(121.0, False))

    def test_a_signed_value_may_be_written_as_a_magnitude_but_not_as_another_number(self):
        evidence = Evidence([{"slack_days": -23, "balance": -60}], "")
        self.assertTrue(evidence.has_number(23.0, False))            # "23 days after the first uncovered date"
        self.assertTrue(evidence.has_number(60.0, False))
        self.assertFalse(evidence.has_number(24.0, False))

    def test_a_label_that_numbers_a_bullet_is_not_read_as_a_figure_but_a_figure_in_the_sentence_is(self):
        from app.verifier import numbers_in
        self.assertEqual(numbers_in("- Source 2, alternate supplier V-2003, 40 EA"), [(40.0, False)])
        self.assertEqual(numbers_in("- Step 1: transfer 160 EA"), [(160.0, False)])
        self.assertEqual(numbers_in("The plan uses Source 2 units"), [(2.0, False)])      # only a label at the start of a bullet is skipped


if __name__ == "__main__":
    unittest.main()

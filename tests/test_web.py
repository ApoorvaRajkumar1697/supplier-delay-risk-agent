"""The web page: every figure on it comes from the tool results, the same facts reach the page, the terminal and the briefing, and the
layout holds the pieces the design names. The page contains no logic, so these tests check what it shows, not how."""
import html
import json
import os
import re
import threading
import unittest
import urllib.request
from http.server import HTTPServer
from unittest import mock

from app import page as web
from app import web as server
from app.pipeline import answer, document, terminal
from app.tools import Toolbox
from app.verifier import ID, NUMBER, DATETIME, Evidence
from test_agent import AT_RISK, PLAN, ScriptedModel, call, text, turn
from test_detection import Scenario, records

TAGS = re.compile(r"<[^>]+>")
QUESTION = "Give me the full briefing."      # nothing the matcher recognises, so offline the fixed rule assesses and plans every open case


def visible(markup):
    return re.sub(r"\s+", " ", html.unescape(TAGS.sub(" ", markup.replace("<wbr>", ""))))      # <wbr> is a line-break hint, not text


def run(question=QUESTION, box=None, client=None):
    return answer(question, box or Toolbox(), client)


def scripted(*turns):
    """A scripted model: these planner turns, then two replies for the narrator and its one repair."""
    return ScriptedModel(*turns, turn(text("x")), turn(text("x")))


def results_of(result):
    return [s["result"] for s in result["state"]["steps"] if "result" in s]


MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
DATEWORD = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*(?: (\d{4}))?\b")


def check_figures(testcase, shown, result):
    """Every number, date and id on the page is in the tool results (or the question)."""
    evidence = Evidence(results_of(result), result["question"])
    evidence.numbers |= {abs(x) for x in evidence.numbers}            # the page writes a negative balance with its own minus sign
    iso = set(DATETIME.findall(json.dumps(results_of(result))))
    for day, month, year in DATEWORD.findall(shown):
        ok = any(d[5:7] == "%02d" % MONTHS[month] and int(d[8:10]) == int(day) and (not year or d[:4] == year) for d in iso)
        testcase.assertTrue(ok, "date %s %s %s is not in the tool results" % (day, month, year))
    for token in set(ID.findall(shown)):
        testcase.assertIn(token, evidence.ids, "id %s is not in the tool results" % token)
    rest = DATEWORD.sub(" ", ID.sub(" ", DATETIME.sub(" ", shown)))
    rest = re.sub(r"\b(?:Option|Step) \d+", " ", rest)
    rest = re.sub(r"\b(?:All|Critical|Watch|Quiet) \d+\b", " ", rest)
    for whole, fraction, percent in NUMBER.findall(rest):
        value = round(float(whole.replace(",", "") + (fraction or "")), 6)
        known = value in evidence.numbers or abs(value) in evidence.numbers or (percent and round(value / 100, 6) in evidence.numbers)
        testcase.assertTrue(known, "number %s%s%s is not in the tool results" % (whole, fraction, percent))


class CaseCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run()
        cls.cards = web.render_state(cls.result)
        cls.text = visible(cls.cards)

    def test_the_critical_case_shows_what_the_hand_values_say(self):
        for expected in ("Critical shortage detected at Plant 1010 (Frankfurt Assembly)", "Action required", "200 EA", "16 Sep",
                         "Covered again 25 Sep", "Uncovered committed demand (worst point)",
                         "Production order MREQ-7001 · 16 Sep · High priority", "Firm sales order MREQ-7002 · 18 Sep · High priority",
                         "balance −60", "balance −200", "Inbound PDOC-4500001234-10 (Rheinmetall Components GmbH) · 25 Sep",
                         "Rheinmetall Components GmbH (V-2001) moved PDOC-4500001234-10 from 11 Sep to 25 Sep (EVT-0006). Reason given: Vendor capacity constraint. Its on-time rate is 72%",
                         "Not counted, forecast and not committed demand: MREQ-7003 (60 EA, 30 Sep)",
                         "Step 1: Transfer 160 EA from Leipzig Distribution (MP-1020-8891)",
                         "Step 2: Order 40 EA from Bavaria Precision Parts AG (V-2002)", "94% on-time delivery", "quality A",
                         "Do these together: they secure 200 EA of the 200 EA", "If that fails: order 200 EA from Bavaria Precision Parts AG (V-2002)",
                         "Cross-plant: counting its own forecast demand it can spare 160 EA, not the 200 EA it would show without it",
                         "Step 1: 160 EA Transfer from Leipzig Distribution (MP-1020-8891)", "Step 2: 40 EA; Fallback: 200 EA Order from Bavaria Precision Parts AG (V-2002)",
                         "Not used Rheinmetall Components GmbH (V-2001)", "Not used Adriatic Castings d.o.o. (V-2003)", "Option score (0 to 1",
                         "Transfer from Leipzig Distribution (MP-1020-8891) 1.00 0.80 1.00 0.50 0.50 0.82",
                         "A transfer scores 1.00 on reliability, an assumption to confirm",
                         "Order from Bavaria Precision Parts AG (V-2002) 0.67 1.00 0.94 0.25 0.50 0.73"):
            self.assertIn(expected, self.text)

    def test_the_tiles_are_the_four_figures_that_are_not_stated_anywhere_else(self):
        tiles = [(k, TAGS.sub("", v)) for k, v in re.findall(r'<div class="tile"><div class="k">(.*?)</div><div class="v[^"]*">(.*?)</div>', self.cards)]
        self.assertEqual(tiles, [("Shortfall", "200 EA"), ("First shortage", "16 Sep"), ("Delivery delay", "14 days"), ("Covered again", "25 Sep")])
        self.assertIn("in 12 days", self.text)                                      # the days until the shortage sit under the date, not in a tile of their own

    def test_the_decision_comes_before_the_evidence_and_the_options(self):
        order = ["Recommended resolution", "Step 1: Transfer 160 EA", "If that fails", "Evidence and calculation",
                 "Why this plan", "How the scores are made, and the customer's order", "Preferred resolution order (roughly)", "Option score (0 to 1"]
        positions = [self.text.index(x) for x in order]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(self.text.count("Step 1: Transfer 160 EA"), 1)             # each fact once

    def test_the_preferred_order_is_in_the_interview_wording_with_what_the_plan_did(self):
        order = self.text[self.text.index("Preferred resolution order (roughly)"):self.text.index("Option score (0 to 1")]
        wording = ["Stock transfer from a plant with genuine surplus — never dropping the sending plant below its own safety stock",
                   "Expedite via an alternate, already-approved, reliable supplier (strong on-time record + top quality tier) for whatever the transfer can't cover",
                   "Partial/split coverage of the urgent piece",
                   "Expedite with the incumbent only as a last resort, because their reliability is poor"]
        positions = [order.index(w) for w in wording]
        self.assertEqual(positions, sorted(positions))
        for status in ("Used 160 EA from Leipzig Distribution", "Used 40 EA from Bavaria Precision Parts AG",
                       "Not needed the plan covers all committed demand", "Last resort, not used Rheinmetall Components GmbH, on-time rate 72%"):
            self.assertIn(status, order)

    def test_no_internal_code_and_no_outside_request_is_on_the_page(self):
        self.assertIsNone(re.search(r"\b(?:S[1-3]|Q[1-5]|BR-\d+|A\d{1,2}|P[1-7])\b", self.text))
        whole = web.page(QUESTION, True, self.cards, web.plant_rail(self.result), web.trust_rail(self.result), web.meta_pills(self.result))
        self.assertNotIn("http://", whole.replace("http://www.w3.org", ""))
        self.assertNotIn("https://", whole)

    def test_every_figure_on_the_page_comes_from_the_tool_results(self):
        check_figures(self, self.text, self.result)

    def test_the_same_question_gives_the_same_page(self):
        self.assertEqual(web.render_state(run()), self.cards)

    def test_the_footer_states_only_what_is_not_in_the_data_and_the_mode_is_not_repeated(self):
        self.assertIn("Not in the data: transfer lead time, transfer cost, supplier price premium, supplier capacity", self.text)
        self.assertNotIn("Briefing written by", self.text)                          # the mode, the writer and the check are in the pills and the trust panel

    def test_what_the_data_lacks_is_read_from_the_plan_not_typed_on_the_page(self):
        import copy
        plan = self.result["state"]["plans"][AT_RISK]
        self.assertEqual([x["item"] for x in plan["not_in_the_data"]][:4],
                         ["transfer lead time", "transfer cost", "supplier price premium", "supplier capacity"])
        changed = copy.deepcopy(self.result)
        for x in changed["state"]["plans"][AT_RISK]["not_in_the_data"]:
            x["item"] = {"transfer cost": "freight booking time"}.get(x["item"], x["item"])
        shown = visible(web.render_state(changed))
        self.assertIn("freight booking time", shown)
        self.assertNotIn("transfer cost", shown)
        self.assertIn("Transfer lead time and freight booking time are not in the data.", shown)
        none = copy.deepcopy(self.result)
        none["state"]["plans"][AT_RISK]["not_in_the_data"] = []
        gone = visible(web.render_state(none))
        self.assertNotIn("are not in the data", gone)
        self.assertNotIn("Confirm these before acting", gone)

    def test_the_cost_and_transfer_reliability_captions_are_read_from_the_plan(self):
        plan = self.result["state"]["plans"][AT_RISK]
        self.assertEqual(plan["scoring"]["cost_basis"], "Not in the data, so neutral.")
        shown = visible(web.render_state(self.result))
        self.assertIn("Cost: not in the data, so neutral.", shown)
        self.assertIn(plan["scoring"]["transfer_reliability_basis"], shown)

    def test_the_quiet_material_plants_are_in_the_rail_once_and_not_repeated_in_the_cards(self):
        rail = visible(web.plant_rail(self.result))
        for plant in ("MP-1010-8892", "MP-1020-7400", "MP-1030-8892"):
            self.assertEqual(rail.count(plant), 1)
            self.assertNotIn(plant, self.text)
        self.assertNotIn("Other material risks", self.text)


class OtherSituationTests(unittest.TestCase):
    def cards(self, mutate, question="q"):
        scenario = Scenario(self, mutate)
        result = run(question, scenario.box)
        return result, web.render_state(result)

    def test_a_plan_that_cannot_cover_the_need_says_how_much_stays_short(self):
        def hard(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2002":
                    r["onTimeDeliveryRate"] = 0.90
        result, cards = self.cards(hard)
        shown = visible(cards)
        self.assertIn("Partial coverage 40 EA of committed demand stay uncovered: MREQ-7002 waits", shown)
        self.assertIn("Applies 40 EA of committed demand stay uncovered", shown)
        self.assertIn("Not available no approved, reliable supplier can arrive in time", shown)
        check_figures(self, shown, result)

    def test_no_source_at_all_says_so(self):
        def none(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2002":
                    r["onTimeDeliveryRate"] = 0.5
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == "MP-1020-8891":
                    r["onHandQuantity"] = 60
        _, cards = self.cards(none)
        shown = visible(cards)
        self.assertIn("No transfer or approved reliable supplier can cover this in time", shown)
        self.assertIn("200 EA of committed demand stay uncovered: MREQ-7001, MREQ-7002", shown)
        self.assertNotIn("If that fails", shown)                      # nothing was proposed, so there is nothing to fall back from
        self.assertNotIn("Partial coverage", shown.split("Options and scores")[0])         # and no split of anything

    def test_a_watch_case_has_no_shortfall_tiles(self):
        def watch(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = 400
        result, cards = self.cards(watch)
        self.assertIn("Needs watching", cards)
        self.assertNotIn("Critical shortage detected", cards)
        self.assertNotIn('class="tile"', cards)
        check_figures(self, visible(cards), result)

    def test_when_everything_is_quiet_it_says_all_clear(self):
        def quiet(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = 500
        _, cards = self.cards(quiet)
        self.assertIn("All clear", cards)
        self.assertNotIn("Recommended resolution", cards)

    def test_a_case_the_model_did_not_investigate_is_one_line_with_a_link(self):
        result = run(client=scripted(turn(text("done"))))
        cards = web.render_state(result)
        self.assertIn("Open case elsewhere, not part of this question: Plant 1010 (Frankfurt Assembly) is critical, "
                      "committed demand is short from 16 Sep, by up to 200 EA", visible(cards))
        self.assertIn("?q=Is+plant+1010+at+risk%2C+and+why%3F", cards)
        self.assertNotIn("Recommended resolution", cards)
        self.assertNotIn("Critical shortage detected", cards)
        self.assertNotIn("Critical</span>", cards)             # the code's safety scan is a quiet line, not a risk card

    def test_a_case_the_model_scanned_for_but_did_not_investigate_is_a_card_that_names_the_peak(self):
        result = run(client=scripted(turn(call("scan_plants", {})), turn(text("done"))))
        cards = web.render_state(result)
        self.assertIn("This needs attention: Plant 1010 (Frankfurt Assembly) is critical, committed demand is short from 16 Sep, by up to 200 EA",
                      visible(cards))
        self.assertNotIn("Open case elsewhere", cards)

    def test_a_case_that_was_only_assessed_has_no_plan_and_one_that_was_only_planned_has_no_evidence(self):
        assessed = run(client=scripted(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("done"))))
        cards = web.render_state(assessed)
        self.assertIn("Evidence and calculation", cards)
        self.assertNotIn('class="decide"', cards)
        planned = run(client=scripted(turn(call("check_plan", PLAN)), turn(text("done"))))
        cards = web.render_state(planned)
        self.assertIn('class="decide"', cards)
        self.assertNotIn("Evidence and calculation", cards)
        check_figures(self, visible(cards), planned)

    def test_a_deviation_from_the_customers_order_is_shown_on_the_decision_card_and_in_the_briefing(self):
        plan = dict(PLAN, steps=[{"source_id": "V-2002", "quantity": 200}], fallback=[{"source_id": "MP-1020-8891", "quantity": 160}])
        result = run(client=scripted(turn(call("check_plan", plan)), turn(text("done"))))
        cards = visible(web.render_state(result))
        self.assertIn("Departs from the stated order", cards)
        self.assertIn("160 EA of transfer stock", cards)
        self.assertIn("Departs from the stated order: ", document(result))

    def test_a_rejected_plan_is_said_to_be_rejected_with_the_rules_reason_and_not_called_unasked(self):
        over = dict(PLAN, steps=[{"source_id": "MP-1020-8891", "quantity": 200}], fallback=[])
        result = run(client=scripted(turn(call("assess_risk", {"material_plant_id": AT_RISK}, "a"), call("check_plan", over, "b")), turn(text("done"))))
        cards = visible(web.render_state(result))
        self.assertIn("No plan was accepted", cards)
        self.assertIn("can send at most 160", cards)                  # the tool's own reason, not ours
        self.assertNotIn("No resolution was planned for this question", cards)
        self.assertNotIn('class="decide"', web.render_state(result))

    def test_a_later_accepted_plan_clears_an_earlier_rejection(self):
        over = dict(PLAN, steps=[{"source_id": "MP-1020-8891", "quantity": 200}], fallback=[])
        result = run(client=scripted(turn(call("check_plan", over, "a")), turn(call("check_plan", PLAN, "b")), turn(text("done"))))
        self.assertNotIn("No plan was accepted", web.render_state(result))

    def test_the_deviation_card_does_not_promise_a_reason_the_template_could_not_write(self):
        plan = dict(PLAN, steps=[{"source_id": "V-2002", "quantity": 200}], fallback=[{"source_id": "MP-1020-8891", "quantity": 160}])
        result = run(client=scripted(turn(call("check_plan", plan)), turn(text("done"))))
        result["narrator"] = "template"
        self.assertIn("No reason was written", visible(web.render_state(result)))
        result["narrator"] = "model"
        self.assertIn("reason is in the written briefing", visible(web.render_state(result)))

    def test_offline_says_the_question_is_not_read(self):
        self.assertIn("whatever the question", visible(web.render_state(run(client=None))))

    def test_offline_says_what_the_matcher_recognised(self):
        shown = visible(web.render_state(run("What should we do about MP-1010-8891?", client=None)))
        self.assertIn("a simple matcher recognised a question about MP-1010-8891 asking what to do", shown)
        self.assertNotIn("whatever the question", shown)

    def test_a_rule_question_offline_shows_the_rule_on_the_page(self):
        shown = visible(web.render_state(run("When does a supplier count as unreliable?", client=None)))
        self.assertIn("at or below 90% is unreliable", shown)
        self.assertIn("V-2001 Rheinmetall Components GmbH 72%", shown)

    def test_a_vendor_question_offline_shows_the_vendor_table(self):
        shown = visible(web.render_state(run("Which vendors are approved for material MAT-8891?", client=None)))
        self.assertIn("Bavaria Precision Parts AG", shown)
        self.assertNotIn("whatever the question", shown)

    def test_lookups_from_the_model_render_as_cards(self):
        model = scripted(turn(call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"}, "a"),
                                   call("find_options", {"material_plant_id": AT_RISK, "kind": "transfers"}, "b"),
                                   call("explore", {"object_type": "MaterialPlant", "field": "material_id", "value": "MAT-8891",
                                                    "follow": ["hasApprovedVendors"]}, "c"),
                                   call("get_business_context", {"topic": "horizon"}, "d")), turn(text("done")))
        result = run(client=model)
        shown = visible(web.render_state(result))
        for expected in ("Supplier check for MP-1010-8891", "Bavaria Precision Parts AG (V-2002) 94% on-time quality A expected 13 Sep Eligible",
                         "Adriatic Castings d.o.o. (V-2003)", "81% on-time quality B expected 9 Oct Not eligible", "Transfer sources for MP-1010-8891",
                         "Leipzig Distribution (MP-1020-8891) 160 EA can be sent on hand 260 EA, safety stock 60 EA",
                         "The vendors approved to supply a material-plant", "On time delivery rate", "Quality rating", "Avg lead time (days)", "5 records reached", "72%", "Context read: Assumptions and unknowns"):
            self.assertIn(expected, shown)
        check_figures(self, shown, result)

    def test_an_id_that_is_not_in_the_data_gets_its_own_badge(self):
        result = run("Is plant 9999 at risk?")
        cards = web.render_state(result)
        self.assertIn("Not in the data", cards)
        self.assertIn("Plant 9999 is not in the data", visible(cards))


    def test_an_explore_that_finds_nothing_is_a_calm_lookup_not_a_second_not_in_the_data_badge(self):
        model = scripted(turn(call("explore", {"object_type": "MaterialPlant", "field": "plant_id", "value": "9999"})), turn(text("done")))
        result = run("Is plant 9999 at risk?", client=model)
        cards = web.render_state(result)
        self.assertEqual(cards.count("Not in the data</span>"), 1)
        self.assertNotIn("No MaterialPlant record with plant_id = 9999", visible(cards))        # the answer already says it; a second banner would repeat it

    def test_a_not_found_lookup_the_answer_does_not_state_is_still_shown(self):
        model = scripted(turn(call("explore", {"object_type": "MaterialPlant", "field": "plant_id", "value": "9998"})), turn(text("done")))
        cards = web.render_state(run("Is plant 1010 at risk?", client=model))
        self.assertIn("No MaterialPlant record with plant_id = 9998", visible(cards))

    def test_a_case_beside_an_investigated_one_is_called_also_and_context_reads_are_one_line(self):
        model = scripted(turn(call("assess_risk", {"material_plant_id": "MP-1010-8892"}, "a"), call("get_business_context", {"topic": "horizon"}, "b"),
                              call("get_business_context", {"topic": "on-time bar"}, "c")), turn(text("done")))
        shown = visible(web.render_state(run(client=model)))
        self.assertIn("Also needs attention: Plant 1010", shown)
        self.assertEqual(shown.count("Context read:"), 1)

    def test_the_answer_banner_is_the_headline_of_the_checked_briefing(self):
        result = dict(run(), markdown="# Title\n\n## Headline\n\nPlant 9999 is not in the data.\n**Eight** vendors are approved.\n\n## Other\n\ntext\n")
        result["brief"] = type("B", (), {"not_in_data": ["Plant 9999 is not in the data."], "headline": ["template headline"]})()
        self.assertEqual(web.headline_lines(result), ["Eight vendors are approved."])

    def test_the_headline_falls_back_to_the_template_when_the_briefing_has_none(self):
        result = dict(run(), markdown="# Title\n")
        self.assertEqual(web.headline_lines(result), list(result["brief"].headline))


    def test_the_banner_colour_follows_only_the_cases_the_run_looked_into(self):
        nothing = run(client=scripted(turn(text("done"))))
        self.assertIn("b-grey\">Answer", web.render_state(nothing))
        self.assertNotIn("b-red\">Answer", web.render_state(nothing))
        looked = run(client=scripted(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("done"))))
        self.assertIn("b-red\">Answer", web.render_state(looked))


    def test_a_case_assessed_but_not_planned_offers_the_next_question(self):
        looked = run(client=scripted(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("done"))))
        cards = web.render_state(looked)
        self.assertIn("What should we do about %s?" % AT_RISK, visible(cards))
        planned = run(client=scripted(turn(call("check_plan", PLAN)), turn(text("done"))))
        self.assertNotIn("No resolution was planned", web.render_state(planned))

    def test_lookup_tables_show_rates_as_percentages_and_name_the_start_record_once(self):
        model = scripted(turn(call("explore", {"object_type": "MaterialPlant", "field": "material_plant_id", "value": AT_RISK,
                                              "follow": ["hasApprovedVendors"]})), turn(text("done")))
        cards = web.render_state(run(client=model))
        self.assertIn("72%", visible(cards))
        self.assertNotIn("0.72", visible(cards))
        self.assertNotIn("Reached by", cards)


class RailAndTrustTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run()

    def anchors(self, rail):
        return re.findall(r'<a class="mp[^"]*" data-st="(\w+)".*?· (MP-[\d-]+)</span></a>', rail, re.S)

    def test_the_rail_has_a_status_bar_chips_a_search_box_and_every_material_plant(self):
        rail = web.plant_rail(self.result)
        self.assertIn('role="img" aria-label="1 critical, 4 quiet of 5 material-plants"', rail)
        for chip in ("All 5", "Critical 1", "Quiet 4"):
            self.assertIn(chip, visible(rail))
        self.assertNotIn("Watch", visible(rail))                      # a tier with none is not shown
        self.assertIn('type="search"', rail)
        rows = self.anchors(rail)
        self.assertEqual([t for t, _ in rows], ["critical", "quiet", "quiet", "quiet", "quiet"])
        self.assertEqual(rows[0][1], AT_RISK)
        self.assertEqual(len({mp for _, mp in rows}), 5)

    def test_a_watch_case_adds_its_chip_and_a_third_bar_segment(self):
        def watch(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == "MP-1030-8892":
                    r["onHandQuantity"] = 10
                    r["safetyStock"] = 500
        scenario = Scenario(self, watch)
        result = run("q", scenario.box)
        rail = web.plant_rail(result)
        self.assertIn("Watch 1", visible(rail))
        self.assertEqual(len(re.findall(r'<i class="(?:red|amber|green)" style="flex:\d+">', rail)), 3)
        self.assertEqual([t for t, _ in self.anchors(rail)], ["critical", "watch", "quiet", "quiet", "quiet"])

    def test_the_material_plants_the_run_investigated_are_marked_and_each_row_asks_about_itself(self):
        rail = web.plant_rail(self.result)
        selected = re.findall(r'class="mp sel".*?· (MP-[\d-]+)</span>', rail, re.S)
        self.assertEqual(selected, [AT_RISK])
        self.assertIn("?q=Is+plant+1010+at+risk%2C+and+why%3F", rail)
        self.assertIn("?q=What+is+the+status+of+MP-1030-8892%3F", rail)
        none = web.plant_rail(run(client=scripted(turn(text("done")))))
        self.assertNotIn('class="mp sel"', none)

    def test_links_say_offline_only_when_offline_was_forced(self):
        self.assertNotIn("offline=1", web.plant_rail(self.result, False))
        self.assertIn("offline=1", web.plant_rail(self.result, True))
        self.assertEqual(web.href("Is plant 1010 at risk?"), "?q=Is+plant+1010+at+risk%3F")

    def test_a_model_step_shows_what_it_asked_then_what_it_was_sent_and_not_the_codes_verdict(self):
        model = scripted(turn(call("scan_plants", {"reason": "see every material-plant"})), turn(call("assess_risk", {"material_plant_id": AT_RISK})),
                         turn(text("done")))
        result = run(client=model)
        rail = web.trust_rail(result)
        shown = visible(rail)
        self.assertIn("Model asked: see every material-plant. Model received: definitions, material plants (5), reliability, assumptions (", shown)
        self.assertLess(shown.index("Model asked:"), shown.index("Model received:"))
        self.assertNotIn("1 open, 4 quiet", shown)                       # the code's own classification is not what the model got
        steps = [s for s in result["state"]["steps"] if s["chosen_by"] == "model"]
        for step in steps:                                               # the text kept on the step is the text that was sent
            self.assertEqual(json.loads(step["sent_to_model"]), json.loads(json.dumps(__import__("app.tools", fromlist=["x"]).model_view(
                __import__("app.tools", fromlist=["x"]).model_result(step["tool"], step["result"])))))
        sent = json.loads(steps[0]["sent_to_model"])
        self.assertNotIn("cases", sent)
        self.assertNotIn("counts", sent)
        for single in ("as of", "checked", "found", "material plant id"):      # single values are not listed as content
            self.assertNotIn(single + ",", shown.split("Model received:")[1].split("Model stopped")[0])
        from app.briefing import describe_received
        self.assertEqual(describe_received('{"found":false,"message":"x is not in the data"}'), "found, message.")
        self.assertEqual(describe_received("refused, nothing ran: repeated"), "refused, nothing ran: repeated.")

    def test_a_refused_model_call_shows_the_message_the_model_was_sent(self):
        model = scripted(turn(call("scan_plants", {})), turn(call("scan_plants", {})), turn(text("done")))
        shown = visible(web.trust_rail(run(client=model)))
        self.assertIn("Model received: refused, nothing ran: this exact call already ran; its result is above", shown)

    def test_steps_the_code_ran_keep_their_lines_in_the_order_asked_then_answered(self):
        shown = visible(web.trust_rail(self.result))
        self.assertNotIn("Model received:", shown)
        self.assertLess(shown.index("Fixed rule asked: an open case that had not been assessed."), shown.index("Code answered: MP-1010-8891: critical"))

    def test_the_trust_rail_names_each_step_who_chose_it_and_what_it_found(self):
        trust = visible(web.trust_rail(self.result))
        for expected in ("Template wrote the briefing", "all 13 checks passed", "scan_plants()", "assess_risk('MP-1010-8891')",
                         "plan_resolution('MP-1010-8891')", "Code ran it first:", "Fixed rule", "Fixed rule asked: an open case that had not been assessed.",
                         "Code answered: checked 5 material-plants: 1 open, 4 quiet."):
            self.assertIn(expected, trust)
        self.assertEqual(trust.count("Code answered:"), 3)
        for gone in ("Built the page", "Question received"):
            self.assertNotIn(gone, trust)

    def test_the_trace_names_the_model_steps_even_when_no_tool_was_called(self):
        result = run(client=scripted(turn(text("The scan already answers this."))))
        trust = visible(web.trust_rail(result))
        self.assertIn("Model stopped: enough evidence", trust)
        self.assertIn("It said: The scan already answers this.", trust)
        self.assertEqual(trust.count("Code answered:"), 1)      # the scan only
        quiet = visible(web.trust_rail(run(client=scripted(turn(text(""))))))
        self.assertIn("It said: no reason given.", quiet)

    def test_the_right_rail_is_only_the_steps_and_the_check_and_notes_are_in_the_full_briefing(self):
        trust = visible(web.trust_rail(self.result))
        self.assertIn("How the agent got here", trust)
        for gone in ("Figures checked", "Wording not checked", "Fallbacks and repairs", "Check failed"):
            self.assertNotIn(gone, trust)
        self.assertEqual(web.trust_rail(self.result).count('class="box"'), 1)
        _, body = server.run_parts(QUESTION, True)
        self.assertIn("Briefing check: passed all 13 checks", visible(body))
        down = run(client=scripted(turn(text(""))))
        self.assertNotIn("Fallbacks and repairs", visible(web.trust_rail(down)))

    def test_a_model_run_shows_the_model_as_the_one_who_chose(self):
        model = scripted(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("done")))
        result = run(client=model)
        trust = visible(web.trust_rail(result))
        self.assertIn("Model · script-1", trust)
        self.assertIn("Model asked:", trust)
        self.assertEqual(web.model_state(result), "live")
        self.assertIn("Live model", visible(web.meta_pills(result)))

    def test_the_pill_tells_offline_live_and_a_failed_model_apart(self):
        self.assertEqual(web.model_state(self.result), "offline")
        self.assertIn("Offline: no model", visible(web.meta_pills(self.result)))
        self.assertIn("Data as of 4 September 2026", visible(web.meta_pills(self.result)))
        from app.llm import LLMError
        down = LLMError("down", "http")
        failed = run(client=ScriptedModel(down, down, down, down))
        self.assertEqual(web.model_state(failed), "failed")
        pill = visible(web.meta_pills(failed))
        self.assertIn("Model call failed: fallback used", pill)
        self.assertNotIn("Live model", pill)
        self.assertIn("Template wrote the briefing", visible(web.trust_rail(failed)))

    def test_a_failed_check_is_shown_not_hidden(self):
        broken = dict(self.result, verification={"ok": False, "failures": [], "checked": []})
        self.assertIn("did not pass the check", visible(web.render_state(broken)))


class SavedDocumentTests(unittest.TestCase):
    """What the saved document tells a reader about the run, all read from the run."""

    def test_a_model_run_states_the_context_the_budget_and_what_the_check_covers(self):
        model = scripted(turn(call("scan_plants", {})), turn(call("get_business_context", {"topic": "supplier reliability"})), turn(text("done")))
        result = run(client=model)
        saved = document(result)
        for expected in ("the planner was given glossary.md, business_rules.yaml, risk_signals.yaml, agent_guide.md",
                         "the writer was given briefing_guide.md", "fetched by topic during the run: objects/Vendor.md",
                         "2 of 10 tool steps used", "Tokens, planner: 300 in, 30 out; writer: 200 in, 20 out", "Ended by: model finished"):
            self.assertIn(expected, saved)
        checked = result["verification"]["checked"]
        self.assertEqual(len(checked), 13)
        self.assertIn("The 13 checks prove", saved)
        self.assertIn("they do not judge how a sentence reads", saved)

    def test_an_offline_run_says_no_model_was_called_and_names_no_context_or_tokens(self):
        saved = document(run())
        self.assertIn("3 of 10 tool steps used; no model was called. Ended by: fixed rule (offline).", saved)
        self.assertNotIn("Tokens", saved)
        self.assertNotIn("the planner was given", saved)

    def test_the_scores_line_gives_the_weights_and_each_sources_axes_from_the_plan(self):
        result = run()
        plan = result["state"]["plans"][AT_RISK]
        line = [x for x in document(result).splitlines() if x.startswith("Scores (")][0]
        for key, weight in plan["scoring"]["weights"].items():
            self.assertIn("%s %g" % (key.replace("_", " "), weight), line)
        for row in plan["option_scores"]:
            self.assertIn("%s %s (" % (row["source_id"], row["total"]), line)
            for key, value in row["axes"].items():
                self.assertIn("%s %g" % (key.replace("_", " "), value), line)

    def test_the_audit_trail_shows_the_scores_of_the_step_that_planned_and_the_rail_lines_are_unchanged(self):
        from app.briefing import audit_trail, flow
        result = run()
        steps = [st for st in flow(result) if st.get("scores")]
        self.assertTrue(steps)
        self.assertTrue(all(st["scores"].startswith("Scores (") for st in steps))
        self.assertTrue(all(label != "Scores" for st in steps for label, _ in st["lines"]))
        self.assertTrue(any("Scores (" in line for line in audit_trail(result)))


class PageAndServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run()

    def test_the_page_has_the_three_columns_and_escapes_the_question(self):
        out = web.page("a<b", False, web.render_state(self.result), web.plant_rail(self.result), web.trust_rail(self.result), web.meta_pills(self.result))
        for cls in ('class="left"', 'class="main"', 'class="right"', 'class="bar"'):
            self.assertIn(cls, out)
        self.assertIn('value="a&lt;b"', out)
        self.assertEqual(out.count("<h1"), 1)
        empty = web.page("", False, "")
        self.assertIn("Ask about delivery-date risk", empty)
        self.assertNotIn('class="left"', empty)
        self.assertIn("<script>alert(1)</script>".replace("<", "&lt;").replace(">", "&gt;"), web.page("<script>alert(1)</script>", True, ""))
        self.assertNotIn("<script>alert(1)</script>", web.page("<script>alert(1)</script>", True, ""))

    def test_the_full_briefing_is_formatted_not_raw_markdown_and_holds_the_audit_trail(self):
        _, body = server.run_parts(QUESTION, True)
        section = body[body.index("<details>"):]
        shown = visible(section)
        for raw in ("## ", "### ", "**", "|---|"):
            self.assertNotIn(raw, shown)
        self.assertIn("How this was produced", shown)
        self.assertIn("assess_risk", shown)
        flat = re.sub(r"\s+", "", shown)
        for line in document(self.result).split("\n"):
            plain = re.sub(r"\s+", "", line.replace("**", "").replace("`", "").replace("#", "").replace("|", "").strip(" -"))
            if plain and set(plain) != {"-"}:
                self.assertIn(plain, flat, line)

    def test_nothing_from_a_draft_can_inject_html(self):
        out = web.md_to_html("<script>alert(1)</script> **b** `<img src=x onerror=1>`\n| <b>h</b> |\n|---|\n| <i>c</i> |")
        for bad in ("<script", "<img", "<i>", "<b>h"):
            self.assertNotIn(bad, out)
        self.assertIn("<b>b</b>", out)

    def test_the_page_and_the_terminal_say_the_same_things(self):
        shown, console = visible(web.render_state(self.result)), terminal(self.result)
        for fact in ("200 EA", "MP-1020-8891", "V-2002", "MREQ-7001"):
            self.assertIn(fact, shown)
            self.assertIn(fact, console)

    def test_the_server_answers_the_default_question_a_given_one_and_nothing_for_other_paths(self):
        httpd = HTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
        base = "http://127.0.0.1:%d" % httpd.server_port

        def get(path):
            with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
                try:
                    with urllib.request.urlopen(base + path, timeout=60) as response:
                        return response.status, response.read().decode("utf-8")
                except urllib.error.HTTPError as error:
                    return error.code, ""
        status, body = get("/")
        self.assertEqual(status, 200)
        self.assertIn("Critical shortage detected at Plant 1010", body)
        self.assertIn("Offline: no model", body)
        self.assertIn("Code version", body)
        status, body = get("/?q=Which+vendors+are+approved+for+MAT-8891%3F&offline=1")
        self.assertIn("Which vendors are approved for MAT-8891?", html.unescape(body))
        status, body = get("/?q=")
        self.assertEqual(status, 200)
        self.assertIn("Ask about delivery-date risk", body)
        self.assertNotIn("Critical shortage detected", body)
        self.assertEqual(get("/favicon.ico")[0], 404)

    def test_a_taken_port_gives_a_plain_message(self):
        busy = HTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(busy.server_close)
        import io
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = server.main(["--port", str(busy.server_port)])
        self.assertEqual(code, 1)
        self.assertIn("Could not start on port", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_a_setup_problem_is_shown_on_the_page_not_as_a_crash(self):
        with mock.patch.object(server, "Toolbox", side_effect=OSError("a context file is missing")):
            httpd = HTTPServer(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
            with urllib.request.urlopen("http://127.0.0.1:%d/" % httpd.server_port, timeout=30) as response:
                body = response.read().decode("utf-8")
        self.assertIn("Could not run the agent: a context file is missing", body)
        self.assertNotIn("Traceback", body)


class GeneratedPageTests(unittest.TestCase):
    def test_the_page_shows_only_grounded_figures_on_every_generated_dataset(self):
        import tempfile
        from pathlib import Path
        from app.context import ContextStore
        from app.data import Dataset
        from test_generated import SEEDS, mutated
        for seed in SEEDS:
            folder = tempfile.mkdtemp()
            self.addCleanup(__import__("shutil").rmtree, folder, True)
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(mutated(seed)), encoding="utf-8")
            box = Toolbox(Dataset(path), ContextStore())
            self.addCleanup(box.close)
            result = answer(QUESTION, box, None)
            shown = visible(web.render_state(result))
            check_figures(self, shown, result)
            self.assertNotIn("Traceback", shown)
            web.plant_rail(result)
            web.trust_rail(result)


if __name__ == "__main__":
    unittest.main()

"""Tests for resolution: spare stock, supplier eligibility, allocation, plan, fallback, scoring and the three model-facing tools.

Part 1 compares the code with values worked out by hand from the records (the arithmetic is in the comments). Part 2 builds small
datasets by hand so the logic is not fitted to the sample. Part 3 states properties that must hold for any data.
"""
import unittest

from app.projection import project
from app.resolution import NOT_IN_DATA, resolve, spare_stock
from app.tools import ToolError, Toolbox, model_result, model_view
from test_detection import AT_RISK, Scenario, by_id, records

SENDER = "MP-1020-8891"

# Spare stock = lowest point of the sender's own balance (own demand incl. forecast, own inbound not counted) - safety stock.
#   MP-1020-8891  on hand 260, safety 60, forecast 40 on 09-28, own inbound 100 on 10-02:  lowest 260-40 = 220  -> 160
#                 forecast ignored: 260 - 60 = 200;  own inbound counted: lowest still 220 (it arrives after the forecast) -> 160
#   MP-1010-8892  on hand 540, safety 120, committed 200 on 09-20, forecast 90 on 10-05:   lowest 540-200-90 = 250 -> 130
#                 forecast ignored: 340 - 120 = 220
#   MP-1030-8892  on hand 300, safety 100, committed 120 on 09-22:                          lowest 180 -> 80
#   MP-1020-7400  on hand 900, safety 200, forecast 250 on 09-25, own inbound 500 on 09-19: lowest 900-250 = 650 -> 450 (own inbound
#                 not counted); forecast ignored: no demand, lowest 900 -> 700; own inbound counted: 900, 1400, 1150, lowest 900 -> 700
#   MP-1010-8891  lowest -200 -> below zero spare, so 0
SPARE = {
    "MP-1020-8891": (160, 200, 160), "MP-1010-8892": (130, 220, 130), "MP-1030-8892": (80, 80, 80),
    "MP-1020-7400": (450, 700, 700), "MP-1010-8891": (0, 0, 0)}
# Need (target A) 200, first uncovered date 2026-09-16, 12 days after the as-of date 2026-09-04.
# Suppliers approved for MP-1010-8891: V-2001 (incumbent; on-time 0.72 not above 0.90; lead 21 days -> arrives 09-25, after 09-16),
#   V-2002 (0.94, A, lead 9 -> arrives 09-13, slack 3 days: eligible), V-2003 (0.81, B, lead 35 -> arrives 10-09: fails all three).
# Plan in the customer's order: transfer min(160, 200) = 160 from MP-1020-8891, then the remaining 40 from V-2002.
# Balance after the plan: 09-04 120 | 09-13 +40 = 160 | 09-16 +160 -180 = 140 | 09-18 -140 = 0 | 09-25 +400 = 400
#   lowest 0 on 09-18; safety stock 150 is not held; 150 - 0 = 150 more would hold it.
# Fallback (the transfer left out): V-2002 alone, 200, arriving 09-13.
# Scores (weights 0.30, 0.25, 0.20, 0.15, 0.10; neutral 0.5):
#   transfer  preference 1, coverage 160/200 = 0.8, reliability .5, slack .5, cost .5: .30+.20+.10+.075+.05 = 0.725
#   V-2002    preference 2/3, coverage 1, reliability .94, slack 3/12 = .25, cost .5: .20+.25+.188+.0375+.05 = 0.7255


class SampleDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()
        cls.out = cls.box.call("plan_resolution", {"material_plant_id": AT_RISK})
        cls.assessed = cls.box.call("assess_risk", {"material_plant_id": AT_RISK})

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def test_spare_stock_of_every_plant(self):
        for mp, (default, no_forecast, own_inbound) in SPARE.items():
            got = spare_stock(self.box.data, self.box.context, mp)["spare"]
            self.assertEqual(got, default, mp)
            self.assertEqual(spare_stock(self.box.data, self.box.context, mp, count_forecast=False)["spare"], no_forecast, mp)
            self.assertEqual(spare_stock(self.box.data, self.box.context, mp, count_own_inbound=True)["spare"], own_inbound, mp)

    def test_need_and_plan(self):
        out = self.out
        self.assertEqual((out["need"]["units"], out["need"]["must_arrive_by"]), (200, "2026-09-16"))
        steps = [(s["option"], s["source_id"], s["quantity"]) for s in out["plan"]["steps"]]
        self.assertEqual(steps, [("transfer", SENDER, 160), ("alternate_supplier", "V-2002", 40)])
        self.assertEqual((out["plan"]["units_secured"], out["plan"]["remaining_gap_units"], out["plan"]["need_closed"]), (200, 0, True))
        self.assertEqual(out["plan"]["steps"][0]["latest_lead_time_days"], 12)
        self.assertEqual(out["plan"]["steps"][0]["transfer_lead_time"], NOT_IN_DATA)
        self.assertEqual(out["plan"]["steps"][1]["expected_arrival"], "2026-09-13")
        self.assertEqual(out["plan"]["steps"][1]["slack_days"], 3)

    def test_secured_units_cover_the_requirements_in_priority_then_date_order(self):
        covered = {c["requirement_id"]: c["covered_by_plan"] for c in self.out["plan"]["coverage"]}
        self.assertEqual(covered, {"MREQ-7001": 60, "MREQ-7002": 140})

    def test_balance_after_the_plan(self):
        after = self.out["plan"]["balance_after_plan"]
        self.assertEqual((after["lowest_balance"], after["lowest_date"]), (0, "2026-09-18"))
        self.assertFalse(after["holds_safety_stock"])
        self.assertEqual(after["further_units_to_hold_safety_stock"], 150)
        # 09-04 120 and 09-16 140 and 09-18 0 are below 150; the 400 delayed units arriving on 09-25 are what restore it
        self.assertEqual(after["holds_safety_stock_from"], "2026-09-25")

    def test_the_fallback_leaves_the_first_source_out(self):
        fallback = self.out["fallback"]
        self.assertEqual(fallback["replaces_failed_source"], SENDER)
        self.assertEqual([(s["source_id"], s["quantity"]) for s in fallback["steps"]], [("V-2002", 200)])
        self.assertTrue(fallback["need_closed"])

    def test_each_supplier_says_in_words_how_many_days_before_or_after_the_first_uncovered_date_it_arrives(self):
        result = self.box.call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"})
        captions = {s["source_id"]: s["slack_caption"] for s in result["eligible"] + result["ruled_out"]}
        self.assertEqual(captions["V-2002"], "arrives 3 days before the first uncovered date 2026-09-16")
        self.assertEqual(captions["V-2001"], "arrives 9 days after the first uncovered date 2026-09-16")
        self.assertEqual(captions["V-2003"], "arrives 23 days after the first uncovered date 2026-09-16")

    def test_suppliers_ruled_out_with_their_reasons(self):
        by = {s["source_id"]: s["reasons"] for s in self.out["ruled_out"]["suppliers"]}
        self.assertEqual(set(by), {"V-2001", "V-2003"})
        self.assertEqual(len(by["V-2001"]), 3)
        self.assertEqual(len(by["V-2003"]), 3)
        self.assertTrue(any("vendor whose delivery moved" in r for r in by["V-2001"]))
        self.assertTrue(any("quality rating B" in r for r in by["V-2003"]))
        self.assertTrue(all(s["decided_by"] == "fixed rule" for s in self.out["ruled_out"]["suppliers"]))

    def test_the_incumbent_is_a_last_resort_with_no_earlier_date_in_the_data(self):
        [inc] = self.out["last_resort_incumbent"]
        self.assertEqual((inc["source_id"], inc["earlier_date"], inc["needed"]), ("V-2001", NOT_IN_DATA, False))

    def test_what_the_shortfall_would_have_been_with_the_old_date(self):
        [slip] = self.assessed["if_no_date_had_moved"]
        self.assertEqual((slip["old_date"], slip["lowest_balance_with_old_date"]), ("2026-09-11", 120))

    def test_scores_match_the_hand_values_and_are_flagged_as_a_proposal(self):
        scores = {s["source_id"]: s["total"] for s in self.out["option_scores"]}
        self.assertAlmostEqual(scores[SENDER], 0.825, delta=0.006)      # reliability 1.0 for a transfer (A25)
        self.assertAlmostEqual(scores["V-2002"], 0.7255, delta=0.006)
        self.assertEqual(self.out["scoring"]["weights_status"], "proposal")

    def test_alternative_figures_are_labelled_and_never_used(self):
        found = self.box.call("find_options", {"material_plant_id": AT_RISK, "kind": "transfers"})
        figures = found["eligible"][0]["alternative_figures"]
        self.assertEqual(figures, {"spare_ignoring_its_forecast": 200, "spare_counting_its_own_inbound": 160})
        self.assertEqual(found["eligible"][0]["available"], 160)

    def test_the_evidence_of_every_signal_reaches_the_tool_output(self):
        """The briefing can only cite what the tool returns: the three signals' evidence must be there, not just their names."""
        signals = {s["signal"]: s for s in self.assessed["assessment"]["signals"]}
        s2, s3 = signals["S2"], signals["S3"]
        self.assertEqual((s2["gap"], s2["safety_stock"], s2["lowest_balance"], s2["pre_existing"]), (350, 150, -200, True))   # on hand 120 is already below 150 today
        self.assertEqual(s2["gap_if_no_date_moved_later"], 30)   # with the old date the lowest balance is 120: 150 - 120
        self.assertEqual((s3["line_id"], s3["on_time_delivery_rate"], s3["peak_shortfall_without_line"], s3["peak_shortfall_with_line"]),
                         ("PDOC-4500001234-10", 0.72, 200, 200))
        # without the 400 line the balance ends at 120 - 320 = -200; with it the balance ends at +200: the line is what ends the shortfall
        self.assertEqual((s3["end_shortfall_without_line"], s3["end_shortfall_with_line"]), (200, 0))
        [cause] = self.assessed["assessment"]["causes"]
        self.assertEqual((cause["event_id"], cause["event_timestamp"], cause["days_later"]), ("EVT-0006", "2026-09-01T07:45:00Z", 14))
        self.assertEqual(cause["reason"], "Vendor capacity constraint")

    def test_a_quiet_material_plant_needs_no_resolution(self):
        out = self.box.call("plan_resolution", {"material_plant_id": SENDER})
        self.assertFalse(out["resolution_needed"])
        self.assertNotIn("plan", out)
        self.assertEqual(self.box.call("find_options", {"material_plant_id": SENDER, "kind": "suppliers"})["options"], None)

    def test_an_unknown_id_is_stated_as_not_in_the_data(self):
        for call in (("assess_risk", {"material_plant_id": "MP-0000-0000"}), ("plan_resolution", {"material_plant_id": "MP-0000-0000"}),
                     ("find_options", {"material_plant_id": "MP-0000-0000", "kind": "suppliers"})):
            out = self.box.call(*call)
            self.assertFalse(out["found"])
            self.assertIn("not in the data", out["message"])

    def test_assumptions_listed_match_what_the_plan_relies_on(self):
        ids = set(self.out["assumption_ids"])
        self.assertLessEqual({"A1", "A2", "A3", "A4", "A10", "A14", "A15", "A16", "A21", "A22"}, ids)
        self.assertEqual({a["id"] for a in self.out["assumptions"]}, ids)


class ToolInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def test_the_tools_and_their_schemas(self):
        names = {s["name"] for s in self.box.specs()}
        self.assertEqual(names, {"scan_plants", "assess_risk", "check_plan", "find_options", "get_business_context", "explore"})
        spec = by_id(self.box.specs(), "name", "find_options")
        self.assertEqual(spec["input_schema"]["properties"]["kind"]["enum"], ["transfers", "suppliers"])
        self.assertEqual(sorted(spec["input_schema"]["required"]), ["kind", "material_plant_id", "reason"])

    def test_bad_calls_are_refused(self):
        for name, args in (("find_options", {"material_plant_id": AT_RISK, "kind": "pigeons"}), ("find_options", {"material_plant_id": AT_RISK}),
                           ("assess_risk", {}), ("assess_risk", {"material_plant_id": AT_RISK, "question": "why"}),
                           ("plan_resolution", {}), ("explore", {}), ("explore", {"object_type": "Vendors"}),
                           ("explore", {"object_type": "Vendor", "field": "vendor_id"}), ("explore", {"object_type": "Vendor", "value": "V-2001"}),
                           ("explore", {"object_type": "Vendor", "field": "no_such_field", "value": "x"}),
                           ("explore", {"object_type": "Vendor", "follow": "hasDocuments"}), ("explore", {"object_type": "Vendor", "follow": [5]}),
                           ("explore", {"object_type": "Vendor", "follow": ["demands"]})):
            with self.assertRaises(ToolError):
                self.box.call(name, args)

    def test_assess_risk_only_detects_and_plan_resolution_only_plans(self):
        assessed = self.box.call("assess_risk", {"material_plant_id": AT_RISK})
        planned = self.box.call("plan_resolution", {"material_plant_id": AT_RISK})
        self.assertTrue(assessed["resolution_needed"])
        for key in ("plan", "fallback", "need", "ruled_out", "option_scores"):
            self.assertNotIn(key, assessed)
            self.assertIn(key, planned)
        for key in ("assessment", "if_no_date_had_moved", "rules_applied"):
            self.assertIn(key, assessed)
            self.assertNotIn(key, planned)
        self.assertEqual(assessed["assessment"]["peak_shortfall"], 200)
        self.assertEqual(planned["need"]["units"], 200)

    def test_business_context_returns_documents_for_a_topic(self):
        out = self.box.call("get_business_context", {"topic": "safety stock"})
        self.assertTrue(out["documents"])
        self.assertIn("topics_available", out)

    def test_no_whole_number_float_in_any_result(self):
        def walk(v):
            if isinstance(v, float):
                self.assertFalse(v.is_integer(), v)
            elif isinstance(v, dict):
                [walk(x) for x in v.values()]
            elif isinstance(v, list):
                [walk(x) for x in v]
        walk(self.box.call("plan_resolution", {"material_plant_id": AT_RISK}))
        walk(self.box.call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"}))


# ------------------------------------------------------------------ part 2: second scenarios made by hand
class CheckPlanTests(unittest.TestCase):
    """A plan the model proposes is validated, not chosen: hard rules reject it, a departure from the customer's order only flags it."""
    GOOD = [{"source_id": SENDER, "quantity": 160}, {"source_id": "V-2002", "quantity": 40}]
    FALLBACK = [{"source_id": "V-2002", "quantity": 200}]

    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def check(self, steps, fallback=None, mp=AT_RISK):
        arguments = {"material_plant_id": mp, "steps": steps}
        if fallback is not None:
            arguments["fallback"] = fallback
        return self.box.call("check_plan", arguments, by_model=True)

    def test_the_plan_the_order_gives_passes_with_the_same_figures_as_the_fixed_rule(self):
        out, fixed = self.check(self.GOOD, self.FALLBACK), self.box.call("plan_resolution", {"material_plant_id": AT_RISK})
        self.assertTrue(out["valid"])
        self.assertEqual((out["violations"], out["deviations"]), ([], []))
        self.assertEqual(out["plan"], fixed["plan"])
        self.assertEqual(out["fallback"], fixed["fallback"])
        self.assertEqual(out["fallback"]["replaces_failed_source"], SENDER)
        self.assertEqual(out["need"], fixed["need"])

    def test_a_transfer_above_the_senders_spare_stock_is_rejected_with_the_figure(self):
        out = self.check([{"source_id": SENDER, "quantity": 200}])         # spare is 160 (220 lowest balance - 60 safety stock)
        self.assertFalse(out["valid"])
        self.assertNotIn("plan", out)
        self.assertTrue(any("at most 160" in v and "200" in v for v in out["violations"]), out["violations"])

    def test_the_same_sender_proposed_twice_counts_together(self):
        out = self.check([{"source_id": SENDER, "quantity": 100}, {"source_id": SENDER, "quantity": 100}])
        self.assertFalse(out["valid"])

    def test_a_ruled_out_source_is_rejected_with_its_own_reasons(self):
        for source in ("V-2001", "V-2003"):
            out = self.check([{"source_id": source, "quantity": 200}])
            self.assertFalse(out["valid"])
            self.assertTrue(any(source in v and "ruled out" in v for v in out["violations"]), out["violations"])

    def test_a_source_the_data_does_not_hold_is_rejected(self):
        out = self.check([{"source_id": "V-9999", "quantity": 10}])
        self.assertFalse(out["valid"])
        self.assertTrue(any("V-9999" in v for v in out["violations"]))

    def test_more_than_the_need_is_rejected(self):
        out = self.check([{"source_id": SENDER, "quantity": 160}, {"source_id": "V-2002", "quantity": 100}])      # 260 for a need of 200
        self.assertFalse(out["valid"])
        self.assertTrue(any("260" in v and "200" in v for v in out["violations"]), out["violations"])

    def test_an_empty_plan_or_a_zero_quantity_is_rejected(self):
        self.assertFalse(self.check([])["valid"])
        self.assertFalse(self.check([{"source_id": "V-2002", "quantity": 0}])["valid"])
        self.assertFalse(self.check([{"source_id": "V-2002", "quantity": -5}])["valid"])

    def test_a_fallback_may_not_use_the_first_source_of_the_plan(self):
        out = self.check(self.GOOD, [{"source_id": SENDER, "quantity": 160}, {"source_id": "V-2002", "quantity": 40}])
        self.assertFalse(out["valid"])
        self.assertTrue(any("fallback" in v and SENDER in v for v in out["violations"]), out["violations"])

    def test_every_violation_is_reported_in_one_answer(self):
        out = self.check([{"source_id": SENDER, "quantity": 500}, {"source_id": "V-2001", "quantity": 10}])
        self.assertGreaterEqual(len(out["violations"]), 2)

    def test_a_plan_that_covers_only_part_is_valid_and_says_how_much_stays_short(self):
        out = self.check([{"source_id": SENDER, "quantity": 160}])
        self.assertTrue(out["valid"])
        self.assertEqual((out["plan"]["units_secured"], out["plan"]["remaining_gap_units"], out["plan"]["need_closed"]), (160, 40, False))
        self.assertTrue(out["plan"]["partial_split"])
        self.assertEqual(out["fallback_statement"], "no fallback was proposed")

    def test_no_fallback_while_other_sources_remain_is_flagged_and_says_so(self):
        out = self.check([{"source_id": SENDER, "quantity": 160}])
        self.assertEqual(out["fallback_statement"], "no fallback was proposed")
        self.assertEqual(len(out["deviations"]), 1)
        self.assertIn("V-2002", out["deviations"][0])

    def test_the_fallback_names_the_source_it_replaces_and_the_model_does_not_see_internal_labels(self):
        out = self.check(self.GOOD, self.FALLBACK)
        self.assertEqual(out["fallback"]["replaces_failed_source"], SENDER)
        self.assertNotIn("if_this_source_fails", out["fallback"])
        seen = model_view(out)
        self.assertNotIn("decided_by", str(seen))
        self.assertIn("decided_by", str(out))          # the code's own record keeps it

    def test_using_a_supplier_while_transfer_stock_is_spare_is_a_deviation_not_a_violation(self):
        out = self.check([{"source_id": "V-2002", "quantity": 200}], [{"source_id": SENDER, "quantity": 160}])
        self.assertTrue(out["valid"])
        self.assertEqual(len(out["deviations"]), 1)
        self.assertIn("160", out["deviations"][0])
        self.assertEqual(out["plan"]["steps"][0]["source_id"], "V-2002")
        self.assertEqual(out["plan"]["units_secured"], 200)

    def test_a_plan_in_the_customers_order_has_no_deviation(self):
        self.assertEqual(self.check([{"source_id": SENDER, "quantity": 160}], [{"source_id": "V-2002", "quantity": 200}])["deviations"], [])

    def test_a_quiet_material_plant_needs_no_plan_and_an_unknown_one_is_reported(self):
        quiet = self.check(self.GOOD, mp=SENDER)
        self.assertFalse(quiet["resolution_needed"])
        self.assertFalse(quiet["valid"])
        missing = self.check(self.GOOD, mp="MP-0000-0000")
        self.assertFalse(missing["found"])

    def test_malformed_steps_are_refused_before_anything_runs(self):
        for steps in ("V-2002", [["V-2002", 40]], [{"source_id": "V-2002"}], [{"source_id": "V-2002", "quantity": "40"}],
                      [{"source_id": "V-2002", "quantity": 40, "why": "cheap"}], [{"source_id": "V-2002", "quantity": True}]):
            with self.assertRaises(ToolError):
                self.box.call("check_plan", {"material_plant_id": AT_RISK, "steps": steps}, by_model=True)
        with self.assertRaises(ToolError):
            self.box.call("check_plan", {"material_plant_id": AT_RISK}, by_model=True)

    def test_the_model_cannot_call_the_fixed_rules_planner_but_code_can(self):
        self.assertNotIn("plan_resolution", {s["name"] for s in self.box.specs()})
        with self.assertRaises(ToolError):
            self.box.call("plan_resolution", {"material_plant_id": AT_RISK}, by_model=True)
        self.assertTrue(self.box.call("plan_resolution", {"material_plant_id": AT_RISK})["resolution_needed"])

    def test_the_schema_the_model_sees_describes_the_steps(self):
        spec = by_id(self.box.specs(), "name", "check_plan")
        steps = spec["input_schema"]["properties"]["steps"]
        self.assertEqual(steps["type"], "array")
        self.assertEqual(sorted(steps["items"]["properties"]), ["quantity", "source_id"])
        self.assertEqual(sorted(spec["input_schema"]["required"]), ["material_plant_id", "reason", "steps"])


class FactsOnlyTests(unittest.TestCase):
    """What the model reads is facts. The verdict (open or quiet, severity, whether a resolution is needed) is its own to give."""
    VERDICT_KEYS = {"severity", "cases", "quiet", "counts", "open_cases", "resolution_needed", "reasons", "signals", "signal_kinds",
                    "quiet_conditions"}

    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()
        cls.scan = model_view(model_result("scan_plants", cls.box.call("scan_plants")))
        cls.assessed = model_view(model_result("assess_risk", cls.box.call("assess_risk", {"material_plant_id": AT_RISK})))
        cls.quiet = model_view(model_result("assess_risk", cls.box.call("assess_risk", {"material_plant_id": SENDER})))

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    @staticmethod
    def keys(value):
        if isinstance(value, dict):
            return set(value) | {k for v in value.values() for k in FactsOnlyTests.keys(v)}
        if isinstance(value, list):
            return {k for v in value for k in FactsOnlyTests.keys(v)}
        return set()

    def test_no_verdict_reaches_the_model_from_the_scan_or_an_assessment(self):
        for view in (dict(self.scan, definitions=None), self.assessed, self.quiet):      # the definitions are the customer's rules, not a verdict
            self.assertEqual(self.keys(view) & self.VERDICT_KEYS, set())
        self.assertNotIn("critical", str(self.scan["material_plants"]).lower())

    def test_the_cause_is_left_for_the_model_to_work_out_from_the_moved_dates(self):
        self.assertNotIn("causes", self.keys(self.assessed))
        self.assertNotIn("if_no_date_had_moved", self.assessed)
        moved = self.assessed["facts"]["delivery_dates_moved_later"][0]
        self.assertEqual((moved["event_id"], moved["old_date"], moved["new_date"]), ("EVT-0006", "2026-09-11", "2026-09-25"))
        self.assertIn("lowest balance 120", moved["lowest_balance_with_old_date_working"])       # the working travels with the fact
        full = self.box.call("assess_risk", {"material_plant_id": AT_RISK})
        self.assertTrue(full["assessment"]["causes"])                                              # the page still has the code's own reading

    def test_the_scan_lists_every_material_plant_in_id_order_not_in_severity_order(self):
        ids = [m["material_plant_id"] for m in self.scan["material_plants"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), 5)
        self.assertEqual(self.scan["checked"], 5)

    def test_the_facts_carry_the_figures_a_judgment_needs(self):
        by_mp = {m["material_plant_id"]: m for m in self.scan["material_plants"]}
        short = by_mp[AT_RISK]
        self.assertEqual((short["committed_demand"]["peak_shortfall"], short["committed_demand"]["first_shortage_date"]), (200, "2026-09-16"))
        self.assertEqual([(u["requirement_id"], u["priority"]) for u in short["committed_demand"]["uncovered_requirements"]],
                         [("MREQ-7001", "High"), ("MREQ-7002", "High")])
        moved = short["delivery_dates_moved_later"][0]
        self.assertEqual((moved["old_date"], moved["new_date"], moved["days_later"]), ("2026-09-11", "2026-09-25", 14))
        self.assertEqual(moved["compared_with_old_date"]["peak_shortfall_before"], 0)
        self.assertEqual((short["stock"]["safety_stock"], short["stock"]["on_hand"]), (150, 120))
        quiet = by_mp[SENDER]
        self.assertEqual(quiet["committed_demand"]["peak_shortfall"], 0)
        self.assertEqual(quiet["committed_demand"]["uncovered_requirements"], [])
        self.assertFalse(quiet["stock"]["lowest_balance_is_below_safety_stock"])
        self.assertEqual(quiet["open_lines_from_unreliable_vendors"][0]["vendor_id"], "V-2001")      # seen, and not a cause here

    def test_the_customers_definitions_come_with_the_facts_without_internal_codes(self):
        import re
        definitions = self.scan["definitions"]
        self.assertEqual({"critical", "watch", "quiet", "reliability_bar", "signals"}, set(definitions))
        self.assertIn("High-priority", definitions["critical"])
        self.assertIn("90%", definitions["reliability_bar"])
        self.assertIsNone(re.search(r"\b(?:BR-\d+|A\d{1,2}|S[1-3]|Q[1-5])\b|on_time_bar", str(definitions)))

    def test_the_scan_carries_every_vendor_and_the_open_assumptions_about_the_bar(self):
        import re
        reliability = self.scan["reliability"]
        rates = {v["vendor_id"]: v["on_time_delivery_rate"] for v in reliability["vendors"]}
        self.assertEqual(rates, {"V-2001": 0.72, "V-2002": 0.94, "V-2003": 0.81, "V-2004": 0.9, "V-2005": 0.88})   # also the vendors on no open line
        self.assertIn("at or below 90%", reliability["bar"])
        notes = reliability["open_assumptions_about_the_bar"]
        self.assertTrue(notes and all(a["status"] == "open" and a["owner"] for a in notes))
        self.assertIn("exactly at the bar", " ".join(a["statement"] for a in notes))
        self.assertIsNone(re.search(r"\b(?:BR-\d+|A\d{1,2})\b|on_time_bar", str(reliability)))
        self.assertNotIn("unreliable", str(reliability["vendors"]))           # the rates are facts; the model applies the bar

    def test_the_code_keeps_its_own_classification_for_the_page_and_the_check(self):
        full = self.box.call("scan_plants")
        self.assertEqual([c["material_plant_id"] for c in full["cases"]], [AT_RISK])
        self.assertEqual(full["cases"][0]["severity"], "critical")
        self.assertEqual(len(full["quiet"]), 4)


class ScenarioTests(unittest.TestCase):
    def assess(self, mutate=None, edits=None):
        scenario = Scenario(self, mutate, edits)
        return scenario, scenario.box.call("plan_resolution", {"material_plant_id": AT_RISK})

    def test_a_transfer_takes_its_reliability_from_the_playbook_and_the_plan_does_not_change(self):
        """A25: one reliability value for every transfer, read from resolution_playbook.yaml, never typed into the code."""
        _, out = self.assess()
        transfer = next(o for o in out["option_scores"] if o["source_id"] == SENDER)
        self.assertEqual(transfer["axes"]["reliability"], 1)
        self.assertEqual(transfer["total"], 0.82)            # 0.30x1 + 0.25x0.80 + 0.20x1.0 + 0.15x0.5 + 0.10x0.5
        self.assertEqual([(s["source_id"], s["quantity"]) for s in out["plan"]["steps"]], [(SENDER, 160), ("V-2002", 40)])
        _, changed = self.assess(edits={"resolution_playbook.yaml": ("transfer_reliability: 1.0", "transfer_reliability: 0.6")})
        transfer = next(o for o in changed["option_scores"] if o["source_id"] == SENDER)
        self.assertEqual(transfer["axes"]["reliability"], 0.6)
        self.assertEqual([(s["source_id"], s["quantity"]) for s in changed["plan"]["steps"]], [(SENDER, 160), ("V-2002", 40)])

    def test_a_sender_with_no_spare_stock_is_ruled_out_and_the_supplier_covers_all(self):
        """Sender on hand 60: 60 - forecast 40 = 20, below its safety stock 60, so spare 0."""
        def mutate(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == SENDER:
                    r["onHandQuantity"] = 60
        _, out = self.assess(mutate)
        self.assertEqual([(s["option"], s["quantity"]) for s in out["plan"]["steps"]], [("alternate_supplier", 200)])
        [ruled] = out["ruled_out"]["transfers"]
        self.assertEqual(ruled["source_id"], SENDER)
        self.assertIn("no spare stock", ruled["reason"])
        self.assertIsNone(out["fallback"])
        self.assertIn("every other source is ruled out", out["fallback_statement"])

    def test_no_eligible_supplier_leaves_a_gap_covered_in_priority_then_date_order(self):
        def mutate(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2002":
                    r["qualityRating"] = "B"
        _, out = self.assess(mutate)
        plan = out["plan"]
        self.assertEqual([(s["option"], s["quantity"]) for s in plan["steps"]], [("transfer", 160)])
        self.assertEqual((plan["remaining_gap_units"], plan["need_closed"], plan["partial_split"]), (40, False, True))
        covered = {c["requirement_id"]: (c["covered_by_plan"], c["still_uncovered"]) for c in plan["coverage"]}
        self.assertEqual(covered, {"MREQ-7001": (60, 0), "MREQ-7002": (100, 40)})
        self.assertTrue(out["last_resort_incumbent"][0]["needed"])
        self.assertIsNone(out["fallback"])

    def test_no_source_at_all_gives_no_plan(self):
        def mutate(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2002":
                    r["onTimeDeliveryRate"] = 0.5
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == SENDER:
                    r["onHandQuantity"] = 60
        _, out = self.assess(mutate)
        self.assertEqual(out["plan"]["steps"], [])
        self.assertEqual(out["plan"]["remaining_gap_units"], 200)
        self.assertIn("no plan", out["fallback_statement"])

    def test_the_on_time_bar_is_strict_at_the_boundary(self):
        def at(rate):
            def mutate(data):
                for r in records(data, "Vendor"):
                    if r["vendorId"] == "V-2002":
                        r["onTimeDeliveryRate"] = rate
            return mutate
        _, out = self.assess(at(0.90))
        self.assertIn("V-2002", [s["source_id"] for s in out["ruled_out"]["suppliers"]])
        _, out = self.assess(at(0.91))
        self.assertIn("V-2002", [s["source_id"] for s in out["plan"]["steps"]])

    def test_a_transfer_that_more_than_covers_the_need_scores_full_coverage_not_more(self):
        """Demand MREQ-7002 cut to 20 makes the peak shortfall 80; Leipzig can send 160, so coverage is 1, not 2."""
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] == "MREQ-7002":
                    r["requirementQuantity"] = 20
        _, out = self.assess(mutate)
        self.assertEqual(out["need"]["units"], 80)
        transfer = next(r for r in out["option_scores"] if r["option"] == "transfer")
        self.assertEqual(transfer["axes"]["coverage"], 1)

    def test_a_supplier_arriving_exactly_on_the_first_uncovered_date_is_eligible(self):
        """Lead time 12 days from 09-04 arrives 09-16, the first uncovered date: on the date counts, a day later does not."""
        def lead(days):
            def mutate(data):
                for r in records(data, "Vendor"):
                    if r["vendorId"] == "V-2002":
                        r["avgLeadTimeDays"] = days
            return mutate
        _, out = self.assess(lead(12))
        step = next(s for s in out["plan"]["steps"] if s["source_id"] == "V-2002")
        self.assertEqual((step["expected_arrival"], step["slack_days"]), ("2026-09-16", 0))
        _, out = self.assess(lead(13))
        self.assertIn("V-2002", [s["source_id"] for s in out["ruled_out"]["suppliers"]])

    def test_the_priority_of_the_requirement_not_its_date_decides_who_is_covered_first(self):
        """Make the later requirement the only High one: a short plan covers it before the earlier Medium one."""
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] == "MREQ-7001":
                    r["priority"] = "Medium"
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2002":
                    r["qualityRating"] = "B"
        _, out = self.assess(mutate)
        covered = {c["requirement_id"]: c["covered_by_plan"] for c in out["plan"]["coverage"]}
        self.assertEqual(covered, {"MREQ-7002": 140, "MREQ-7001": 20})

    def test_two_eligible_suppliers_are_ranked_and_the_check_on_the_ranking_is_reported(self):
        def mutate(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2003":
                    r.update(qualityRating="A", onTimeDeliveryRate=0.95, avgLeadTimeDays=5)
        scenario, out = self.assess(mutate)
        found = scenario.box.call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"})
        self.assertEqual([s["source_id"] for s in found["eligible"]], ["V-2003", "V-2002"])
        self.assertEqual(out["plan"]["steps"][1]["source_id"], "V-2003")
        robustness = found["robustness"]
        self.assertEqual(robustness["best"], "V-2003")
        self.assertIs(robustness["best_stays_best"], True)
        self.assertGreater(robustness["variants_checked"], 2)

    def test_spare_stock_already_promised_to_an_earlier_case_is_not_offered_again(self):
        scenario = Scenario(self)
        evaluation = scenario.evaluate()
        result = resolve(scenario.box.data, scenario.box.context, evaluation, {SENDER: 160})
        [ruled] = result["options"]["transfers"]["ruled_out"]
        self.assertIn("already promised", ruled["reason"])
        self.assertEqual([s["option"] for s in result["plan"]["steps"]], ["alternate_supplier"])
        partly = resolve(scenario.box.data, scenario.box.context, evaluation, {SENDER: 100})
        self.assertEqual(partly["plan"]["steps"][0]["quantity"], 60)

    def test_forecast_never_changes_the_need(self):
        """A large forecast on the at-risk plant adds nothing to the need or to what is bought."""
        def mutate(data):
            records(data, "MaterialRequirements").append({
                "requirementId": "MREQ-7998", "materialPlantId": AT_RISK, "requirementType": "Forecast",
                "requirementQuantity": 1000, "requirementDate": "2026-09-20", "priority": "High", "status": "Open"})
        _, out = self.assess(mutate)
        self.assertEqual(out["need"]["units"], 200)
        self.assertEqual(out["plan"]["units_secured"], 200)

    def test_a_plant_below_safety_stock_without_a_shortfall_gets_options_for_the_gap(self):
        """On hand 400: 400 - 180 - 140 = 80, covered but 70 below the safety stock of 150. The need is those 70 units (target B),
        due by the date of the lowest balance, 09-18. A 70-unit transfer arriving that day leaves 09-16 at 220 and 09-18 at
        220 + 70 - 140 = 150, which holds the safety stock."""
        def mutate(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = 400
        _, out = self.assess(mutate)
        self.assertEqual((out["need"]["goal"], out["need"]["units"], out["need"]["must_arrive_by"]), ("hold_safety_stock", 70, "2026-09-18"))
        self.assertEqual([(s["option"], s["source_id"], s["quantity"]) for s in out["plan"]["steps"]], [("transfer", SENDER, 70)])
        after = out["plan"]["balance_after_plan"]
        self.assertEqual((after["lowest_balance"], after["holds_safety_stock"], after["further_units_to_hold_safety_stock"]), (150, True, 0))
        self.assertEqual(after["holds_safety_stock_from"], "2026-09-04")
        self.assertEqual(out["plan"]["coverage"], [])
        self.assertIn("A24", out["assumption_ids"])
        self.assertEqual(out["fallback"]["steps"][0]["source_id"], "V-2002")

    def test_a_safety_stock_gap_already_at_its_lowest_today_has_no_arrival_deadline(self):
        """Both orders served and 100 on hand: the lowest point (100) is the as-of date itself, so nobody can arrive by it."""
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] in ("MREQ-7001", "MREQ-7002"):
                    r["status"] = "Covered"
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = 100
        edits = {"resolution_playbook.yaml": ("resolution_order: [transfer, alternate_supplier,",
                                              "resolution_order: [alternate_supplier, transfer,")}
        _, out = self.assess(mutate, edits)
        self.assertEqual((out["need"]["goal"], out["need"]["units"], out["need"]["must_arrive_by"]), ("hold_safety_stock", 50, None))
        [step] = out["plan"]["steps"]
        self.assertEqual((step["source_id"], step["quantity"], step["slack_days"]), ("V-2002", 50, None))

    def test_a_plant_with_neither_a_shortfall_nor_a_safety_stock_gap_needs_nothing(self):
        """The slip leaves committed demand covered and stock above safety stock: such a plant is quiet, so nothing is offered."""
        def mutate(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = 500
        _, out = self.assess(mutate)
        self.assertFalse(out["resolution_needed"])
        self.assertNotIn("plan", out)

    def test_safety_stock_counts_as_held_when_the_balance_after_the_plan_equals_it(self):
        """Safety stock 0: the plan leaves the lowest balance at exactly 0, which holds it; with 1 it does not."""
        def with_safety(quantity):
            def mutate(data):
                for r in records(data, "MaterialPlant"):
                    if r["materialPlantId"] == AT_RISK:
                        r["safetyStock"] = quantity
            return mutate
        _, out = self.assess(with_safety(0))
        after = out["plan"]["balance_after_plan"]
        self.assertEqual((after["lowest_balance"], after["holds_safety_stock"], after["further_units_to_hold_safety_stock"]), (0, True, 0))
        _, out = self.assess(with_safety(1))
        self.assertEqual(out["plan"]["balance_after_plan"]["holds_safety_stock"], False)

    def test_the_resolution_order_is_read_from_the_context(self):
        """With the supplier ahead of the transfer in the context file, the supplier is used first and takes the whole need."""
        edits = {"resolution_playbook.yaml": ("resolution_order: [transfer, alternate_supplier,",
                                              "resolution_order: [alternate_supplier, transfer,")}
        scenario, out = self.assess(None, edits)
        self.assertEqual([(s["option"], s["quantity"]) for s in out["plan"]["steps"]], [("alternate_supplier", 200)])
        self.assertEqual([(s["option"], s["quantity"]) for s in out["fallback"]["steps"]], [("transfer", 160)])


# ------------------------------------------------------------------ part 3: properties that hold for any data
class PropertyTests(unittest.TestCase):
    def scenarios(self):
        def none(data):
            pass

        def small_spare(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == SENDER:
                    r["onHandQuantity"] = 120

        def vendors(data):
            for r in records(data, "Vendor"):
                if r["vendorId"] == "V-2003":
                    r.update(qualityRating="A", onTimeDeliveryRate=0.95, avgLeadTimeDays=5)
        return [Scenario(self, m) for m in (none, small_spare, vendors)]

    def test_properties_hold_in_every_scenario(self):
        for scenario in self.scenarios():
            box = scenario.box
            out = box.call("plan_resolution", {"material_plant_id": AT_RISK})
            bar = box.context.parameter("on_time_bar")
            quality = box.context.parameter("required_quality_rating")
            for plan in [out["plan"], out["fallback"]]:
                if not plan:
                    continue
                self.assertLessEqual(plan["units_secured"], plan["need_units"])
                for step in plan["steps"]:
                    if step["option"] == "transfer":
                        spare = spare_stock(box.data, box.context, step["source_id"])["spare"]
                        self.assertLessEqual(step["quantity"], spare)
                        gave = project(box.data, box.context, step["source_id"], "full",
                                       extra_supply=[{"id": "gift", "date": box.data.as_of, "quantity": -step["quantity"]}],
                                       skip_lines=tuple(l["purchase_document_line_id"] for l in box.data.inbound_lines(step["source_id"])))
                        self.assertGreaterEqual(gave["lowest_balance"], gave["safety_stock"], "a sender never drops below its safety stock")
                    else:
                        vendor = box.data.vendor(step["source_id"])
                        approved = {v["vendor_id"] for v in box.data.approved_vendors(AT_RISK)}
                        self.assertIn(vendor["vendor_id"], approved)
                        self.assertGreater(vendor["on_time_delivery_rate"], bar)
                        self.assertEqual(vendor["quality_rating"], quality)
                        self.assertLessEqual(step["expected_arrival"], out["need"]["must_arrive_by"])
                        self.assertNotIn(vendor["vendor_id"], {c["vendor_id"] for c in box.call("assess_risk", {"material_plant_id": AT_RISK})["assessment"]["causes"]})

    def test_the_steps_use_each_source_once_and_the_total_is_the_sum(self):
        for scenario in self.scenarios():
            plan = scenario.box.call("plan_resolution", {"material_plant_id": AT_RISK})["plan"]
            ids = [s["source_id"] for s in plan["steps"]]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(plan["units_secured"], sum(s["quantity"] for s in plan["steps"]))
            self.assertEqual(sum(c["covered_by_plan"] for c in plan["coverage"]), plan["units_secured"])

    def test_the_tools_do_not_take_or_read_a_question(self):
        box = Toolbox()
        self.addCleanup(box.close)
        for spec in box.specs():
            for name in spec["input_schema"]["properties"]:
                self.assertNotIn(name, ("question", "query", "text", "prompt"))


if __name__ == "__main__":
    unittest.main()

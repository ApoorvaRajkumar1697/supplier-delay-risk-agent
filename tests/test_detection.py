"""Tests for the projection, the signals, the severity, the quiet reasons and scan_plants.

Part 1 compares the code with the hand-derived values in test_expected_values.py. Part 2 builds small datasets by hand so the
logic is not fitted to one set of numbers. Part 3 states properties that must hold for any data.
"""
import copy
import inspect
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.context import CONTEXT_DIR, ContextStore
from app.data import Dataset
from app.detection import evaluate
from app.tools import TOOLS, ToolError, Toolbox
from test_expected_values import EXPECTED

ROOT = Path(__file__).resolve().parents[1]
RAW = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
AT_RISK = "MP-1010-8891"


def records(data, object_type):
    return data["objects"][object_type]["records"]


class Scenario:
    """A dataset built from the sample by a mutation, and optionally a changed copy of the context files."""

    def __init__(self, test, mutate=None, context_edits=None):
        data = copy.deepcopy(RAW)
        if mutate:
            mutate(data)
        folder = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, str(folder), True)
        path = folder / "data.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        context_root = None
        if context_edits:
            context_root = folder / "context-model"
            shutil.copytree(CONTEXT_DIR, context_root)
            for name, (old, new) in context_edits.items():
                file = context_root / name
                text = file.read_text(encoding="utf-8")
                assert old in text, old
                file.write_text(text.replace(old, new), encoding="utf-8")
        self.box = Toolbox(Dataset(path), ContextStore(context_root))
        test.addCleanup(self.box.close)

    def evaluate(self, material_plant_id=AT_RISK):
        return evaluate(self.box.data, self.box.context, material_plant_id)

    def scan(self):
        return self.box.call("scan_plants")


def signals_of(evaluation):
    return {s["signal"] for s in evaluation["signals"]}


def conditions_of(evaluation):
    return {q["condition"] for q in evaluation["quiet_conditions"]}


def by_id(items, key, value):
    return next(i for i in items if i[key] == value)


# ------------------------------------------------------------------ part 1: the sample data against the hand values
class SampleDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = Toolbox()
        cls.evaluations = {m["material_plant_id"]: evaluate(cls.box.data, cls.box.context, m["material_plant_id"])
                           for m in cls.box.data.material_plants()}

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def test_every_material_plant_matches_the_hand_values(self):
        for mp, expected in EXPECTED["material_plants"].items():
            got = self.evaluations[mp]
            self.assertEqual(got["committed"]["lowest_balance"], expected["committed_lowest"], mp)
            self.assertEqual(got["full_view"]["lowest_balance"], expected["full_lowest"], mp)
            self.assertEqual(got["committed"]["peak_shortfall"], expected["peak_shortfall"], mp)
            self.assertEqual(got["severity"], expected["severity"], mp)
            self.assertEqual(signals_of(got), expected["signals"], mp)
            self.assertEqual(conditions_of(got), expected["quiet"], mp)

    def test_the_at_risk_case_in_detail(self):
        expected, got = EXPECTED["material_plants"][AT_RISK], self.evaluations[AT_RISK]["committed"]
        self.assertEqual(got["peak_date"], expected["peak_date"])
        self.assertEqual(got["first_shortage_date"], expected["first_shortage"])
        self.assertEqual(got["back_to_zero_date"], expected["back_to_zero"])
        self.assertEqual({u["requirement_id"]: u["uncovered_quantity"] for u in got["uncovered"]}, expected["uncovered"])
        self.assertEqual((got["target_a"], got["target_b"]), (expected["target_a"], expected["target_b"]))
        self.assertEqual(got["uncovered_window"], {"from": "2026-09-16", "to": "2026-09-25", "open_ended": False, "days": 9})
        self.assertTrue(got["below_safety_stock_at_as_of"])
        self.assertEqual(got["first_date_below_safety_stock"], "2026-09-04")

    def test_the_slip_is_found_on_the_right_line_and_event(self):
        s1 = by_id(self.evaluations[AT_RISK]["signals"], "signal", "S1")
        cause = EXPECTED["causal_event"]
        self.assertEqual((s1["event_id"], s1["line_id"], s1["vendor_id"], s1["old_date"], s1["new_date"], s1["reason"],
                          s1["event_timestamp"]),
                         (cause["event_id"], cause["line_id"], cause["vendor_id"], cause["old_date"], cause["new_date"],
                          cause["reason"], cause["timestamp"]))
        self.assertEqual(s1["days_later"], 14)
        self.assertEqual({d["requirement_id"] for d in s1["demand_affected"]}, {"MREQ-7001", "MREQ-7002"})

    def test_the_counterfactual_with_the_old_date(self):
        expected = EXPECTED["material_plants"][AT_RISK]
        s1 = by_id(self.evaluations[AT_RISK]["signals"], "signal", "S1")
        self.assertEqual(s1["counterfactual"]["peak_shortfall_before"], expected["old_date_peak_shortfall"])
        self.assertEqual(s1["counterfactual"]["peak_shortfall_now"], expected["target_a"])
        self.assertEqual(s1["counterfactual_lowest_balance"], expected["old_date_lowest"])
        self.assertEqual(s1["counterfactual"]["window_before"], "no shortfall")

    def test_the_safety_stock_signal_says_what_the_slip_did_not_cause(self):
        s2 = by_id(self.evaluations[AT_RISK]["signals"], "signal", "S2")
        expected = EXPECTED["material_plants"][AT_RISK]
        self.assertEqual((s2["gap"], s2["gap_if_no_date_moved_later"]), (expected["target_b"], expected["target_b_old_date"]))
        self.assertTrue(s2["pre_existing"])

    def test_the_critical_path_signal_names_the_unreliable_vendor(self):
        s3 = by_id(self.evaluations[AT_RISK]["signals"], "signal", "S3")
        self.assertEqual((s3["vendor_id"], s3["on_time_delivery_rate"], s3["line_id"]), ("V-2001", 0.72, "PDOC-4500001234-10"))
        self.assertEqual((s3["peak_shortfall_without_line"], s3["peak_shortfall_with_line"]), (200, 200))
        self.assertEqual(s3["window_without_line"], "short from 2026-09-16, never back above zero")
        self.assertEqual(s3["window_with_line"], "short from 2026-09-16, back above zero on 2026-09-25")

    def test_the_captions_show_the_arithmetic(self):
        captions = self.evaluations[AT_RISK]["committed"]["captions"]
        self.assertEqual(captions["lowest_balance"], "lowest balance -200 on 2026-09-18 = on hand 120 - demand 320 (MREQ-7001 180, MREQ-7002 140)")
        self.assertEqual(captions["target_b"], "safety stock 150 - lowest balance -200 = 350 (never below 0)")

    def test_quiet_reasons_say_what_was_seen_and_not_raised(self):
        reasons = {q["condition"]: q for q in self.evaluations["MP-1020-7400"]["quiet_conditions"]}
        self.assertEqual(reasons["Q3"]["vendor_id"], "V-2005")
        self.assertEqual(reasons["Q3"]["on_time_delivery_rate"], 0.88)
        self.assertEqual(reasons["Q3"]["peak_shortfall_without_line"], 0)
        self.assertEqual(reasons["Q2"]["forecast_demand"], ["MREQ-7022"])
        received = {q["condition"]: q for q in self.evaluations["MP-1010-8892"]["quiet_conditions"]}["Q5"]
        self.assertEqual(received["lines"], [{"line_id": "PDOC-4500001250-10", "status": "Received"}])

    def test_the_vendor_exactly_at_the_bar_is_not_reliable(self):
        """V-2004 is at exactly the bar, so it counts as unreliable, but its line is received and so not on any critical path."""
        self.assertEqual(self.box.data.vendor("V-2004")["on_time_delivery_rate"], self.box.context.parameter("on_time_bar"))
        self.assertNotIn("Q3", conditions_of(self.evaluations["MP-1010-8892"]))
        self.assertNotIn("S3", signals_of(self.evaluations["MP-1010-8892"]))

    def test_scan_plants_returns_the_case_first_and_every_quiet_plant_with_reasons(self):
        scan = self.box.call("scan_plants")
        self.assertEqual([c["material_plant_id"] for c in scan["cases"]], [AT_RISK])
        self.assertEqual(sorted(q["material_plant_id"] for q in scan["quiet"]),
                         sorted(m for m in EXPECTED["material_plants"] if m != AT_RISK))
        self.assertEqual(scan["checked"], 5)
        for quiet in scan["quiet"]:
            self.assertTrue(quiet["reasons"], quiet["material_plant_id"])
            for reason in quiet["reasons"]:
                self.assertTrue(reason["meaning"])
        case = scan["cases"][0]
        self.assertEqual(case["priorities_at_risk"], ["High"])
        self.assertEqual(case["signal_kinds"], ["Confirmed delivery date moved later", "Stock projected below safety stock", "Unreliable vendor on the critical path"])
        for detail in ("uncovered_requirements", "causes", "signals", "captions", "other_plants_with_same_material", "lowest_balance"):
            self.assertNotIn(detail, case, "the scan is a triage; %s comes from assess_risk" % detail)
        assessed = self.box.call("assess_risk", {"material_plant_id": AT_RISK})["assessment"]
        self.assertEqual(assessed["other_plants_with_same_material"], ["MP-1020-8891"])
        self.assertEqual(assessed["causes"][0]["event_id"], "EVT-0006")
        quiet = by_id(scan["quiet"], "material_plant_id", "MP-1020-8891")
        self.assertEqual(quiet["other_plants_with_same_material"], ["MP-1010-8891"])

    def test_every_id_in_the_scan_is_a_record_in_the_data(self):
        known = set()
        for spec in RAW["objects"].values():
            for record in spec["records"]:
                known.update(v for k, v in record.items() if k.endswith("Id") and isinstance(v, str))
        known.update(e["eventId"] for e in RAW["events"]["records"])
        scan = self.box.call("scan_plants")
        for item in scan["cases"] + scan["quiet"]:
            self.assertTrue(item["evidence_ids"])
            self.assertTrue(set(item["evidence_ids"]) <= known, set(item["evidence_ids"]) - known)
        case = scan["cases"][0]
        for needed in ("MP-1010-8891", "MREQ-7001", "MREQ-7002", "PDOC-4500001234-10", "EVT-0006", "V-2001"):
            self.assertIn(needed, case["evidence_ids"])

    def test_the_assumptions_the_scan_used_are_listed_in_plain_words(self):
        scan = self.box.call("scan_plants")
        ids = {a["id"] for a in scan["assumptions"]}
        self.assertTrue({"A5", "A7", "A13", "A20"} <= ids)
        for a in scan["assumptions"]:
            self.assertTrue(a["statement"] and a["owner"])
        self.assertNotIn("A12", ids, "no PartiallyCovered requirement exists in the data")
        self.assertNotIn("A19", ids)
        self.assertNotIn("A23", ids)


# ------------------------------------------------------------------ part 2: small datasets built by hand
class ScenarioTests(unittest.TestCase):
    def line_event(self, data, **changes):
        event = next(e for e in data["events"]["records"] if e["activity"] == "Delivery Date Changed")
        event["attributes"].update(changes)

    def test_only_medium_priority_demand_short_is_watch_not_critical(self):
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] in ("MREQ-7001", "MREQ-7002"):
                    r["priority"] = "Medium"
        got = Scenario(self, mutate).evaluate()
        self.assertEqual(got["severity"], "watch")
        self.assertEqual(got["committed"]["peak_shortfall"], 200)
        self.assertEqual(signals_of(got), {"S1", "S2", "S3"})

    def test_the_priority_that_makes_a_case_critical_is_a_parameter(self):
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] in ("MREQ-7001", "MREQ-7002"):
                    r["priority"] = "Medium"
        edits = {"risk_signals.yaml": ("critical_priority: High", "critical_priority: Medium")}
        self.assertEqual(Scenario(self, mutate, edits).evaluate()["severity"], "critical")

    def test_a_second_shortage_after_the_first_is_covered_is_a_second_window(self):
        """The 400 inbound on 09-25 closes the first window (09-16 to 09-25); a committed 500 on 10-05 against the 200 left opens another."""
        def mutate(data):
            records(data, "MaterialRequirements").append({
                "requirementId": "MREQ-7999", "materialPlantId": AT_RISK, "requirementType": "SalesOrder",
                "requirementQuantity": 500, "requirementDate": "2026-10-05", "priority": "High", "status": "Open"})
        got = Scenario(self, mutate).evaluate()["committed"]
        self.assertEqual([(w["from"], w["to"], w["open_ended"]) for w in got["windows"]],
                         [("2026-09-16", "2026-09-25", False), ("2026-10-05", None, True)])
        self.assertEqual(got["end_shortfall"], 300)

    def test_no_figure_in_the_scan_is_a_whole_number_float(self):
        def walk(value):
            if isinstance(value, float):
                self.assertFalse(value.is_integer(), value)
            elif isinstance(value, dict):
                for v in value.values():
                    walk(v)
            elif isinstance(value, list):
                for v in value:
                    walk(v)
        walk(Scenario(self).scan())

    def with_on_hand(self, quantity):
        def mutate(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == AT_RISK:
                    r["onHandQuantity"] = quantity
        return Scenario(self, mutate).evaluate()

    def test_a_slip_that_leaves_demand_covered_but_stock_short_of_safety_is_watch(self):
        """On hand 400: 400 - 180 - 140 = 80, covered but below the safety stock of 150, so only the safety-stock signal."""
        got = self.with_on_hand(400)
        self.assertEqual((got["severity"], signals_of(got)), ("watch", {"S2"}))
        self.assertEqual(got["committed"]["lowest_balance"], 80)
        self.assertIn("Q4", conditions_of(got))

    def test_stock_exactly_at_the_safety_stock_is_not_below_it(self):
        """On hand 470: 470 - 180 - 140 = 150, exactly the safety stock of 150, so the safety-stock signal is not raised."""
        got = self.with_on_hand(470)
        self.assertEqual(got["committed"]["lowest_balance"], got["committed"]["safety_stock"])
        self.assertNotIn("S2", signals_of(got))
        self.assertEqual(got["severity"], "quiet")

    def test_a_slip_that_leaves_demand_covered_is_seen_and_not_raised(self):
        """On hand 500: 500 - 180 - 140 = 180, above the safety stock, so nothing is raised."""
        got = self.with_on_hand(500)
        self.assertEqual(got["severity"], "quiet")
        self.assertEqual(conditions_of(got), {"Q1", "Q3", "Q4"})
        q4 = by_id(got["quiet_conditions"], "condition", "Q4")
        self.assertEqual((q4["old_date"], q4["new_date"], q4["peak_shortfall_now"], q4["peak_shortfall_before"]),
                         ("2026-09-11", "2026-09-25", 0, 0))

    def test_a_slip_that_changes_nothing_is_not_the_cause_of_a_shortfall_that_exists_anyway(self):
        """A further 1000 due on 09-20 makes the plant short either way; the date moving from 09-14 to 09-15 changes no figure."""
        def mutate(data):
            demand = copy.deepcopy(records(data, "MaterialRequirements")[0])
            demand.update(requirementId="MREQ-TEST", requirementQuantity=1000, requirementDate="2026-09-20")
            records(data, "MaterialRequirements").append(demand)
            by_id(records(data, "PurchaseDocumentLine"), "purchaseDocumentLineId", "PDOC-4500001234-10")["confirmedDeliveryDate"] = "2026-09-15"
            self.line_event(data, oldConfirmedDeliveryDate="2026-09-14", newConfirmedDeliveryDate="2026-09-15")
        got = Scenario(self, mutate).evaluate()
        self.assertEqual(got["severity"], "critical")
        self.assertNotIn("S1", signals_of(got))
        self.assertIn("Q4", conditions_of(got))

    def test_a_date_moved_earlier_is_not_a_slip(self):
        def mutate(data):
            self.line_event(data, oldConfirmedDeliveryDate="2026-09-25", newConfirmedDeliveryDate="2026-09-11")
        got = Scenario(self, mutate).evaluate()
        self.assertNotIn("S1", signals_of(got))
        self.assertNotIn("Q4", conditions_of(got))

    def test_a_date_change_to_the_same_date_is_neither_a_slip_nor_a_quiet_slip(self):
        def mutate(data):
            self.line_event(data, oldConfirmedDeliveryDate="2026-09-25", newConfirmedDeliveryDate="2026-09-25")
        got = Scenario(self, mutate).evaluate()
        self.assertNotIn("S1", signals_of(got))
        self.assertNotIn("Q4", conditions_of(got))

    def test_a_slip_that_lengthens_the_shortfall_without_deepening_it_is_raised(self):
        """Peak 200 either way, but the old date ended the shortfall sooner: the window is the difference."""
        def mutate(data):
            self.line_event(data, oldConfirmedDeliveryDate="2026-09-20")
        got = Scenario(self, mutate).evaluate()
        s1 = by_id(got["signals"], "signal", "S1")
        self.assertEqual(s1["counterfactual"]["peak_shortfall_before"], 200)
        self.assertEqual(s1["counterfactual"]["window_before"], "short from 2026-09-16, back above zero on 2026-09-20")

    def test_demand_dated_before_the_as_of_date_counts_on_the_as_of_date(self):
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] == "MREQ-7001":
                    r["requirementDate"] = "2026-08-30"
        got = Scenario(self, mutate).evaluate()["committed"]
        self.assertEqual(got["first_shortage_date"], "2026-09-04")
        self.assertEqual(got["overdue"], [{"id": "MREQ-7001", "kind": "demand", "dated": "2026-08-30", "counted_on": "2026-09-04"}])
        self.assertIn("A19", Scenario(self, mutate).evaluate()["assumption_ids"])

    def test_an_overdue_inbound_line_counts_on_the_as_of_date(self):
        def mutate(data):
            for r in records(data, "PurchaseDocumentLine"):
                if r["purchaseDocumentLineId"] == "PDOC-4500001234-10":
                    r["confirmedDeliveryDate"] = "2026-09-01"
        evaluation = Scenario(self, mutate).evaluate()
        self.assertEqual(evaluation["committed"]["overdue"][0]["counted_on"], "2026-09-04")
        self.assertEqual(evaluation["committed"]["peak_shortfall"], 0)
        self.assertIn("A23", evaluation["assumption_ids"])

    def test_a_partly_received_line_brings_only_what_is_still_open(self):
        def mutate(data):
            for r in records(data, "PurchaseDocumentLine"):
                if r["purchaseDocumentLineId"] == "PDOC-4500001234-10":
                    r["lineStatus"], r["goodsReceiptQuantity"] = "PartiallyReceived", 100
        steps = Scenario(self, mutate).evaluate()["committed"]["steps"]
        arrival = by_id(steps, "id", "PDOC-4500001234-10")
        self.assertEqual((arrival["quantity"], arrival["balance_after"]), (300, 100))

    def test_a_received_line_brings_nothing(self):
        steps = Scenario(self).evaluate("MP-1010-8892")["committed"]["steps"]
        self.assertEqual([s["id"] for s in steps], ["MREQ-7020"])

    def test_a_delivery_and_a_requirement_on_the_same_date_net_delivery_first(self):
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] == "MREQ-7002":
                    r["requirementDate"], r["requirementQuantity"] = "2026-09-25", 200
        got = Scenario(self, mutate).evaluate()["committed"]
        self.assertEqual(got["peak_shortfall"], 60)
        self.assertEqual([s["id"] for s in got["steps"]][-2:], ["PDOC-4500001234-10", "MREQ-7002"])

    def add_line(self, data, quantity, date, vendor="V-2002"):
        """A second inbound line for the at-risk material-plant, from the given vendor."""
        document = copy.deepcopy(records(data, "PurchaseDocument")[0])
        document.update(purchaseDocumentId="PDOC-TEST", vendorId=vendor)
        line = copy.deepcopy(records(data, "PurchaseDocumentLine")[0])
        line.update(purchaseDocumentLineId="PDOC-TEST-10", purchaseDocumentId="PDOC-TEST", orderedQuantity=quantity,
                    confirmedDeliveryDate=date, requestedDeliveryDate=date, lineStatus="Confirmed", goodsReceiptQuantity=0)
        records(data, "PurchaseDocument").append(document)
        records(data, "PurchaseDocumentLine").append(line)

    def test_an_unreliable_line_that_changes_nothing_is_seen_and_not_raised(self):
        """A reliable delivery on 09-20 ends the shortage before the unreliable one arrives on 09-25, so the unreliable line is not on the critical path."""
        got = Scenario(self, lambda data: self.add_line(data, 500, "2026-09-20")).evaluate()
        self.assertNotIn("S3", signals_of(got))
        q3 = by_id(got["quiet_conditions"], "condition", "Q3")
        self.assertEqual((q3["line_id"], q3["peak_shortfall_without_line"], q3["end_shortfall_without_line"]),
                         ("PDOC-4500001234-10", 200, 0))

    def test_an_unreliable_line_that_only_shrinks_the_remaining_gap_is_on_the_critical_path(self):
        """With a further 1000 due on 09-20 the plant is short either way and the peak is the same (1200); the 400 still cuts what is left from 1200 to 800."""
        def mutate(data):
            demand = copy.deepcopy(records(data, "MaterialRequirements")[0])
            demand.update(requirementId="MREQ-TEST", requirementQuantity=1000, requirementDate="2026-09-20")
            records(data, "MaterialRequirements").append(demand)
        got = Scenario(self, mutate).evaluate()
        s3 = by_id(got["signals"], "signal", "S3")
        self.assertEqual((s3["peak_shortfall_without_line"], s3["peak_shortfall_with_line"]), (1200, 1200))
        self.assertEqual((s3["end_shortfall_without_line"], s3["end_shortfall_with_line"]), (1200, 800))

    def test_a_vendor_exactly_at_the_bar_is_unreliable_and_just_above_is_not(self):
        def at_bar(data):
            by_id(records(data, "Vendor"), "vendorId", "V-2001")["onTimeDeliveryRate"] = 0.9
        def above(data):
            by_id(records(data, "Vendor"), "vendorId", "V-2001")["onTimeDeliveryRate"] = 0.91
        self.assertIn("S3", signals_of(Scenario(self, at_bar).evaluate()))
        self.assertNotIn("S3", signals_of(Scenario(self, above).evaluate()))

    def test_the_on_time_bar_is_read_from_the_context(self):
        edits = {"risk_signals.yaml": ("on_time_bar: 0.90", "on_time_bar: 0.70")}
        got = Scenario(self, context_edits=edits).evaluate()
        self.assertEqual(signals_of(got), {"S1", "S2"})
        self.assertEqual(Scenario(self, context_edits={"risk_signals.yaml": ("on_time_bar: 0.90", "on_time_bar: 0.95")}).evaluate()
                         ["severity"], "critical")

    def test_which_demand_is_committed_is_read_from_the_context(self):
        edits = {"risk_signals.yaml": ("committed_demand_types: [ProductionOrder, SalesOrder]", "committed_demand_types: [ProductionOrder]")}
        got = Scenario(self, context_edits=edits).evaluate()["committed"]
        self.assertEqual((got["peak_shortfall"], [u["requirement_id"] for u in got["uncovered"]]), (60, ["MREQ-7001"]))

    def test_a_gap_caused_only_by_forecast_demand_is_quiet(self):
        def mutate(data):
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] == "MREQ-7022":
                    r["requirementQuantity"] = 3000
        got = Scenario(self, mutate).evaluate("MP-1020-7400")
        self.assertEqual(got["severity"], "quiet")
        self.assertEqual(got["full_view"]["lowest_balance"], -1600)
        self.assertEqual(got["committed"]["peak_shortfall"], 0)
        self.assertIn("Q2", conditions_of(got))

    def test_cases_are_ordered_by_severity_then_first_uncovered_date(self):
        def mutate(data):
            for r in records(data, "MaterialPlant"):
                if r["materialPlantId"] == "MP-1010-8892":
                    r["onHandQuantity"] = 100
                if r["materialPlantId"] == "MP-1030-8892":
                    r["onHandQuantity"] = 50
            for r in records(data, "MaterialRequirements"):
                if r["requirementId"] == "MREQ-7020":
                    r["requirementDate"] = "2026-09-10"
        scan = Scenario(self, mutate).scan()
        self.assertEqual([(c["material_plant_id"], c["severity"]) for c in scan["cases"]],
                         [("MP-1010-8892", "critical"), (AT_RISK, "critical"), ("MP-1030-8892", "watch")])

    def test_an_unknown_material_plant_raises(self):
        with self.assertRaises(KeyError):
            Scenario(self).evaluate("MP-NONE")


# ------------------------------------------------------------------ part 3: properties that must hold for any data
class PropertyTests(unittest.TestCase):
    def evaluations(self, scenario):
        return {m["material_plant_id"]: scenario.evaluate(m["material_plant_id"]) for m in scenario.box.data.material_plants()}

    def test_forecast_demand_never_changes_a_severity_or_a_signal(self):
        def without_forecast(data):
            data["objects"]["MaterialRequirements"]["records"] = [
                r for r in records(data, "MaterialRequirements") if r["requirementType"] != "Forecast"]
        with_forecast, without = self.evaluations(Scenario(self)), self.evaluations(Scenario(self, without_forecast))
        for mp in with_forecast:
            self.assertEqual(with_forecast[mp]["severity"], without[mp]["severity"], mp)
            self.assertEqual(signals_of(with_forecast[mp]), signals_of(without[mp]), mp)

    def test_a_material_plant_is_a_case_exactly_when_it_has_a_signal(self):
        for mp, got in self.evaluations(Scenario(self)).items():
            self.assertEqual(got["severity"] == "quiet", not got["signals"], mp)
            self.assertEqual(got["severity"] == "critical" and not got["committed"]["uncovered"], False, mp)

    def test_the_safety_stock_gap_is_never_smaller_than_the_shortfall_and_never_negative(self):
        for mp, got in self.evaluations(Scenario(self)).items():
            committed = got["committed"]
            self.assertGreaterEqual(committed["target_b"], 0, mp)
            self.assertGreaterEqual(committed["target_b"], committed["target_a"], mp)
        quiet = self.evaluations(Scenario(self))["MP-1030-8892"]["committed"]
        self.assertEqual((quiet["lowest_balance"], quiet["safety_stock"], quiet["target_b"]), (180, 100, 0))

    def test_a_shortfall_always_leaves_a_requirement_uncovered_and_vice_versa(self):
        for mp, got in self.evaluations(Scenario(self)).items():
            self.assertEqual(got["committed"]["peak_shortfall"] > 0, bool(got["committed"]["uncovered"]), mp)

    def test_the_balance_never_changes_except_at_a_recorded_step(self):
        for mp, got in self.evaluations(Scenario(self)).items():
            balance = got["committed"]["start_balance"]
            for step in got["committed"]["steps"]:
                balance += step["change"]
                self.assertEqual(balance, step["balance_after"], mp)

    def test_each_figure_carries_its_ids(self):
        scenario = Scenario(self)
        for case in scenario.scan()["cases"]:
            result = scenario.box.call("assess_risk", {"material_plant_id": case["material_plant_id"]})
            item, ids = result["assessment"], set(result["evidence_ids"])
            self.assertTrue({u["requirement_id"] for u in item["uncovered_requirements"]} <= ids)
            self.assertTrue({c["line_id"] for c in item["causes"]} <= ids)
            self.assertTrue({c["event_id"] for c in item["causes"]} <= ids)

    def test_tools_are_deterministic_and_serialisable(self):
        box = Toolbox()
        self.addCleanup(box.close)
        first = box.call("scan_plants")
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(box.call("scan_plants"), sort_keys=True))

    def test_no_tool_takes_the_users_question(self):
        for tool in TOOLS.values():
            names = set(tool.parameters)
            self.assertEqual(set(list(inspect.signature(tool.function).parameters)[1:]), names, tool.name)
            self.assertFalse(names & {"question", "query", "prompt", "text", "message"}, tool.name)

    def test_the_registry_refuses_what_it_cannot_run(self):
        box = Toolbox()
        self.addCleanup(box.close)
        for name, arguments in (("no_such_tool", {}), ("scan_plants", {"material_plant_id": "x"}), ("scan_plants", "x")):
            with self.assertRaises(ToolError) as caught:
                box.call(name, arguments)
            self.assertIn("nothing ran", str(caught.exception))
        self.assertEqual(list(box.specs()[0]["input_schema"]["properties"]), ["reason"])

    def test_the_context_assumptions_listed_exist(self):
        scan = Scenario(self).scan()
        known = ContextStore().assumptions
        for item in scan["cases"] + scan["quiet"]:
            self.assertTrue(set(item["assumption_ids"]) <= set(known))


if __name__ == "__main__":
    unittest.main()

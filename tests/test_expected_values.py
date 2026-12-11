"""Expected values for the sample data, derived by hand from the records.

EXPECTED holds literal numbers worked out on paper from data/mock_data_schema.json (the arithmetic is in the comments). The tool
tests compare the code against these literals. The tests in this file prove the literals themselves: an independent derivation
from the raw JSON, sharing no code with the app, must reproduce every one of them.

Working (as-of date 2026-09-04, committed view = production orders and sales orders; open lines = Open, Confirmed, Delayed,
PartiallyReceived; a line's stock is usable on its confirmed date, so on a shared date inbound comes before demand):

MP-1010-8891  on hand 120, safety stock 150
    committed: 09-04 120 | 09-16 -180 -> -60 | 09-18 -140 -> -200 | 09-25 +400 -> 200
    lowest -200, peak shortfall 200 (09-18), first short 09-16, back at or above zero 09-25
    uncovered: MREQ-7001 60 of 180 (balance -60 after it), MREQ-7002 140 of 140 (balance -200 after it); both High priority
    old date 09-11: 09-04 120 | 09-11 +400 -> 520 | 09-16 340 | 09-18 200: lowest 120, no shortfall
    target A = peak shortfall = 200; target B = safety stock - lowest committed balance = 150 - (-200) = 350 (30 with the old date)
    full view adds forecast 60 on 09-30: 200 -> 140; lowest unchanged at -200
MP-1020-8891  on hand 260, safety stock 60; no committed demand; forecast 40 on 09-28; inbound 100 on 10-02
    committed lowest 260; full view 260 -> 220 -> 320, lowest 220
MP-1010-8892  on hand 540, safety stock 120; committed 200 on 09-20; forecast 90 on 10-05; the only line is received
    committed 540 -> 340, lowest 340; full view 340 -> 250, lowest 250
MP-1030-8892  on hand 300, safety stock 100; committed 120 on 09-22 (Medium priority); no lines
    committed 300 -> 180, lowest 180
MP-1020-7400  on hand 900, safety stock 200; forecast 250 on 09-25; inbound 500 on 09-19
    committed lowest 900; full view 900 -> 1400 -> 1150, lowest 900

Spare stock of a sender (lowest point of its own balance over the horizon minus its safety stock, never below 0; own demand with
forecast counted, own inbound not counted):
    MP-1020-8891: lowest 220 -> 220 - 60 = 160   (forecast ignored: 260 - 60 = 200; counting its own inbound: still 220 -> 160)
    MP-1030-8892: lowest 180 -> 180 - 100 = 80   (no forecast, so the same ignoring it)
    MP-1010-8892: lowest 250 -> 250 - 120 = 130  (forecast ignored: 340 - 120 = 220)
    MP-1010-8891: lowest -200 -> negative -> 0
    MP-1020-7400: no other plant holds MAT-7400, so it has no sender and no receiver

Suppliers for MP-1010-8891 (first uncovered date 09-16; arrival = as-of + average lead time):
    V-2002 0.94, A, 9 days -> 09-13, slack 3 days: eligible
    V-2003 0.81, B, 35 days -> 10-09: fails on-time, quality, arrival
    V-2001 0.72, A, 21 days -> 09-25: the vendor of the delayed line; fails on-time, arrival (and is the incumbent)

Plan for MP-1010-8891: need 200. Transfer min(160, 200) = 160 from MP-1020-8891, arriving by 09-16; supplier V-2002 for the
    remaining 40, arriving 09-13. Fallback without the transfer: V-2002 alone for 200.
    after the plan: 09-13 +40 -> 160 | 09-16 +160 -180 -> 140 | 09-18 -140 -> 0 | 09-25 +400 -> 400: lowest 0 on 09-18,
    safety stock 150 not held, 150 further units needed to hold it
"""
import json
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXPECTED = {
    "as_of": "2026-09-04",
    "causal_event": {"event_id": "EVT-0006", "line_id": "PDOC-4500001234-10", "vendor_id": "V-2001", "old_date": "2026-09-11",
                     "new_date": "2026-09-25", "reason": "Vendor capacity constraint", "timestamp": "2026-09-01T07:45:00Z"},
    "material_plants": {
        "MP-1010-8891": {"committed_lowest": -200, "full_lowest": -200, "peak_shortfall": 200, "peak_date": "2026-09-18",
                         "first_shortage": "2026-09-16", "back_to_zero": "2026-09-25",
                         "uncovered": {"MREQ-7001": 60, "MREQ-7002": 140},
                         "old_date_lowest": 120, "old_date_peak_shortfall": 0,
                         "target_a": 200, "target_b": 350, "target_b_old_date": 30,
                         "severity": "critical", "signals": {"S1", "S2", "S3"}, "quiet": set(),
                         "below_safety_at_as_of": True},
        "MP-1020-8891": {"committed_lowest": 260, "full_lowest": 220, "peak_shortfall": 0, "severity": "quiet",
                         "signals": set(), "quiet": {"Q1", "Q2", "Q3"}},
        "MP-1010-8892": {"committed_lowest": 340, "full_lowest": 250, "peak_shortfall": 0, "severity": "quiet",
                         "signals": set(), "quiet": {"Q1", "Q5"}},
        "MP-1030-8892": {"committed_lowest": 180, "full_lowest": 180, "peak_shortfall": 0, "severity": "quiet",
                         "signals": set(), "quiet": {"Q1"}},
        "MP-1020-7400": {"committed_lowest": 900, "full_lowest": 900, "peak_shortfall": 0, "severity": "quiet",
                         "signals": set(), "quiet": {"Q1", "Q2", "Q3"}},
    },
    "spare": {   # sender: (default, forecast ignored, counting own inbound)
        "MP-1020-8891": (160, 200, 160),
        "MP-1030-8892": (80, 80, 80),
        "MP-1010-8892": (130, 220, 130),
        "MP-1010-8891": (0, 0, 0),
    },
    "transfer_candidates": {"MP-1010-8891": ["MP-1020-8891"], "MP-1020-8891": ["MP-1010-8891"],
                            "MP-1010-8892": ["MP-1030-8892"], "MP-1030-8892": ["MP-1010-8892"], "MP-1020-7400": []},
    "suppliers": {   # for MP-1010-8891
        "V-2002": {"eligible": True, "arrival": "2026-09-13", "slack_days": 3, "fails": set()},
        "V-2003": {"eligible": False, "arrival": "2026-10-09", "fails": {"on_time", "quality", "arrival"}},
        "V-2001": {"eligible": False, "arrival": "2026-09-25", "fails": {"is_incumbent", "on_time", "arrival"}},
    },
    "plan": {"need": 200, "transfer": {"from": "MP-1020-8891", "quantity": 160, "needed_by": "2026-09-16"},
             "supplier": {"vendor_id": "V-2002", "quantity": 40, "arrival": "2026-09-13"},
             "fallback_supplier_quantity": 200, "lowest_after_plan": 0, "lowest_after_plan_date": "2026-09-18",
             "safety_gap_after_plan": 150},
}


# ---- an independent derivation from the raw JSON, used only to prove the literals above ------------------------------------
def _derive():
    data = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
    obj = {name: spec["records"] for name, spec in data["objects"].items()}
    as_of = data["metadata"]["asOfDate"]
    plants = {r["materialPlantId"]: r for r in obj["MaterialPlant"]}
    vendors = {r["vendorId"]: r for r in obj["Vendor"]}
    open_lines = ("Open", "Confirmed", "Delayed", "PartiallyReceived")

    def timeline(mp, forecast, line_dates=None, skip_line=None, extra=()):
        events = []   # (date, order, change): inbound (0) before demand (1) on the same date
        for r in obj["MaterialRequirements"]:
            if r["materialPlantId"] == mp and r["status"] in ("Open", "PartiallyCovered"):
                if forecast or r["requirementType"] != "Forecast":
                    events.append((max(r["requirementDate"], as_of), 1, -r["requirementQuantity"], r["requirementId"]))
        for r in obj["PurchaseDocumentLine"]:
            if r["materialPlantId"] == mp and r["lineStatus"] in open_lines and r["purchaseDocumentLineId"] != skip_line:
                when = (line_dates or {}).get(r["purchaseDocumentLineId"], r["confirmedDeliveryDate"])
                events.append((max(when, as_of), 0, r["orderedQuantity"] - r["goodsReceiptQuantity"], r["purchaseDocumentLineId"]))
        events.extend(extra)
        events.sort()
        balance, steps = plants[mp]["onHandQuantity"], []
        for when, _, change, key in events:
            balance += change
            steps.append((when, balance, key))
        return plants[mp]["onHandQuantity"], steps

    def summary(start, steps):
        lowest = min([start] + [b for _, b, _ in steps])
        first = next((d for d, b, _ in steps if b < 0), None)
        back = next((d for d, b, _ in steps if first and d > first and b >= 0), None)
        lowest_date = next((d for d, b, _ in steps if b == lowest), as_of)   # the as-of date when the start is the lowest point
        return {"lowest": lowest, "peak": max(0, -lowest), "first": first, "back": back, "lowest_date": lowest_date,
                "peak_date": lowest_date if lowest < 0 else None}

    result = {"as_of": as_of, "mp": {}, "spare": {}}
    for mp in plants:
        committed = summary(*timeline(mp, False))
        full = summary(*timeline(mp, True))
        entry = {"committed_lowest": committed["lowest"], "full_lowest": full["lowest"], "peak_shortfall": committed["peak"],
                 "first_shortage": committed["first"], "back_to_zero": committed["back"], "peak_date": committed["peak_date"]}
        start, steps = timeline(mp, False)
        uncovered = {}
        for when, bal, key in steps:
            if key.startswith("MREQ") and bal < 0:
                requirement = next(r for r in obj["MaterialRequirements"] if r["requirementId"] == key)
                uncovered[key] = min(requirement["requirementQuantity"], -bal)
        entry["uncovered"] = uncovered
        entry["safety_stock"] = plants[mp]["safetyStock"]
        result["mp"][mp] = entry
    # counterfactual
    old = next(e for e in data["events"]["records"] if e["activity"] == "Delivery Date Changed")["attributes"]["oldConfirmedDeliveryDate"]
    cf = summary(*timeline("MP-1010-8891", False, line_dates={"PDOC-4500001234-10": old}))
    result["old_date"] = cf
    # spare stock of a sender
    for mp in plants:
        ss = plants[mp]["safetyStock"]
        def spare(forecast, own_inbound):
            start, steps = timeline(mp, forecast)
            if not own_inbound:
                start, steps = timeline_without_inbound(mp, forecast)
            lowest = min([start] + [b for _, b, _ in steps])
            return max(0, lowest - ss)
        def timeline_without_inbound(mp_, forecast):
            events = sorted((max(r["requirementDate"], as_of), -r["requirementQuantity"]) for r in obj["MaterialRequirements"]
                            if r["materialPlantId"] == mp_ and r["status"] in ("Open", "PartiallyCovered")
                            and (forecast or r["requirementType"] != "Forecast"))
            b, steps = plants[mp_]["onHandQuantity"], []
            for when, change in events:
                b += change
                steps.append((when, b, ""))
            return plants[mp_]["onHandQuantity"], steps
        result["spare"][mp] = (spare(True, False), spare(False, False), spare(True, True))
    # plan for the at-risk material-plant: transfer arrives on the first uncovered date, supplier on as-of + lead time
    first = result["mp"]["MP-1010-8891"]["first_shortage"]
    supplier_arrival = (date.fromisoformat(as_of) + timedelta(days=vendors["V-2002"]["avgLeadTimeDays"])).isoformat()
    extra = [(first, 0, 160, "TRANSFER"), (supplier_arrival, 0, 40, "V-2002")]
    plan = summary(*timeline("MP-1010-8891", False, extra=extra))
    result["plan"] = plan
    result["suppliers"] = {v: (date.fromisoformat(as_of) + timedelta(days=vendors[v]["avgLeadTimeDays"])).isoformat() for v in vendors}
    return result


class ExpectedValuesAreRightTests(unittest.TestCase):
    """The hand-derived literals are reproduced by an independent derivation from the raw records."""

    @classmethod
    def setUpClass(cls):
        cls.derived = _derive()

    def test_the_as_of_date(self):
        self.assertEqual(self.derived["as_of"], EXPECTED["as_of"])

    def test_the_projection_of_every_material_plant(self):
        for mp, expected in EXPECTED["material_plants"].items():
            got = self.derived["mp"][mp]
            for key in ("committed_lowest", "full_lowest", "peak_shortfall"):
                self.assertEqual(got[key], expected[key], f"{mp} {key}")

    def test_the_at_risk_case_in_detail(self):
        expected, got = EXPECTED["material_plants"]["MP-1010-8891"], self.derived["mp"]["MP-1010-8891"]
        for key in ("peak_date", "first_shortage", "back_to_zero", "uncovered"):
            self.assertEqual(got[key], expected[key], key)
        self.assertEqual(got["peak_shortfall"], expected["target_a"])
        self.assertEqual(got["safety_stock"] - got["committed_lowest"], expected["target_b"])
        self.assertTrue(plants_on_hand_below_safety())

    def test_the_counterfactual_with_the_old_date(self):
        expected = EXPECTED["material_plants"]["MP-1010-8891"]
        self.assertEqual(self.derived["old_date"]["lowest"], expected["old_date_lowest"])
        self.assertEqual(self.derived["old_date"]["peak"], expected["old_date_peak_shortfall"])
        self.assertEqual(150 - self.derived["old_date"]["lowest"], expected["target_b_old_date"])

    def test_no_other_material_plant_has_a_committed_shortfall(self):
        short = {mp for mp, e in self.derived["mp"].items() if e["peak_shortfall"] > 0}
        self.assertEqual(short, {"MP-1010-8891"})

    def test_spare_stock_of_every_sender(self):
        for mp, expected in EXPECTED["spare"].items():
            self.assertEqual(self.derived["spare"][mp], expected, mp)

    def test_transfer_candidates_are_the_same_material_at_other_plants(self):
        data = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
        records = data["objects"]["MaterialPlant"]["records"]
        for mp, expected in EXPECTED["transfer_candidates"].items():
            me = next(r for r in records if r["materialPlantId"] == mp)
            others = sorted(r["materialPlantId"] for r in records if r["materialId"] == me["materialId"] and r["plantId"] != me["plantId"])
            self.assertEqual(others, expected, mp)

    def test_approved_vendors_of_the_at_risk_material_plant(self):
        data = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
        approved = sorted(v["vendorId"] for v in data["objects"]["Vendor"]["records"] if "MP-1010-8891" in v["approvedForMaterials"])
        self.assertEqual(approved, sorted(EXPECTED["suppliers"]))

    def test_supplier_arrival_dates(self):
        for vendor, expected in EXPECTED["suppliers"].items():
            self.assertEqual(self.derived["suppliers"][vendor], expected["arrival"], vendor)
        first = date.fromisoformat(EXPECTED["material_plants"]["MP-1010-8891"]["first_shortage"])
        slack = (first - date.fromisoformat(EXPECTED["suppliers"]["V-2002"]["arrival"])).days
        self.assertEqual(slack, EXPECTED["suppliers"]["V-2002"]["slack_days"])

    def test_the_plan_and_its_balance(self):
        plan = EXPECTED["plan"]
        self.assertEqual(plan["transfer"]["quantity"] + plan["supplier"]["quantity"], plan["need"])
        self.assertEqual(plan["transfer"]["quantity"], min(EXPECTED["spare"]["MP-1020-8891"][0], plan["need"]))
        self.assertEqual(plan["fallback_supplier_quantity"], plan["need"])
        got = self.derived["plan"]
        self.assertEqual(got["lowest"], plan["lowest_after_plan"])
        self.assertEqual(got["lowest_date"], plan["lowest_after_plan_date"])
        self.assertEqual(150 - got["lowest"], plan["safety_gap_after_plan"])

    def test_the_causal_event_is_in_the_data(self):
        data = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
        event = next(e for e in data["events"]["records"] if e["eventId"] == EXPECTED["causal_event"]["event_id"])
        causal = EXPECTED["causal_event"]
        self.assertEqual((event["objectId"], event["timestamp"], event["attributes"]["reason"]),
                         (causal["line_id"], causal["timestamp"], causal["reason"]))
        self.assertEqual((event["attributes"]["oldConfirmedDeliveryDate"], event["attributes"]["newConfirmedDeliveryDate"]),
                         (causal["old_date"], causal["new_date"]))


def plants_on_hand_below_safety():
    data = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
    plant = next(r for r in data["objects"]["MaterialPlant"]["records"] if r["materialPlantId"] == "MP-1010-8891")
    return plant["onHandQuantity"] < plant["safetyStock"]


if __name__ == "__main__":
    unittest.main()

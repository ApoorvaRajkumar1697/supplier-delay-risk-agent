"""Generated checks: many small datasets made by seeded random changes to the sample, each held to rules that must be true for any data.

Two kinds of check. (1) The projected balance is compared with a separate day-by-day simulation that shares no code with the app.
(2) Properties of detection and resolution: nothing is over-secured, a sender is never overdrawn, a plan that closes its need leaves
the balance where the need says it should, and no call fails. The seeds are fixed, so a failure names a seed that can be replayed.
"""
import copy
import json
import random
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from app.context import ContextStore
from app.data import Dataset
from app.projection import project
from app.resolution import resolve_all, spare_stock
from app.tools import Toolbox

ROOT = Path(__file__).resolve().parents[1]
RAW = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
SEEDS = range(60)
OPEN_LINE = {"Open", "Confirmed", "Delayed", "PartiallyReceived"}
OPEN_DEMAND = {"Open", "PartiallyCovered"}


def mutated(seed):
    """The sample with seeded random changes to quantities, dates, priorities, statuses, vendor figures and approvals."""
    rnd = random.Random(seed)
    data = copy.deepcopy(RAW)
    objects = data["objects"]
    for r in objects["MaterialPlant"]["records"]:
        if rnd.random() < .6:
            r["onHandQuantity"] = rnd.choice([0, 20, 60, 100, 120, 150, 260, 400, 800])
        if rnd.random() < .4:
            r["safetyStock"] = rnd.choice([0, 50, 100, 150, 300])
    demands = objects["MaterialRequirements"]["records"]
    for r in demands:
        if rnd.random() < .5:
            r["requirementQuantity"] = rnd.choice([10, 50, 100, 180, 300, 700])
        if rnd.random() < .3:
            r["requirementDate"] = rnd.choice(["2026-08-30", "2026-09-04", "2026-09-10", "2026-09-16", "2026-09-30", "2026-11-01"])
        if rnd.random() < .3:
            r["priority"] = rnd.choice(["High", "Medium", "Low"])
        if rnd.random() < .2:
            r["status"] = rnd.choice(["Open", "Covered", "PartiallyCovered"])
        if rnd.random() < .2:
            r["requirementType"] = rnd.choice(["SalesOrder", "ProductionOrder", "Forecast"])
    plants = [m["materialPlantId"] for m in objects["MaterialPlant"]["records"]]
    for i in range(rnd.randint(0, 4)):
        demands.append({"requirementId": "MREQ-G%d" % i, "materialPlantId": rnd.choice(plants),
                        "requirementType": rnd.choice(["SalesOrder", "ProductionOrder", "Forecast"]),
                        "requirementQuantity": rnd.choice([10, 100, 500]), "requirementDate": rnd.choice(["2026-09-08", "2026-09-20", "2026-10-10"]),
                        "priority": rnd.choice(["High", "Medium", "Low"]), "status": "Open"})
    for r in objects["PurchaseDocumentLine"]["records"]:
        if rnd.random() < .4:
            r["confirmedDeliveryDate"] = rnd.choice(["2026-09-01", "2026-09-11", "2026-09-25", "2026-10-20"])
        if rnd.random() < .3:
            r["orderedQuantity"] = rnd.choice([100, 400, 900])
        if rnd.random() < .2:
            r["goodsReceiptQuantity"] = rnd.choice([0, 50, 100])
        if rnd.random() < .2:
            r["lineStatus"] = rnd.choice(["Open", "Confirmed", "Delayed", "PartiallyReceived", "Received"])
    for v in objects["Vendor"]["records"]:
        if rnd.random() < .4:
            v["onTimeDeliveryRate"] = rnd.choice([0.5, 0.89, 0.9, 0.91, 0.99])
        if rnd.random() < .3:
            v["qualityRating"] = rnd.choice(["A", "B", "C"])
        if rnd.random() < .4:
            v["avgLeadTimeDays"] = rnd.choice([1, 9, 12, 13, 40])
        if rnd.random() < .3:
            v["approvedForMaterials"] = rnd.sample(plants, rnd.randint(0, len(plants)))
    return data


def simulate(data, material_plant_id, view):
    """Day by day, written separately from the app: stock on hand at the end of each day, from the as-of date to the last event."""
    as_of = date.fromisoformat(data["metadata"]["asOfDate"])
    objects = data["objects"]
    plant = next(m for m in objects["MaterialPlant"]["records"] if m["materialPlantId"] == material_plant_id)
    types = {"SalesOrder", "ProductionOrder"} | ({"Forecast"} if view == "full" else set())
    out = [(max(date.fromisoformat(r["requirementDate"]), as_of), r["requirementQuantity"]) for r in objects["MaterialRequirements"]["records"]
           if r["materialPlantId"] == material_plant_id and r["status"] in OPEN_DEMAND and r["requirementType"] in types]
    inn = [(max(date.fromisoformat(l["confirmedDeliveryDate"]), as_of), l["orderedQuantity"] - l["goodsReceiptQuantity"])
           for l in objects["PurchaseDocumentLine"]["records"]
           if l["materialPlantId"] == material_plant_id and l["lineStatus"] in OPEN_LINE and l["orderedQuantity"] - l["goodsReceiptQuantity"] > 0]
    last = max([d for d, _ in out + inn] + [as_of])
    balance, series, day = plant["onHandQuantity"], [(as_of, plant["onHandQuantity"])], as_of
    while day <= last:
        balance += sum(q for d, q in inn if d == day) - sum(q for d, q in out if d == day)
        series.append((day, balance))
        day += timedelta(days=1)
    lowest = min(b for _, b in series)
    short = [d for d, b in series[1:] if b < 0]
    return {"lowest_balance": lowest, "peak_shortfall": max(0, -lowest), "end_balance": balance,
            "first_shortage_date": short[0].isoformat() if short else None}


class GeneratedTests(unittest.TestCase):
    def open_box(self, seed):
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = Path(folder) / "data.json"
        data = mutated(seed)
        path.write_text(json.dumps(data), encoding="utf-8")
        box = Toolbox(Dataset(path), ContextStore())
        self.addCleanup(box.close)
        return data, box

    def test_the_projection_matches_a_separate_day_by_day_simulation(self):
        for seed in SEEDS:
            data, box = self.open_box(seed)
            for plant in box.data.material_plants():
                for view in ("committed", "full"):
                    got = project(box.data, box.context, plant["material_plant_id"], view)
                    want = simulate(data, plant["material_plant_id"], view)
                    self.assertEqual({k: got[k] for k in want}, want, (seed, plant["material_plant_id"], view))

    def test_properties_of_detection_and_resolution(self):
        for seed in SEEDS:
            _, box = self.open_box(seed)
            context = box.context
            box.call("scan_plants")
            evaluations, resolved = resolve_all(box.data, context)
            taken = Counter()
            for mp, (evaluation, result) in resolved.items():
                where = (seed, mp)
                committed = evaluation["committed"]
                goal = result["goal"]
                self.assertEqual(goal["need"], result["need_units"], where)
                if goal["kind"] == "cover_shortfall":
                    self.assertEqual(goal["need"], committed["target_a"], where)
                if evaluation["severity"] == "critical":
                    self.assertTrue(committed["uncovered"], where)
                plan = result["plan"]
                if not plan:
                    continue
                self.assertLessEqual(plan["units_secured"], plan["need_units"], where)
                self.assertTrue(all(s["quantity"] > 0 for s in plan["steps"]), where)
                after = plan["balance_after_plan"]
                if plan["need_closed"] and goal["kind"] == "cover_shortfall":
                    self.assertGreaterEqual(after["lowest_balance"], 0, where)
                if plan["need_closed"] and goal["kind"] == "hold_safety_stock" and goal["deadline"]:
                    self.assertIsNotNone(after["holds_safety_stock_from"], where)
                    self.assertLessEqual(after["holds_safety_stock_from"], goal["deadline"], where)
                if not plan["need_closed"] and goal["kind"] == "cover_shortfall":
                    self.assertGreaterEqual(after["lowest_balance"], -plan["remaining_gap_units"], where)
                covered = sum(c["covered_by_plan"] for c in plan["coverage"])
                self.assertEqual(covered, plan["units_secured"] if goal["kind"] == "cover_shortfall" else 0, where)
                for step in plan["steps"]:
                    if step["option"] == "transfer":
                        taken[step["source_id"]] += step["quantity"]
            for sender, quantity in taken.items():
                self.assertLessEqual(quantity, spare_stock(box.data, context, sender)["spare"], (seed, sender))
            for plant in box.data.material_plants():
                self.assertTrue(box.call("assess_risk", {"material_plant_id": plant["material_plant_id"]})["found"])


if __name__ == "__main__":
    unittest.main()

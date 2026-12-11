"""Tests for app/data.py and app/context.py, and the code-level properties that hold for everything under app/."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from app.context import CONTEXT_DIR, ContextStore
from app.data import Dataset
from test_expected_values import EXPECTED

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
RAW = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))


def raw_records(object_type):
    return RAW["objects"][object_type]["records"]


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Dataset()

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    def test_the_as_of_date_is_the_dataset_date(self):
        self.assertEqual(self.data.as_of, RAW["metadata"]["asOfDate"])
        self.assertEqual(self.data.as_of, EXPECTED["as_of"])

    def test_the_as_of_date_follows_the_data_not_the_clock(self):
        moved = json.loads(json.dumps(RAW))
        moved["metadata"]["asOfDate"] = "2026-10-01"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "moved.json"
            path.write_text(json.dumps(moved), encoding="utf-8")
            other = Dataset(path)
            try:
                self.assertEqual(other.as_of, "2026-10-01")
            finally:
                other.close()

    def test_the_loaded_data_passes_the_integrity_report(self):
        self.assertTrue(self.data.integrity["ok"])
        self.assertEqual(self.data.integrity["quality_findings"], [])

    def test_material_plants_match_the_source(self):
        ids = [m["material_plant_id"] for m in self.data.material_plants()]
        self.assertEqual(ids, sorted(r["materialPlantId"] for r in raw_records("MaterialPlant")))
        self.assertIsNone(self.data.material_plant("MP-NONE"))
        self.assertEqual(self.data.material_plant("MP-1010-8891")["safety_stock"], 150)

    def test_demands_match_the_source_for_every_material_plant(self):
        for mp in self.data.material_plants():
            raw = sorted((r["requirementId"], r["requirementQuantity"], r["requirementDate"], r["priority"], r["requirementType"])
                         for r in raw_records("MaterialRequirements") if r["materialPlantId"] == mp["material_plant_id"])
            got = sorted((d["requirement_id"], d["requirement_quantity"], d["requirement_date"], d["priority"], d["requirement_type"])
                         for d in self.data.demands(mp["material_plant_id"]))
            self.assertEqual(got, raw, mp["material_plant_id"])

    def test_inbound_lines_carry_their_vendor(self):
        lines = {l["purchase_document_line_id"]: l for l in self.data.inbound_lines("MP-1010-8891")}
        self.assertEqual(list(lines), ["PDOC-4500001234-10"])
        line = lines["PDOC-4500001234-10"]
        self.assertEqual((line["vendor_id"], line["ordered_quantity"], line["confirmed_delivery_date"], line["line_status"]),
                         ("V-2001", 400, "2026-09-25", "Delayed"))
        self.assertEqual((line["on_time_delivery_rate"], line["quality_rating"], line["avg_lead_time_days"]), (0.72, "A", 21))

    def test_every_line_is_reachable_through_exactly_one_material_plant(self):
        seen = [l["purchase_document_line_id"] for mp in self.data.material_plants() for l in self.data.inbound_lines(mp["material_plant_id"])]
        self.assertEqual(sorted(seen), sorted(r["purchaseDocumentLineId"] for r in raw_records("PurchaseDocumentLine")))

    def test_approved_vendors_come_from_the_junction_table(self):
        for mp in self.data.material_plants():
            raw = sorted(v["vendorId"] for v in raw_records("Vendor") if mp["material_plant_id"] in v["approvedForMaterials"])
            self.assertEqual([v["vendor_id"] for v in self.data.approved_vendors(mp["material_plant_id"])], raw)

    def test_transfer_candidates_are_the_same_material_at_other_plants(self):
        for mp, expected in EXPECTED["transfer_candidates"].items():
            self.assertEqual([o["material_plant_id"] for o in self.data.other_plants_with_same_material(mp)], expected, mp)

    def test_events_are_filtered_and_decoded(self):
        changed = self.data.events(activity="Delivery Date Changed")
        self.assertEqual([e["event_id"] for e in changed], [EXPECTED["causal_event"]["event_id"]])
        self.assertEqual(changed[0]["attributes"]["newConfirmedDeliveryDate"], EXPECTED["causal_event"]["new_date"])
        on_line = self.data.events(object_id="PDOC-4500001234-10")
        self.assertEqual([e["timestamp"] for e in on_line], sorted(e["timestamp"] for e in on_line))
        self.assertGreaterEqual(len(on_line), 3)
        self.assertEqual(self.data.events(object_id="NO-SUCH"), [])

    def test_unknown_ids_give_nothing_not_an_error(self):
        self.assertIsNone(self.data.vendor("V-NONE"))
        self.assertIsNone(self.data.line("NO-LINE"))
        self.assertEqual(self.data.demands("MP-NONE"), [])
        self.assertEqual(self.data.approved_vendors("MP-NONE"), [])


class ContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = ContextStore()

    def yaml(self, name):
        return yaml.safe_load((CONTEXT_DIR / name).read_text(encoding="utf-8"))

    def test_parameters_are_the_values_in_the_files(self):
        signals, playbook = self.yaml("risk_signals.yaml")["parameters"], self.yaml("resolution_playbook.yaml")["parameters"]
        for name, value in list(signals.items()) + list(playbook.items()):
            self.assertEqual(self.store.parameter(name), value, name)
        self.assertEqual(set(self.store.parameters()), set(signals) | set(playbook))

    def test_an_unknown_parameter_raises_instead_of_defaulting(self):
        with self.assertRaises(KeyError):
            self.store.parameter("on_time_barr")

    def test_a_changed_file_changes_the_parameter(self):
        """The store reads the files; nothing is cached in code."""
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "context-model"
            shutil.copytree(CONTEXT_DIR, copy)
            path = copy / "risk_signals.yaml"
            path.write_text(path.read_text(encoding="utf-8").replace("on_time_bar: 0.90", "on_time_bar: 0.85"), encoding="utf-8")
            self.assertEqual(ContextStore(copy).parameter("on_time_bar"), 0.85)
        self.assertEqual(self.store.parameter("on_time_bar"), 0.9)

    def test_the_always_loaded_documents_are_the_manifest_ones_in_full(self):
        always = {f["path"] for f in self.store.files() if f["load"] == "always"}
        documents = self.store.always_documents()
        self.assertEqual({d["path"] for d in documents}, always)
        for d in documents:
            self.assertEqual(d["text"], (CONTEXT_DIR / d["path"]).read_text(encoding="utf-8"))
            self.assertFalse(d["truncated"])

    def test_assumptions(self):
        self.assertEqual([a["id"] for a in self.store.assumptions_for(["A10", "A2", "A2", "A1"])], ["A1", "A2", "A10"])
        with self.assertRaises(KeyError):
            self.store.assumptions_for(["A999"])

    def test_policies_constraints_and_rules_are_readable(self):
        self.assertEqual([p["id"] for p in self.store.policies()][:2], ["P1", "P2"])
        self.assertTrue(self.store.constraints())
        self.assertEqual(self.store.rule("BR-08")["kind"], "resolve")

    def paths(self, topic, budget=12000):
        return [d["path"] for d in self.store.retrieve(topic, budget)["documents"]]

    def test_retrieval_finds_the_file_for_the_topic(self):
        self.assertEqual(self.paths("vendor on-time rate and quality")[0], "objects/Vendor.md")
        self.assertEqual(self.paths("the delivery date changed event history")[0], "objects/Event.md")
        self.assertEqual(self.paths("options: alternate supplier, expedite, partial split, fallback")[0], "resolution_playbook.yaml")

    def test_a_question_about_reliability_reaches_the_assumptions_on_the_bar_under_any_of_its_words(self):
        for topic in ("supplier reliability", "unreliable", "when is a vendor reliable", "on-time bar"):
            self.assertIn("assumptions.yaml", self.paths(topic), topic)

    def test_retrieval_is_deterministic_and_ignores_case_and_punctuation(self):
        self.assertEqual(self.paths("Vendor, ON-TIME rate!"), self.paths("vendor on time rate"))

    def test_retrieval_respects_the_budget_and_marks_a_cut(self):
        out = self.store.retrieve("business rules customer preferences interview", budget_chars=1500)
        self.assertLessEqual(sum(len(d["text"]) for d in out["documents"]), 1500 + 60)
        self.assertTrue(any(d["truncated"] for d in out["documents"]))
        for d in out["documents"]:
            if d["truncated"]:
                self.assertIn("[cut: the file continues]", d["text"])

    def test_retrieval_with_nothing_matching_lists_the_topics(self):
        out = self.store.retrieve("zzz qqq")
        self.assertEqual(out["documents"], [])
        self.assertIn("vendor", out["topics_available"])


class CodeProperties(unittest.TestCase):
    """Properties of everything under app/: they hold for modules added later, so the checks scan the files."""

    def sources(self):
        return {p.name: p.read_text(encoding="utf-8") for p in APP.glob("*.py")}

    def test_no_module_reads_the_clock(self):
        for name, text in self.sources().items():
            self.assertIsNone(re.search(r"date\.today|datetime\.now|utcnow|time\.time\(|time\.localtime", text), name)

    def test_no_parameter_value_is_repeated_in_code(self):
        numbers = [v for v in ContextStore().parameters().values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        self.assertTrue(numbers, "at least the on-time bar is numeric")
        for name, text in self.sources().items():
            for value in numbers:
                forms = {repr(value), str(value), "%.2f" % value}
                for form in forms:
                    self.assertIsNone(re.search(r"(?<![\w.])%s(?![\w.])" % re.escape(form), text), f"{name} repeats {form}")

    def test_only_the_model_client_may_use_the_network(self):
        for name, text in self.sources().items():
            if name == "llm.py":
                continue
            if name in ("web.py", "page.py"):     # the local page serves (http.server) and encodes links (urllib.parse); it never makes a request
                self.assertIsNone(re.search(r"^\s*(import|from)\s+(socket|requests|ssl|http\.client|urllib\.request|urllib\.error)\b", text, re.M), name)
            else:
                self.assertIsNone(re.search(r"^\s*(import|from)\s+(socket|http|urllib|requests|ssl)\b", text, re.M), name)

    def test_the_data_module_holds_no_business_rule(self):
        text = (APP / "data.py").read_text(encoding="utf-8")
        for token in ("Forecast", "ProductionOrder", "SalesOrder", "Open'", "Delayed", "safety"):
            self.assertNotIn(token, text.replace("safety_stock", ""), token)
        self.assertIsNone(re.search(r"(?<![\w.])\d+\.\d+(?![\w.])", text))


if __name__ == "__main__":
    unittest.main()

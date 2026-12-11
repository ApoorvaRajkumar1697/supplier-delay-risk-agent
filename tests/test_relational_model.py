"""Tests for the relational layer: the schema, the loader and the integrity report."""
import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module():
    spec = importlib.util.spec_from_file_location("build_db", ROOT / "data-model" / "build_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_db_module = load_module()
SOURCE = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
TABLE_OF = {name: table for name, (table, _) in build_db_module.OBJECT_TABLES.items()}
EXPECTED_TABLES = {"dataset_metadata", "vendor", "material_plant", "vendor_material_plant_approval", "material_requirements",
                   "purchase_requirement", "purchase_document", "purchase_document_line", "event"}


def snake(name):
    return build_db_module.snake(name)


class Connects:
    """Opens a database for a test and closes it afterwards."""
    def connect(self):
        conn = build_db_module.build_db()
        self.addCleanup(conn.close)
        return conn


class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = build_db_module.build_db()
        cls.addClassCleanup(cls.conn.close)

    def test_the_nine_tables_exist(self):
        names = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(names, EXPECTED_TABLES)

    def test_every_source_attribute_is_a_column(self):
        for object_type, spec in SOURCE["objects"].items():
            columns = {r[1] for r in self.conn.execute(f"PRAGMA table_info({TABLE_OF[object_type]})")}
            for attribute in spec["attributes"]:
                if attribute == "approvedForMaterials":
                    continue                                     # becomes the junction table
                self.assertIn(snake(attribute), columns, f"{object_type}.{attribute}")

    def test_primary_keys_match_the_source(self):
        for object_type, spec in SOURCE["objects"].items():
            pk = [r[1] for r in self.conn.execute(f"PRAGMA table_info({TABLE_OF[object_type]})") if r[5]]
            self.assertEqual(pk, [snake(spec["primaryKey"])], object_type)

    def test_every_foreign_key_in_the_source_attributes_is_declared(self):
        for object_type, spec in SOURCE["objects"].items():
            declared = {(r[3], r[2], r[4]) for r in self.conn.execute(f"PRAGMA foreign_key_list({TABLE_OF[object_type]})")}
            for attribute, meta in spec["attributes"].items():
                if "foreignKey" in meta:
                    parent_type, parent_attr = meta["foreignKey"].split(".")
                    self.assertIn((snake(attribute), TABLE_OF[parent_type], snake(parent_attr)), declared,
                                  f"{object_type}.{attribute}")

    def test_every_source_relationship_is_a_key_or_a_junction(self):
        for rel in SOURCE["relationships"]:
            if rel["cardinality"] == "many-to-one":
                fks = {(r[3], r[2]) for r in self.conn.execute(f"PRAGMA foreign_key_list({TABLE_OF[rel['from']]})")}
                self.assertIn((snake(rel["via"]), TABLE_OF[rel["to"]]), fks, rel)
            else:
                self.assertEqual(rel["cardinality"], "many-to-many")
                fks = {r[2] for r in self.conn.execute("PRAGMA foreign_key_list(vendor_material_plant_approval)")}
                self.assertEqual(fks, {"vendor", "material_plant"})
                pk = {r[1] for r in self.conn.execute("PRAGMA table_info(vendor_material_plant_approval)") if r[5]}
                self.assertEqual(pk, {"vendor_id", "material_plant_id"})

    def test_the_unique_keys_exist(self):
        def unique_sets(table):
            out = []
            for _, name, unique, *_ in self.conn.execute(f"PRAGMA index_list({table})"):
                if unique:
                    out.append(tuple(r[2] for r in self.conn.execute(f"PRAGMA index_info({name})")))
            return out
        self.assertIn(("material_id", "plant_id"), unique_sets("material_plant"))
        self.assertIn(("purchase_document_id", "line_number"), unique_sets("purchase_document_line"))

    def test_the_schema_holds_no_business_thresholds(self):
        sql = (ROOT / "data-model" / "schema.sql").read_text(encoding="utf-8").lower()
        for word in ("on_time_bar", "0.9", "reliab", "critical", "severity", "shortfall"):
            self.assertNotIn(word, sql, word)


class ConstraintTests(Connects, unittest.TestCase):
    def setUp(self):
        self.conn = self.connect()
        self.conn.execute("PRAGMA foreign_keys = ON")

    def rejects(self, sql, args=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(sql, args)

    def test_a_value_that_looks_wrong_is_loaded_not_rejected(self):
        """The schema does not guess what the source's values mean; the integrity report shows them instead."""
        self.conn.execute("INSERT INTO vendor VALUES ('V-X', 'n', 'DE', 5, 1.5, 'A')")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM vendor WHERE vendor_id = 'V-X'").fetchone()[0], 1)

    def test_an_unknown_quality_tier_is_rejected(self):
        self.rejects("INSERT INTO vendor VALUES ('V-X', 'n', 'DE', 5, 0.5, 'D')")

    def test_a_demand_type_outside_the_enum_is_rejected(self):
        first = self.conn.execute("SELECT material_plant_id FROM material_plant").fetchone()[0]
        self.rejects("INSERT INTO material_requirements VALUES ('R-X', ?, 'Wish', 5, '2026-09-01', 'High', 'Open')", (first,))

    def test_a_demand_for_an_unknown_material_plant_is_rejected(self):
        self.rejects("INSERT INTO material_requirements VALUES ('R-X', 'MP-NONE', 'Forecast', 5, '2026-09-01', 'High', 'Open')")

    def test_a_duplicate_primary_key_is_rejected(self):
        vendor_id = self.conn.execute("SELECT vendor_id FROM vendor").fetchone()[0]
        self.rejects("INSERT INTO vendor VALUES (?, 'n', 'DE', 5, 0.5, 'A')", (vendor_id,))

    def test_a_duplicate_line_number_in_a_document_is_rejected(self):
        row = self.conn.execute("SELECT * FROM purchase_document_line").fetchone()
        clone = list(row)
        clone[0] = "NEW-LINE"                                   # new key, same document and line number
        self.rejects(f"INSERT INTO purchase_document_line VALUES ({', '.join('?' for _ in clone)})", clone)

    def test_an_event_about_an_unknown_object_type_loads_and_is_reported(self):
        """object_type is not enumerated in the source, so the schema does not reject it; the integrity report does."""
        self.conn.execute("INSERT INTO event VALUES ('EVT-X', 'Spaceship', 'x', 'a', '2026-09-01T00:00:00Z', '{}')")
        report = build_db_module.integrity_report(self.conn, SOURCE)
        self.assertFalse(report["ok"])
        self.assertIn("unknown object type", report["orphan_events"][0]["reason"])


class LoaderTests(Connects, unittest.TestCase):
    def test_row_counts_equal_the_source(self):
        conn = self.connect()
        report = build_db_module.integrity_report(conn, SOURCE)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["count_mismatches"], {})
        for object_type, spec in SOURCE["objects"].items():
            self.assertEqual(report["row_counts"][TABLE_OF[object_type]], len(spec["records"]))
        self.assertEqual(report["row_counts"]["event"], len(SOURCE["events"]["records"]))

    def test_the_approval_array_became_junction_rows(self):
        conn = self.connect()
        for vendor in SOURCE["objects"]["Vendor"]["records"]:
            rows = {r[0] for r in conn.execute("SELECT material_plant_id FROM vendor_material_plant_approval WHERE vendor_id = ?", (vendor["vendorId"],))}
            self.assertEqual(rows, set(vendor["approvedForMaterials"]), vendor["vendorId"])

    def test_the_as_of_date_comes_from_the_data(self):
        conn = self.connect()
        value = conn.execute("SELECT value FROM dataset_metadata WHERE key = 'as_of_date'").fetchone()[0]
        self.assertEqual(value, SOURCE["metadata"]["asOfDate"])

    def test_event_payloads_survive_as_json(self):
        conn = self.connect()
        for event in SOURCE["events"]["records"]:
            stored = conn.execute("SELECT attributes FROM event WHERE event_id = ?", (event["eventId"],)).fetchone()[0]
            self.assertEqual(json.loads(stored), event.get("attributes") or {}, event["eventId"])

    def test_every_value_is_loaded_unchanged(self):
        conn = self.connect()
        for object_type, spec in SOURCE["objects"].items():
            table, pk = build_db_module.OBJECT_TABLES[object_type]
            for record in spec["records"]:
                row = conn.execute(f"SELECT * FROM {table} WHERE {pk} = ?", (record[spec["primaryKey"]],)).fetchone()
                for attribute, value in record.items():
                    if attribute != "approvedForMaterials":
                        self.assertEqual(row[snake(attribute)], value, f"{object_type} {attribute}")

    def test_writing_a_file_and_overwriting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "run.db")
            build_db_module.build_db(path).close()
            build_db_module.build_db(path).close()               # a second build replaces the first
            conn = sqlite3.connect(path)
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM vendor").fetchone()[0], len(SOURCE["objects"]["Vendor"]["records"]))
            finally:
                conn.close()

    def test_the_command_line_prints_a_report_and_exits_zero(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = build_db_module.main([])
        self.assertEqual(code, 0)
        self.assertIn("Integrity: OK", out.getvalue())

    def test_camel_case_becomes_snake_case(self):
        self.assertEqual(snake("purchaseDocumentLineId"), "purchase_document_line_id")
        self.assertEqual(snake("onTimeDeliveryRate"), "on_time_delivery_rate")
        self.assertEqual(snake("name"), "name")


class IntegrityReportTests(Connects, unittest.TestCase):
    def setUp(self):
        self.conn = self.connect()
        self.conn.execute("PRAGMA foreign_keys = OFF")          # lets a test plant a broken row

    def test_a_dangling_foreign_key_is_reported(self):
        self.conn.execute("UPDATE purchase_document SET vendor_id = 'V-NONE'")
        report = build_db_module.integrity_report(self.conn, SOURCE)
        self.assertFalse(report["ok"])
        self.assertTrue(report["foreign_key_violations"])

    def test_an_event_about_a_missing_object_is_reported(self):
        self.conn.execute("INSERT INTO event VALUES ('EVT-X', 'PurchaseDocumentLine', 'NO-SUCH-LINE', 'a', '2026-09-01T00:00:00Z', '{}')")
        report = build_db_module.integrity_report(self.conn, SOURCE)
        self.assertFalse(report["ok"])
        self.assertEqual([o["event_id"] for o in report["orphan_events"]], ["EVT-X"])

    def test_a_missing_row_is_reported_as_a_count_mismatch(self):
        self.conn.execute("DELETE FROM material_requirements WHERE rowid = (SELECT MIN(rowid) FROM material_requirements)")
        report = build_db_module.integrity_report(self.conn, SOURCE)
        self.assertFalse(report["ok"])
        self.assertIn("material_requirements", report["count_mismatches"])

    def test_the_clean_database_has_no_findings(self):
        report = build_db_module.integrity_report(self.conn, SOURCE)
        self.assertEqual((report["foreign_key_violations"], report["orphan_events"], report["count_mismatches"],
                          report["quality_findings"]), ([], [], {}, []))
        self.assertTrue(report["ok"])

    def findings(self):
        return {(f["table"], f["column"], f["problem"]) for f in build_db_module.integrity_report(self.conn, SOURCE)["quality_findings"]}

    def test_a_rate_above_one_is_a_finding_not_a_failure(self):
        self.conn.execute("UPDATE vendor SET on_time_delivery_rate = 1.5")
        self.assertIn(("vendor", "on_time_delivery_rate", "outside 0 to 1"), self.findings())
        self.assertTrue(build_db_module.integrity_report(self.conn, SOURCE)["ok"])

    def test_a_malformed_date_is_a_finding(self):
        self.conn.execute("UPDATE material_requirements SET requirement_date = '1 Sep'")
        self.assertIn(("material_requirements", "requirement_date", "not an ISO date"), self.findings())

    def test_a_negative_quantity_is_a_finding(self):
        self.conn.execute("UPDATE material_plant SET on_hand_quantity = -1")
        self.assertIn(("material_plant", "on_hand_quantity", "negative"), self.findings())

    def test_more_received_than_ordered_is_a_finding(self):
        self.conn.execute("UPDATE purchase_document_line SET goods_receipt_quantity = ordered_quantity + 1")
        self.assertIn(("purchase_document_line", "goods_receipt_quantity", "more received than ordered"), self.findings())

    def test_a_malformed_timestamp_is_a_finding(self):
        self.conn.execute("UPDATE event SET timestamp = 'yesterday'")
        self.assertIn(("event", "timestamp", "not an ISO timestamp"), self.findings())


class DiagramTests(Connects, unittest.TestCase):
    def test_the_diagram_names_every_table_and_the_image_exists(self):
        text = (ROOT / "data-model" / "erd.md").read_text(encoding="utf-8")
        for table in EXPECTED_TABLES:
            self.assertIn(table, text, table)
        self.assertTrue((ROOT / "data-model" / "erd.png").stat().st_size > 1000)

    def test_the_diagram_names_every_column(self):
        text = (ROOT / "data-model" / "erd.md").read_text(encoding="utf-8")
        conn = self.connect()
        for table in EXPECTED_TABLES:
            for column in (r[1] for r in conn.execute(f"PRAGMA table_info({table})")):
                self.assertIn(column, text, f"{table}.{column}")


if __name__ == "__main__":
    unittest.main()

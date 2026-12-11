"""The relationship graph and the explore tool.

Joins are declared once (context-model/relationships.yaml) and built by one interpreter (app/graph.py). These tests check that the
declarations agree with the relational model, that the interpreter returns exactly what hand-written SQL returns (the SQL below is
the independent check, on the sample data and on generated datasets), that no join is written anywhere else, and that the explore tool
refuses what it must and reports what it finds.
"""
import copy
import json
import sqlite3
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from app import tools as tools_module
from app.data import Dataset
from app.graph import Graph, GraphError
from app.tools import ToolError, Toolbox
from test_generated import SEEDS, mutated

ROOT = Path(__file__).resolve().parents[1]
SPEC = yaml.safe_load((ROOT / "context-model" / "relationships.yaml").read_text(encoding="utf-8"))
SOURCE = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
AT_RISK = "MP-1010-8891"
LINE = "PDOC-4500001234-10"


# ------------------------------------------------------------------------------------------------ the independent check (hand-written SQL)
def hand(conn, sql, *args):
    return [dict(zip([c[0] for c in cursor.description], row)) for cursor in [conn.execute(sql, args)] for row in cursor.fetchall()]


def hand_other_plants(conn, mp):
    return hand(conn, "SELECT o.* FROM material_plant m JOIN material_plant o ON o.material_id = m.material_id AND o.plant_id <> m.plant_id "
                      "WHERE m.material_plant_id = ? ORDER BY o.material_plant_id", mp)


def hand_demands(conn, mp):
    return hand(conn, "SELECT * FROM material_requirements WHERE material_plant_id = ? ORDER BY requirement_date, requirement_id", mp)


def hand_inbound(conn, mp):
    return hand(conn, "SELECT l.*, d.vendor_id, d.document_date, d.status AS document_status, d.currency, "
                      "v.name AS vendor_name, v.on_time_delivery_rate, v.quality_rating, v.avg_lead_time_days "
                      "FROM purchase_document_line l JOIN purchase_document d ON d.purchase_document_id = l.purchase_document_id "
                      "JOIN vendor v ON v.vendor_id = d.vendor_id WHERE l.material_plant_id = ? "
                      "ORDER BY l.confirmed_delivery_date, l.purchase_document_line_id", mp)


def hand_approved(conn, mp):
    return hand(conn, "SELECT v.* FROM vendor v JOIN vendor_material_plant_approval a ON a.vendor_id = v.vendor_id "
                      "WHERE a.material_plant_id = ? ORDER BY v.vendor_id", mp)


def hand_line(conn, line_id):
    rows = hand(conn, "SELECT l.*, d.vendor_id FROM purchase_document_line l JOIN purchase_document d "
                      "ON d.purchase_document_id = l.purchase_document_id WHERE l.purchase_document_line_id = ?", line_id)
    return rows[0] if rows else None


def whole(rows):
    """The stored values with a whole-number float shown as an integer, as the data layer returns them."""
    return [{k: (int(v) if isinstance(v, float) and v.is_integer() else v) for k, v in row.items()} for row in rows]


def assert_same_as_hand(test, data):
    conn = data.conn
    for mp in [m["material_plant_id"] for m in data.material_plants()] + ["MP-0000-0000"]:
        test.assertEqual(data.other_plants_with_same_material(mp), whole(hand_other_plants(conn, mp)), mp)
        test.assertEqual(data.demands(mp), whole(hand_demands(conn, mp)), mp)
        test.assertEqual(data.inbound_lines(mp), whole(hand_inbound(conn, mp)), mp)
        test.assertEqual(data.approved_vendors(mp), whole(hand_approved(conn, mp)), mp)
    for (line_id,) in conn.execute("SELECT purchase_document_line_id FROM purchase_document_line").fetchall():
        test.assertEqual(data.line(line_id), whole([hand_line(conn, line_id)])[0], line_id)
    test.assertIsNone(data.line("PDOC-0-00"))


class EquivalenceTests(unittest.TestCase):
    def test_the_graph_returns_what_hand_written_sql_returns_on_the_sample_data(self):
        data = Dataset()
        self.addCleanup(data.close)
        assert_same_as_hand(self, data)

    def test_and_on_every_generated_dataset(self):
        for seed in SEEDS:
            folder = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, folder, True)
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(mutated(seed)), encoding="utf-8")
            data = Dataset(path)
            self.addCleanup(data.close)
            assert_same_as_hand(self, data)


class OrderAndValuesTests(unittest.TestCase):
    def test_rows_come_back_in_the_documented_order_whatever_the_order_of_the_source(self):
        """The order is stated by the data layer (date, then id), not inherited from the order the source happened to list records in."""
        data = copy.deepcopy(SOURCE)
        lines = data["objects"]["PurchaseDocumentLine"]["records"]
        original = next(l for l in lines if l["purchaseDocumentLineId"] == LINE)
        earlier = dict(original, purchaseDocumentLineId="PDOC-4500001234-20", lineNumber=20, confirmedDeliveryDate="2026-09-01")
        sameday = dict(original, purchaseDocumentLineId="PDOC-4500001234-15", lineNumber=15, confirmedDeliveryDate="2026-09-01")
        lines += [earlier, sameday]                       # stored after the original, so stored order is the opposite of date order
        demands = data["objects"]["MaterialRequirements"]["records"]
        demands.reverse()
        data["objects"]["Vendor"]["records"].reverse()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = Path(folder) / "data.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        reordered = Dataset(path)
        self.addCleanup(reordered.close)
        assert_same_as_hand(self, reordered)
        self.assertEqual([l["purchase_document_line_id"] for l in reordered.inbound_lines(AT_RISK)],
                         ["PDOC-4500001234-15", "PDOC-4500001234-20", LINE])
        dates = [(d["requirement_date"], d["requirement_id"]) for d in reordered.demands(AT_RISK)]
        self.assertGreater(len(dates), 1)
        self.assertEqual(dates, sorted(dates))
        vendors = [v["vendor_id"] for v in reordered.approved_vendors(AT_RISK)]
        self.assertEqual(vendors, sorted(vendors))

    def test_a_whole_number_is_returned_as_an_integer_everywhere(self):
        data = Dataset()
        self.addCleanup(data.close)
        row = data.graph.chain(data.conn, "MaterialPlant", "material_plant_id", AT_RISK, [])[0][0][0]
        self.assertEqual((row["on_hand_quantity"], type(row["on_hand_quantity"])), (120, int))
        self.assertEqual(type(data.inbound_lines(AT_RISK)[0]["ordered_quantity"]), int)


class AnySchemaTests(unittest.TestCase):
    """The interpreter is generic: on a schema it has never seen, with different names on each side of every join, it joins correctly."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE customer (cust_no TEXT PRIMARY KEY, region TEXT, branch TEXT);
            CREATE TABLE orders (order_no TEXT PRIMARY KEY, cust_ref TEXT, total REAL);
            CREATE TABLE tag (tag_id TEXT PRIMARY KEY);
            CREATE TABLE customer_tag (c TEXT, t TEXT);
            CREATE TABLE journal (jid TEXT PRIMARY KEY, kind TEXT, ref TEXT, note TEXT);
            INSERT INTO customer VALUES ('C1', 'north', 'a'), ('C2', 'north', 'b'), ('C3', 'south', 'a');
            INSERT INTO orders VALUES ('O1', 'C1', 5.0), ('O2', 'C1', 6.5), ('O3', 'C2', 7.0);
            INSERT INTO tag VALUES ('T1'), ('T2');
            INSERT INTO customer_tag VALUES ('C1', 'T1'), ('C1', 'T2'), ('C2', 'T2');
            INSERT INTO journal VALUES ('J1', 'Customer', 'C1', 'x'), ('J2', 'Order', 'C1', 'wrong type'), ('J3', 'Order', 'O1', 'y');
        """)
        self.objects = {"Customer": ("customer", "cust_no"), "Order": ("orders", "order_no"), "Tag": ("tag", "tag_id"),
                        "Journal": ("journal", "jid")}
        self.columns = {t: [r[1] for r in self.conn.execute('PRAGMA table_info("%s")' % t)]
                        for (t,) in self.conn.execute("SELECT name FROM sqlite_master")}
        spec = {"declared": [
            {"from": "Order", "to": "Customer", "type": "placedBy", "inverse": "placed", "cardinality": "many-to-one",
             "keys": {"from": "cust_ref", "to": "cust_no"}},
            {"from": "Customer", "to": "Tag", "type": "labelledWith", "inverse": "labels", "cardinality": "many-to-many",
             "keys": {"junction": "customer_tag", "from": "c", "to": "t"}}],
            "additional": [
                {"name": "inSameRegion", "kind": "same_attribute", "from": "Customer", "to": "Customer", "cardinality": "one-to-many",
                 "keys": {"attribute": "region", "exclude": "cust_no"}},
                {"name": "journalled", "kind": "polymorphic", "from": "any object", "to": "Journal", "cardinality": "one-to-many",
                 "keys": {"type_column": "kind", "id_column": "ref"}}],
            "derived": [{"name": "orders_of_tag", "question": "q", "from": "Tag", "steps": ["labels", "placed"]}]}
        self.graph = Graph(spec, self.objects, self.columns)

    def ids(self, start, value, steps, last):
        rows, _ = self.graph.chain(self.conn, start, self.objects[start][1], value, steps)
        return [r[-1][last] for r in rows]

    def test_a_foreign_key_is_followed_forward_and_back_when_its_two_columns_have_different_names(self):
        self.assertEqual(self.ids("Order", "O3", ["placedBy"], "cust_no"), ["C2"])
        self.assertEqual(self.ids("Customer", "C1", ["placed"], "order_no"), ["O1", "O2"])

    def test_a_junction_is_followed_both_ways_when_its_columns_are_named_differently(self):
        self.assertEqual(self.ids("Customer", "C1", ["labelledWith"], "tag_id"), ["T1", "T2"])
        self.assertEqual(self.ids("Tag", "T2", ["labels"], "cust_no"), ["C1", "C2"])

    def test_same_attribute_excludes_the_start_by_its_own_key(self):
        self.assertEqual(self.ids("Customer", "C1", ["inSameRegion"], "cust_no"), ["C2"])

    def test_a_polymorphic_relationship_matches_the_type_name_and_the_id(self):
        self.assertEqual(self.ids("Customer", "C1", ["journalled"], "jid"), ["J1"])
        self.assertEqual(self.ids("Order", "O1", ["journalled"], "jid"), ["J3"])
        self.assertEqual(self.ids("Order", "C1", ["journalled"], "jid"), [])

    def test_a_named_path_chains_hops_and_a_junction_then_a_foreign_key_inverse(self):
        start, steps = self.graph.path("orders_of_tag")
        self.assertEqual(self.ids(start, "T2", steps, "order_no"), ["O1", "O2", "O3"])

    def test_values_are_whole_numbers_where_they_are_whole(self):
        rows, _ = self.graph.chain(self.conn, "Order", "order_no", "O1", [])
        self.assertEqual((rows[0][0]["total"], type(rows[0][0]["total"])), (5, int))


class DeclarationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Dataset()
        cls.graph = cls.data.graph

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    def test_every_foreign_key_in_the_relational_model_is_declared_and_every_declaration_is_real(self):
        """The binding lives in the semantic layer; this check keeps it from drifting from the foreign keys of the DDL."""
        conn = self.data.conn
        real = set()
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in conn.execute('PRAGMA foreign_key_list("%s")' % table).fetchall():
                real.add((table, row[3], row[2], row[4]))              # (table, column, referenced table, referenced column)
        objects = self.graph.objects
        declared = set()
        for r in SPEC["declared"]:
            k = r["keys"]
            if "junction" in k:
                declared.add((k["junction"], k["from"], objects[r["from"]][0], objects[r["from"]][1]))
                declared.add((k["junction"], k["to"], objects[r["to"]][0], objects[r["to"]][1]))
            else:
                declared.add((objects[r["from"]][0], k["from"], objects[r["to"]][0], k["to"]))
        self.assertEqual(declared, real)

    def test_the_words_of_each_table_join_state_the_same_columns_as_its_keys(self):
        for r in SPEC["declared"]:
            if "junction" in r["keys"]:
                self.assertIn(r["keys"]["junction"], r["table_join"])
                continue
            tables = {o: self.graph.objects[o][0] for o in (r["from"], r["to"])}
            self.assertEqual(r["table_join"], "%s.%s = %s.%s" % (tables[r["from"]], r["keys"]["from"], tables[r["to"]], r["keys"]["to"]))

    def test_the_model_that_reasons_is_never_shown_a_join(self):
        """It sees object fields, relationship names, meaning and cardinality; never a table join or a junction table."""
        shown = self.graph.describe()
        for r in SPEC["declared"]:
            self.assertNotIn(r["table_join"], shown)
            if "junction" in r["keys"]:
                self.assertNotIn(r["keys"]["junction"], shown)
        self.assertNotIn(" JOIN ", shown)

    def test_every_relationship_name_is_unique_and_each_declared_one_has_its_inverse(self):
        names = [n for r in SPEC["declared"] for n in (r["type"], r["inverse"])] + [r["name"] for r in SPEC["additional"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(self.graph.relations))
        for r in SPEC["declared"]:
            forward, inverse = self.graph.relations[r["type"]], self.graph.relations[r["inverse"]]
            self.assertEqual((forward.source, forward.target), (inverse.target, inverse.source))

    def test_every_named_path_resolves_and_ends_where_its_steps_lead(self):
        self.assertEqual(set(self.graph.paths), {d["name"] for d in SPEC["derived"] if "steps" in d})
        for name, path in self.graph.paths.items():
            self.assertIn(self.graph.end_of(path["from"], path["steps"]), self.graph.objects)

    def test_a_broken_declaration_is_an_error_when_the_graph_loads_not_at_the_first_question(self):
        objects, columns = self.graph.objects, self.graph.columns

        def broken(change):
            spec = copy.deepcopy(SPEC)
            change(spec)
            return lambda: Graph(spec, objects, columns)

        cases = {
            "a key column that does not exist": lambda s: s["declared"][0]["keys"].update({"from": "no_such_column"}),
            "a duplicate relationship name": lambda s: s["additional"].append(dict(s["additional"][0])),
            "an object that does not exist": lambda s: s["declared"][0].update({"to": "Nothing"}),
            "an unknown kind": lambda s: s["additional"][0].update({"kind": "magic"}),
            "a path step that cannot be followed": lambda s: next(d for d in s["derived"] if d.get("steps")).update({"steps": ["placedWith", "belongsTo"]}),
            "a path step that does not exist": lambda s: next(d for d in s["derived"] if d.get("steps")).update({"steps": ["nope"]}),
            "a junction column that does not exist": lambda s: s["declared"][6]["keys"].update({"to": "nope"}),
        }
        for what, change in cases.items():
            with self.assertRaises(GraphError, msg=what):
                broken(change)()


class NoJoinTextOutsideTheInterpreterTests(unittest.TestCase):
    def test_no_join_is_written_anywhere_in_the_application_but_the_graph(self):
        for folder in ("app", "scripts"):
            for path in (ROOT / folder).glob("*.py"):
                if path.name == "graph.py":
                    continue
                self.assertIsNone(re.search(r"\bJOIN\b", path.read_text(encoding="utf-8")), "%s writes a join; declare it in relationships.yaml" % path)

    def test_the_interpreter_holds_no_table_or_column_name_of_the_data(self):
        text = (ROOT / "app" / "graph.py").read_text(encoding="utf-8")
        for name in ("material_plant", "purchase_document", "vendor_id", "on_time_delivery_rate", "MP-", "V-2001"):
            self.assertNotIn(name, text)


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Dataset()
        cls.graph, cls.conn = cls.data.graph, cls.data.conn

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    def chain(self, start, field, value, steps, limit=None):
        return self.graph.chain(self.conn, start, field, value, steps, limit)

    def test_the_supply_of_the_at_risk_material_plant_ends_at_its_vendor(self):
        rows, truncated = self.chain("MaterialPlant", "material_plant_id", AT_RISK, ["hasSupplyLines", "belongsTo", "placedWith"])
        self.assertEqual([[hop[k] for hop, k in zip(row, ("material_plant_id", "purchase_document_line_id", "purchase_document_id", "vendor_id"))]
                          for row in rows], [[AT_RISK, LINE, "PDOC-4500001234", "V-2001"]])
        self.assertFalse(truncated)

    def test_a_many_to_many_is_followed_in_both_directions(self):
        rows, _ = self.chain("MaterialPlant", "material_plant_id", AT_RISK, ["hasApprovedVendors"])
        self.assertEqual([r[1]["vendor_id"] for r in rows], ["V-2001", "V-2002", "V-2003"])
        rows, _ = self.chain("Vendor", "vendor_id", "V-2002", ["approvedToSupply"])
        self.assertEqual([r[1]["material_plant_id"] for r in rows], ["MP-1010-8891", "MP-1020-8891"])

    def test_the_same_material_at_another_plant_excludes_the_start(self):
        rows, _ = self.chain("MaterialPlant", "material_plant_id", AT_RISK, ["atOtherPlants"])
        self.assertEqual([r[1]["material_plant_id"] for r in rows], ["MP-1020-8891"])

    def test_events_are_found_by_object_type_and_id_and_their_payload_is_decoded(self):
        rows, _ = self.chain("PurchaseDocumentLine", "purchase_document_line_id", LINE, ["hasEvents"])
        self.assertEqual([r[1]["event_id"] for r in rows], ["EVT-0003", "EVT-0005", "EVT-0006"])
        self.assertEqual(rows[-1][1]["attributes"], {"newConfirmedDeliveryDate": "2026-09-25", "oldConfirmedDeliveryDate": "2026-09-11",
                                                     "reason": "Vendor capacity constraint"})
        # the same id under the wrong object type finds nothing: the event log is matched on type and id
        document_events = [e for e in SOURCE["events"]["records"] if e["objectType"] == "PurchaseDocument" and e["objectId"] == "PDOC-4500001234"]
        rows, _ = self.chain("PurchaseDocument", "purchase_document_id", "PDOC-4500001234", ["hasEvents"])
        self.assertEqual(len(rows), len(document_events))

    def test_two_hops_through_the_same_kind_of_object_count_every_path(self):
        documents = [r for r in SOURCE["objects"]["PurchaseDocument"]["records"] if r["vendorId"] == "V-2001"]
        lines = [l for l in SOURCE["objects"]["PurchaseDocumentLine"]["records"] if l["purchaseDocumentId"] in {d["purchaseDocumentId"] for d in documents}]
        rows, _ = self.chain("Vendor", "vendor_id", "V-2001", ["hasDocuments", "hasLines"])
        self.assertEqual(len(rows), len(lines))

    def test_a_filter_value_is_a_bound_parameter_never_part_of_the_query(self):
        rows, _ = self.chain("Vendor", "vendor_id", "' OR '1'='1", [])
        self.assertEqual(rows, [])
        with self.assertRaises(GraphError):
            self.chain("Vendor", "vendor_id; DROP TABLE vendor", "x", [])

    def test_a_limit_truncates_and_says_so_and_no_limit_returns_everything(self):
        rows, truncated = self.chain("Event", None, None, [], limit=2)
        self.assertEqual((len(rows), truncated), (2, True))
        rows, truncated = self.chain("Event", None, None, [], limit=len(SOURCE["events"]["records"]))
        self.assertEqual((len(rows), truncated), (len(SOURCE["events"]["records"]), False))
        self.assertEqual(len(self.chain("Event", None, None, [])[0]), len(SOURCE["events"]["records"]))

    def test_what_can_be_followed_is_said_when_a_step_is_refused(self):
        with self.assertRaises(GraphError) as caught:
            self.chain("Vendor", None, None, ["demands"])
        self.assertIn("approvedToSupply", str(caught.exception))
        with self.assertRaises(GraphError) as caught:
            self.chain("Nothing", None, None, [])
        self.assertIn("MaterialPlant", str(caught.exception))

    def test_the_description_for_the_model_lists_every_relationship_and_every_object(self):
        text = self.graph.describe()
        for name in self.graph.relations:
            self.assertIn(name, text)
        for obj, (_, key) in self.graph.objects.items():
            self.assertIn("%s (key %s)" % (obj, key), text)


class ExploreToolTests(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox()
        self.addCleanup(self.box.close)

    def explore(self, **arguments):
        return self.box.call("explore", arguments)

    def test_it_answers_the_vendors_approved_for_a_material_across_its_plants_with_the_path_of_ids(self):
        out = self.explore(object_type="MaterialPlant", field="material_id", value="MAT-8891", follow=["hasApprovedVendors"])
        self.assertEqual((out["found"], out["reaches"], out["count"], out["truncated"]), (True, "Vendor", 5, False))
        self.assertEqual([r["path"] for r in out["results"]],
                         [["MP-1010-8891", "V-2001"], ["MP-1010-8891", "V-2002"], ["MP-1010-8891", "V-2003"],
                          ["MP-1020-8891", "V-2001"], ["MP-1020-8891", "V-2002"]])
        self.assertEqual(out["results"][0]["record"]["on_time_delivery_rate"], 0.72)
        self.assertIn("on_time_delivery_rate", out["fields"])

    def test_without_follow_it_returns_the_records_themselves(self):
        out = self.explore(object_type="Vendor", field="vendor_id", value="V-2003")
        self.assertEqual([r["path"] for r in out["results"]], [["V-2003"]])
        self.assertEqual(len(self.explore(object_type="Vendor")["results"]), 5)
        self.assertEqual(self.explore(object_type="Vendor", follow=[])["follow"], [])

    def test_a_missing_start_is_not_in_the_data_but_a_start_with_nothing_beyond_it_is_a_found_empty_result(self):
        out = self.explore(object_type="Vendor", field="vendor_id", value="V-9999")
        self.assertFalse(out["found"])
        self.assertIn("not in the data", out["message"])
        out = self.explore(object_type="MaterialPlant", field="material_plant_id", value="MP-1020-7400", follow=["hasApprovedVendors", "hasEvents"])
        self.assertEqual((out["found"], out["count"]), (True, 0))

    def test_what_it_refuses_it_refuses_with_the_reason_and_runs_nothing(self):
        for arguments, expected in (
                ({"object_type": "Vendors"}, "not an object"),
                ({"object_type": "Vendor", "field": "vendor_id"}, "go together"),
                ({"object_type": "Vendor", "field": "no_such_field", "value": "x"}, "no field"),
                ({"object_type": "Vendor", "follow": ["demands"]}, "cannot be followed"),
                ({"object_type": "Vendor", "follow": "hasDocuments"}, "list of text"),
                ({"object_type": "Vendor", "follow": [5]}, "list of text"),
                ({"object_type": "Vendor", "field": "vendor_id; DROP TABLE vendor", "value": "x"}, "no field")):
            with self.assertRaises(ToolError, msg=str(arguments)) as caught:
                self.explore(**arguments)
            self.assertIn(expected, str(caught.exception))

    def test_results_are_limited_and_the_tool_says_when_more_exist(self):
        original = tools_module.LOOKUP_LIMIT
        tools_module.LOOKUP_LIMIT = 2
        self.addCleanup(setattr, tools_module, "LOOKUP_LIMIT", original)
        out = self.explore(object_type="Event")
        self.assertEqual((out["count"], out["truncated"], len(out["results"])), (2, True, 2))

    def test_the_model_is_shown_the_relationships_from_the_one_declaration(self):
        spec = next(t for t in self.box.specs() if t["name"] == "explore")
        for name in self.box.data.graph.relations:
            self.assertIn(name, spec["description"])
        self.assertEqual(spec["input_schema"]["properties"]["follow"]["type"], "array")
        self.assertEqual(spec["input_schema"]["properties"]["follow"]["items"], {"type": "string"})
        self.assertEqual(spec["input_schema"]["required"], ["object_type", "reason"])


if __name__ == "__main__":
    unittest.main()

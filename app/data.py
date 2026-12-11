"""Read-only access to the data layer.

This module builds the relational model (data-model/) in memory from the source JSON and returns records as plain dicts.
It holds no business rules: no thresholds, no notion of "open", "committed" or "at risk". Those live in the context layer and
are applied by the tools. The as-of date comes from the data, never from the clock. It writes no join: every join is built by
the graph (app/graph.py) from the relationships declared in the context layer, and is asked for here by the name of a path.
"""
import importlib.util
import json
import sqlite3
from pathlib import Path

from app.graph import Graph

ROOT = Path(__file__).resolve().parents[1]


def _load_builder():
    """The data layer lives in a folder whose name is not a Python package, so it is loaded by path."""
    path = ROOT / "data-model" / "build_db.py"
    spec = importlib.util.spec_from_file_location("build_db", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plain(value):
    """A float that holds a whole number is the same quantity as the integer; show it as one so no figure prints with a stray decimal point."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _row(row):
    return {key: plain(row[key]) for key in row.keys()}


def _rows(cursor):
    return [_row(row) for row in cursor.fetchall()]


LOOKUP_LIMIT = 25
EVENT = ("event", "event_id")


class Dataset:
    """The data layer, opened. One instance per run; close() when done."""

    def __init__(self, data_path=None):
        builder = _load_builder()
        self.data_path = str(data_path or builder.DATA_PATH)
        self.conn = builder.build_db(":memory:", self.data_path)
        self.conn.row_factory = sqlite3.Row
        self.integrity = builder.integrity_report(self.conn, builder.load_source(self.data_path))
        objects = dict(builder.OBJECT_TABLES)
        objects["Event"] = EVENT
        self.graph = Graph.load(self.conn, objects)
        row = self.conn.execute("SELECT value FROM dataset_metadata WHERE key = 'as_of_date'").fetchone()
        if row is None:
            raise ValueError("the dataset has no as-of date")
        self.as_of = row[0]

    def close(self):
        self.conn.close()

    # --- material-plants
    def material_plants(self):
        return _rows(self.conn.execute("SELECT * FROM material_plant ORDER BY material_plant_id"))

    def material_plant(self, material_plant_id):
        row = self.conn.execute("SELECT * FROM material_plant WHERE material_plant_id = ?", (material_plant_id,)).fetchone()
        return _row(row) if row else None

    def _path(self, name, key):
        """The rows along a named path (declared in the context layer) from the object with this key; one list of records per row."""
        start, steps = self.graph.path(name)
        rows, _ = self.graph.chain(self.conn, start, self.graph.objects[start][1], key, steps)
        return rows

    def other_plants_with_same_material(self, material_plant_id):
        """Material-plants with the same material number at a different plant (the transfer candidates)."""
        return sorted((row[1] for row in self._path("other_plants", material_plant_id)), key=lambda r: r["material_plant_id"])

    # --- demand and supply (raw rows; which of them count is decided by the tools from the context layer)
    def demands(self, material_plant_id):
        return sorted((row[1] for row in self._path("demands", material_plant_id)), key=lambda r: (r["requirement_date"], r["requirement_id"]))

    def inbound_lines(self, material_plant_id):
        """Every purchase line that supplies the material-plant, with its document and vendor."""
        rows = []
        for _, line, document, vendor in self._path("inbound_supply", material_plant_id):
            rows.append(dict(line, vendor_id=document["vendor_id"], document_date=document["document_date"],
                             document_status=document["status"], currency=document["currency"], vendor_name=vendor["name"],
                             on_time_delivery_rate=vendor["on_time_delivery_rate"], quality_rating=vendor["quality_rating"],
                             avg_lead_time_days=vendor["avg_lead_time_days"]))
        return sorted(rows, key=lambda r: (r["confirmed_delivery_date"], r["purchase_document_line_id"]))

    def line(self, purchase_document_line_id):
        rows = self._path("line_document", purchase_document_line_id)
        return dict(rows[0][0], vendor_id=rows[0][1]["vendor_id"]) if rows else None

    # --- vendors
    def vendor(self, vendor_id):
        row = self.conn.execute("SELECT * FROM vendor WHERE vendor_id = ?", (vendor_id,)).fetchone()
        return _row(row) if row else None

    def vendors(self):
        """Every vendor in the data, in id order."""
        return [_row(row) for row in self.conn.execute("SELECT * FROM vendor ORDER BY vendor_id").fetchall()]

    def approved_vendors(self, material_plant_id):
        """Vendors with an approval record for the material-plant (the many-to-many, followed through its junction table)."""
        return sorted((row[1] for row in self._path("approved_vendors", material_plant_id)), key=lambda r: r["vendor_id"])

    def all_ids(self):
        """Every identifier the data holds (plants, materials, material-plants, vendors, documents, lines, requirements, events)."""
        queries = ["SELECT material_plant_id FROM material_plant", "SELECT material_id FROM material_plant", "SELECT plant_id FROM material_plant",
                   "SELECT vendor_id FROM vendor", "SELECT purchase_document_id FROM purchase_document",
                   "SELECT purchase_document_line_id FROM purchase_document_line", "SELECT requirement_id FROM material_requirements",
                   "SELECT purchase_requirement_id FROM purchase_requirement", "SELECT event_id FROM event"]
        return {row[0] for q in queries for row in self.conn.execute(q)}

    def fields(self, object_type):
        """The column names of an object, from the database itself."""
        return self.graph.fields(object_type)

    # --- events
    def events(self, object_id=None, activity=None):
        """Events in time order, payload decoded. Filter by object id and/or activity."""
        sql, args = "SELECT * FROM event WHERE 1 = 1", []
        if object_id is not None:
            sql += " AND object_id = ?"
            args.append(object_id)
        if activity is not None:
            sql += " AND activity = ?"
            args.append(activity)
        events = _rows(self.conn.execute(sql + " ORDER BY timestamp, event_id", args))
        for event in events:
            event["attributes"] = json.loads(event["attributes"])
        return events

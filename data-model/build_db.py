"""
Builds the relational model (schema.sql) from the source JSON and checks its integrity.

    python3 data-model/build_db.py                  build in memory and print the integrity report
    python3 data-model/build_db.py --out run.db     also write a SQLite file
    python3 data-model/build_db.py --data FILE      use another source file with the same shape

From Python:

    build_db(db_path=":memory:", data_path=DATA_PATH)   -> sqlite3.Connection
    integrity_report(conn, data)                        -> dict (see below)

The loader only moves data into tables. It applies no business rule. Source attribute names (camelCase) become
snake_case column names. The array Vendor.approvedForMaterials becomes rows of vendor_material_plant_approval.
"""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_PATH = HERE.parent / "data" / "mock_data_schema.json"
SCHEMA_PATH = HERE / "schema.sql"

# source object type -> table name and primary key column
OBJECT_TABLES = {
    "Vendor": ("vendor", "vendor_id"),
    "MaterialPlant": ("material_plant", "material_plant_id"),
    "MaterialRequirements": ("material_requirements", "requirement_id"),
    "PurchaseRequirement": ("purchase_requirement", "purchase_requirement_id"),
    "PurchaseDocument": ("purchase_document", "purchase_document_id"),
    "PurchaseDocumentLine": ("purchase_document_line", "purchase_document_line_id"),
}


def snake(name):
    """camelCase -> snake_case (purchaseDocumentLineId -> purchase_document_line_id)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def load_source(data_path=DATA_PATH):
    with open(data_path, encoding="utf-8") as f:
        return json.load(f)


def _insert(conn, table, row):
    cols = list(row)
    conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [row[c] for c in cols])


def build_db(db_path=":memory:", data_path=DATA_PATH):
    """Create the tables from schema.sql and fill them from the source file. Returns an open connection."""
    data = load_source(data_path)
    if db_path != ":memory:" and Path(db_path).exists():
        Path(db_path).unlink()
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute("PRAGMA foreign_keys = ON")
    meta = data["metadata"]
    for key, value in (("name", meta["name"]), ("version", meta["version"]), ("as_of_date", meta["asOfDate"]),
                       ("currency", meta["currency"])):
        _insert(conn, "dataset_metadata", {"key": key, "value": value})
    # Parents before children, so the foreign keys hold at every insert.
    for object_type in ("Vendor", "MaterialPlant", "PurchaseRequirement", "MaterialRequirements", "PurchaseDocument",
                        "PurchaseDocumentLine"):
        table, _ = OBJECT_TABLES[object_type]
        for record in data["objects"][object_type]["records"]:
            row = {snake(k): v for k, v in record.items() if k != "approvedForMaterials"}
            _insert(conn, table, row)
    for record in data["objects"]["Vendor"]["records"]:      # after the material-plants they point at
        for mp in record["approvedForMaterials"]:
            _insert(conn, "vendor_material_plant_approval", {"vendor_id": record["vendorId"], "material_plant_id": mp})
    for event in data["events"]["records"]:
        row = {snake(k): v for k, v in event.items()}
        row["attributes"] = json.dumps(event.get("attributes") or {}, sort_keys=True)
        _insert(conn, "event", row)
    conn.commit()
    return conn


# Value checks that describe how the data should look. A finding is reported; it never stops the load.
DATE_COLUMNS = {"material_requirements": ["requirement_date"], "purchase_requirement": ["needed_by_date", "created_date"],
                "purchase_document": ["document_date"],
                "purchase_document_line": ["requested_delivery_date", "confirmed_delivery_date"]}
NON_NEGATIVE = {"vendor": ["avg_lead_time_days"], "material_plant": ["on_hand_quantity", "safety_stock", "reorder_point", "standard_cost"],
                "material_requirements": ["requirement_quantity"], "purchase_requirement": ["requested_quantity"],
                "purchase_document_line": ["ordered_quantity", "net_price", "goods_receipt_quantity"]}
DATE_PATTERN = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"


def quality_findings(conn):
    """Rows whose values look wrong. Returns a list of {table, column, row, problem}; empty when the data looks sane."""
    found = []
    pk = {t: p for t, p in OBJECT_TABLES.values()}

    def add(table, column, row, problem):
        found.append({"table": table, "column": column, "row": row, "problem": problem})

    for table, columns in DATE_COLUMNS.items():
        for column in columns:
            for key, in conn.execute(f"SELECT {pk[table]} FROM {table} WHERE {column} NOT GLOB '{DATE_PATTERN}*'"):
                add(table, column, key, "not an ISO date")
    for key, in conn.execute(f"SELECT event_id FROM event WHERE timestamp NOT GLOB '{DATE_PATTERN}T*'"):
        add("event", "timestamp", key, "not an ISO timestamp")
    for table, columns in NON_NEGATIVE.items():
        for column in columns:
            for key, in conn.execute(f"SELECT {pk[table]} FROM {table} WHERE {column} < 0"):
                add(table, column, key, "negative")
    for key, in conn.execute("SELECT vendor_id FROM vendor WHERE on_time_delivery_rate < 0 OR on_time_delivery_rate > 1"):
        add("vendor", "on_time_delivery_rate", key, "outside 0 to 1")
    for key, in conn.execute("SELECT purchase_document_line_id FROM purchase_document_line WHERE ordered_quantity = 0"):
        add("purchase_document_line", "ordered_quantity", key, "zero")
    for key, in conn.execute("SELECT purchase_document_line_id FROM purchase_document_line WHERE goods_receipt_quantity > ordered_quantity"):
        add("purchase_document_line", "goods_receipt_quantity", key, "more received than ordered")
    return found


def integrity_report(conn, data=None):
    """Counts and integrity checks. `ok` is True only if every check passes.

    row_counts          rows per table
    source_counts       records per source object type (and events, and approvals) that the tables must match
    count_mismatches    tables whose row count differs from the source
    foreign_key_violations  rows whose declared foreign key points nowhere (PRAGMA foreign_key_check)
    orphan_events       events whose object_type/object_id does not name an existing object
    quality_findings    values that look wrong (see quality_findings); reported, never fatal to the load

    `ok` covers structure only (counts, keys, events). Quality findings are reported separately because the source decides
    what its values mean.
    """
    data = data or load_source()
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    row_counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    source_counts = {OBJECT_TABLES[o][0]: len(v["records"]) for o, v in data["objects"].items()}
    source_counts["event"] = len(data["events"]["records"])
    source_counts["vendor_material_plant_approval"] = sum(
        len(v["approvedForMaterials"]) for v in data["objects"]["Vendor"]["records"])
    mismatches = {t: (row_counts.get(t), n) for t, n in source_counts.items() if row_counts.get(t) != n}
    fk = [dict(zip(("table", "rowid", "parent", "fk_index"), r)) for r in conn.execute("PRAGMA foreign_key_check")]
    orphans = []
    for event_id, object_type, object_id in conn.execute("SELECT event_id, object_type, object_id FROM event"):
        if object_type not in OBJECT_TABLES:
            orphans.append({"event_id": event_id, "reason": f"unknown object type {object_type}"})
            continue
        table, pk = OBJECT_TABLES[object_type]
        if conn.execute(f"SELECT 1 FROM {table} WHERE {pk} = ?", (object_id,)).fetchone() is None:
            orphans.append({"event_id": event_id, "reason": f"{object_type} {object_id} does not exist"})
    return {"row_counts": row_counts, "source_counts": source_counts, "count_mismatches": mismatches,
            "foreign_key_violations": fk, "orphan_events": orphans,
            "quality_findings": quality_findings(conn),
            "ok": not mismatches and not fk and not orphans}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the relational model from the source JSON and check it.")
    ap.add_argument("--data", default=str(DATA_PATH), help="source JSON file")
    ap.add_argument("--out", help="write a SQLite file here (default: in memory only)")
    args = ap.parse_args(argv)
    conn = build_db(args.out or ":memory:", args.data)
    report = integrity_report(conn, load_source(args.data))
    conn.close()
    print("Rows per table:")
    for table, n in report["row_counts"].items():
        print(f"  {table:34s} {n}")
    print(f"Count mismatches against the source: {report['count_mismatches'] or 'none'}")
    print(f"Foreign key violations: {len(report['foreign_key_violations']) or 'none'}")
    print(f"Orphan events: {len(report['orphan_events']) or 'none'}")
    print(f"Values that look wrong: {len(report['quality_findings']) or 'none'}")
    for f in report["quality_findings"]:
        print(f"  {f['table']}.{f['column']} {f['row']}: {f['problem']}")
    if args.out:
        print(f"Wrote {args.out}")
    print("Integrity: " + ("OK" if report["ok"] else "FAILED"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

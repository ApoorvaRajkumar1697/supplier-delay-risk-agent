-- Relational model of the procure-to-receive dataset (SQLite).
--
-- This file is the raw relational truth: objects, keys, foreign keys and the enumerations the source defines. It holds no
-- business rules (no thresholds, no risk logic) and no assumptions about value ranges: a value that looks wrong (a negative
-- quantity, a rate above 1, a malformed date) is loaded as it is and reported by build_db.py in the integrity report, so a
-- different dataset still loads and the finding is visible. The meaning of the data lives in context-model/.
--
-- Every column is NOT NULL because the dataset description states that no value is missing.
--
-- Naming: a table is the snake_case form of the source object name (MaterialRequirements -> material_requirements, plural
-- as in the source). Columns are the snake_case form of the source attributes. Dates are ISO-8601 text, timestamps are
-- ISO-8601 UTC text. All quantities are in the base unit declared on material_plant.
--
-- Cardinality (each line is parent 1 -> children N):
--   vendor 1 -> N purchase_document                  (a document is placed with one vendor)
--   purchase_document 1 -> N purchase_document_line  (a line belongs to one document)
--   purchase_requirement 1 -> N purchase_document_line (a line is converted from one requisition)
--   material_plant 1 -> N purchase_document_line     (a line supplies one material-plant)
--   material_plant 1 -> N purchase_requirement       (a requisition requests one material-plant)
--   material_plant 1 -> N material_requirements      (a demand is against one material-plant)
--   vendor N <-> N material_plant                    (approval, through vendor_material_plant_approval)
--   event N -> 1 object of any of the six types      (polymorphic reference, checked by build_db.py)

PRAGMA foreign_keys = ON;

CREATE TABLE dataset_metadata (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE vendor (
    vendor_id              TEXT PRIMARY KEY,
    name                   TEXT NOT NULL,
    country                TEXT NOT NULL,
    avg_lead_time_days     INTEGER NOT NULL,
    on_time_delivery_rate  REAL NOT NULL,
    quality_rating         TEXT NOT NULL CHECK (quality_rating IN ('A', 'B', 'C'))
);

CREATE TABLE material_plant (
    material_plant_id     TEXT PRIMARY KEY,
    material_id           TEXT NOT NULL,
    material_description  TEXT NOT NULL,
    plant_id              TEXT NOT NULL,
    plant_name            TEXT NOT NULL,
    base_unit             TEXT NOT NULL,
    on_hand_quantity      REAL NOT NULL,
    safety_stock          REAL NOT NULL,
    reorder_point         REAL NOT NULL,
    standard_cost         REAL NOT NULL,
    UNIQUE (material_id, plant_id)
);

-- Junction table for the many-to-many "vendor is approved to supply material-plant".
-- In the source this is the array Vendor.approvedForMaterials.
CREATE TABLE vendor_material_plant_approval (
    vendor_id          TEXT NOT NULL REFERENCES vendor (vendor_id),
    material_plant_id  TEXT NOT NULL REFERENCES material_plant (material_plant_id),
    PRIMARY KEY (vendor_id, material_plant_id)
);

CREATE TABLE material_requirements (
    requirement_id        TEXT PRIMARY KEY,
    material_plant_id     TEXT NOT NULL REFERENCES material_plant (material_plant_id),
    requirement_type      TEXT NOT NULL CHECK (requirement_type IN ('ProductionOrder', 'SalesOrder', 'Forecast')),
    requirement_quantity  REAL NOT NULL,
    requirement_date      TEXT NOT NULL,
    priority              TEXT NOT NULL CHECK (priority IN ('High', 'Medium', 'Low')),
    status                TEXT NOT NULL CHECK (status IN ('Open', 'PartiallyCovered', 'Covered'))
);

CREATE TABLE purchase_requirement (
    purchase_requirement_id  TEXT PRIMARY KEY,
    material_plant_id        TEXT NOT NULL REFERENCES material_plant (material_plant_id),
    requested_quantity       REAL NOT NULL,
    needed_by_date           TEXT NOT NULL,
    created_date             TEXT NOT NULL,
    status                   TEXT NOT NULL CHECK (status IN ('Open', 'Converted', 'Closed'))
);

CREATE TABLE purchase_document (
    purchase_document_id  TEXT PRIMARY KEY,
    document_type         TEXT NOT NULL CHECK (document_type IN ('PurchaseOrder')),
    vendor_id             TEXT NOT NULL REFERENCES vendor (vendor_id),
    document_date         TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('Open', 'PartiallyReceived', 'Closed')),
    currency              TEXT NOT NULL
);

CREATE TABLE purchase_document_line (
    purchase_document_line_id  TEXT PRIMARY KEY,
    purchase_document_id       TEXT NOT NULL REFERENCES purchase_document (purchase_document_id),
    line_number                INTEGER NOT NULL,
    material_plant_id          TEXT NOT NULL REFERENCES material_plant (material_plant_id),
    purchase_requirement_id    TEXT NOT NULL REFERENCES purchase_requirement (purchase_requirement_id),
    ordered_quantity           REAL NOT NULL,
    net_price                  REAL NOT NULL,
    requested_delivery_date    TEXT NOT NULL,
    confirmed_delivery_date    TEXT NOT NULL,
    goods_receipt_quantity     REAL NOT NULL,
    line_status                TEXT NOT NULL CHECK (line_status IN ('Open', 'Confirmed', 'Delayed', 'PartiallyReceived', 'Received')),
    UNIQUE (purchase_document_id, line_number)
);

-- Append-only event log. object_type and object_id point at any of the six object types, so this cannot be a declared
-- foreign key; build_db.py verifies that every event names a known object type and an existing object.
-- attributes is a JSON object (stored as text, written by build_db.py with json.dumps) with the activity-specific payload,
-- for example the old and new confirmed delivery dates.
CREATE TABLE event (
    event_id     TEXT PRIMARY KEY,
    object_type  TEXT NOT NULL,
    object_id    TEXT NOT NULL,
    activity     TEXT NOT NULL,
    timestamp    TEXT NOT NULL,
    attributes   TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX idx_event_object ON event (object_type, object_id);
CREATE INDEX idx_line_material_plant ON purchase_document_line (material_plant_id);
CREATE INDEX idx_demand_material_plant ON material_requirements (material_plant_id);

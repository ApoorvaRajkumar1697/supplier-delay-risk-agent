# Entity-relationship diagram

The relational model in [`schema.sql`](schema.sql): nine tables, every foreign key, with cardinality. GitHub renders the Mermaid diagram below; [`erd.png`](erd.png) is the same diagram as an image.

```mermaid
erDiagram
    purchase_document }o--|| vendor : "placedWith"
    purchase_document_line }o--|| purchase_document : "belongsTo"
    purchase_document_line }o--|| purchase_requirement : "convertedFrom"
    purchase_document_line }o--|| material_plant : "supplies"
    purchase_requirement }o--|| material_plant : "requests"
    material_requirements }o--|| material_plant : "demands"
    vendor ||--o{ vendor_material_plant_approval : "approvedToSupply"
    material_plant ||--o{ vendor_material_plant_approval : "approvedToSupply"
    event }o..|| purchase_document_line : "refers to (by type and id)"

    vendor {
        TEXT vendor_id PK
        TEXT name
        TEXT country
        INTEGER avg_lead_time_days
        REAL on_time_delivery_rate
        TEXT quality_rating
    }
    material_plant {
        TEXT material_plant_id PK
        TEXT material_id
        TEXT material_description
        TEXT plant_id
        TEXT plant_name
        TEXT base_unit
        REAL on_hand_quantity
        REAL safety_stock
        REAL reorder_point
        REAL standard_cost
    }
    vendor_material_plant_approval {
        TEXT vendor_id PK, FK
        TEXT material_plant_id PK, FK
    }
    material_requirements {
        TEXT requirement_id PK
        TEXT material_plant_id FK
        TEXT requirement_type
        REAL requirement_quantity
        TEXT requirement_date
        TEXT priority
        TEXT status
    }
    purchase_requirement {
        TEXT purchase_requirement_id PK
        TEXT material_plant_id FK
        REAL requested_quantity
        TEXT needed_by_date
        TEXT created_date
        TEXT status
    }
    purchase_document {
        TEXT purchase_document_id PK
        TEXT document_type
        TEXT vendor_id FK
        TEXT document_date
        TEXT status
        TEXT currency
    }
    purchase_document_line {
        TEXT purchase_document_line_id PK
        TEXT purchase_document_id FK
        INTEGER line_number
        TEXT material_plant_id FK
        TEXT purchase_requirement_id FK
        REAL ordered_quantity
        REAL net_price
        TEXT requested_delivery_date
        TEXT confirmed_delivery_date
        REAL goods_receipt_quantity
        TEXT line_status
    }
    event {
        TEXT event_id PK
        TEXT object_type
        TEXT object_id
        TEXT activity
        TEXT timestamp
        TEXT attributes
    }
    dataset_metadata {
        TEXT key PK
        TEXT value
    }
```

## Reading the diagram

- **Cardinality.** Each many-to-one relationship is drawn from the child (`}o`, many) to the parent (`||`, exactly one), with the relationship name the source uses (`placedWith`, `belongsTo`, `convertedFrom`, `supplies`, `requests`, `demands`). The source states many-to-one for all six; it does not say a parent must have a child, so none is drawn as required.
- **Many-to-many.** A vendor is approved for many material-plants and a material-plant has many approved vendors. The source stores this as an array on the vendor (`approvedForMaterials`); the relational model normalises it into the junction table `vendor_material_plant_approval` with a composite primary key.
- **Events.** An event points at any of the six object types through `object_type` and `object_id`. A database cannot declare one foreign key to several tables, so the dotted line is a polymorphic reference. `build_db.py` checks that every event points at an existing object; an event with an unknown object type is reported the same way. The diagram draws the line to the purchase document line because that is where the delivery date changes live.
- **Same material, several plants.** `material_plant` has a unique key on (`material_id`, `plant_id`). Rows with the same `material_id` at different plants are how other plants holding the same material are found.
- **Dataset metadata.** Key/value rows: dataset name, version, the as-of date and the currency. The as-of date is the date all questions about time are measured from.
- **Value checks.** The schema declares keys, foreign keys and the enumerations the source defines. It does not reject a value that looks wrong (a negative quantity, a rate above 1, a malformed date); `build_db.py` loads it and lists it as a finding in the integrity report, so a different dataset still loads and the problem is visible.
- **No business rules.** Thresholds, signals and the meaning of the numbers are in `context-model/`, not here.

## Rebuilding

```
python3 data-model/build_db.py            # builds in memory and prints the integrity report
python3 data-model/build_db.py --out run.db
```

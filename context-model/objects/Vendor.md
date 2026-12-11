# Vendor

**Meaning.** A supplier that fulfils purchase documents. In this scenario a vendor matters in three ways: it is the *incumbent* of a delayed line, it may be an *alternate supplier* for a material-plant, and its reliability decides whether a line is trusted.

**Key.** `vendorId` (prefix `V-`). Table `vendor`.

**Joins**
- A vendor has many purchase documents: `PurchaseDocument.vendorId` -> `Vendor.vendorId`. A line's vendor is found through its document (line -> document -> vendor).
- A vendor is approved for many material-plants and a material-plant has many approved vendors (many-to-many). The source stores the approvals as the array `approvedForMaterials`; the relational model has them as rows of `vendor_material_plant_approval`.

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `vendorId` | Unique vendor identifier | Citing the vendor as evidence |
| `name` | Legal name | Showing a person which vendor |
| `country` | ISO country of the supplying site | Context only |
| `avgLeadTimeDays` | Historical average lead time in calendar days | Expected arrival of a new order: as-of date plus this (A9) |
| `onTimeDeliveryRate` | Share of lines delivered on or before the confirmed date over the trailing twelve months, 0 to 1 | Reliable or unreliable (signal S3, rule BR-10, assumptions A6 and A7) |
| `qualityRating` | Quality tier, A (best) to C | Top tier required for an alternate supplier (A8) |
| `approvedForMaterials` | The material-plant ids the vendor is approved to supply | Only an approved vendor may be used (BR-10) |

**How to read it**
- Reliable means `onTimeDeliveryRate` strictly above the bar in `risk_signals.yaml`; a vendor at or below the bar is unreliable.
- An approval is for a specific material-plant, not for a material in general. A vendor approved for a material at one plant is not automatically approved at another.
- The incumbent is the vendor of the delayed line. It is never offered as an alternate supplier.

**Pitfalls**
- Do not treat a high quality rating as reliability. The on-time rate is the reliability measure.
- `onTimeDeliveryRate` is a trailing average. It says how often the vendor kept its dates, not whether it will keep one particular date.

# PurchaseRequirement

**Meaning.** A request to buy a material-plant (a requisition). When it becomes an order, a purchase document line is created from it. It links a demand-driven need to the order that serves it.

**Key.** `purchaseRequirementId` (prefix `PR-`). Table `purchase_requirement`.

**Joins**
- `PurchaseRequirement.materialPlantId` -> `MaterialPlant.materialPlantId`.
- `PurchaseDocumentLine.purchaseRequirementId` -> `PurchaseRequirement.purchaseRequirementId` (a line is converted from one requisition).

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `purchaseRequirementId` | Unique identifier | Citing where an order came from |
| `materialPlantId` | The material-plant to be procured | Joining to inventory |
| `requestedQuantity` | Quantity requested | Context: what the order was meant to cover |
| `neededByDate` | Date the procured material must be available | Context: how late a delivery is against the need |
| `createdDate` | Date the requisition was raised | Context |
| `status` | `Open`, `Converted` or `Closed`. `Converted` means a line was created from it | Context |

**How to read it**
- It explains why an inbound line exists. It does not add stock; only the purchase document line does.
- `neededByDate` can differ from the line's requested and confirmed delivery dates; comparing them shows how far a delivery is from the original need.

**Pitfalls**
- A requisition is not inbound stock. Do not add `requestedQuantity` to the projection.

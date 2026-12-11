# PurchaseDocument

**Meaning.** The header of a purchase order. It groups one or more lines under one vendor.

**Key.** `purchaseDocumentId` (prefix `PDOC-`). Table `purchase_document`.

**Joins**
- `PurchaseDocument.vendorId` -> `Vendor.vendorId` (many documents per vendor).
- `PurchaseDocumentLine.purchaseDocumentId` -> `PurchaseDocument.purchaseDocumentId` (a document has one or more lines).

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `purchaseDocumentId` | Unique identifier | Citing the order |
| `documentType` | Document category; only `PurchaseOrder` is used | Context |
| `vendorId` | The supplier the document is placed with | Finding the vendor of a line |
| `documentDate` | Date the document was issued | Context |
| `status` | `Open`, `PartiallyReceived` or `Closed` | Context; the line status decides what is still inbound |
| `currency` | Document currency | Showing prices |

**How to read it**
- To find the vendor of a line, go line -> document -> vendor.
- Whether stock is still expected is decided by the line status and quantities, not by the header status alone.

**Pitfalls**
- A closed header means nothing is awaited on its lines. An open header can still contain lines that were received.

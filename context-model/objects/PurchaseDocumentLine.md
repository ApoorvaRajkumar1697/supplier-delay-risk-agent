# PurchaseDocumentLine

**Meaning.** One item on a purchase order: a quantity of a material for a material-plant, from a vendor, with a date the vendor currently commits to. This is the inbound supply. The `confirmedDeliveryDate` is the date to compare with demand.

**Key.** `purchaseDocumentLineId` (prefix of the document id, then the line number). Table `purchase_document_line`. The pair (`purchaseDocumentId`, `lineNumber`) is also unique.

**Joins**
- `PurchaseDocumentLine.purchaseDocumentId` -> `PurchaseDocument.purchaseDocumentId` (many-to-one).
- `PurchaseDocumentLine.materialPlantId` -> `MaterialPlant.materialPlantId` (the material-plant it supplies).
- `PurchaseDocumentLine.purchaseRequirementId` -> `PurchaseRequirement.purchaseRequirementId` (what it was converted from).
- Events about the line: `Event.objectType` = `PurchaseDocumentLine` and `Event.objectId` = the line id.

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `purchaseDocumentLineId` | Unique line identifier | Citing the line as evidence |
| `purchaseDocumentId` | The parent document | Finding the vendor |
| `lineNumber` | Line number within the document | Context |
| `materialPlantId` | The material-plant being purchased | Which projection the line belongs to |
| `purchaseRequirementId` | The requisition it was converted from | Context |
| `orderedQuantity` | Quantity ordered | Open quantity = ordered minus received |
| `netPrice` | Net unit price in the document currency | Context; premiums are not in the data (A3) |
| `requestedDeliveryDate` | Date originally requested | Comparing with the confirmed date |
| `confirmedDeliveryDate` | Date the vendor currently confirms | When the open quantity enters the balance |
| `goodsReceiptQuantity` | Quantity received so far | Open quantity |
| `lineStatus` | `Open`, `Confirmed`, `Delayed`, `PartiallyReceived` or `Received` | Open lines are inbound; `Received` is already in on-hand |

**How to read it**
- Open quantity = `orderedQuantity` minus `goodsReceiptQuantity`. It arrives on `confirmedDeliveryDate` (A13).
- A line whose `lineStatus` is `Received` has arrived; its stock is in `onHandQuantity` already and must not be added again.
- When the confirmed date is later than the requested date, the vendor has moved the date. The event log records when and why (event "Delivery Date Changed", with the old and new date in its payload).

**Pitfalls**
- Counting a `Received` line as inbound double-counts stock.
- The requested date is not the delivery date. Use the confirmed date.

# Event

**Meaning.** An append-only record of a business activity on an object, with a timestamp and an optional payload. Replaying the events of an object reconstructs its history: creations, confirmations, goods receipts and date changes. Events explain *when and why* something changed, which the current attribute values cannot.

**Key.** `eventId` (prefix `EVT-`). Table `event`.

**Joins**
- An event points at any object through `objectType` (one of the six object type names) and `objectId`. This is a polymorphic reference: a database cannot declare it as a foreign key, so the loader checks that the object exists.
- The events that matter most for risk are those on a `PurchaseDocumentLine`.

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `eventId` | Unique event identifier | Citing the cause of a risk |
| `objectType` | The type of object the event belongs to | Finding the object |
| `objectId` | The id of that object | Finding the object |
| `activity` | The business activity that occurred | What happened |
| `timestamp` | When it happened (ISO-8601, UTC) | Ordering events; when a date was changed |
| `attributes` | Optional payload, a JSON object | The details (see below) |

**Activities in the data:** "Purchase Requirement Created", "Purchase Order Created", "Purchase Order Approved", "Line Created", "Delivery Date Confirmed", "Delivery Date Changed", "Goods Received", "Requirement Registered".

**Payloads that matter**
- "Delivery Date Confirmed": `confirmedDeliveryDate`, the date confirmed.
- "Delivery Date Changed": `oldConfirmedDeliveryDate`, `newConfirmedDeliveryDate` and `reason`. A new date later than the old date is a slip (signal S1).
- "Line Created": `orderedQuantity`. "Goods Received": `goodsReceiptQuantity`.

**How to read it**
- The cause of a risk is the event that changed a date, with its id, timestamp and reason. Citing it answers "which line moved, from what date to what date, and why".
- Events never change the current attributes by themselves; the attributes already hold the current state. Use events for history and cause.

**Pitfalls**
- Do not infer a cause the events do not record. If there is no event for a change, say the cause is not in the data.

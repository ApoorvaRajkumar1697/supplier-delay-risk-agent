# Glossary

The terms that define risk in this scenario, and how the quantities are put together. Use these words with these meanings. Object and attribute names are from the source data (see `objects/`). No data values appear here.

## Objects in plain words
- **Material-plant**: one material at one plant. The unit that is at risk or quiet. Holds on-hand stock, safety stock and a reorder point.
- **Vendor / supplier**: a company that fulfils purchase orders. Has an average lead time, an on-time delivery rate, a quality rating and a list of material-plants it is approved for.
- **Requirement (demand)**: a quantity of a material-plant that is needed on a date, with a type, a priority and a status.
- **Purchase requirement**: a request to buy. A purchase document line is created from it.
- **Purchase document**: a purchase order header, placed with one vendor.
- **Purchase document line (inbound line)**: one item on a purchase order. It brings stock to one material-plant on its confirmed delivery date.
- **Event**: a recorded business activity on an object, with a timestamp and a payload (for example a delivery date change with the old and new date).
- **As-of date**: the date the data describes. All "days until" and "how long ago" are measured from it, never from today's clock.

## Demand
- **Committed demand**: requirements of type ProductionOrder or SalesOrder. These must be served. Rule BR-04.
- **Forecast demand**: requirements of type Forecast. Shown, never counted, never a reason to spend. Rule BR-05.
- **Open demand**: a requirement whose status is Open or PartiallyCovered. A Covered requirement is already served and is ignored.
- **Priority**: High, Medium or Low. High-priority committed demand is protected first.
- **Overdue demand**: demand dated before the as-of date. It counts as due on the as-of date (A19). An open inbound line dated before the as-of date is overdue and counts as arriving on the as-of date (A23).

## Supply
- **Confirmed delivery date**: the date the vendor currently commits to for a line. The requested delivery date is what was asked for originally.
- **Open inbound line**: a purchase document line whose status is Open, Confirmed, Delayed or PartiallyReceived. Its open quantity is the ordered quantity minus the goods receipt quantity. A Received line has arrived; its stock is already in on-hand.
- **Delivery date change**: an event with the activity "Delivery Date Changed". Its payload holds the old and the new confirmed delivery date and a reason. A later new date is a slip.
- **Spare stock (of a sending plant)**: what the plant can give without going below its own safety stock: the lowest point of its own projected balance over the horizon (own open demand, forecast included; own inbound lines not counted) minus its safety stock, never negative (A10). Forecast never raises a signal or justifies spend; it only limits what a sender may give.

## Coverage: how the quantities aggregate
- **Projected balance** on a date: on-hand quantity, plus the open quantity of every open inbound line whose confirmed delivery date is on or before that date (A13), minus the quantity of every open committed requirement dated on or before that date (overdue counts from the as-of date). Computed per material-plant, in date order, starting at the as-of date (which is itself evaluated), from the stock on hand as of the as-of date and only the recorded inbound lines and demands (A18). The unit is the material-plant's base unit.
- **Committed view**: the projection using committed demand only. Signals, severity and spend use this view.
- **Full view**: the projection that also subtracts forecast demand. Shown for information.
- **Shortfall** on a date: how far the committed projected balance is below zero, or zero if it is not.
- **Peak shortfall (target A)**: the largest shortfall over the horizon. It is the quantity that must be secured to cover committed demand, and it is the need a recommendation covers (A22).
- **First shortage date**: the first date the committed projected balance is below zero.
- **Uncovered window**: from the first shortage date until the date the committed projected balance returns to zero or above (or "no recovery in the data").
- **Days until shortage**: the first shortage date minus the as-of date.
- **Safety stock**: the buffer a material-plant should not drop below.
- **Safety stock gap (target B)**: how far the lowest committed projected balance is below safety stock: safety stock minus the lowest committed projected balance, or zero. Target B is what would be needed to cover committed demand and also hold the safety stock, so it is never smaller than target A when a shortfall exists. It is reported as an optional top-up, not as the need (A22).
- **Counterfactual**: the same projection with the delivery date a change replaced. It shows what the shortfall would have been without the date change (rule BR-13).
- **Horizon**: the dates considered. All dated demand and inbound lines in the data (A5).

## Risk
- **Signal**: one of three conditions defined in `risk_signals.yaml`: a confirmed delivery date moved later (S1), stock projected below safety stock (S2), an unreliable vendor on the critical path (S3).
- **Case**: a material-plant with at least one signal. One case per material-plant.
- **Severity**: critical when the committed projection has a shortfall that leaves a High-priority committed requirement uncovered; watch when stock is projected below safety stock only, or when only Medium or Low-priority committed requirements are uncovered. Spend is justified for critical; for watch the options are shown and spending is the customer's decision (A20).
- **Uncovered requirement**: a committed requirement is uncovered, in whole or part, when after it is subtracted in date order the committed projected balance is below zero; later committed requirements stay uncovered while the balance stays below zero.
- **Pre-existing safety-stock gap**: stock already below safety stock on the as-of date, whatever any date change did.
- **Quiet**: a material-plant with no signal. It is checked, listed and not raised (BR-06). Some things are seen but not raised (quiet conditions Q1 to Q5).
- **Critical path (of a vendor line)**: the material-plant would have a committed shortfall, or a worse one, without that line. Worse means deeper at its lowest point, still deeper at the end of the horizon, or lasting longer.
- **Worse outlook**: one committed projection is worse than another when its peak shortfall is larger, when the shortfall that remains at the end of the horizon is larger, or when the shortfall lasts longer (a shortfall that never ends lasts longest).
- **At risk** (in a question like "is X at risk?"): the material-plant is a case with severity critical, meaning committed demand will be uncovered. A watch case is not at risk of a shortfall but needs watching (stock below safety stock). A quiet material-plant is not at risk.

## Vendors and options
- **On-time delivery rate**: the share of lines a vendor delivered on or before the confirmed date over the trailing twelve months, from 0 to 1.
- **Reliable vendor**: on-time delivery rate strictly above the bar in `risk_signals.yaml` (A6). **Unreliable**: at or below the bar (A7).
- **Quality rating**: tier A (best) to C. The customer wants the top tier (A8).
- **Approved vendor**: a vendor with an approval record for the material-plant. Only approved vendors may be used (BR-10).
- **Incumbent**: the vendor of the delayed line.
- **Transfer**: moving stock of the same material from another plant.
- **Alternate supplier order**: an order with an approved, reliable vendor other than the incumbent.
- **Partial split**: covering the nearest high-priority requirement with the fastest source and letting the rest wait for the original delivery (BR-12).
- **Expedite**: asking the incumbent for an earlier date. Last resort (BR-09).
- **Primary resolution**: the recommended combination of sources. **Fallback**: what to do if the primary's first source fails.
- **Ruled out**: an option that fails a hard rule or cannot arrive in time, listed with its reason.

## Plans
- **Proposed plan**: the sources and quantities the model chooses to cover a shortfall. It becomes the recommendation only after `check_plan` passes it.
- **Violation**: a proposal breaks a hard constraint (a sender below its own safety stock, a source that is ruled out, more units than the need). The plan is rejected and has no figures.
- **Deviation**: a proposal keeps every hard constraint but departs from the customer's stated order. It is accepted, flagged, and must be explained in the briefing.

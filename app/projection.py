"""The projected balance of a material-plant: the building block every signal and every plan is computed from.

Starting from the on-hand stock at the as-of date, each open inbound line adds its open quantity on its confirmed delivery date
and each open requirement subtracts its quantity on its date, in date order (on a shared date the delivery comes first). Which
statuses are open, which demand types are committed and so on are read from the context files; nothing is hard-coded here.
Every figure returned carries the ids of the records it was computed from, and a one-line caption with its arithmetic.
"""
from datetime import date

NEVER = float("inf")


def num(value):
    """A quantity without a trailing .0."""
    return ("%g" % value) if isinstance(value, float) else str(value)


def _days(later, earlier):
    return (date.fromisoformat(later) - date.fromisoformat(earlier)).days


def open_demands(data, context, material_plant_id, view):
    """Open requirements in the view: 'committed' counts committed demand types only, 'full' adds the forecast."""
    types = set(context.parameter("committed_demand_types"))
    if view == "full":
        types |= set(context.parameter("forecast_demand_types"))
    elif view != "committed":
        raise ValueError(f"unknown view: {view}")
    statuses = set(context.parameter("open_demand_statuses"))
    return [d for d in data.demands(material_plant_id) if d["status"] in statuses and d["requirement_type"] in types]


def open_inbound_lines(data, context, material_plant_id):
    """Inbound lines that still bring stock: an open status and a positive open quantity (ordered minus received)."""
    statuses = set(context.parameter("open_inbound_line_statuses"))
    lines = []
    for line in data.inbound_lines(material_plant_id):
        open_quantity = line["ordered_quantity"] - line["goods_receipt_quantity"]
        if line["line_status"] in statuses and open_quantity > 0:
            lines.append(dict(line, open_quantity=open_quantity))
    return lines


def project(data, context, material_plant_id, view="committed", line_dates=None, skip_lines=(), extra_supply=()):
    """Project one material-plant.

    line_dates    {line id: date}: use this date instead of the line's confirmed date (the counterfactual)
    skip_lines    line ids left out (the critical-path test)
    extra_supply  [{"id", "date", "quantity"}]: further deliveries added (a plan under test)
    """
    plant = data.material_plant(material_plant_id)
    if plant is None:
        raise KeyError(f"unknown material-plant: {material_plant_id}")
    as_of = data.as_of
    events, overdue = [], []
    for d in open_demands(data, context, material_plant_id, view):
        when = max(d["requirement_date"], as_of)
        if d["requirement_date"] < as_of:
            overdue.append({"id": d["requirement_id"], "kind": "demand", "dated": d["requirement_date"], "counted_on": as_of})
        events.append({"date": when, "order": 1, "kind": "demand", "id": d["requirement_id"], "change": -d["requirement_quantity"],
                       "quantity": d["requirement_quantity"], "priority": d["priority"], "requirement_type": d["requirement_type"]})
    for line in open_inbound_lines(data, context, material_plant_id):
        if line["purchase_document_line_id"] in skip_lines:
            continue
        dated = (line_dates or {}).get(line["purchase_document_line_id"], line["confirmed_delivery_date"])
        if dated < as_of:
            overdue.append({"id": line["purchase_document_line_id"], "kind": "inbound", "dated": dated, "counted_on": as_of})
        events.append({"date": max(dated, as_of), "order": 0, "kind": "inbound", "id": line["purchase_document_line_id"],
                       "change": line["open_quantity"], "quantity": line["open_quantity"], "vendor_id": line["vendor_id"]})
    for extra in extra_supply:
        events.append({"date": max(extra["date"], as_of), "order": 0, "kind": "added", "id": extra["id"],
                       "change": extra["quantity"], "quantity": extra["quantity"]})
    events.sort(key=lambda e: (e["date"], e["order"], e["id"]))

    start = plant["on_hand_quantity"]
    balance, steps = start, []
    for event in events:
        balance += event["change"]
        steps.append(dict(event, balance_after=balance))
    safety = plant["safety_stock"]
    points = [(as_of, start, None)] + [(s["date"], s["balance_after"], i) for i, s in enumerate(steps)]

    lowest = min(balance_ for _, balance_, _ in points)
    lowest_date, lowest_index = next((d, i) for d, b, i in points if b == lowest)
    first_short = next((s["date"] for s in steps if s["balance_after"] < 0), None)
    windows, open_from = [], None
    for s in steps:
        if open_from is None and s["balance_after"] < 0:
            open_from = s["date"]
        elif open_from is not None and s["balance_after"] >= 0:
            windows.append({"from": open_from, "to": s["date"], "open_ended": False, "days": _days(s["date"], open_from)})
            open_from = None
    if open_from is not None:
        windows.append({"from": open_from, "to": None, "open_ended": True, "days": None})
    back = windows[0]["to"] if windows else None
    uncovered = [{"requirement_id": s["id"], "uncovered_quantity": min(s["quantity"], -s["balance_after"]),
                  "requirement_quantity": s["quantity"], "priority": s["priority"], "date": s["date"]}
                 for s in steps if s["kind"] == "demand" and s["balance_after"] < 0]
    below = next((d for d, b, _ in points if b < safety), None)
    window = windows[0] if windows else None
    result = {
        "material_plant_id": material_plant_id, "view": view, "as_of": as_of, "unit": plant["base_unit"],
        "start_balance": start, "safety_stock": safety, "steps": steps, "overdue": overdue,
        "lowest_balance": lowest, "lowest_date": lowest_date,
        "peak_shortfall": max(0, -lowest), "peak_date": lowest_date if lowest < 0 else None,
        "end_balance": balance, "end_shortfall": max(0, -balance),
        "first_shortage_date": first_short, "back_to_zero_date": back, "uncovered_window": window, "windows": windows, "uncovered": uncovered,
        "first_date_below_safety_stock": below, "below_safety_stock_at_as_of": start < safety,
        "target_a": max(0, -lowest), "target_b": max(0, safety - lowest),
    }
    result["captions"] = _captions(result, lowest_index)
    return result


def _captions(result, lowest_index):
    """One line of arithmetic for each derived figure."""
    upto = result["steps"][: (lowest_index + 1) if lowest_index is not None else 0]
    inbound = [s for s in upto if s["kind"] != "demand"]
    demand = [s for s in upto if s["kind"] == "demand"]
    parts = ["on hand " + num(result["start_balance"])]
    if inbound:
        parts.append("+ inbound %s (%s)" % (num(sum(s["quantity"] for s in inbound)), ", ".join(s["id"] for s in inbound)))
    if demand:
        parts.append("- demand %s (%s)" % (num(sum(s["quantity"] for s in demand)),
                                           ", ".join("%s %s" % (s["id"], num(s["quantity"])) for s in demand)))
    lowest = "lowest balance %s on %s = %s" % (num(result["lowest_balance"]), result["lowest_date"], " ".join(parts))
    captions = {"lowest_balance": lowest}
    if result["peak_shortfall"]:
        captions["peak_shortfall"] = "peak shortfall %s = 0 - (%s), the lowest balance" % (
            num(result["peak_shortfall"]), num(result["lowest_balance"]))
    captions["target_b"] = "safety stock %s - lowest balance %s = %s (never below 0)" % (
        num(result["safety_stock"]), num(result["lowest_balance"]), num(result["target_b"]))
    return captions


def window_length(projection):
    """Total days in shortfall across all windows: 0 when there is none, infinity when the balance never returns to zero."""
    windows = projection["windows"]
    if any(w["open_ended"] for w in windows):
        return NEVER
    return sum(w["days"] for w in windows)


def is_worse(candidate, reference):
    """Whether `candidate` is a worse committed outlook than `reference`: a deeper shortfall at its lowest point or still deeper
    at the end of the horizon, or one that lasts longer."""
    return (candidate["peak_shortfall"] > reference["peak_shortfall"]
            or candidate["end_shortfall"] > reference["end_shortfall"]
            or window_length(candidate) > window_length(reference))

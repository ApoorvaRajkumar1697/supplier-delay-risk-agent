"""Detection: the signals, the severity and the reasons a material-plant stays quiet.

Everything is computed from the projection (app/projection.py) with values from the context files: which vendors are unreliable
(the on-time bar), which priority makes a shortfall critical, which statuses are open. No question text is read here, and no
language model is involved. Each signal and each quiet reason carries the ids of the records it rests on.
"""
from app.projection import is_worse, open_demands, open_inbound_lines, project, _days

SEVERITY_RANK = {"critical": 0, "watch": 1, "quiet": 2}
DAY_AFTER_ALL = "9999-12-31"


def _window_text(projection):
    windows = projection["windows"]
    if not windows:
        return "no shortfall"
    return "; ".join("short from %s, %s" % (w["from"], "never back above zero" if w["open_ended"] else "back above zero on %s" % w["to"])
                     for w in windows)


def _later_slips(data, context, lines):
    """For each open line, its latest delivery-date-change event when it moved the date later. The activity name and the payload
    attributes that hold the old and new date are parameters of the context layer."""
    activity = context.parameter("date_change_activity")
    old_key, new_key = context.parameter("old_date_attribute"), context.parameter("new_date_attribute")
    slips = []
    for line in lines:
        changes = data.events(object_id=line["purchase_document_line_id"], activity=activity)
        if not changes:
            continue
        event = changes[-1]
        old, new = event["attributes"][old_key], event["attributes"][new_key]
        if new > old:
            slips.append({"line": line, "event": event, "old": old, "new": new})
    return slips


def _worse_than_before(committed, before):
    return {"peak_shortfall_now": committed["peak_shortfall"], "peak_shortfall_before": before["peak_shortfall"],
            "end_shortfall_now": committed["end_shortfall"], "end_shortfall_before": before["end_shortfall"],
            "window_now": _window_text(committed), "window_before": _window_text(before)}


def evaluate(data, context, material_plant_id):
    """Everything known about one material-plant: signals, severity, quiet reasons, projections, assumptions used."""
    plant = data.material_plant(material_plant_id)
    if plant is None:
        raise KeyError(f"unknown material-plant: {material_plant_id}")
    bar = context.parameter("on_time_bar")
    committed = project(data, context, material_plant_id, "committed")
    full = project(data, context, material_plant_id, "full")
    lines = open_inbound_lines(data, context, material_plant_id)
    all_lines = data.inbound_lines(material_plant_id)
    signals, quiet = [], []
    signal_names = {s["id"]: s["name"] for s in context.signals["signals"]}

    # S1: a confirmed date moved later and the committed outlook is worse than with the old date
    slips = _later_slips(data, context, lines)
    for slip in slips:
        line, event = slip["line"], slip["event"]
        before = project(data, context, material_plant_id, "committed", line_dates={line["purchase_document_line_id"]: slip["old"]})
        if is_worse(committed, before):
            earlier = {u["requirement_id"]: u["uncovered_quantity"] for u in before["uncovered"]}
            affected = [u for u in committed["uncovered"] if u["uncovered_quantity"] > earlier.get(u["requirement_id"], 0)]
            signals.append(dict(
                signal="S1", name=signal_names["S1"], line_id=line["purchase_document_line_id"], vendor_id=line["vendor_id"],
                vendor_name=line["vendor_name"], event_id=event["event_id"], event_timestamp=event["timestamp"],
                old_date=slip["old"], new_date=slip["new"], days_later=_days(slip["new"], slip["old"]),
                reason=event["attributes"].get("reason"), open_quantity=line["open_quantity"], demand_affected=affected,
                counterfactual=_worse_than_before(committed, before),
                counterfactual_lowest_balance=before["lowest_balance"], counterfactual_captions=before["captions"]))
        else:
            quiet.append(dict(condition="Q4", line_id=line["purchase_document_line_id"], event_id=event["event_id"],
                              old_date=slip["old"], new_date=slip["new"], **_worse_than_before(committed, before)))

    # S2: stock projected below safety stock in the committed view
    if committed["lowest_balance"] < committed["safety_stock"]:
        gap_without_slips = None
        if slips:
            dates = {s["line"]["purchase_document_line_id"]: s["old"] for s in slips}
            without = project(data, context, material_plant_id, "committed", line_dates=dates)
            gap_without_slips = without["target_b"]
        signals.append(dict(
            signal="S2", name=signal_names["S2"], safety_stock=committed["safety_stock"], on_hand=committed["start_balance"],
            first_date_below_safety_stock=committed["first_date_below_safety_stock"],
            lowest_balance=committed["lowest_balance"], lowest_date=committed["lowest_date"], gap=committed["target_b"],
            pre_existing=committed["below_safety_stock_at_as_of"], gap_if_no_date_moved_later=gap_without_slips,
            caption=committed["captions"]["target_b"]))

    # S3: an unreliable vendor's open line is what stands between the material-plant and a shortfall
    for line in lines:
        if line["on_time_delivery_rate"] <= bar:
            without = project(data, context, material_plant_id, "committed", skip_lines=(line["purchase_document_line_id"],))
            evidence = dict(line_id=line["purchase_document_line_id"], vendor_id=line["vendor_id"], vendor_name=line["vendor_name"],
                            on_time_delivery_rate=line["on_time_delivery_rate"], open_quantity=line["open_quantity"],
                            confirmed_delivery_date=line["confirmed_delivery_date"],
                            peak_shortfall_without_line=without["peak_shortfall"], peak_shortfall_with_line=committed["peak_shortfall"],
                            end_shortfall_without_line=without["end_shortfall"], end_shortfall_with_line=committed["end_shortfall"],
                            window_without_line=_window_text(without), window_with_line=_window_text(committed))
            if is_worse(without, committed):
                signals.append(dict(signal="S3", name=signal_names["S3"], **evidence))
            else:
                quiet.append(dict(condition="Q3", **evidence))

    # the other quiet conditions
    demand_committed = open_demands(data, context, material_plant_id, "committed")
    demand_forecast = [d for d in open_demands(data, context, material_plant_id, "full") if d not in demand_committed]
    if committed["peak_shortfall"] == 0 and committed["lowest_balance"] >= committed["safety_stock"]:
        quiet.append(dict(condition="Q1", lowest_balance=committed["lowest_balance"], safety_stock=committed["safety_stock"],
                          lowest_date=committed["lowest_date"], caption=committed["captions"]["lowest_balance"]))
    if demand_forecast and not demand_committed:
        quiet.append(dict(condition="Q2", forecast_demand=[d["requirement_id"] for d in demand_forecast],
                          lowest_balance_with_forecast=full["lowest_balance"]))
    if all_lines and not lines:
        quiet.append(dict(condition="Q5", lines=[{"line_id": l["purchase_document_line_id"], "status": l["line_status"]} for l in all_lines]))
    quiet.sort(key=lambda q: q["condition"])

    severity = _severity(context, committed, signals)
    return {
        "material_plant_id": material_plant_id, "material_id": plant["material_id"], "plant_id": plant["plant_id"],
        "material_description": plant["material_description"], "plant_name": plant["plant_name"], "unit": plant["base_unit"],
        "as_of": data.as_of, "severity": severity, "signals": signals, "quiet_conditions": quiet,
        "committed": committed, "full_view": {k: full[k] for k in ("lowest_balance", "lowest_date", "peak_shortfall", "target_b")},
        "checked": {"open_committed_demand": [d["requirement_id"] for d in demand_committed],
                    "forecast_demand_not_counted": [d["requirement_id"] for d in demand_forecast],
                    "open_inbound_lines": [l["purchase_document_line_id"] for l in lines],
                    "closed_inbound_lines": [l["purchase_document_line_id"] for l in all_lines
                                             if l["purchase_document_line_id"] not in {o["purchase_document_line_id"] for o in lines}]},
        "other_plants_with_same_material": [o["material_plant_id"] for o in data.other_plants_with_same_material(material_plant_id)],
        "assumption_ids": _assumptions_used(data, context, committed, full, lines, severity, bar),
    }


def _severity(context, committed, signals):
    order = context.parameter("priority_order")
    cutoff = order.index(context.parameter("critical_priority"))
    if any(order.index(u["priority"]) <= cutoff for u in committed["uncovered"]):
        return "critical"
    return "watch" if signals else "quiet"


def _assumptions_used(data, context, committed, full, lines, severity, bar):
    """Ids of the assumptions that shaped this evaluation. Which assumption belongs to which situation is written in the
    context files (`shown_when`); the code only works out which situations occurred."""
    active = {"always"}
    if any(l["on_time_delivery_rate"] <= bar for l in lines):
        active.add("unreliable_vendor_line")
    if committed["uncovered"]:
        active.add("uncovered_demand")
    if severity != "quiet":
        active.add("case_raised")
    for projection in (committed, full):
        if any(o["kind"] == "demand" for o in projection["overdue"]):
            active.add("overdue_demand")
        if any(o["kind"] == "inbound" for o in projection["overdue"]):
            active.add("overdue_inbound")
    if any(d["status"] == "PartiallyCovered" for d in data.demands(committed["material_plant_id"])):
        active.add("partially_covered_demand")
    return context.assumptions_shown_when(active)


def evidence_ids(evaluation):
    """Every record id behind a material-plant's figures, so each can be cited."""
    ids = {evaluation["material_plant_id"]}
    ids.update(evaluation["checked"]["open_committed_demand"], evaluation["checked"]["forecast_demand_not_counted"],
               evaluation["checked"]["open_inbound_lines"], evaluation["checked"]["closed_inbound_lines"])
    for signal in evaluation["signals"]:
        for key in ("line_id", "vendor_id", "event_id"):
            if key in signal:
                ids.add(signal[key])
    return sorted(ids)


def case_sort_key(context, evaluation):
    """Order cases by the convention in the context files (severity, then first uncovered date, then id)."""
    parts = {"severity": SEVERITY_RANK[evaluation["severity"]],
             "first_uncovered_date": evaluation["committed"]["first_shortage_date"] or DAY_AFTER_ALL,
             "material_plant_id": evaluation["material_plant_id"]}
    return tuple(parts[name] for name in context.parameter("case_order"))

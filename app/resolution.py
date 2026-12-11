"""Resolution: what can close a risk, from where, in what order, and what is left after it.

Everything here follows the customer's order of preference (resolution_playbook.yaml): a stock transfer from a plant with spare
stock, then an approved reliable alternate supplier, then partial cover of the most urgent requirements, with the incumbent vendor
as a last resort. Values (the reliability bar, the quality rating, the order, the weights) are read from the context files.
Nothing here reads a question or calls a language model. A value the data does not hold is reported as NOT_IN_DATA.
"""
from datetime import date, timedelta

from app.detection import case_sort_key, evaluate
from app.projection import _days, open_inbound_lines, project

NOT_IN_DATA = "not in the data"


def _rate(value):
    return "%d%%" % round(value * 100)


# ----------------------------------------------------------------------------------------------- spare stock at a sender
def spare_stock(data, context, sender_id, count_forecast=None, count_own_inbound=None):
    """What a sending plant can give away: the lowest point of its own projected balance, minus its safety stock, never below zero.

    By default its own demand counts including forecast and its own inbound lines do not (both are parameters). The two keyword
    arguments exist to compute the labelled alternative figures; the decision never uses them.
    """
    forecast = context.parameter("sender_spare_counts_forecast") if count_forecast is None else count_forecast
    inbound = context.parameter("sender_spare_counts_own_inbound") if count_own_inbound is None else count_own_inbound
    skipped = () if inbound else tuple(l["purchase_document_line_id"] for l in open_inbound_lines(data, context, sender_id))
    view = "full" if forecast else "committed"
    projection = project(data, context, sender_id, view, skip_lines=skipped)
    keep = projection["safety_stock"] if context.parameter("sender_keeps_safety_stock") else 0
    spare = max(0, projection["lowest_balance"] - keep)
    return {"spare": spare, "lowest_balance": projection["lowest_balance"], "lowest_date": projection["lowest_date"],
            "safety_stock": keep, "on_hand": projection["start_balance"], "unit": projection["unit"],
            "caption": "lowest balance %s on %s - safety stock %s = %s spare (never below 0)" % (
                projection["lowest_balance"], projection["lowest_date"], keep, spare)}


# ----------------------------------------------------------------------------------------------------------------- scoring
def _score(context, kind, coverage, reliability, slack):
    scoring = context.playbook["scoring"]
    neutral = scoring["neutral_score"]
    order = context.parameter("resolution_order")
    axes = {"preference": 1 - order.index(kind) / (len(order) - 1), "coverage": coverage,
            "reliability": neutral if reliability is None else reliability,
            "time_slack": neutral if slack is None else slack, "cost": neutral}
    return {"axes": axes, "total": sum(scoring["weights"][name] * axes[name] for name in axes)}


def _rank(options):
    """Order options of one kind by score, then id. The customer's order, not the score, decides between kinds."""
    return sorted(options, key=lambda o: (-o["score"]["total"], o["source_id"]))


def _robustness(context, options):
    """Whether the best option of a kind stays best when the weights change: equal weights, and each axis left out in turn."""
    if len(options) < 2:
        return None
    axes = list(context.playbook["scoring"]["weights"])
    variants = {"proposed weights": context.playbook["scoring"]["weights"], "equal weights": {a: 1 for a in axes}}
    for axis in axes:
        variants["without " + axis.replace("_", " ")] = {a: (0 if a == axis else 1) for a in axes}
    winners = {}
    for name, weights in variants.items():
        best = min(options, key=lambda o: (-sum(weights[a] * o["score"]["axes"][a] for a in axes), o["source_id"]))
        winners[name] = best["source_id"]
    return {"best": winners["proposed weights"], "variants_checked": len(variants),
            "best_stays_best": len(set(winners.values())) == 1,
            "changes_under": sorted(n for n, w in winners.items() if w != winners["proposed weights"])}


def _score_view(option):
    return {"total": round(option["score"]["total"], 2), "axes": {k: round(v, 2) for k, v in option["score"]["axes"].items()}}


# --------------------------------------------------------------------------------------------------------------- transfers
def transfer_options(data, context, evaluation, need, reserved):
    """Other plants holding the same material: who can give how much. `reserved` is what earlier cases already took."""
    candidates, ruled_out = [], []
    for other in data.other_plants_with_same_material(evaluation["material_plant_id"]):
        sender = other["material_plant_id"]
        spare = spare_stock(data, context, sender)
        alternatives = {
            "spare_ignoring_its_forecast": spare_stock(data, context, sender, count_forecast=False)["spare"],
            "spare_counting_its_own_inbound": spare_stock(data, context, sender, count_own_inbound=True)["spare"]}
        taken = reserved.get(sender, 0)
        available = max(0, spare["spare"] - taken)
        base = {"source_id": sender, "plant": other["plant_name"], "sender_on_hand": spare["on_hand"],
                "sender_safety_stock": spare["safety_stock"], "sender_lowest_balance": spare["lowest_balance"],
                "sender_spare_stock": spare["spare"], "reserved_for_other_cases": taken, "available": available,
                "caption": spare["caption"], "alternative_figures": alternatives}
        if available <= 0:
            reason = ("all of its spare stock (%s) is already promised to another case" % spare["spare"] if spare["spare"] and taken
                      else "it has no spare stock: its lowest projected balance %s is not above its safety stock %s"
                      % (spare["lowest_balance"], spare["safety_stock"]))
            ruled_out.append(dict(base, reason=reason, decided_by="fixed rule"))
            continue
        score = _score(context, "transfer", min(1, available / need) if need else 0,
                       context.playbook["scoring"]["transfer_reliability"], None)      # A25: one value for every transfer
        candidates.append(dict(base, score=score))
    return _rank(candidates), ruled_out


# -------------------------------------------------------------------------------------------------------------- suppliers
def _slack_caption(first_date, arrival):
    """Slack in words: how many days before (or after) the first uncovered date the supplier would arrive."""
    if not first_date:
        return None
    days = _days(first_date, arrival)
    return "arrives %d days %s the first uncovered date %s" % (abs(days), "before" if days >= 0 else "after", first_date)


def supplier_options(data, context, evaluation, first_date, incumbents):
    """Approved vendors for this material-plant: who may be used, and why each of the others may not."""
    bar = context.parameter("on_time_bar")
    quality = context.parameter("required_quality_rating")
    days_available = max(1, _days(first_date, data.as_of)) if first_date else 1
    eligible, ruled_out = [], []
    for vendor in data.approved_vendors(evaluation["material_plant_id"]):
        arrival = _add_days(data.as_of, vendor["avg_lead_time_days"])
        reasons = []
        if vendor["vendor_id"] in incumbents:
            reasons.append("it is the vendor whose delivery moved")
        if vendor["on_time_delivery_rate"] <= bar:
            reasons.append("its on-time rate %s is not above the %s bar" % (_rate(vendor["on_time_delivery_rate"]), _rate(bar)))
        if vendor["quality_rating"] != quality:
            reasons.append("its quality rating %s is not %s" % (vendor["quality_rating"], quality))
        if first_date and arrival > first_date:
            reasons.append("it would arrive on %s, after the first uncovered date %s" % (arrival, first_date))
        base = {"source_id": vendor["vendor_id"], "vendor": vendor["name"], "on_time_delivery_rate": vendor["on_time_delivery_rate"],
                "quality_rating": vendor["quality_rating"], "average_lead_time_days": vendor["avg_lead_time_days"],
                "expected_arrival": arrival,
                "slack_days": _days(first_date, arrival) if first_date else None,
                "slack_caption": _slack_caption(first_date, arrival),
                "arrival_caption": "as-of date %s + %s days lead time = %s" % (data.as_of, vendor["avg_lead_time_days"], arrival),
                "price_premium": NOT_IN_DATA, "capacity": NOT_IN_DATA}
        if reasons:
            ruled_out.append(dict(base, reasons=reasons, decided_by="fixed rule"))
        else:
            slack = None if base["slack_days"] is None else max(0, min(1, base["slack_days"] / days_available))
            eligible.append(dict(base, score=_score(context, "alternate_supplier", 1, vendor["on_time_delivery_rate"], slack)))
    return _rank(eligible), ruled_out


def _add_days(day, days):
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def goal_of(evaluation):
    """What the units are for. A committed shortfall comes first (target A, deadline: the first uncovered date). With none, a plant
    below its safety stock is brought back to it (target B); a source must then arrive by the date of the lowest projected
    balance, and when that is the as-of date itself no source can, so no deadline is applied and arrival dates are only shown (A24)."""
    committed = evaluation["committed"]
    if committed["target_a"]:
        return {"kind": "cover_shortfall", "need": committed["target_a"], "deadline": committed["first_shortage_date"],
                "caption": committed["captions"]["peak_shortfall"]}
    if committed["target_b"]:
        deadline = committed["lowest_date"] if committed["lowest_date"] > committed["as_of"] else None
        return {"kind": "hold_safety_stock", "need": committed["target_b"], "deadline": deadline,
                "caption": committed["captions"]["target_b"]}
    return {"kind": "none", "need": 0, "deadline": None, "caption": None}


# ------------------------------------------------------------------------------------------------------------------- plan
def _coverage(context, uncovered, secured):
    """Secured units go to the most urgent requirement first: highest priority, then earliest date (a plan's own choice)."""
    order = context.parameter("priority_order")
    left, covered = secured, []
    for u in sorted(uncovered, key=lambda u: (order.index(u["priority"]), u["date"], u["requirement_id"])):
        got = min(left, u["uncovered_quantity"])
        left -= got
        covered.append({"requirement_id": u["requirement_id"], "priority": u["priority"], "date": u["date"],
                        "uncovered_quantity": u["uncovered_quantity"], "covered_by_plan": got,
                        "still_uncovered": u["uncovered_quantity"] - got})
    return covered


def _lower_priority_served_first(context, committed):
    """Requirements the date-based projection covers although a higher-priority one due on or after them stays uncovered."""
    order = context.parameter("priority_order")
    waiting = committed["uncovered"]
    served = [s for s in committed["steps"] if s["kind"] == "demand" and s["balance_after"] >= 0]
    return sorted({s["id"] for s in served for w in waiting
                   if order.index(w["priority"]) < order.index(s["priority"]) and s["date"] <= w["date"]})


def _transfer_step(data, t, quantity, first_date):
    return {"option": "transfer", "source_id": t["source_id"], "plant": t["plant"], "quantity": quantity,
            "sender_spare_stock": t["sender_spare_stock"], "must_arrive_by": first_date,
            "latest_lead_time_days": _days(first_date, data.as_of) if first_date else None, "transfer_lead_time": NOT_IN_DATA,
            "cost": NOT_IN_DATA, "score": round(t["score"]["total"], 2), "spare_caption": t["caption"],
            "alternative_figures": t["alternative_figures"]}


def _supplier_step(s, quantity):
    return {"option": "alternate_supplier", "source_id": s["source_id"], "vendor": s["vendor"], "quantity": quantity,
            "on_time_delivery_rate": s["on_time_delivery_rate"], "quality_rating": s["quality_rating"],
            "expected_arrival": s["expected_arrival"], "arrival_caption": s["arrival_caption"],
            "slack_days": s["slack_days"], "slack_caption": s["slack_caption"], "price_premium": NOT_IN_DATA, "capacity": NOT_IN_DATA,
            "score": round(s["score"]["total"], 2)}


def build_plan(data, context, evaluation, options, goal, exclude=()):
    """Allocate in the customer's order until the need is met or the sources run out. This is the fixed rule's plan (offline, and the
    fallback when no model proposes one); a model's own proposal goes through check_proposal instead."""
    need, first_date = goal["need"], goal["deadline"]
    remaining, steps, spare_left = need, [], {}
    suppliers_left = [s for s in options["suppliers"]["eligible"] if s["source_id"] not in exclude]

    def take_transfers(remaining):
        for t in options["transfers"]["candidates"]:
            if t["source_id"] in exclude:
                continue
            take = min(t["available"], remaining)
            spare_left[t["source_id"]] = t["available"] - take
            if take > 0:
                steps.append(_transfer_step(data, t, take, first_date))
                remaining -= take
        return remaining

    def take_suppliers(remaining):
        for s in suppliers_left:
            if remaining <= 0:
                break
            take = remaining      # a supplier's capacity is not in the data; it is taken as able to cover the rest
            steps.append(_supplier_step(s, take))
            remaining -= take
        return remaining

    # The customer's order decides which kind is used first. Partial cover and the incumbent are not sources that add units here:
    # partial cover is how the units are shared out (see _coverage) and the incumbent is named separately (see _incumbent).
    for kind in context.parameter("resolution_order"):
        if kind == "transfer":
            remaining = take_transfers(remaining)
        elif kind == "alternate_supplier":
            remaining = take_suppliers(remaining)
    return assemble_plan(data, context, evaluation, goal, steps, spare_left, suppliers_left)


def assemble_plan(data, context, evaluation, goal, steps, spare_left, suppliers_left):
    """The plan's figures for a given set of steps: units secured, coverage by priority, the balance after the plan."""
    committed, need = evaluation["committed"], goal["need"]
    secured = sum(s["quantity"] for s in steps)
    remaining = need - secured
    supply = [{"id": s["source_id"], "date": (s["must_arrive_by"] or data.as_of) if s["option"] == "transfer" else s["expected_arrival"],
               "quantity": s["quantity"]} for s in steps]
    after = project(data, context, evaluation["material_plant_id"], "committed", extra_supply=supply)
    below = [i for i, step in enumerate(after["steps"]) if step["balance_after"] < after["safety_stock"]]
    if after["below_safety_stock_at_as_of"]:
        below.append(-1)
    holds_from = (data.as_of if not below else
                  (after["steps"][max(below) + 1]["date"] if max(below) + 1 < len(after["steps"]) else None))
    relies = []
    if any(s["option"] == "transfer" for s in steps):
        relies.append({"item": "transfer lead time", "state": NOT_IN_DATA, "assumption_id": "A1"})
    if any(s["option"] == "alternate_supplier" for s in steps):
        relies.append({"item": "supplier capacity", "state": NOT_IN_DATA, "assumption_id": "A4"})
    return {
        "goal": goal["kind"], "steps": steps, "units_secured": secured, "need_units": need, "remaining_gap_units": remaining, "need_closed": remaining <= 0,
        "partial_split": goal["kind"] == "cover_shortfall" and 0 < secured < need,
        "coverage": _coverage(context, committed["uncovered"], secured) if goal["kind"] == "cover_shortfall" else [],
        "relies_on_unknown": relies,
        "balance_after_plan": {"lowest_balance": after["lowest_balance"], "lowest_date": after["lowest_date"],
                               "safety_stock": after["safety_stock"], "holds_safety_stock": after["lowest_balance"] >= after["safety_stock"],
                               "holds_safety_stock_from": holds_from,
                               "further_units_to_hold_safety_stock": after["target_b"], "caption": after["captions"]["lowest_balance"],
                               "further_caption": after["captions"]["target_b"]},
        "further_sources": {"transfers": [{"source_id": k, "available_after_plan": v} for k, v in sorted(spare_left.items()) if v > 0],
                            "suppliers": [{"source_id": s["source_id"], "vendor": s["vendor"]} for s in suppliers_left]},
    }


def _as_steps(data, goal, options, proposed, label, violations):
    """Turn a proposed [{source_id, quantity}] into plan steps. Every reason a proposal cannot stand is added to violations."""
    transfers = {t["source_id"]: t for t in options["transfers"]["candidates"]}
    suppliers = {s["source_id"]: s for s in options["suppliers"]["eligible"]}
    ruled_out = {r["source_id"]: r for k in ("transfers", "suppliers") for r in options[k]["ruled_out"]}
    taken, steps = {}, []
    for item in proposed:
        source, quantity = item["source_id"], item["quantity"]
        if quantity <= 0:
            violations.append("%s: the quantity for %s must be above zero" % (label, source))
            continue
        if source in transfers:
            taken[source] = taken.get(source, 0) + quantity
            if taken[source] > transfers[source]["available"]:
                violations.append("%s: %s can send at most %d without going below its own safety stock; %d was proposed" % (
                    label, source, transfers[source]["available"], taken[source]))
            else:
                steps.append(_transfer_step(data, transfers[source], quantity, goal["deadline"]))
        elif source in suppliers:
            steps.append(_supplier_step(suppliers[source], quantity))
        elif source in ruled_out:
            violations.append("%s: %s is ruled out: %s" % (label, source, "; ".join(ruled_out[source].get("reasons", [])) or "it fails a rule"))
        else:
            violations.append("%s: %s is not a transfer source or approved supplier for this material-plant" % (label, source))
    return steps, taken


def check_proposal(data, context, evaluation, result, proposed, proposed_fallback=None):
    """Validate a plan the model proposed against the customer's hard rules and compute its figures. Nothing is chosen here.

    Returns {"valid", "violations", "deviations", "plan", "fallback", "fallback_statement"}. A proposal that breaks a rule is invalid and
    has no plan. A departure from the customer's order is a deviation, shown with the plan, not a violation."""
    goal, options = result["goal"], result["options"]
    violations, deviations = [], []
    usable = [t["source_id"] for t in options["transfers"]["candidates"] if t["available"] > 0] + [x["source_id"] for x in options["suppliers"]["eligible"]]
    if not proposed and usable:
        violations.append("the plan has no steps, but these sources can still supply: %s" % ", ".join(usable))
    steps, taken = _as_steps(data, goal, options, proposed, "plan", violations)
    secured = sum(s["quantity"] for s in steps)
    if secured > goal["need"]:
        violations.append("plan: %d units are proposed for a need of %d; the plan may not secure more than the need" % (secured, goal["need"]))
    fallback_steps, fallback_taken = [], {}
    if proposed_fallback:
        fallback_steps, fallback_taken = _as_steps(data, goal, options, proposed_fallback, "fallback", violations)
        failing = proposed[0]["source_id"] if proposed else None
        if any(s["source_id"] == failing for s in fallback_steps) or any(i["source_id"] == failing for i in proposed_fallback):
            violations.append("fallback: it must not use %s, the first source of the plan, because it is the one that may fail" % failing)
        if sum(s["quantity"] for s in fallback_steps) > goal["need"]:
            violations.append("fallback: it may not secure more than the need of %d" % goal["need"])
    if violations:
        return {"valid": False, "violations": violations, "deviations": []}
    order = context.parameter("resolution_order")
    spare_unused = {t["source_id"]: t["available"] - taken.get(t["source_id"], 0) for t in options["transfers"]["candidates"]}
    used_kinds = {s["option"] for s in steps}
    for i, earlier in enumerate(order):
        later_used = [k for k in order[i + 1:] if k in used_kinds]
        unused = sum(spare_unused.values()) if earlier == "transfer" else 0
        if later_used and unused > 0:
            deviations.append("the plan uses %s while %d %s of transfer stock above the sender's safety stock are not used; the stated order puts transfers first"
                              % (later_used[0].replace("_", " "), unused, evaluation["unit"]))
    suppliers_left = list(options["suppliers"]["eligible"])      # as the fixed rule lists them: every eligible supplier could supply further units
    plan = assemble_plan(data, context, evaluation, goal, steps,
                         {k: v for k, v in spare_unused.items() if v > 0 or k in taken}, suppliers_left)
    fallback, statement = None, None
    if not proposed:
        statement = "no plan: no transfer or supplier can cover the need"
    elif fallback_steps:
        spare_f = {t["source_id"]: t["available"] - fallback_taken.get(t["source_id"], 0) for t in options["transfers"]["candidates"]
                   if t["source_id"] != proposed[0]["source_id"]}      # the source that failed is not available to the fallback
        fallback = dict(assemble_plan(data, context, evaluation, goal, fallback_steps, spare_f,
                                      [x for x in options["suppliers"]["eligible"] if x["source_id"] != proposed[0]["source_id"]]),
                        replaces_failed_source=proposed[0]["source_id"])
    else:
        others = [t["source_id"] for t in options["transfers"]["candidates"] if t["available"] > 0] + [x["source_id"] for x in options["suppliers"]["eligible"]]
        others = [o for o in others if o != proposed[0]["source_id"]]
        if others:
            statement = "no fallback was proposed"
            deviations.append("no fallback was proposed although these sources remain: %s" % ", ".join(others))
        else:
            statement = "no fallback: every other source is ruled out"
    return {"valid": True, "violations": [], "deviations": deviations, "plan": plan, "fallback": fallback, "fallback_statement": statement}


# ----------------------------------------------------------------------------------------------------------------- resolve
def resolve(data, context, evaluation, reserved):
    """The full resolution of one case, or None when the material-plant is quiet."""
    committed = evaluation["committed"]
    if evaluation["severity"] == "quiet":
        return None
    goal = goal_of(evaluation)
    need, deadline = goal["need"], goal["deadline"]
    incumbents = {s["vendor_id"] for s in evaluation["signals"] if s["signal"] == "S1"}
    candidates, no_transfer = ([], []) if not need else transfer_options(data, context, evaluation, need, reserved)
    eligible, no_supplier = ([], []) if not need else supplier_options(data, context, evaluation, deadline, incumbents)
    options = {"transfers": {"candidates": candidates, "ruled_out": no_transfer, "robustness": _robustness(context, candidates)},
               "suppliers": {"eligible": eligible, "ruled_out": no_supplier, "robustness": _robustness(context, eligible)}}
    if not need:
        return {"goal": goal, "need_units": 0, "options": options, "plan": None, "fallback": None,
                "fallback_statement": "there is no shortfall and stock is at or above its safety stock, so no resolution is needed",
                "incumbent": _incumbent(data, incumbents, 0)}
    plan = build_plan(data, context, evaluation, options, goal)
    fallback, statement = None, None
    if plan["steps"]:
        alternative = build_plan(data, context, evaluation, options, goal, exclude=(plan["steps"][0]["source_id"],))
        if alternative["steps"]:
            fallback = dict(alternative, replaces_failed_source=plan["steps"][0]["source_id"])
        else:
            statement = "no fallback: every other source is ruled out"
    else:
        statement = "no plan: no transfer or supplier can cover the need"
    return {"goal": goal, "need_units": need, "options": options, "plan": plan, "fallback": fallback, "fallback_statement": statement,
            "incumbent": _incumbent(data, incumbents, plan["remaining_gap_units"]),
            "lower_priority_served_first": _lower_priority_served_first(context, committed)}


def _incumbent(data, incumbents, gap):
    """The vendor whose delivery moved: asked for an earlier date only as a last resort, and no earlier date is in the data."""
    out = []
    for vendor_id in sorted(incumbents):
        vendor = data.vendor(vendor_id)
        out.append({"source_id": vendor_id, "vendor": vendor["name"], "on_time_delivery_rate": vendor["on_time_delivery_rate"],
                    "earlier_date": NOT_IN_DATA, "last_resort": True, "needed": gap > 0, "assumption_id": "A16"})
    return out


def resolve_all(data, context):
    """Resolve every case in the order cases are listed. Spare stock a case takes is not offered again to a later case."""
    evaluations = [evaluate(data, context, m["material_plant_id"]) for m in data.material_plants()]
    reserved, results = {}, {}
    for e in sorted((e for e in evaluations if e["severity"] != "quiet"), key=lambda e: case_sort_key(context, e)):
        result = resolve(data, context, e, reserved)
        for step in (result["plan"] or {"steps": []})["steps"]:
            if step["option"] == "transfer":
                reserved[step["source_id"]] = reserved.get(step["source_id"], 0) + step["quantity"]
        results[e["material_plant_id"]] = (e, result)
    return {e["material_plant_id"]: e for e in evaluations}, results


def option_scores(options):
    """Every option's score with its axes, for display."""
    rows = []
    for kind, key in (("transfer", "transfers"), ("alternate_supplier", "suppliers")):
        for o in options[key]["candidates" if key == "transfers" else "eligible"]:
            rows.append({"option": kind, "source_id": o["source_id"], **_score_view(o)})
    return rows


def assumption_ids(context, evaluation, result):
    """The assumptions behind a resolution: those of the detection plus those of the situations the resolution met."""
    active = {"case_resolved", "transfer_considered", "suppliers_considered"}
    plan = result["plan"]
    if plan and any(s["option"] == "transfer" for s in plan["steps"]):
        active.add("plan_uses_transfer")
    if plan and any(s["option"] == "alternate_supplier" for s in plan["steps"]):
        active.add("plan_uses_supplier")
    if result["incumbent"]:
        active.add("incumbent_named")
    if result["goal"]["kind"] == "hold_safety_stock":
        active.add("safety_goal")
    return sorted(set(evaluation["assumption_ids"]) | set(context.assumptions_shown_when(active)), key=lambda i: int(i[1:]))

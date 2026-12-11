"""The tools the model can choose from, and the registry that runs them.

A tool is a deterministic function over the data layer and the context layer. It takes only structured arguments (an id, a kind,
a topic), never the user's question, and returns plain JSON-serialisable data with the ids and dates behind every figure. No
tool calls a language model or the network. Adding a tool means one entry in TOOLS; the agent loop does not change.
"""
import re

from app.context import ContextStore
from app.data import LOOKUP_LIMIT, Dataset, plain
from app.graph import GraphError
from app.detection import case_sort_key, evaluate, evidence_ids
from app.projection import _days
from app.resolution import assumption_ids, check_proposal, option_scores, resolve_all


class ToolError(Exception):
    """A call that was refused. Nothing ran; the message says why and is shown to the planner, never hidden."""


def _assumption_view(context, ids):
    return [{"id": a["id"], "status": a["status"], "owner": a["owner"], "statement": " ".join(str(a["statement"]).split()),
             "default": " ".join(str(a["default"]).split())} for a in context.assumptions_for(ids)]


# The situations in assumptions.yaml that name the kind of step an unknown matters to, as the plan's option kind.
STEP_KIND = {"plan_uses_transfer": "transfer", "plan_uses_supplier": "alternate_supplier"}


def _not_in_the_data(context, used):
    """What the playbook lists as unknown and this resolution touches, each with the kinds of plan step it matters to. The words are the
    playbook's and the situations are the assumption's own `shown_when`, so nothing about what is missing is written anywhere else."""
    out = []
    for u in context.playbook["unknown"]:
        if u["assumption"] in used:
            when = context.assumptions[u["assumption"]].get("shown_when", [])
            out.append({"item": u["item"], "assumption_id": u["assumption"], "matters_to_steps": [STEP_KIND[w] for w in when if w in STEP_KIND]})
    return out


def _case_summary(context, evaluation):
    committed = evaluation["committed"]
    causes = [{"event_id": s["event_id"], "event_timestamp": s["event_timestamp"], "line_id": s["line_id"], "vendor_id": s["vendor_id"],
               "vendor_name": s["vendor_name"], "old_date": s["old_date"], "new_date": s["new_date"], "days_later": s["days_later"],
               "reason": s["reason"]} for s in evaluation["signals"] if s["signal"] == "S1"]
    return {
        "material_plant_id": evaluation["material_plant_id"], "material_id": evaluation["material_id"],
        "plant_id": evaluation["plant_id"], "material_description": evaluation["material_description"],
        "plant_name": evaluation["plant_name"], "unit": evaluation["unit"], "severity": evaluation["severity"],
        "signals": evaluation["signals"],
        "peak_shortfall": committed["peak_shortfall"], "peak_date": committed["peak_date"],
        "first_shortage_date": committed["first_shortage_date"],
        "days_until_first_shortage": _days(committed["first_shortage_date"], committed["as_of"]) if committed["first_shortage_date"] else None,
        "back_to_zero_date": committed["back_to_zero_date"], "uncovered_window": committed["uncovered_window"],
        "uncovered_requirements": committed["uncovered"],
        "priorities_at_risk": sorted({u["priority"] for u in committed["uncovered"]}, key=context.parameter("priority_order").index),
        "lowest_balance": committed["lowest_balance"], "safety_stock": committed["safety_stock"],
        "causes": causes, "captions": committed["captions"],
        "projection": {"start_balance": committed["start_balance"], "steps": committed["steps"]},
        "other_plants_with_same_material": evaluation["other_plants_with_same_material"],
        "evidence_ids": evidence_ids(evaluation), "assumption_ids": evaluation["assumption_ids"],
    }


def _triage(context, evaluation):
    """What the scan says about an open case: which material-plant, how severe, what kind of signal, and the headline figures.
    The detail (uncovered demand, the delivery that moved and why, the arithmetic) comes from assess_risk."""
    committed = evaluation["committed"]
    return {
        "material_plant_id": evaluation["material_plant_id"], "material_id": evaluation["material_id"],
        "plant_id": evaluation["plant_id"], "material_description": evaluation["material_description"],
        "plant_name": evaluation["plant_name"], "unit": evaluation["unit"], "severity": evaluation["severity"],
        "signal_kinds": [s["name"] for s in evaluation["signals"]],
        "peak_shortfall": committed["peak_shortfall"], "first_shortage_date": committed["first_shortage_date"],
        "safety_stock": committed["safety_stock"],
        "priorities_at_risk": sorted({u["priority"] for u in committed["uncovered"]}, key=context.parameter("priority_order").index),
        "evidence_ids": evidence_ids(evaluation), "assumption_ids": evaluation["assumption_ids"],
    }


def _quiet_summary(context, evaluation):
    meanings = {q["id"]: q["meaning"] for q in context.signals["quiet_conditions"]}
    committed = evaluation["committed"]
    return {
        "material_plant_id": evaluation["material_plant_id"], "material_id": evaluation["material_id"],
        "plant_id": evaluation["plant_id"], "material_description": evaluation["material_description"],
        "plant_name": evaluation["plant_name"], "unit": evaluation["unit"], "severity": "quiet",
        "reasons": [dict(q, meaning=meanings[q["condition"]]) for q in evaluation["quiet_conditions"]],
        "checked": evaluation["checked"], "other_plants_with_same_material": evaluation["other_plants_with_same_material"],
        "lowest_balance": committed["lowest_balance"], "safety_stock": committed["safety_stock"],
        "caption": committed["captions"]["lowest_balance"], "evidence_ids": evidence_ids(evaluation),
        "assumption_ids": evaluation["assumption_ids"],
    }


def _facts(context, evaluation):
    """What the data shows about one material-plant, without the verdict. Whether it needs action, and how severe, is the model's call
    from the customer's definitions; the code keeps its own classification only to check that call."""
    committed = evaluation["committed"]
    dates_moved = []
    for sg in evaluation["signals"]:
        if sg["signal"] == "S1":
            dates_moved.append({"event_id": sg["event_id"], "event_timestamp": sg["event_timestamp"], "line_id": sg["line_id"],
                                "vendor_id": sg["vendor_id"], "vendor_name": sg["vendor_name"], "old_date": sg["old_date"],
                                "new_date": sg["new_date"], "days_later": sg["days_later"], "reason": sg["reason"],
                                "demand_affected": [d["requirement_id"] for d in sg["demand_affected"]],
                                "lowest_balance_with_old_date": sg["counterfactual_lowest_balance"],
                                "lowest_balance_with_old_date_working": sg["counterfactual_captions"]["lowest_balance"],
                                "compared_with_old_date": sg["counterfactual"]})
    for q in evaluation["quiet_conditions"]:
        if q["condition"] == "Q4":
            dates_moved.append({"event_id": q["event_id"], "line_id": q["line_id"], "old_date": q["old_date"], "new_date": q["new_date"],
                                "compared_with_old_date": {k: v for k, v in q.items() if k not in ("condition", "line_id", "event_id", "old_date", "new_date")}})
    unreliable = [{k: v for k, v in x.items() if k not in ("signal", "name", "condition")}
                  for x in evaluation["signals"] + evaluation["quiet_conditions"] if x.get("signal") == "S3" or x.get("condition") == "Q3"]
    return {
        "material_plant_id": evaluation["material_plant_id"], "material_id": evaluation["material_id"], "plant_id": evaluation["plant_id"],
        "material_description": evaluation["material_description"], "plant_name": evaluation["plant_name"], "unit": evaluation["unit"],
        "stock": {"on_hand": committed["start_balance"], "safety_stock": committed["safety_stock"],
                  "lowest_projected_balance": committed["lowest_balance"], "lowest_date": committed["lowest_date"],
                  "lowest_balance_is_below_safety_stock": committed["lowest_balance"] < committed["safety_stock"],
                  "gap_to_safety_stock": committed["target_b"], "below_safety_stock_on_the_as_of_date": committed["below_safety_stock_at_as_of"],
                  "first_date_below_safety_stock": committed["first_date_below_safety_stock"]},
        "committed_demand": {"open_requirements": evaluation["checked"]["open_committed_demand"],
                             "peak_shortfall": committed["peak_shortfall"], "peak_date": committed["peak_date"],
                             "first_shortage_date": committed["first_shortage_date"],
                             "days_until_first_shortage": _days(committed["first_shortage_date"], committed["as_of"]) if committed["first_shortage_date"] else None,
                             "back_to_zero_date": committed["back_to_zero_date"], "uncovered_requirements": committed["uncovered"]},
        "forecast_demand_not_counted": evaluation["checked"]["forecast_demand_not_counted"],
        "delivery_dates_moved_later": dates_moved,
        "open_inbound_lines": evaluation["checked"]["open_inbound_lines"], "received_or_closed_lines": evaluation["checked"]["closed_inbound_lines"],
        "open_lines_from_unreliable_vendors": unreliable,
        "evidence_ids": evidence_ids(evaluation),
    }


RULE_REFERENCES = re.compile(r"\s*\((?:[A-Z]{1,2}-?\d+)(?:,\s*[A-Z]{1,2}-?\d+)*\)")


def _definitions(context):
    """The customer's definitions the model applies to the facts, read from the context files (rule and assumption ids left out: they
    are references for a reader of the files, and the briefing may not print them)."""
    sev = {k: RULE_REFERENCES.sub("", " ".join(str(v).split())) for k, v in context.signals["severity"].items()}
    return {"critical": sev["critical"], "watch": sev["watch"], "quiet": sev["none"],
            "reliability_bar": "a vendor whose on-time delivery rate is at or below %s%% is unreliable" % round(context.parameter("on_time_bar") * 100),
            "signals": {sg["name"]: " ".join(str(sg["meaning"]).split()).replace("on_time_bar", "the reliability bar") for sg in context.signals["signals"]}}


def _reliability(box):
    """The customer's reliability bar with every vendor in the data and its on-time rate, and the open assumptions about the bar.
    The scan's cases mention only the vendors on open lines; this is the whole set, so a question about reliability is answered from all of it."""
    bar = box.context.parameter("on_time_bar")
    notes = [dict(a, statement=a["statement"].replace("on_time_bar", "the reliability bar"))
             for a in _assumption_view(box.context, box.context.assumptions_shown_when({"reliability_bar"}))]
    return {"bar": "a vendor whose on-time delivery rate is at or below %s%% is unreliable" % round(bar * 100),
            "vendors": [{"vendor_id": v["vendor_id"], "vendor_name": v["name"], "on_time_delivery_rate": v["on_time_delivery_rate"]}
                        for v in box.data.vendors()],
            "open_assumptions_about_the_bar": notes}


def scan_plants(box):
    """Check every material-plant. Open cases come first, most severe first; quiet ones follow with the reasons they are quiet.
    The result carries the code's classification (for the page, the template and the check) and the facts the model reads."""
    evaluations = [evaluate(box.data, box.context, m["material_plant_id"]) for m in box.data.material_plants()]
    cases = sorted((e for e in evaluations if e["severity"] != "quiet"), key=lambda e: case_sort_key(box.context, e))
    quiet = [e for e in evaluations if e["severity"] == "quiet"]
    used = sorted({i for e in evaluations for i in e["assumption_ids"]}, key=lambda s: int(s[1:]))
    return {
        "as_of": box.data.as_of, "checked": len(evaluations),
        "counts": {"checked": len(evaluations), "open_cases": len(cases), "quiet": len(quiet)},
        "cases": [_triage(box.context, e) for e in cases],
        "quiet": [_quiet_summary(box.context, e) for e in quiet],
        "facts": sorted((_facts(box.context, e) for e in evaluations), key=lambda f: f["material_plant_id"]),
        "definitions": _definitions(box.context),
        "reliability": _reliability(box),
        "assumptions": _assumption_view(box.context, used),
    }


def _not_found(material_plant_id):
    return {"found": False, "material_plant_id": material_plant_id,
            "message": "%s is not in the data; no figure can be given for it" % material_plant_id}


def _resolution_parts(box, material_plant_id):
    if box.data.material_plant(material_plant_id) is None:
        return None
    evaluations, resolved = resolve_all(box.data, box.context)
    return evaluations[material_plant_id], resolved.get(material_plant_id, (None, None))[1]


def _forecast_view(box, material_plant_id):
    """Open forecast demand of the material-plant: shown, never counted, never a reason to spend."""
    types = set(box.context.parameter("forecast_demand_types"))
    statuses = set(box.context.parameter("open_demand_statuses"))
    return [{"requirement_id": d["requirement_id"], "quantity": d["requirement_quantity"], "date": d["requirement_date"]}
            for d in box.data.demands(material_plant_id) if d["requirement_type"] in types and d["status"] in statuses]


def assess_risk(box, material_plant_id):
    """Is this material-plant at risk, how much and why. Detection only: no plan (see plan_resolution)."""
    parts = _resolution_parts(box, material_plant_id)
    if parts is None:
        return _not_found(material_plant_id)
    evaluation, result = parts
    facts = _facts(box.context, evaluation)
    if result is None:
        return {"found": True, "material_plant_id": material_plant_id, "resolution_needed": False,
                "assessment": _quiet_summary(box.context, evaluation), "facts": facts,
                "assumptions": _assumption_view(box.context, evaluation["assumption_ids"])}
    return {
        "found": True, "material_plant_id": material_plant_id, "resolution_needed": bool(result["need_units"]), "facts": facts,
        "assessment": _case_summary(box.context, evaluation),
        "forecast_not_counted": _forecast_view(box, material_plant_id),
        "if_no_date_had_moved": [{"line_id": sg["line_id"], "old_date": sg["old_date"], "new_date": sg["new_date"],
                                  "lowest_balance_with_old_date": sg["counterfactual_lowest_balance"],
                                  "caption": sg["counterfactual_captions"]["lowest_balance"]}
                                 for sg in evaluation["signals"] if sg["signal"] == "S1"],
        "rules_applied": {"on_time_bar": box.context.parameter("on_time_bar"),
                          "required_quality_rating": box.context.parameter("required_quality_rating")},
        "evidence_ids": evidence_ids(evaluation), "assumption_ids": evaluation["assumption_ids"],
        "assumptions": _assumption_view(box.context, evaluation["assumption_ids"]),
    }


def _resolution_view(box, evaluation, result, plan, fallback, fallback_statement):
    """The resolution figures of one material-plant in one shape, whether the plan is the fixed rule's or one the model proposed."""
    options = result["options"]
    ids = sorted(set(evidence_ids(evaluation)) | {o["source_id"] for k in ("candidates", "eligible") for g in options.values()
                                                  for o in g.get(k, [])})
    used = assumption_ids(box.context, evaluation, dict(result, plan=plan))
    return {
        "found": True, "material_plant_id": evaluation["material_plant_id"], "resolution_needed": True, "unit": evaluation["unit"],
        "need": {"goal": result["goal"]["kind"], "units": result["need_units"], "caption": result["goal"]["caption"],
                 "must_arrive_by": result["goal"]["deadline"]},
        "plan": plan, "fallback": fallback, "fallback_statement": fallback_statement,
        "ruled_out": {"transfers": options["transfers"]["ruled_out"], "suppliers": options["suppliers"]["ruled_out"]},
        "last_resort_incumbent": result["incumbent"],
        "lower_priority_served_first": result.get("lower_priority_served_first", []),
        "option_scores": option_scores(options),
        "scoring": {"weights": box.context.playbook["scoring"]["weights"], "weights_status": box.context.playbook["scoring"]["weights_status"],
                    "transfer_reliability": box.context.playbook["scoring"]["transfer_reliability"],
                    "transfer_reliability_basis": "an assumption to confirm: the data has no history of how reliably a plant moves stock",
                    "cost_basis": box.context.playbook["scoring"]["axis_meaning"]["cost"],
                    "note": "the score ranks sources of the same kind; the customer's order decides between kinds",
                    "robustness": {"transfers": options["transfers"]["robustness"], "suppliers": options["suppliers"]["robustness"]}},
        "evidence_ids": ids, "assumption_ids": used, "assumptions": _assumption_view(box.context, used),
        "not_in_the_data": _not_in_the_data(box.context, used),
    }


def _no_plan_needed(material_plant_id):
    return {"found": True, "material_plant_id": material_plant_id, "resolution_needed": False,
            "message": "there is no shortfall and stock is at or above its safety stock, so no plan is needed"}


def plan_resolution(box, material_plant_id):
    """The fixed rule's plan for one material-plant, in the customer's order. Run by code (offline, fallback); not offered to the model."""
    parts = _resolution_parts(box, material_plant_id)
    if parts is None:
        return _not_found(material_plant_id)
    evaluation, result = parts
    if result is None or not result["need_units"]:
        return _no_plan_needed(material_plant_id)
    return _resolution_view(box, evaluation, result, result["plan"], result["fallback"], result["fallback_statement"])


def check_plan(box, material_plant_id, steps, fallback=None):
    """Check a plan the model proposes against the customer's hard rules and work out its figures. It chooses nothing."""
    parts = _resolution_parts(box, material_plant_id)
    if parts is None:
        return _not_found(material_plant_id)
    evaluation, result = parts
    if result is None or not result["need_units"]:
        return dict(_no_plan_needed(material_plant_id), valid=False, violations=[], deviations=[])
    checked = check_proposal(box.data, box.context, evaluation, result, steps, fallback)
    if not checked["valid"]:
        return {"found": True, "material_plant_id": material_plant_id, "resolution_needed": True, "valid": False,
                "violations": checked["violations"], "deviations": [],
                "message": "the plan is rejected and nothing was recorded; fix the violations and call check_plan again"}
    view = _resolution_view(box, evaluation, result, checked["plan"], checked["fallback"], checked["fallback_statement"])
    return dict(view, valid=True, violations=[], deviations=checked["deviations"], proposed_by="model")


def find_options(box, material_plant_id, kind):
    """The sources of one kind for a material-plant: who is eligible with how much and when, and who is ruled out and why."""
    parts = _resolution_parts(box, material_plant_id)
    if parts is None:
        return _not_found(material_plant_id)
    evaluation, result = parts
    if result is None or not result["need_units"]:
        return {"found": True, "material_plant_id": material_plant_id, "kind": kind, "options": None,
                "message": "there is no shortfall and stock is at or above its safety stock, so no source is needed"}
    group = result["options"][kind]
    key = "candidates" if kind == "transfers" else "eligible"
    clean = [dict(o, score={"total": round(o["score"]["total"], 2), "axes": {a: round(v, 2) for a, v in o["score"]["axes"].items()}})
             for o in group[key]]
    return {"found": True, "material_plant_id": material_plant_id, "kind": kind, "need_units": result["need_units"],
            "goal": result["goal"]["kind"], "must_arrive_by": result["goal"]["deadline"], "eligible": clean, "ruled_out": group["ruled_out"],
            "robustness": group["robustness"], "weights_status": box.context.playbook["scoring"]["weights_status"]}


def get_business_context(box, topic):
    """The customer's rules, definitions and assumptions that bear on a topic, from the context files."""
    return box.context.retrieve(topic)


def explore(box, object_type, field=None, value=None, follow=None):
    """Start from the records of one object (all, or those whose field equals a value) and follow named relationships. Read-only."""
    graph, follow = box.data.graph, list(follow or [])
    if (field is None) != (value is None):
        raise ToolError("refused, nothing ran: 'field' and 'value' go together; give both or neither")
    try:
        end = graph.end_of(object_type, follow)
        starts, _ = graph.chain(box.data.conn, object_type, field, value, [], limit=1)
    except GraphError as error:
        raise ToolError("refused, nothing ran: %s" % error) from None
    if not starts:
        return {"found": False, "object_type": object_type, "field": field, "value": value,
                "message": "no %s record%s; that is not in the data" % (object_type, " with %s = %s" % (field, value) if field else "")}
    rows, truncated = graph.chain(box.data.conn, object_type, field, value, follow, limit=LOOKUP_LIMIT)
    keys = [graph.objects[o][1] for o in [object_type] + [r.target for r in graph.walk(object_type, follow)]]
    return {"found": True, "object_type": object_type, "field": field, "value": value, "follow": follow, "reaches": end,
            "followed": graph.describe_steps(object_type, follow), "count": len(rows), "truncated": truncated, "fields": graph.fields(end),
            "results": [{"path": [hop[k] for hop, k in zip(row, keys)], "record": row[-1]} for row in rows]}


class Tool:
    def __init__(self, name, description, function, parameters=None, model_facing=True):
        self.name, self.description, self.function, self.model_facing = name, description, function, model_facing
        self.parameters = parameters or {}     # name -> {"type": "string", "description": str, "required": bool, "enum": [...]}

    def spec(self, box=None):
        """The tool as a model-facing definition (JSON schema). A description may be a function of the toolbox (the graph is read from the data)."""
        properties = {k: {key: v[key] for key in ("type", "description", "enum", "items") if key in v} for k, v in self.parameters.items()}
        description = self.description(box) if callable(self.description) else self.description
        properties["reason"] = {"type": "string", "description": REASON_ARGUMENT}
        return {"name": self.name, "description": description,
                "input_schema": {"type": "object", "properties": properties,
                                 "required": [k for k, v in self.parameters.items() if v.get("required")] + ["reason"],
                                 "additionalProperties": False}}


# Every model-facing tool takes a reason: one plain sentence on why the model is making this call. A tool never uses it;
# the agent records it next to the step, so a person can see why each step was taken and who wrote that reason.
REASON_ARGUMENT = "One plain sentence: why you are making this call and what you expect it to tell you."

TOOLS = {t.name: t for t in [
    Tool("scan_plants",
         "The facts about every material-plant, in id order. Each has: stock (on hand, safety stock, the lowest projected balance and its "
         "date; a negative balance is a shortfall); committed_demand (the peak shortfall, the first date short, which requirements are "
         "uncovered with their priority); delivery_dates_moved_later (each with the position it would have had on the old date); "
         "open_lines_from_unreliable_vendors (with the shortfall with and without the line); forecast demand, which is shown and never "
         "counted. It also gives the reliability bar, every vendor in the data with its on-time rate (the cases name only the vendors on "
         "open lines), and the open assumptions about the bar. Quantities are in the material's unit. It does not say which material-plants need action or how severe: you decide that from these "
         "facts and the customer's definitions, which come with the result. The facts of a material-plant are the same ones assess_risk "
         "returns under 'facts'; assess_risk adds the stock projection line by line, the window in which demand stays uncovered, the "
         "priorities at risk, the rules applied and the assumptions that apply. Takes no arguments; call it first.",
         scan_plants),
    Tool("assess_risk",
         "For one material-plant, the same facts the scan gives for it, plus what the scan does not carry: the stock projection line by line "
         "(each inbound line and each demand with the running balance), the shortfall (how much, from when to when) and the window in "
         "which demand stays uncovered, the requirements left uncovered with their priority, the rules applied and the assumptions that "
         "apply. The facts include the delivery that moved and what the shortfall would have been with its old date, and open lines "
         "from unreliable vendors. It gives no verdict; judge risk and severity from these facts and the "
         "customer's definitions. It does not plan a resolution; use find_options and check_plan for that. An id that is not in the data "
         "is reported as such.",
         assess_risk,
         {"material_plant_id": {"type": "string", "required": True, "description": "A material-plant id from scan_plants, for example the id of a case."}}),
    Tool("plan_resolution",
         "The fixed rule's plan for one material-plant, in the customer's order. Run by code when no model proposes a plan.",
         plan_resolution,
         {"material_plant_id": {"type": "string", "required": True, "description": "A material-plant id."}},
         model_facing=False),
    Tool("check_plan",
         "Propose a resolution for one material-plant and have it checked against the customer's hard rules. You choose the sources and "
         "quantities from find_options; this tool chooses nothing. If a rule is broken (a sender would drop below its own safety stock, "
         "a source is ruled out, more than the need is secured) the plan is rejected with the reasons: change it and call again. If it "
         "stands, you get its figures: units secured, who is still uncovered, the balance after the plan, what it relies on that is not "
         "in the data. A plan that departs from the customer's stated order is accepted but flagged as a deviation, and you must say why "
         "in the briefing. Give a fallback that does not use the first source of the plan; the result names the source it replaces (replaces_failed_source). If find_options shows that no source can supply anything, "
         "send an empty list of steps: that records that no plan is possible, and is refused while any source remains.",
         check_plan,
         {"material_plant_id": {"type": "string", "required": True, "description": "A material-plant id with a shortfall."},
          "steps": {"type": "array", "required": True, "description": "The proposed plan, in order: each step a source id from find_options and a whole number of units. Empty only when no source can supply.",
                    "items": {"type": "object", "properties": {"source_id": {"type": "string"}, "quantity": {"type": "integer"}},
                              "required": ["source_id", "quantity"]}},
          "fallback": {"type": "array", "description": "What to do if the first source of the plan fails, same shape as steps.",
                       "items": {"type": "object", "properties": {"source_id": {"type": "string"}, "quantity": {"type": "integer"}},
                                 "required": ["source_id", "quantity"]}}}),
    Tool("find_options",
         "For one material-plant with a shortfall: the sources of one kind, as facts and rule checks. Transfers: other plants with the "
         "same material and how much each can send above its own safety stock. Suppliers: approved vendors with on-time rate, quality, "
         "arrival date and slack; those ruled out come with the rule they fail. Each source has a score that ranks sources of the same "
         "kind only. Use it to weigh the options before proposing a plan with check_plan, or to answer a question about one kind of source.",
         find_options,
         {"material_plant_id": {"type": "string", "required": True, "description": "A material-plant id."},
          "kind": {"type": "string", "required": True, "enum": ["transfers", "suppliers"], "description": "Which sources to list."}}),
    Tool("get_business_context",
         "Read the customer's rules, definitions and assumptions about a topic (for example 'safety stock', 'supplier reliability', "
         "'resolution order'). Use it when a question is about what a term or rule means rather than about a particular plant.",
         get_business_context,
         {"topic": {"type": "string", "required": True, "description": "A short topic phrase."}}),
    Tool("explore",
         lambda box: ("Read the stored records and follow how they are connected. Start from one kind of record, optionally only those whose "
                      "field equals a value (for example a material-plant by its id, or the material-plants of one material), then follow "
                      "named relationships, one name per hop, to reach other records (for example from a material-plant to the vendors "
                      "approved for it, to the lines that supply it, or from a purchase line to its events). Each result lists the ids along "
                      "the way and the record reached. Read-only; up to %d results; it never computes a figure. Use it for a question about "
                      "the data itself that the other tools do not answer.\n\n%s" % (LOOKUP_LIMIT, box.data.graph.describe())),
         explore,
         {"object_type": {"type": "string", "required": True, "description": "The kind of record to start from."},
          "field": {"type": "string", "description": "A field of that record. Give it together with value."},
          "value": {"type": "string", "description": "The value the field must equal."},
          "follow": {"type": "array", "items": {"type": "string"},
                     "description": "Relationship names to follow, in order, each from the kind of record reached so far. Empty or omitted: the records themselves."}}),
]}


# Internal codes the model must never see, because it would copy them into the briefing: the signal and quiet-condition codes, and the
# ids that point at an assumption. Each of these comes with a plain name or statement the model reads instead.
HIDDEN_FROM_THE_MODEL = {"signal", "condition", "assumption_ids", "assumption_id", "decided_by"}


def model_result(name, result):
    """A tool result as the model sees it: facts, not the code's verdict. The scan lists every material-plant in id order with its facts
    and the customer's definitions; an assessment keeps its figures and drops the severity, the signals' verdict and the quiet reasons.
    Whether a material-plant needs action and how severe it is, is for the model to decide from these."""
    if name == "scan_plants":
        return {"as_of": result["as_of"], "checked": result["checked"], "definitions": result["definitions"],
                "material_plants": result["facts"], "reliability": result["reliability"], "assumptions": result["assumptions"]}
    if name == "assess_risk" and result.get("found") and "facts" in result:
        # no verdict and no pre-drawn cause: the moved dates and what the position would have been on the old date are in the facts
        view = {k: v for k, v in result.items() if k not in ("resolution_needed", "assessment", "if_no_date_had_moved")}
        view["assessment"] = {k: v for k, v in result["assessment"].items() if k not in ("severity", "signals", "reasons", "causes")}
        return view
    return result


def model_view(value):
    """A tool result as the model sees it: the same facts without internal codes. The agent state, the page and the verifier keep the full result."""
    if isinstance(value, dict):
        drop = HIDDEN_FROM_THE_MODEL | ({"id"} if "statement" in value and "owner" in value else set())
        return {k: model_view(v) for k, v in value.items() if k not in drop}
    if isinstance(value, list):
        return [model_view(v) for v in value]
    return value


def _normalised(value):
    """Every whole-number float in a result becomes an integer, so no figure prints with a stray decimal point."""
    if isinstance(value, dict):
        return {k: _normalised(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalised(v) for v in value]
    return plain(value)


class Toolbox:
    """The data and the context a tool run needs, and the one place tools are called from."""

    def __init__(self, data=None, context=None):
        self.data = data or Dataset()
        self.context = context or ContextStore()
        self.tools = dict(TOOLS)

    def specs(self):
        return [t.spec(self) for t in self.tools.values() if t.model_facing]

    def call(self, name, arguments=None, by_model=False):
        tool = self.tools.get(name)
        if tool is not None and by_model and not tool.model_facing:
            tool = None
        if tool is None:
            raise ToolError(f"refused, nothing ran: there is no tool named '{name}'. Available: {', '.join(sorted(n for n, t in self.tools.items() if t.model_facing or not by_model))}")
        arguments = {} if arguments is None else arguments
        if not isinstance(arguments, dict):
            raise ToolError("refused, nothing ran: the arguments must be an object")
        arguments = {k: v for k, v in arguments.items() if k != "reason"}
        unknown = sorted(set(arguments) - set(tool.parameters))
        if unknown:
            raise ToolError(f"refused, nothing ran: '{name}' has no argument {', '.join(repr(u) for u in unknown)}")
        for key, spec in tool.parameters.items():
            if key not in arguments:
                if spec.get("required"):
                    raise ToolError(f"refused, nothing ran: '{name}' needs the argument '{key}'")
                continue
            if spec.get("type") == "array":
                items = spec.get("items", {}).get("type")
                if items == "object":
                    if not isinstance(arguments[key], list) or not all(
                            isinstance(v, dict) and set(v) == {"source_id", "quantity"} and isinstance(v["source_id"], str)
                            and isinstance(v["quantity"], int) and not isinstance(v["quantity"], bool) for v in arguments[key]):
                        raise ToolError(f"refused, nothing ran: the argument '{key}' must be a list of steps, each with a text source_id and a whole-number quantity")
                elif not isinstance(arguments[key], list) or not all(isinstance(v, str) for v in arguments[key]):
                    raise ToolError(f"refused, nothing ran: the argument '{key}' must be a list of text")
                continue
            if not isinstance(arguments[key], str):
                raise ToolError(f"refused, nothing ran: the argument '{key}' must be text")
            if "enum" in spec and arguments[key] not in spec["enum"]:
                raise ToolError(f"refused, nothing ran: '{key}' must be one of {', '.join(spec['enum'])}")
        return _normalised(tool.function(self, **arguments))

    def close(self):
        self.data.close()

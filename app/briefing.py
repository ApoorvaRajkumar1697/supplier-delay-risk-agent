"""The briefing: one set of builders that turn a run's state into the document, the terminal view and the page text.

build() assembles the briefing from the tool results in the state, with a template and nothing else: every figure, date and id it
prints is a field a tool returned, and every derived figure carries the tool's own one-line arithmetic. The result is a structure
(sections made of lines), so the saved markdown, the terminal view and later the page all show the same facts. A model may write the
markdown instead (see pipeline.py); then the verifier decides whether its text may be shown, and this template is the fallback.
"""
import json
import re

from app.verifier import CASE_SECTIONS, HEADLINE, NOT_IN_DATA, PLAIN_NAME, sections_for, unknown_references

ASSUMPTIONS = "Assumptions"
QUIET = "Healthy material-plants"
ATTENTION = "Also needs attention"


def _rate(value):
    return "%d%%" % round(value * 100)


def _plain(text):
    return " ".join(str(text).split())


def _working(caption):
    """A tool's one-line arithmetic, introduced as such."""
    return "Working: %s." % _plain(caption).rstrip(".")


def _first_sentence(text):
    text = _plain(text)
    match = re.match(r"(.+?[.!?])(?:\s|$)", text)
    return match.group(1) if match else text


def _sentence(text):
    text = _plain(text)
    return text if text.endswith((".", "!", "?")) else text + "."


class Brief:
    """Sections made of lines. The markdown, terminal and page renderers read this."""

    def __init__(self, question, as_of):
        self.question, self.as_of = question, as_of
        self.headline = []
        self.lookups = []        # {"title", "lines"}: answers read straight from a lookup or from the scan's definitions
        self.cases = []          # {"mp", "title", "severity", "sections": {name: [lines]}} or {"mp", "line"} for one-liners
        self.attention = []
        self.quiet = []
        self.assumptions = []
        self.not_in_data = []
        self.notes = []


# ------------------------------------------------------------------------------------------------------------------- builders
def build(state, box):
    scan = state["scan"]
    brief = Brief(state["question"], scan["as_of"] if scan else None)
    if not scan:
        brief.headline.append("The check of the material-plants could not run, so there is nothing to report.")
        return brief
    for token in unknown_references(state["question"], box.data):
        brief.not_in_data.append("%s is %s; the answer below covers what does exist." % (token[0].upper() + token[1:], NOT_IN_DATA))
    counts = scan["counts"]
    brief.headline.append(_headline(scan, counts))
    brief.lookups = _lookups(state, scan, box)
    for case in scan["cases"]:
        mp = case["material_plant_id"]
        assessed, planned = state["assessments"].get(mp), state["plans"].get(mp)
        if assessed is None and planned is None:
            brief.attention.append("%s (%s, %s) is a %s case that was not investigated in this run: %s %s short from %s." % (
                mp, case["plant_name"], case["material_description"], case["severity"], case["peak_shortfall"], case["unit"],
                case["first_shortage_date"]) if case["first_shortage_date"] else
                "%s (%s, %s) is a %s case that was not investigated in this run: stock is projected below its safety stock of %s %s." % (
                    mp, case["plant_name"], case["material_description"], case["severity"], case["safety_stock"], case["unit"]))
            continue
        brief.cases.append(_case(case, assessed, planned, box))
    for item in scan["quiet"]:
        brief.quiet.append(_quiet(item))
    brief.assumptions = _assumptions(state)
    return brief


def _lookups(state, scan, box):
    """Answers to a question about the records or the customer's rules: each approved-vendor lookup that found something, then the topics
    the offline matcher recognised. Every line is a field the lookup or the scan returned."""
    out = []
    for step in state["steps"]:
        result = step.get("result")
        if step["tool"] != "explore" or not result or not result.get("found") or result["reaches"] != "Vendor":
            continue
        out.append({"title": "Approved vendors for %s" % result["value"], "lines": _vendor_lines(result, box), "kind": "lookup"})
    for topic in (state.get("matched") or {}).get("topics", []):
        out.append(_topic(topic, scan))
    return out


def _vendor_lines(result, box):
    bar = box.context.parameter("on_time_bar")
    vendors, order = {}, []
    for row in result["results"]:
        record = row["record"]
        if record["vendor_id"] not in vendors:
            vendors[record["vendor_id"]] = (record, [])
            order.append(record["vendor_id"])
        vendors[record["vendor_id"]][1].append(row["path"][0])
    lines = []
    for vendor_id in order:
        record, where = vendors[vendor_id]
        text = "- %s %s (%s) is approved for %s: on time %s, quality %s, average lead time %s days." % (
            vendor_id, record["name"], record["country"], ", ".join(where), _rate(record["on_time_delivery_rate"]), record["quality_rating"],
            record["avg_lead_time_days"])
        if record["on_time_delivery_rate"] <= bar:
            text += " It is at or below the reliability bar of %s, so the customer's rules treat it as unreliable." % _rate(bar)
        lines.append(text)
    return lines


def _topic(topic, scan):
    if topic == "reliability":
        reliability = scan["reliability"]
        lines = [_sentence(reliability["bar"][0].upper() + reliability["bar"][1:]),
                 "On-time rates in the data: %s." % "; ".join("%s %s %s" % (v["vendor_id"], v["vendor_name"], _rate(v["on_time_delivery_rate"]))
                                                             for v in reliability["vendors"])]
        for v in reliability["open_assumptions_about_the_bar"]:
            lines.append("- Open, %s can answer: %s Until then: %s" % (v["owner"], _first_sentence(v["statement"]), _first_sentence(v["default"])))
        return {"title": "When a supplier counts as unreliable", "lines": lines, "kind": "topic"}
    definitions = scan["definitions"]
    return {"title": "What critical, watch and quiet mean", "kind": "topic",
            "lines": ["- Critical: %s" % _plain(definitions["critical"]), "- Watch: %s" % _plain(definitions["watch"]),
                      "- Quiet: %s" % _plain(definitions["quiet"])]}


def _headline(scan, counts):
    parts = []
    for case in scan["cases"]:
        mp = case["material_plant_id"]
        who = "%s (%s, %s at %s)" % (mp, case["material_description"], case["material_id"], case["plant_name"])
        if case["first_shortage_date"]:
            parts.append("%s is %s: committed demand is %s %s short, first short on %s." % (
                who, case["severity"], case["peak_shortfall"], case["unit"], case["first_shortage_date"]))
        else:
            parts.append("%s is %s: stock is projected below its safety stock of %s %s." % (who, case["severity"], case["safety_stock"], case["unit"]))
    if not scan["cases"]:
        parts.append("Nothing needs action: every material-plant checked is quiet.")
    parts.append("Checked %s material-plants as of %s: %s open, %s quiet." % (counts["checked"], scan["as_of"], counts["open_cases"], counts["quiet"]))
    return " ".join(parts)


def _case(case, assessed, planned, box):
    """One open case, with the sections for the tools that ran on it. The scan gives only a triage of the case; the assessment, when it ran, gives the detail."""
    case = assessed["assessment"] if assessed else case
    unit = case["unit"]
    mp = case["material_plant_id"]
    title = "%s: %s at %s (%s)" % (mp, case["material_description"], case["plant_name"], case["severity"])
    builders = {"Shortfall": lambda: _shortfall(case, unit, box), "Why it happened": lambda: _why(case, assessed, unit),
                "Recommended resolution": lambda: _resolution(planned, unit), "Fallback": lambda: _fallback(planned, unit),
                "Ruled out": lambda: _ruled_out(planned), "Evidence": lambda: _evidence(case, assessed, planned)}
    return {"mp": mp, "title": title, "severity": case["severity"],
            "sections": {name: builders[name]() for name in sections_for(assessed, planned)}}


def _shortfall(case, unit, box):
    lines = []
    if case["first_shortage_date"]:
        lines.append("Peak shortfall: %s %s on %s. %s" % (case["peak_shortfall"], unit, case["peak_date"], _working(case["captions"]["peak_shortfall"])))
        lines.append("First short on %s, %s days after the as-of date." % (case["first_shortage_date"], case["days_until_first_shortage"]))
        window = case["uncovered_window"]
        if window["open_ended"]:
            lines.append("The balance is short from %s and does not come back above zero." % window["from"])
        else:
            lines.append("Short from %s until it is back above zero on %s (%s days)." % (window["from"], window["to"], window["days"]))
        order = box.context.parameter("priority_order")
        lines.append("Committed demand left uncovered, highest priority first:")
        for u in sorted(case["uncovered_requirements"], key=lambda u: (order.index(u["priority"]), u["date"], u["requirement_id"])):
            lines.append("- %s: %s of %s %s uncovered, %s priority, due %s." % (
                u["requirement_id"], u["uncovered_quantity"], u["requirement_quantity"], unit, u["priority"], u["date"]))
    else:
        lines.append("No committed shortfall. %s" % _working(case["captions"]["lowest_balance"]))
    lines.append("Safety stock is %s %s and the lowest projected balance is %s %s. %s" % (
        case["safety_stock"], unit, case["lowest_balance"], unit, _working(case["captions"]["target_b"])))
    return lines


def _why(case, result, unit):
    lines = []
    for cause in case["causes"]:
        lines.append("%s (%s) moved the confirmed delivery date of %s from %s to %s, %s days later. Event %s, recorded %s. Reason given: \"%s\"." % (
            cause["vendor_name"], cause["vendor_id"], cause["line_id"], cause["old_date"], cause["new_date"], cause["days_later"],
            cause["event_id"], cause["event_timestamp"], _plain(cause["reason"])))
    for slip in result["if_no_date_had_moved"]:
        lines.append("With the old date %s the lowest projected balance would have been %s %s. %s" % (
            slip["old_date"], slip["lowest_balance_with_old_date"], unit, _working(slip["caption"])))
    for sig in case["signals"]:
        if sig["signal"] == "S2":
            text = "Stock is projected %s %s below its safety stock of %s %s." % (sig["gap"], unit, sig["safety_stock"], unit)
            if sig["pre_existing"]:
                text += " It was already below the safety stock on the as-of date."
            if sig.get("gap_if_no_date_moved_later") is not None and case["causes"]:
                text += " With the old date the gap would have been %s %s." % (sig["gap_if_no_date_moved_later"], unit)
            lines.append(text)
        elif sig["signal"] == "S3":
            bar = result["rules_applied"]["on_time_bar"]
            lines.append("%s (%s) delivers on time %s of the time, at or below the %s reliability bar, and its open line %s (%s %s, due %s) "
                         "is what ends the shortfall: without it %s %s would still be short at the end of the horizon, with it %s." % (
                             sig["vendor_name"], sig["vendor_id"], _rate(sig["on_time_delivery_rate"]), _rate(bar), sig["line_id"],
                             sig["open_quantity"], unit, sig["confirmed_delivery_date"], sig["end_shortfall_without_line"], unit,
                             sig["end_shortfall_with_line"]))
    if not lines:
        lines.append("No signal was raised.")
    return lines


def _step_line(step, unit):
    if step["option"] == "transfer":
        text = "Transfer %s %s from %s (%s)." % (step["quantity"], unit, step["source_id"], step["plant"])
        if step["must_arrive_by"]:
            text += " It must arrive by %s, %s days after the as-of date; the transfer lead time is %s." % (
                step["must_arrive_by"], step["latest_lead_time_days"], "not in the data")
        text += " The sending plant can spare %s %s above its own safety stock; that would be %s %s if its own forecast were ignored. %s" % (
            step["sender_spare_stock"], unit, step["alternative_figures"]["spare_ignoring_its_forecast"], unit, _working(step["spare_caption"]))
        return text
    text = "Order %s %s from %s (%s). Expected arrival %s" % (step["quantity"], unit, step["source_id"], step["vendor"], step["expected_arrival"])
    if step["slack_days"] is not None:
        text += ", %s days before it is needed" % step["slack_days"]
    text += "; on-time rate %s, quality %s; price premium and capacity are %s. %s" % (
        _rate(step["on_time_delivery_rate"]), step["quality_rating"], NOT_IN_DATA, _working(step["arrival_caption"]))
    return text


def _plan_lines(plan, unit, label, full=True):
    lines = []
    for number, step in enumerate(plan["steps"], 1):
        lines.append("%d. %s" % (number, _step_line(step, unit)))
    if not plan["steps"]:
        lines.append("No source can supply any of the %s %s needed." % (plan["need_units"], unit))
    lines.append("%s secures %s of the %s %s needed%s." % (label, plan["units_secured"], plan["need_units"], unit,
                                                           "" if plan["need_closed"] else ", leaving %s %s uncovered" % (plan["remaining_gap_units"], unit)))
    covered = [c for c in plan["coverage"] if c["covered_by_plan"]]
    if covered and full:
        lines.append("The units go to the most urgent requirement first: %s." % ", ".join(
            "%s %s %s" % (c["requirement_id"], c["covered_by_plan"], unit) for c in covered))
    after = plan["balance_after_plan"]
    text = "After the plan the lowest projected balance is %s %s on %s. %s" % (after["lowest_balance"], unit, after["lowest_date"], _working(after["caption"]))
    lines.append(text)
    if after["holds_safety_stock"]:
        lines.append("Safety stock of %s %s is held." % (after["safety_stock"], unit))
    else:
        held = (" Stock is back at or above the safety stock from %s." % after["holds_safety_stock_from"]) if after["holds_safety_stock_from"] else ""
        lines.append("Safety stock of %s %s is not held at the lowest point; %s %s more would hold it.%s %s" % (
            after["safety_stock"], unit, after["further_units_to_hold_safety_stock"], unit, held, _working(after["further_caption"])))
        sources = plan["further_sources"]
        names = ["%s (%s %s spare)" % (t["source_id"], t["available_after_plan"], unit) for t in sources["transfers"]] + \
                ["%s (%s)" % (s["source_id"], s["vendor"]) for s in sources["suppliers"]]
        if names and full:
            lines.append("Sources that could supply it: %s." % ", ".join(names))
    for item in plan["relies_on_unknown"]:
        lines.append("This plan relies on %s, which is %s." % (item["item"], item["state"]))
    return lines


def scores_text(result):
    """The score of every option with its axes and the weights, from a resolution result; empty when nothing was scored."""
    scores = result.get("option_scores")
    if not scores:
        return ""
    axes = lambda s: ", ".join("%s %g" % (k.replace("_", " "), v) for k, v in s["axes"].items())
    return "Scores (the weighting is a proposal, not given by the customer; the customer's order decides between kinds): %s. Weights: %s." % (
        "; ".join("%s %s (%s)" % (s["source_id"], s["total"], axes(s)) for s in scores),
        ", ".join("%s %g" % (k.replace("_", " "), v) for k, v in result["scoring"]["weights"].items()))


def _resolution(result, unit):
    if not result["resolution_needed"]:
        return ["No resolution is needed: there is no shortfall and stock is at or above its safety stock."]
    plan, need = result["plan"], result["need"]
    goal = ("cover the committed shortfall" if need["goal"] == "cover_shortfall" else "hold the safety stock")
    lines = ["Need: %s %s to %s%s. %s" % (need["units"], unit, goal, " by %s" % need["must_arrive_by"] if need["must_arrive_by"] else "",
                                          _working(need["caption"]))]
    lines += _plan_lines(plan, unit, "The plan")
    for departure in result.get("deviations") or []:
        lines.append("Departs from the stated order: %s." % _plain(departure).rstrip("."))
    if result["lower_priority_served_first"]:
        lines.append("Warning: the date-based projection covers %s although a higher-priority requirement stays uncovered; "
                     "holding stock back for the higher-priority requirement is the planner's decision." % ", ".join(result["lower_priority_served_first"]))
    scores = scores_text(result)
    if scores:
        lines.append(scores)
    return lines


def _fallback(result, unit):
    if not result["resolution_needed"]:
        return ["No fallback is needed."]
    fallback = result["fallback"]
    if fallback is None:
        return [_sentence(result["fallback_statement"] or "No fallback is needed.").capitalize()]
    return ["If %s fails:" % fallback["replaces_failed_source"]] + _plan_lines(fallback, unit, "The fallback", full=False)


def _ruled_out(result):
    if not result["resolution_needed"]:
        return ["Nothing was ruled out."]
    lines = []
    ruled = result["ruled_out"]
    for t in ruled["transfers"]:
        lines.append("- Transfer from %s (%s): %s." % (t["source_id"], t["plant"], t["reason"]))
    for s in ruled["suppliers"]:
        lines.append("- %s (%s): %s." % (s["source_id"], s["vendor"], "; ".join(s["reasons"])))
    for inc in result["last_resort_incumbent"]:
        lines.append("- Asking %s (%s) for an earlier date is a last resort: an earlier date is %s%s." % (
            inc["vendor"], inc["source_id"], "not in the data", "" if inc["needed"] else "; it is not needed because the plan covers the need"))
    return lines or ["Nothing was ruled out."]


def _evidence(case, assessed, planned):
    ids = set(case.get("evidence_ids", [])) | set((assessed or {}).get("evidence_ids", [])) | set((planned or {}).get("evidence_ids", []))
    return ["Records behind these figures: %s." % ", ".join(sorted(ids))]


def _quiet(item):
    reasons = " ".join(_sentence(r["meaning"]) for r in item["reasons"])
    return "%s (%s, %s) is quiet. %s Lowest projected balance %s %s against a safety stock of %s %s. %s" % (
        item["material_plant_id"], item["plant_name"], item["material_description"], reasons, item["lowest_balance"],
        item["unit"], item["safety_stock"], item["unit"], _working(item["caption"]))


def _assumptions(state):
    seen, rows = set(), []
    views = list(state["scan"]["assumptions"])
    for result in list(state["assessments"].values()) + list(state["plans"].values()):
        views += result.get("assumptions", [])
    for view in views:
        if view["id"] in seen:
            continue
        seen.add(view["id"])
        rows.append(view)
    open_rows = [v for v in rows if v["status"] == "open"]
    applied = [v for v in rows if v["status"] != "open"]
    lines = []
    for v in open_rows:
        lines.append("- Open, %s can answer: %s Until then: %s" % (v["owner"], _first_sentence(v["statement"]), _first_sentence(v["default"])))
    for v in applied:
        lines.append("- Applied: %s" % _first_sentence(v["statement"]))
    return lines


# ------------------------------------------------------------------------------------------------------------------ renderers
def to_markdown(brief):
    out = ["# Procurement risk briefing", "", "As of %s. Question: %s" % (brief.as_of, _plain(brief.question) or "(none)"), ""]
    out += ["## %s" % HEADLINE, ""] + brief.not_in_data + [" ".join(brief.headline), ""]
    for lookup in brief.lookups:
        out += ["## %s" % lookup["title"], ""] + lookup["lines"] + [""]
    for case in brief.cases:
        out += ["## %s" % case["title"], ""]
        for name in CASE_SECTIONS:
            if name in case["sections"]:
                out += ["### %s" % name, ""] + case["sections"][name] + [""]
    if brief.attention:
        out += ["## %s" % ATTENTION, ""] + ["- " + line for line in brief.attention] + [""]
    if brief.assumptions:
        out += ["## %s" % ASSUMPTIONS, ""] + brief.assumptions + [""]
    if brief.quiet:
        out += ["## %s" % QUIET, ""] + ["- " + line for line in brief.quiet] + [""]
    return "\n".join(out).rstrip() + "\n"


def to_terminal(brief):
    """The same facts without the evidence list: the headline, then for each case the shortfall, why it happened, the recommendation, the fallback and what was ruled out."""
    out = [brief.question and "Question: %s" % _plain(brief.question) or "Question: (none)", ""]
    out += brief.not_in_data + [" ".join(brief.headline), ""]
    for lookup in brief.lookups:
        out += [lookup["title"].upper(), ""] + ["  " + line for line in lookup["lines"]] + [""]
    for case in brief.cases:
        out += [case["title"].upper(), ""]
        for name in [n for n in ("Shortfall", "Why it happened", "Recommended resolution", "Fallback", "Ruled out") if n in case["sections"]]:
            out += ["%s:" % name] + ["  " + line for line in case["sections"][name]] + [""]
    for line in brief.attention:
        out.append("Also needs attention: " + line)
    if brief.attention:
        out.append("")
    if brief.quiet:
        out += ["Healthy material-plants:"] + ["  - " + line.split(" is quiet.")[0] + " is quiet" for line in brief.quiet] + [""]
    return "\n".join(out).rstrip() + "\n"


def describe_step(step):
    """A plain-language line for what a step returned (or why it was refused). Used in the audit trail."""
    if "error" in step:
        return "refused: %s" % _plain(step["error"])
    result, tool = step["result"], step["tool"]
    if tool == "scan_plants":
        counts = result["counts"]
        return "checked %s material-plants: %s open, %s quiet" % (counts["checked"], counts["open_cases"], counts["quiet"])
    if not result.get("found", True):
        return _plain(result["message"])
    if tool == "assess_risk":
        assessment = result["assessment"]
        if assessment["severity"] == "quiet":
            return "%s: quiet" % result["material_plant_id"]
        return "%s: %s, %s" % (result["material_plant_id"], assessment["severity"],
                               "committed demand %s %s short" % (assessment["peak_shortfall"], assessment["unit"]) if assessment["first_shortage_date"]
                               else "stock below its safety stock")
    if tool == "plan_resolution":
        if not result["resolution_needed"]:
            return "%s: no resolution needed" % result["material_plant_id"]
        return "%s: need %s %s, plan with %s source(s) secures %s" % (
            result["material_plant_id"], result["need"]["units"], result["unit"], len(result["plan"]["steps"]), result["plan"]["units_secured"])
    if tool == "check_plan":
        if not result.get("valid"):
            return "%s: plan rejected (%s)" % (result["material_plant_id"], "; ".join(_plain(v) for v in result["violations"]) or result.get("message", ""))
        if not result["plan"]["steps"]:
            return "%s: no plan is possible, no source can supply (need %s %s stays uncovered)" % (result["material_plant_id"], result["need"]["units"], result["unit"])
        return "%s: plan secures %s of %s %s%s" % (result["material_plant_id"], result["plan"]["units_secured"], result["need"]["units"], result["unit"],
                                                  ", departs from the stated order" if result["deviations"] else ", follows the stated order")
    if tool == "explore":
        return "%s%s: %s result(s)%s" % (result["object_type"], "".join(" > " + f for f in result["follow"]), result["count"],
                                         " (more exist)" if result["truncated"] else "")
    if tool == "find_options":
        return "%s %s: %s eligible, %s ruled out" % (result["material_plant_id"], result["kind"], len(result.get("eligible") or []),
                                                    len(result.get("ruled_out") or []))
    if tool == "get_business_context":
        return "%s context file(s): %s" % (len(result["documents"]), ", ".join(d["title"] for d in result["documents"]))
    return "returned a result"


def _stated(text):
    t = _plain(text).strip().rstrip(" .")
    return t + "." if t else ""


def describe_received(sent):
    """What the model was sent, from the text itself: the fields that carry content (lists and sections, not single values such as an id or
    a flag), with the size of each list, or the message of a refusal. Nothing is written per tool; whatever the tool returned after the
    filters is what is listed. A reply made only of single values lists them all."""
    try:
        value = json.loads(sent)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        return _stated(" ".join(str(sent).split()))
    shown = {k: v for k, v in value.items() if isinstance(v, (list, dict))} or value
    return ", ".join("%s (%d)" % (k.replace("_", " "), len(v)) if isinstance(v, list) else k.replace("_", " ") for k, v in shown.items()) + "."


def flow(result):
    """What happened, in order, as [{"who", "title", "lines": [(label, text)]}]. The page and the saved briefing both read it.

    who is "code", "model" or "rule" (the fixed rule). A tool step names who asked for it and what code answered; the model's own
    stop, its writing and the code's check are steps of their own, so nothing between the question and the answer is missing.
    """
    state, steps = result["state"], []
    asked = {"runs automatically": ("code", "Code ran it first"), "model": ("model", "Model asked"), "fixed rule": ("rule", "Fixed rule asked"),
             "matcher": ("matcher", "Matcher asked")}
    for step in state["steps"]:
        who, label = asked[step["chosen_by"]]
        args = ", ".join(repr(v) for v in step["arguments"].values())
        item = {"who": who, "title": "%s(%s)" % (step["tool"], args), "tool": True,
                "lines": [(label + ":", _stated(step["reason"])), ("Code answered:", _stated(describe_step(step)))]}
        if step.get("sent_to_model") is not None:            # a step the model asked for: what it was sent back, for the page
            item["received"] = describe_received(step["sent_to_model"])
        if step["tool"] in ("check_plan", "plan_resolution") and isinstance(step.get("result"), dict) and step["result"].get("option_scores"):
            item["scores"] = scores_text(step["result"])     # kept apart from the lines so the page's rail does not change
        steps.append(item)
    if state.get("ended_by") == "model finished":
        said = _stated(state.get("planner_said") or "")
        steps.append({"who": "model", "title": "Model stopped: enough evidence", "lines": [("It said:", said or "no reason given.")]})
    narrator = result["narrator"]
    if narrator.startswith("model"):
        steps.append({"who": "model", "title": "Model wrote the briefing", "lines": [("From:", "the tool results above.")]})
        if "repaired" in narrator:
            steps.append({"who": "model", "title": "Model rewrote it once", "lines": [("Why:", "the first draft failed the check.")]})
    else:
        steps.append({"who": "code", "title": "Template wrote the briefing", "lines": [("From:", "the tool results above; no model wrote the wording.")]})
    v = result["verification"]
    detail = ("all %d checks passed." % len(v["checked"]) if v["ok"] else "failed: " + "; ".join(
        "%s (%s)" % (PLAIN_NAME.get(f["invariant"], f["invariant"]), f["detail"]) for f in v["failures"][:3]) or "failed.")
    steps.append({"who": "code", "title": "Code checked the briefing", "lines": [("Figures, dates, ids, sections:", detail)]})
    return steps


def audit_trail(result):
    """The flow as numbered lines for the saved briefing."""
    return ["%d. %s (%s). %s" % (i, st["title"], {"code": "code", "model": "model", "rule": "fixed rule", "matcher": "offline matcher"}[st["who"]],
                                 " ".join(["%s %s" % pair for pair in st["lines"]] + ([st["scores"]] if st.get("scores") else [])))
            for i, st in enumerate(flow(result), 1)]

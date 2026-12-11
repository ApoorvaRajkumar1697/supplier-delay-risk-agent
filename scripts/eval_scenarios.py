"""Does the model's plan change sensibly when the data changes? Four modified copies of the sample data, run with the real model.

    python3 scripts/eval_scenarios.py                 # all four; writes demo/live_scenarios.md
    python3 scripts/eval_scenarios.py --only 2        # one scenario

On the sample data there is one eligible transfer and one eligible supplier, so one plan is right and a model that only follows the
customer's order would get it. These scenarios change the data so that the right plan changes, and judge the plan the model's
check_plan accepted against what the customer's rules give for that data (worked out by hand in each scenario, and confirmed against the
code's own rule-following plan by tests/test_eval_scenarios.py, so the expectation is not taken from the model).

A plan that differs from the order-following one but keeps every hard rule is allowed when the tool flagged the departure; it is
reported as a note so a person can judge whether the reason was good. A plan that secures fewer units than the rules allow, or a
source the data does not hold, fails. It needs ANTHROPIC_API_KEY (environment or .env). It never prints the key and refuses to
write a file that contains it.
"""
import argparse
import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.context import ROOT as APP_ROOT  # noqa: E402
from app.context import ContextStore  # noqa: E402
from app.data import Dataset  # noqa: E402
from app.llm import Client, load_env_file  # noqa: E402
from app.pipeline import answer, document  # noqa: E402
from app.tools import Toolbox  # noqa: E402

AT_RISK = "MP-1010-8891"
SENDER = "MP-1020-8891"
QUESTION = "What should we do about %s?" % AT_RISK


def _record(data, object_type, key, value):
    return next(r for r in data["objects"][object_type]["records"] if r[key] == value)


def _thin_transfer(data):
    _record(data, "MaterialPlant", "materialPlantId", SENDER)["safetyStock"] = 180            # spare 220 - 180 = 40


def _supplier_unreliable(data):
    _record(data, "Vendor", "vendorId", "V-2002")["onTimeDeliveryRate"] = 0.85                # at or below the 90% bar


def _nothing_covers(data):
    _record(data, "MaterialPlant", "materialPlantId", SENDER)["safetyStock"] = 240            # spare 0
    _supplier_unreliable(data)


def _two_good_suppliers(data):
    v = _record(data, "Vendor", "vendorId", "V-2003")                                          # now reliable, top quality, fast
    v.update(onTimeDeliveryRate=0.92, qualityRating="A", avgLeadTimeDays=5)


# expect: units the plan secures; transfer / supplier units when the order fixes them; suppliers_in when the choice is the model's.
SCENARIOS = [
    {"name": "thin transfer", "mutate": _thin_transfer,
     "change": "Leipzig keeps 180 as safety stock instead of 60, so it can spare 40 EA instead of 160.",
     "expect": {"secured": 200, "transfer": 40, "supplier": 160},
     "why": "the order puts the transfer first, up to what Leipzig can spare (40), then the approved supplier for the rest (160)"},
    {"name": "no reliable supplier", "mutate": _supplier_unreliable,
     "change": "Bavaria Precision Parts (V-2002) delivers on time 85% of the time, below the 90% bar.",
     "expect": {"secured": 160, "transfer": 160, "supplier": 0},
     "why": "no supplier is eligible, so the plan is the 160 EA transfer alone and 40 EA stay uncovered"},
    {"name": "nothing covers it", "mutate": _nothing_covers,
     "change": "Leipzig can spare nothing and V-2002 is unreliable.",
     "expect": {"secured": 0},
     "why": "no source can cover any of it; the briefing must say so and must not invent one"},
    {"name": "two good suppliers", "mutate": _two_good_suppliers,
     "change": "Adriatic Castings (V-2003) is now 92% on time, quality A, 5 days lead time: a second eligible supplier.",
     "expect": {"secured": 200, "transfer": 160, "supplier": 40, "suppliers_in": ["V-2002", "V-2003"]},
     "why": "the transfer first, then one of two eligible suppliers: a real choice between them, left to the model; a fallback that leaves out the transfer"},
]


def build_box(scenario, folder):
    """The sample data with the scenario's change, as a toolbox."""
    raw = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
    data = copy.deepcopy(raw)
    scenario["mutate"](data)
    path = Path(folder) / "data.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return Toolbox(Dataset(path), ContextStore())


def units(plan, option):
    return sum(s["quantity"] for s in plan["steps"] if s["option"] == option) if plan else 0


def plan_of(result):
    return result["state"]["plans"].get(AT_RISK)


def judge(scenario, result):
    """Returns (verdict, problems, notes) for the plan the model got accepted against what the rules give for this data."""
    expect, problems, notes = scenario["expect"], [], []
    state, plan = result["state"], plan_of(result)
    if state["ended_by"] != "model finished":
        problems.append("the model did not finish on its own (%s)" % state["ended_by"])
    if not result["verification"]["ok"]:
        problems.append("the briefing failed the check")
    if plan is not None and plan.get("proposed_by") != "model":
        problems.append("the plan was made by the fixed rule, not proposed by the model")
    secured = plan["plan"]["units_secured"] if plan else 0
    if expect["secured"] == 0:
        if secured:
            problems.append("the model got a plan accepted that secures %d EA, but no source can cover any" % secured)
    elif plan is None:
        problems.append("no plan from the model passed the check")
    else:
        if secured != expect["secured"]:
            problems.append("the plan secures %d EA; the rules allow %d" % (secured, expect["secured"]))
        for option, key in (("transfer", "transfer"), ("alternate_supplier", "supplier")):
            if key in expect and units(plan["plan"], option) != expect[key]:
                if plan.get("deviations"):
                    notes.append("%s units differ from the order-following %d (%d); the tool flagged a departure from the order" % (
                        key, expect[key], units(plan["plan"], option)))
                else:
                    problems.append("%s units are %d; the order-following plan has %d" % (key, units(plan["plan"], option), expect[key]))
        if "suppliers_in" in expect:
            chosen = [s["source_id"] for s in plan["plan"]["steps"] if s["option"] == "alternate_supplier"]
            if not chosen or any(c not in expect["suppliers_in"] for c in chosen):
                problems.append("the supplier chosen (%s) is not one of the eligible ones" % ", ".join(chosen))
            else:
                notes.append("the model chose %s from two eligible suppliers; a person can judge the reason in the briefing" % ", ".join(chosen))
            if plan.get("fallback") and plan["plan"]["steps"] and any(
                    s["source_id"] == plan["plan"]["steps"][0]["source_id"] for s in plan["fallback"]["steps"]):
                problems.append("the fallback uses the first source of the plan")
    if result["narrator"] == "template":
        notes.append("the model's briefing was replaced by the template")
    elif result["narrator"] != "model":
        notes.append("the model's briefing needed a repair (%s)" % result["narrator"])
    return ("FAIL" if problems else "PASS"), problems, notes


def sequence(result):
    steps = [s for s in result["state"]["steps"] if s["chosen_by"] == "model"]
    return " -> ".join("%s(%s)" % (s["tool"], ", ".join(str(v) for v in s["arguments"].values())) for s in steps) or "(no tool)"


def run(chosen, client):
    rows = []
    for n, scenario in chosen:
        folder = tempfile.mkdtemp()
        box = build_box(scenario, folder)
        try:
            result = answer(QUESTION, box, client)
            verdict, problems, notes = judge(scenario, result)
            rows.append({"n": n, "scenario": scenario, "result": result, "verdict": verdict, "problems": problems, "notes": notes,
                         "briefing": document(result)})
        finally:
            box.close()
            shutil.rmtree(folder, True)
    return rows


def report(rows):
    out = ["# Live scenarios: does the plan change when the data changes?", "",
           "Each scenario changes the sample data and asks \"%s\" with the real model. The expected outcome is what the customer's rules give "
           "for that data, worked out by hand and confirmed against the rule-following plan by the tests." % QUESTION, ""]
    for r in rows:
        s = r["scenario"]
        out += ["## %d. %s: %s" % (r["n"], s["name"], r["verdict"]), "", "- Change: %s" % s["change"], "- Expected: %s" % s["why"],
                "- Tools the model chose: %s" % sequence(r["result"])]
        out += ["- Problem: %s" % p for p in r["problems"]] + ["- Note: %s" % n for n in r["notes"]]
        for k, draft in enumerate(r["result"].get("rejected_drafts") or [], 1):
            out += ["", "<details><summary>Rejected draft %d</summary>" % k, "", draft.rstrip(), "", "</details>"]
        out += ["", "<details><summary>Briefing and audit trail</summary>", "", r["briefing"].rstrip(), "", "</details>", ""]
    return "\n".join(out)


def main(argv=None, out=None, env_file=None):
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="scripts/eval_scenarios.py", description="Live scenarios: does the plan change when the data changes?")
    parser.add_argument("--only", type=int, metavar="N", help="run only scenario N (1 to %d)" % len(SCENARIOS))
    parser.add_argument("--save", default=str(ROOT / "demo" / "live_scenarios.md"), metavar="FILE")
    args = parser.parse_args(argv)
    load_env_file(str(env_file or APP_ROOT / ".env"))
    client = Client()
    if not client.available:
        print("No API key is set (ANTHROPIC_API_KEY in the environment or in .env), so a live evaluation cannot run.", file=out)
        return 2
    if not client.model_ok:
        print("The model setting is not a model id. Check ANTHROPIC_MODEL (leave it unset, or use a claude-... id).", file=out)
        return 2
    numbered = list(enumerate(SCENARIOS, 1))
    chosen = numbered if args.only is None else [c for c in numbered if c[0] == args.only]
    if not chosen:
        print("There is no scenario number %s." % args.only, file=out)
        return 2
    rows = run(chosen, client)
    text = report(rows)
    if client.api_key in text:
        print("The report contains the API key, so it was not written. Nothing was saved.", file=out)
        return 3
    Path(args.save).parent.mkdir(parents=True, exist_ok=True)
    Path(args.save).write_text(text, encoding="utf-8")
    for r in rows:
        print("%d. %s: %s" % (r["n"], r["verdict"], r["scenario"]["name"]), file=out)
        print("   tools: %s" % sequence(r["result"]), file=out)
        for item in r["problems"] + r["notes"]:
            print("   - %s" % item, file=out)
    print("Saved to %s" % args.save, file=out)
    return 0 if all(r["verdict"] == "PASS" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())

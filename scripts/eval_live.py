"""One live evaluation: five questions that need different tool sequences, run with the real model.

    python3 scripts/eval_live.py                      # all five; writes demo/live_eval.md
    python3 scripts/eval_live.py --only 3             # one question

The point is to see whether the model's choices fit the question. For each question it records the tools the model chose (in order),
whether the ones the question needs were among them, whether the model finished on its own (not the fixed rule), who wrote the
briefing, and whether the briefing passed the verifier. A tool the question does not need is reported as a note, not a failure:
whether a model looks further than necessary is a judgment, and the notes make it visible. It needs ANTHROPIC_API_KEY (environment
or .env). It never prints the key and refuses to write a file that contains it.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.context import ROOT as APP_ROOT  # noqa: E402
from app.llm import Client, load_env_file  # noqa: E402
from app.pipeline import answer, document  # noqa: E402
from app.tools import Toolbox  # noqa: E402

AT_RISK = "MP-1010-8891"

# What each question needs (the tools whose results the answer cannot do without) and what it does not (reported as a note).
CASES = [
    {"question": "Is plant 1010 at risk, and why?",
     "needs": [("scan_plants", {})], "not_needed": ["check_plan"]},
    {"question": "What should we do about %s?" % AT_RISK,
     "needs": [("check_plan", {"material_plant_id": AT_RISK})], "not_needed": []},
    {"question": "Which vendors are approved for material MAT-8891, and how reliable are they?",
     "needs": [("explore", {})], "not_needed": ["check_plan"]},
    {"question": "What does near-term mean for this customer?",
     "needs": [("get_business_context", {})], "not_needed": ["check_plan"]},
    {"question": "Is plant 9999 at risk?",
     "needs": [], "not_needed": ["check_plan"]},
]


def chosen_steps(result):
    return [s for s in result["state"]["steps"] if s["chosen_by"] == "model"]


def ran(result, tool, arguments):
    return any(s["tool"] == tool and "result" in s and all(s["arguments"].get(k) == v for k, v in arguments.items())
               for s in chosen_steps(result))


def judge(case, result):
    """Returns (verdict, problems, notes). FAIL when a needed tool was not chosen, the fixed rule took over, or the check failed."""
    problems, notes = [], []
    for tool, arguments in case["needs"]:
        if not ran(result, tool, arguments):
            problems.append("the model did not call %s%s" % (tool, " for %s" % ", ".join(arguments.values()) if arguments else ""))
    if result["state"]["ended_by"] != "model finished":
        problems.append("the model did not finish on its own (%s)" % result["state"]["ended_by"])
    if not result["verification"]["ok"]:
        problems.append("the briefing failed the check")
    for tool in case["not_needed"]:
        if any(s["tool"] == tool for s in chosen_steps(result)):
            notes.append("the model also called %s, which the question does not need" % tool)
    if not any(s["tool"] == "scan_plants" for s in chosen_steps(result)):
        notes.append("the model did not ask for the scan; the code ran it")
    if result["narrator"] == "template":
        notes.append("the model's briefing was replaced by the template")
    elif result["narrator"] != "model":
        notes.append("the model's briefing needed a repair (%s)" % result["narrator"])
    return ("FAIL" if problems else "PASS"), problems, notes


def sequence(result):
    names = ["%s(%s)" % (s["tool"], ", ".join(str(v) for v in s["arguments"].values())) for s in chosen_steps(result)]
    return " -> ".join(names) or "(no tool)"


def run(numbered_cases, box, client):
    """numbered_cases: [(question number, case)]. The number is the question's place in CASES, also when only some are run."""
    rows = []
    for number, case in numbered_cases:
        result = answer(case["question"], box, client)
        verdict, problems, notes = judge(case, result)
        rows.append({"n": number, "case": case, "result": result, "verdict": verdict, "problems": problems, "notes": notes})
    return rows


def report(rows):
    out = ["# Live evaluation", "", "Each row: the tools the model chose for the question, in order (the model normally scans first; if it does not, the code runs the scan afterwards and the row says so).", "",
           "| # | Question | Tools the model chose | Briefing by | Check | Verdict |", "|---|---|---|---|---|---|"]
    for r in rows:
        res = r["result"]
        out.append("| %d | %s | %s | %s | %s | %s |" % (r["n"], r["case"]["question"], sequence(res), res["narrator"],
                                                      "passed" if res["verification"]["ok"] else "FAILED", r["verdict"]))
    for r in rows:
        out += ["", "## %d. %s" % (r["n"], r["case"]["question"]), ""]
        out += ["- Problems: %s" % "; ".join(r["problems"]) if r["problems"] else "- Problems: none"]
        out += ["- Notes: %s" % "; ".join(r["notes"]) if r["notes"] else "- Notes: none"]
        for n, draft in enumerate(r["result"].get("rejected_drafts", []), 1):
            out += ["", "Rejected model draft %d (for diagnosis):" % n, "", "~~~", draft.replace("~~~", "~ ~ ~"), "~~~"]
        out += ["", document(r["result"]).replace("\n# ", "\n#### ").replace("# Procurement risk briefing", "#### Procurement risk briefing", 1)]
    return "\n".join(out).rstrip() + "\n"


def main(argv=None, out=None, env_file=None):
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="scripts/eval_live.py", description="Live evaluation of the model's tool choices")
    parser.add_argument("--only", type=int, metavar="N", help="run only question number N (1 to %d)" % len(CASES))
    parser.add_argument("--save", default=str(ROOT / "demo" / "live_eval.md"), metavar="FILE")
    args = parser.parse_args(argv)
    load_env_file(str(env_file or APP_ROOT / ".env"))
    client = Client()
    if not client.available:
        print("No API key is set (ANTHROPIC_API_KEY in the environment or in .env), so a live evaluation cannot run.", file=out)
        return 2
    if not client.model_ok:
        print("The model setting is not a model id. Check ANTHROPIC_MODEL (leave it unset, or use a claude-... id).", file=out)
        return 2
    numbered = list(enumerate(CASES, 1))
    cases = numbered if args.only is None else [c for c in numbered if c[0] == args.only]
    if not cases:
        print("There is no question number %s." % args.only, file=out)
        return 2
    box = Toolbox()
    try:
        rows = run(cases, box, client)
    finally:
        box.close()
    text = report(rows)
    if client.api_key in text:
        print("The report contains the API key, so it was not written. Nothing was saved.", file=out)
        return 3
    Path(args.save).parent.mkdir(parents=True, exist_ok=True)
    Path(args.save).write_text(text, encoding="utf-8")
    for r in rows:
        print("%d. %s: %s" % (r["n"], r["verdict"], r["case"]["question"]), file=out)
        print("   tools: %s" % sequence(r["result"]), file=out)
        for item in r["problems"] + r["notes"]:
            print("   - %s" % item, file=out)
    print("Saved to %s" % args.save, file=out)
    return 0 if all(r["verdict"] == "PASS" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())

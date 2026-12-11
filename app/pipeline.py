"""One question in, one checked briefing out: the agent investigates, a narrator writes, the verifier decides what may be shown.

The narrator is the model when there is one: it writes the briefing from the tool results, the verifier checks it, a draft that fails
gets one repair, and a draft that fails again is replaced by the template. Offline, or when the model cannot be used, the template
writes it. The text that is shown has always passed the verifier, or the result says plainly that it did not.
"""
import json

from app.agent import Agent
from app.briefing import audit_trail, build, to_markdown, to_terminal
from app.llm import LLMError
from app.tools import model_result, model_view
from app.prompts import narrator_message, narrator_system, repair_message
from app.verifier import CHECKED, PLAIN_NAME, verify

NARRATOR_MAX_TOKENS = 8192      # a briefing with a plan, a fallback and the healthy material-plants is long; a cut-off draft is unusable


def _evidence_json(state):
    results = [model_view(model_result(s["tool"], s["result"])) for s in state["steps"] if "result" in s]
    return json.dumps(results, separators=(",", ":"), ensure_ascii=False)


def _text(reply):
    return "\n".join(b.get("text", "") for b in reply["content"] if b.get("type") == "text").strip()


def answer(question, box, client=None):
    """Run the whole pipeline. Returns the state, the briefing structure, the text, who wrote it and the verification result."""
    state = Agent(box, client).run(question)
    brief = build(state, box)
    markdown = to_markdown(brief)
    narrator, notes, rejected = "template", [], []
    writer_usage = {"input_tokens": 0, "output_tokens": 0}
    verification = verify(markdown, state, box.data)
    context = None
    if state["mode"] == "model":
        written = _model_briefing(client, state, box, notes, rejected, writer_usage)
        if written is not None:
            markdown, verification, narrator = written
        context = {"planner": [d["path"] for d in box.context.always_documents()], "writer": [d["path"] for d in box.context.narrator_documents()],
                   "retrieved": _retrieved(state)}
    return {"question": state["question"], "state": state, "brief": brief, "markdown": markdown, "narrator": narrator,
            "verification": verification, "notes": list(state["notes"]) + notes, "mode": state["mode"], "model": state["model"],
            "rejected_drafts": rejected, "writer_usage": writer_usage, "context": context}


def _retrieved(state):
    """The context files the model fetched by topic, once each, in the order first fetched."""
    found = []
    for step in state["steps"]:
        if step["tool"] == "get_business_context" and "result" in step:
            found += [d["path"] for d in step["result"]["documents"] if d["path"] not in found]
    return found


def _tally(usage, reply):
    for name in usage:
        value = (reply.get("usage") or {}).get(name)
        if isinstance(value, int):
            usage[name] += value
    return reply


def _model_briefing(client, state, box, notes, rejected, usage=None):
    """The model's briefing if it passes the check (after at most one repair); None when the template must be used."""
    system = narrator_system(box.context.narrator_documents())
    messages = [{"role": "user", "content": narrator_message(state["question"], _evidence_json(state))}]
    try:
        draft = _text(_tally(usage if usage is not None else {}, client.messages(system, messages, max_tokens=NARRATOR_MAX_TOKENS)))
    except LLMError as error:
        notes.append("The model could not write the briefing (%s), so the template wrote it." % error)
        return None
    result = verify(draft, state, box.data)
    if result["ok"]:
        return draft, result, "model"
    rejected.append(draft)
    messages += [{"role": "assistant", "content": draft or "(empty)"}, {"role": "user", "content": repair_message(result["failures"])}]
    try:
        second = _text(_tally(usage if usage is not None else {}, client.messages(system, messages, max_tokens=NARRATOR_MAX_TOKENS)))
    except LLMError as error:
        notes.append("The model's first draft failed the check and the repair could not run (%s), so the template wrote the briefing." % error)
        return None
    repaired = verify(second, state, box.data)
    if not repaired["ok"]:
        rejected.append(second)
    if repaired["ok"]:
        notes.append("The model's first draft failed the check: %s. One repair passed." % _failures_text(result))
        return second, repaired, "model (repaired once)"
    first, second_text = _failures_text(result), _failures_text(repaired)
    notes.append("The model's draft failed the check twice, so the template wrote the briefing. First draft: %s." % first
                 + (" Second draft: %s." % second_text if second_text != first else " The repair failed the same way."))
    return None


def _failures_text(verification):
    """The failed checks with their detail, as a short line (at most three, the first of each kind)."""
    seen, parts = set(), []
    for f in verification["failures"]:
        if f["invariant"] not in seen:
            seen.add(f["invariant"])
            parts.append("%s (%s)" % (PLAIN_NAME.get(f["invariant"], f["invariant"]), f["detail"]))
    return "; ".join(parts[:3]) or "no detail"


def closing_line(result):
    verification = result["verification"]
    mode = "offline: no model chose the steps" if result["mode"] == "offline" else "live: %s" % result["model"]["model"]
    checked = "passed all %d checks" % len(CHECKED) if verification["ok"] else "FAILED: %s" % "; ".join(
        "%s (%s)" % (PLAIN_NAME.get(f["invariant"], f["invariant"]), f["detail"]) for f in verification["failures"][:3])
    return "Mode: %s. Narrator: %s. Briefing check: %s." % (mode, result["narrator"], checked)


def run_lines(result):
    """What a reader needs to judge the run: the context the model had, the budget it used, and what the check covers."""
    state, lines = result["state"], []
    context = result.get("context")
    if context:
        lines.append("Context: the planner was given %s; the writer was given %s; fetched by topic during the run: %s." % (
            ", ".join(context["planner"]), ", ".join(context["writer"]), ", ".join(context["retrieved"]) or "nothing"))
    spent = "%d of %d tool steps used" % (len(state["steps"]), state["max_steps"])
    if result["mode"] == "offline":
        lines.append("Budget: %s; no model was called. Ended by: %s." % (spent, state.get("ended_by", "not recorded")))
    else:
        u, w = state["usage"], result.get("writer_usage") or {"input_tokens": 0, "output_tokens": 0}
        lines.append("Budget: %s. Tokens, planner: %d in, %d out; writer: %d in, %d out. Ended by: %s." % (
            spent, u["input_tokens"], u["output_tokens"], w["input_tokens"], w["output_tokens"], state.get("ended_by", "not recorded")))
    checked = result["verification"].get("checked") or []
    if checked:
        lines.append("The %d checks prove that figures, dates and ids exist in the tool results; they do not judge how a sentence reads." % len(checked))
    return lines


def document(result):
    """The full saved document: the briefing, the audit trail, the notes and the closing line."""
    out = [result["markdown"].rstrip(), "", "## How this was produced", "", closing_line(result), ""] + [x + "\n" for x in run_lines(result)]
    out += ["### Steps", ""] + audit_trail(result) + [""]
    if result["notes"]:
        out += ["### Notes", ""] + ["- " + n for n in result["notes"]] + [""]
    return "\n".join(out).rstrip() + "\n"


def terminal(result):
    return to_terminal(result["brief"]).rstrip() + "\n\n" + closing_line(result) + "\n"

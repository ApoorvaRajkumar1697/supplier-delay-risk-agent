"""The agent: a planner/executor loop over the tools. It owns the loop, the state, the budget and the fallbacks, and nothing else.

Pattern. The model sees the question and chooses one tool call at a time (native tool calling); the code executes each call and
returns the result. Spotting where the problem is starts with the model asking for the scan of all material-plants. If the model ends
without it, the code runs the scan, so no open case can go unreported. The loop ends when the model says it is done, when the step
budget is used up, or when a fallback takes over. The fixed rule is that fallback: it assesses and plans every open case the model has not looked at. With no model key the fixed rule is the whole investigation, and
the run says so. The code never reads the question to decide what it is about; that is the model's job. Writing and checking the
briefing is a separate step (briefing and verifier) that reads the state returned here.

State returned by run(): question, mode, model, steps (each with who chose it and why), notes (real fallbacks only), the scan,
the assessments and the plans (by material-plant), which open cases were looked at and which were not.
"""
import json

from app.llm import LLMError
from app.offline import route
from app.prompts import first_message, planner_system
from app.tools import ToolError, model_result, model_view

MAX_STEPS = 10                # tool calls per run, the model's scan included
MAX_MISUSE = 3               # refused or repeated calls before the fixed rule takes over
MAX_QUESTION_CHARS = 2000
PLANNER_MAX_TOKENS = 4096
REASON_CHARS = 300

CHOSEN_AUTOMATICALLY = "runs automatically"
CHOSEN_BY_MODEL = "model"
CHOSEN_BY_RULE = "fixed rule"
CHOSEN_BY_MATCHER = "matcher"


def _compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _text_of(blocks):
    return " ".join(b.get("text", "").strip() for b in blocks if b.get("type") == "text" and b.get("text", "").strip())


class Agent:
    def __init__(self, box, client=None, max_steps=MAX_STEPS):
        self.box, self.client, self.max_steps = box, client, max_steps

    # ------------------------------------------------------------------------------------------------------------------ run
    def run(self, question):
        question = (question or "").strip()
        notes = []
        if len(question) > MAX_QUESTION_CHARS:
            question = question[:MAX_QUESTION_CHARS]
            notes.append("The question was longer than %d characters and was cut to that length." % MAX_QUESTION_CHARS)
        live = self.client is not None and self.client.available
        self.state = {"question": question, "mode": "model" if live else "offline", "model": self.client.describe() if live else None,
                      "steps": [], "notes": notes, "usage": {"input_tokens": 0, "output_tokens": 0}, "max_steps": self.max_steps,
                      "ended_by": None}
        self._seen = {}
        self._misuse = 0
        if not live:
            scan = self._execute("scan_plants", {}, CHOSEN_AUTOMATICALLY, "no model is set, so the run starts by checking all material-plants")
            if scan is None:
                self.state["ended_by"] = "scan failed"
                return self._finish(scan)
            routed = route(question, scan)
            if routed:
                notes.append("No model key is set, so no model read the question. A simple matcher recognised %s and ran only the tools for it. "
                             "The check of every material-plant still ran." % routed["said"])
                self.state["matched"] = routed
                self._matched(routed)
                self.state["ended_by"] = "matcher (offline)"
                return self._finish(scan)
            notes.append("No model key is set, so no model chose the steps. A fixed rule assessed every open case and planned its resolution, whatever the question.")
            self._fixed_rule(scan)
            self.state["ended_by"] = "fixed rule (offline)"
            return self._finish(scan)
        self._plan(question)
        scan = self._ensure_scan()
        if scan is None:
            self.state["ended_by"] = "scan failed"
        return self._finish(scan)

    def _scan_result(self):
        return next((s["result"] for s in self.state["steps"] if s["tool"] == "scan_plants" and "result" in s), None)

    def _ensure_scan(self):
        """The scan result. The model normally asks for it; when it did not, the code runs it, so no open case can go unreported."""
        scan = self._scan_result()
        if scan is None:        # outside the step budget: this is the guarantee, not one of the model's choices
            self.state["notes"].append("The model did not ask for the scan, so the code ran it to be sure no open case is missed.")
            scan = self._execute("scan_plants", {}, CHOSEN_BY_RULE, "the model did not scan, so the code did, to be sure no open case is missed")
        return scan

    # --------------------------------------------------------------------------------------------------------------- planner
    def _plan(self, question):
        system = planner_system(self.box.context.always_documents())
        tools = self.box.specs()
        messages = [{"role": "user", "content": first_message(question)}]
        while True:
            try:
                reply = self.client.messages(system, messages, tools=tools, max_tokens=PLANNER_MAX_TOKENS)
            except LLMError as error:
                self.state["notes"].append("The model could not be used (%s), so the fixed rule finished the investigation." % error)
                self._fixed_rule(self._ensure_scan())
                self.state["ended_by"] = "fixed rule (model failed)"
                return
            for name in ("input_tokens", "output_tokens"):
                value = reply["usage"].get(name)
                if isinstance(value, int):
                    self.state["usage"][name] += value
            blocks = [self._clean(b) for b in reply["content"]
                      if (b.get("type") == "text" and b.get("text", "").strip()) or b.get("type") == "tool_use"]
            calls = [b for b in blocks if b["type"] == "tool_use"]
            if not calls:
                self.state["planner_said"] = _text_of(blocks)[:REASON_CHARS]
                self.state["ended_by"] = "model finished"
                return
            messages.append({"role": "assistant", "content": blocks})
            reason = _text_of(blocks)[:REASON_CHARS] or "not given"
            results = []
            for call in calls:
                results.append(self._answer_call(call, reason))
            messages.append({"role": "user", "content": results})
            if self._misuse >= MAX_MISUSE:
                self.state["notes"].append("The model's calls were refused or repeated %d times, so the fixed rule finished the investigation." % self._misuse)
                self._fixed_rule(self._ensure_scan())
                self.state["ended_by"] = "fixed rule (misused tools)"
                return
            if len(self.state["steps"]) >= self.max_steps:
                self.state["notes"].append("The step budget (%d tool calls) was reached." % self.max_steps)
                self.state["ended_by"] = "step budget"
                return

    @staticmethod
    def _clean(block):
        if block["type"] == "text":
            return {"type": "text", "text": block.get("text", "")}
        arguments = block.get("input")
        return {"type": "tool_use", "id": block.get("id", ""), "name": block.get("name", ""),
                "input": arguments if isinstance(arguments, dict) else {}}

    def _answer_call(self, call, reason):
        """Run one tool call the model asked for and build the matching tool_result block."""
        base = {"type": "tool_result", "tool_use_id": call["id"]}
        arguments = dict(call["input"])
        stated = arguments.pop("reason", None)
        if isinstance(stated, str) and stated.strip():
            reason = " ".join(stated.split())[:REASON_CHARS]
        call = dict(call, input=arguments)
        if len(self.state["steps"]) >= self.max_steps:
            return dict(base, content="not run: the step budget is used up", is_error=True)
        key = (call["name"], _compact(call["input"]))
        if key in self._seen:
            self._misuse += 1
            self._record(call["name"], call["input"], CHOSEN_BY_MODEL, reason, error="repeated: this call already ran with the same arguments")
            return self._sent(base, "refused, nothing ran: this exact call already ran; its result is above", True)
        result = self._execute(call["name"], call["input"], CHOSEN_BY_MODEL, reason)
        if result is None:
            self._misuse += 1
            return self._sent(base, self.state["steps"][-1]["error"], True)
        return self._sent(base, _compact(model_view(model_result(call["name"], result))), False)

    def _sent(self, base, content, is_error):
        """The tool_result block for the model. The exact text sent is kept on the step it answers, so the page shows what the model received."""
        self.state["steps"][-1]["sent_to_model"] = content
        return dict(base, content=content, is_error=True) if is_error else dict(base, content=content)

    # ---------------------------------------------------------------------------------------------------------------- the fixed rule
    def _fixed_rule(self, scan):
        """Assess and plan every open case that has not been, in the order the scan lists them, within the budget."""
        for case in scan["cases"]:
            mp = case["material_plant_id"]
            for tool, reason in (("assess_risk", "an open case that had not been assessed"),
                                 ("plan_resolution", "an open case that needs a resolution and had no plan")):
                if self._ran(tool, mp) or (tool == "plan_resolution" and self._planned(mp)):
                    continue
                if tool == "plan_resolution" and not self._needs_resolution(mp):
                    continue
                if len(self.state["steps"]) >= self.max_steps:
                    self.state["notes"].append("The step budget (%d tool calls) was reached before every open case was assessed and planned." % self.max_steps)
                    return
                self._execute(tool, {"material_plant_id": mp}, CHOSEN_BY_RULE, reason)

    def _matched(self, routed):
        """Run what the offline matcher chose: the assessments, the plans if the question asked what to do, and the lookups."""
        for mp in routed["assess"]:
            if len(self.state["steps"]) >= self.max_steps:
                self.state["notes"].append("The step budget (%d tool calls) was reached." % self.max_steps)
                return
            self._execute("assess_risk", {"material_plant_id": mp}, CHOSEN_BY_MATCHER, "the question names this material-plant or its plant")
            if routed["plan"] and self._needs_resolution(mp) and len(self.state["steps"]) < self.max_steps:
                self._execute("plan_resolution", {"material_plant_id": mp}, CHOSEN_BY_MATCHER, "the question asks what to do about it")
        for arguments in routed["explore"]:
            if len(self.state["steps"]) >= self.max_steps:
                return
            self._execute("explore", arguments, CHOSEN_BY_MATCHER, "the question asks which vendors are approved")

    def _ran(self, tool, mp):
        return any(s["tool"] == tool and s["arguments"].get("material_plant_id") == mp and "result" in s for s in self.state["steps"])

    def _planned(self, mp):
        """A plan stands for a material-plant when the fixed rule produced one or the model's proposal passed the check."""
        return any(s["tool"] == "check_plan" and s["arguments"].get("material_plant_id") == mp and s.get("result", {}).get("valid")
                   for s in self.state["steps"])

    def _needs_resolution(self, mp):
        """An assessed case says whether it needs a resolution; a case not yet assessed is taken to need one (the plan tool says if not)."""
        for step in self.state["steps"]:
            if step["tool"] == "assess_risk" and step["arguments"].get("material_plant_id") == mp and "result" in step:
                return bool(step["result"].get("resolution_needed"))
        return True

    # ------------------------------------------------------------------------------------------------------------------ execute
    def _execute(self, name, arguments, chosen_by, reason):
        """Run a tool through the toolbox. A refusal is recorded and returned as None; it is never hidden."""
        key = (name, _compact(arguments))
        try:
            result = self.box.call(name, arguments, by_model=(chosen_by == CHOSEN_BY_MODEL))
        except ToolError as error:
            self._record(name, arguments, chosen_by, reason, error=str(error))
            return None
        self._seen[key] = True
        self._record(name, arguments, chosen_by, reason, result=result)
        return result

    def _record(self, name, arguments, chosen_by, reason, result=None, error=None):
        step = {"n": len(self.state["steps"]) + 1, "tool": name, "arguments": arguments, "chosen_by": chosen_by, "reason": reason}
        if error is not None:
            step["error"] = error
        else:
            step["result"] = result
        self.state["steps"].append(step)

    # ------------------------------------------------------------------------------------------------------------------- finish
    def _finish(self, scan):
        state = self.state
        state["scan"] = scan
        assessed, planned = {}, {}
        for step in state["steps"]:
            if "result" not in step or not step["result"].get("found"):
                continue
            if step["tool"] == "assess_risk":
                assessed[step["arguments"]["material_plant_id"]] = step["result"]
            elif step["tool"] == "plan_resolution" or (step["tool"] == "check_plan" and step["result"].get("valid")):
                planned[step["arguments"]["material_plant_id"]] = step["result"]
        state["assessments"], state["plans"] = assessed, planned
        open_cases = [c["material_plant_id"] for c in scan["cases"]] if scan else []
        state["open_cases"] = open_cases
        state["not_investigated"] = [mp for mp in open_cases if mp not in assessed and mp not in planned]
        return state

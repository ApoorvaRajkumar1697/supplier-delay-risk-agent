"""The agent loop: control flow, state, budget and fallbacks, with a scripted stand-in for the model.

The stand-in replies from a fixed script, so each test states exactly what the model "chose" and checks what the agent did with it.
"""
import json
import unittest

from app.agent import MAX_QUESTION_CHARS, Agent
from app.llm import Client, LLMError
from app.tools import Toolbox, model_result, model_view

AT_RISK = "MP-1010-8891"
QUIET = "MP-1020-8891"


def call(name, arguments, id_="toolu_1"):
    return {"type": "tool_use", "id": id_, "name": name, "input": arguments}


PLAN = {"material_plant_id": AT_RISK,
        "steps": [{"source_id": "MP-1020-8891", "quantity": 160}, {"source_id": "V-2002", "quantity": 40}],
        "fallback": [{"source_id": "V-2002", "quantity": 200}]}


def text(value):
    return {"type": "text", "text": value}


def turn(*blocks, stop=None):
    stop = stop or ("tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")
    return {"content": list(blocks), "stop_reason": stop, "usage": {"input_tokens": 100, "output_tokens": 10}, "model": "script"}


class ScriptedModel:
    """Replies from a list; an item that is an exception is raised instead. Records what it was sent."""
    available = True

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def describe(self):
        return {"provider": "script", "model": "script-1"}

    def messages(self, system, messages, tools=None, max_tokens=0):
        self.sent.append({"system": system, "messages": json.loads(json.dumps(messages)), "tools": tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def scanned(*turns):
    """A model that asks for the scan first, as the planner prompt tells it to, then does what the turns say."""
    return ScriptedModel(turn(call("scan_plants", {}, "scan")), *turns)


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox()
        self.addCleanup(self.box.close)

    def run_agent(self, question, model=None, **kwargs):
        return Agent(self.box, model, **kwargs).run(question)


class OfflineTests(AgentTestCase):
    def test_with_no_model_the_fixed_rule_assesses_every_open_case_and_says_so(self):
        state = self.run_agent("Give me the full briefing.")
        self.assertEqual(state["mode"], "offline")
        self.assertEqual([(s["tool"], s["chosen_by"]) for s in state["steps"]], [("scan_plants", "runs automatically"), ("assess_risk", "fixed rule"),
                                                                                      ("plan_resolution", "fixed rule")])
        self.assertEqual(state["steps"][1]["arguments"], {"material_plant_id": AT_RISK})
        self.assertEqual((list(state["assessments"]), list(state["plans"])), ([AT_RISK], [AT_RISK]))
        self.assertEqual((state["open_cases"], state["not_investigated"]), ([AT_RISK], []))
        self.assertEqual(len(state["notes"]), 1)
        self.assertIn("No model key", state["notes"][0])
        self.assertIsNone(state["model"])

    def test_a_client_without_a_key_is_the_same_as_no_client(self):
        state = self.run_agent("q", Client(api_key="", environ={}))
        self.assertEqual(state["mode"], "offline")

    def test_questions_the_matcher_does_not_recognise_get_the_same_steps(self):
        """Nothing recognisable in the question: the fixed rule runs on every open case, whatever was asked."""
        def shape(question):
            state = self.run_agent(question)
            return [(s["tool"], s["arguments"], s["chosen_by"]) for s in state["steps"]]
        self.assertEqual(shape("Give me the full briefing."), shape("What is the capital of France?"))
        self.assertEqual(shape(""), shape("Show me everything about plant 9999"))

    def test_a_named_material_plant_is_assessed_and_planned_only_when_asked_what_to_do(self):
        asked = self.run_agent("Is MP-1010-8891 at risk?")
        self.assertEqual([(s["tool"], s["chosen_by"]) for s in asked["steps"]], [("scan_plants", "runs automatically"), ("assess_risk", "matcher")])
        self.assertEqual(asked["matched"]["plan"], False)
        planned = self.run_agent("What should we do about MP-1010-8891?")
        self.assertEqual([s["tool"] for s in planned["steps"]], ["scan_plants", "assess_risk", "plan_resolution"])
        self.assertEqual(planned["ended_by"], "matcher (offline)")
        self.assertIn("simple matcher recognised", planned["notes"][0])

    def test_a_plant_number_assesses_the_open_cases_of_that_plant_and_none_elsewhere(self):
        own = self.run_agent("Is plant 1010 at risk, and why?")
        self.assertEqual([s["arguments"] for s in own["steps"] if s["tool"] == "assess_risk"], [{"material_plant_id": AT_RISK}])
        other = self.run_agent("Is plant 1020 at risk?")
        self.assertEqual([s["tool"] for s in other["steps"]], ["scan_plants"])
        self.assertEqual(other["not_investigated"], [AT_RISK])        # the open case at the other plant is listed, not dropped

    def test_an_overview_question_assesses_every_open_case_without_planning(self):
        state = self.run_agent("Which material-plants are at risk?")
        self.assertEqual([s["tool"] for s in state["steps"]], ["scan_plants", "assess_risk"])
        self.assertEqual(state["not_investigated"], [])

    def test_a_vendor_question_runs_the_lookup_and_not_the_assessment(self):
        state = self.run_agent("Which vendors are approved for material MAT-8891?")
        self.assertEqual([s["tool"] for s in state["steps"]], ["scan_plants", "explore"])
        self.assertEqual(state["steps"][1]["arguments"]["value"], "MAT-8891")

    def test_a_rule_question_is_answered_from_the_scan_and_runs_nothing_more(self):
        state = self.run_agent("When does a supplier count as unreliable?")
        self.assertEqual([s["tool"] for s in state["steps"]], ["scan_plants"])
        self.assertEqual(state["matched"]["topics"], ["reliability"])

    def test_with_a_model_the_matcher_is_never_consulted(self):
        """The model decides what a question is about; the matcher exists only for the case where there is no model."""
        import app.agent as agent_module
        def refuse(*args, **kwargs):
            raise AssertionError("the matcher was consulted in a live run")
        original, agent_module.route = agent_module.route, refuse
        self.addCleanup(setattr, agent_module, "route", original)
        model = scanned(turn(text("Done.")))
        state = self.run_agent("What should we do about MP-1010-8891?", model)
        self.assertEqual(state["mode"], "model")
        self.assertNotIn("matched", state)

    def test_a_long_question_is_cut_and_noted(self):
        state = self.run_agent("x" * (MAX_QUESTION_CHARS + 50))
        self.assertEqual(len(state["question"]), MAX_QUESTION_CHARS)
        self.assertTrue(any("cut to that length" in n for n in state["notes"]))


class ModelLoopTests(AgentTestCase):
    def test_the_model_chooses_a_tool_and_the_result_goes_back_to_it(self):
        model = scanned(turn(text("The question is about plant 1010, so I look at its case."), call("assess_risk", {"material_plant_id": AT_RISK})),
                        turn(text("Done.")))
        state = self.run_agent("Is plant 1010 at risk, and why?", model)
        self.assertEqual(state["mode"], "model")
        self.assertEqual(state["model"], {"provider": "script", "model": "script-1"})
        self.assertEqual([(s["tool"], s["chosen_by"]) for s in state["steps"]], [("scan_plants", "model"), ("assess_risk", "model")])
        self.assertEqual(state["steps"][1]["reason"], "The question is about plant 1010, so I look at its case.")
        self.assertEqual(state["ended_by"], "model finished")
        self.assertEqual(state["notes"], [])
        self.assertEqual(list(state["assessments"]), [AT_RISK])
        self.assertEqual(state["usage"], {"input_tokens": 300, "output_tokens": 30})
        second = model.sent[2]["messages"]
        self.assertEqual([m["role"] for m in second], ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual(second[3]["content"][-1]["type"], "tool_use")
        [result] = second[4]["content"]
        self.assertEqual((result["type"], result["tool_use_id"], result.get("is_error")), ("tool_result", "toolu_1", None))
        self.assertEqual(json.loads(result["content"]), model_view(model_result("assess_risk", state["steps"][1]["result"])))

    def test_the_reason_the_model_gives_with_a_call_is_the_step_reason_and_is_not_a_tool_argument(self):
        mp = "MP-1010-8891"
        model = scanned(turn(call("assess_risk", {"material_plant_id": mp, "reason": "  The scan flags it,\n so I need the detail. "})), turn(text("done")))
        result = self.run_agent("Why?", model=model)
        step = [s for s in result["steps"] if s["tool"] == "assess_risk"][0]
        self.assertEqual(step["reason"], "The scan flags it, so I need the detail.")
        self.assertEqual(step["arguments"], {"material_plant_id": mp})
        self.assertEqual(step["chosen_by"], "model")

    def test_every_model_facing_tool_asks_for_a_reason(self):
        for spec in self.box.specs():
            self.assertIn("reason", spec["input_schema"]["required"], spec["name"])

    def test_a_repeat_with_a_different_reason_is_still_a_repeat(self):
        mp = "MP-1010-8891"
        model = ScriptedModel(turn(call("assess_risk", {"material_plant_id": mp, "reason": "a"})),
                              turn(call("assess_risk", {"material_plant_id": mp, "reason": "b"}, "toolu_2")), turn(text("done")))
        result = self.run_agent("Why?", model=model)
        self.assertEqual(sum(1 for s in result["steps"] if s["tool"] == "assess_risk" and "result" in s), 1)

    def test_the_model_is_shown_only_the_question_the_tools_and_the_customer_context(self):
        model = ScriptedModel(turn(text("Done.")))
        self.run_agent("Why is it late?", model)
        sent = model.sent[0]
        first = sent["messages"][0]["content"]
        self.assertIn("Why is it late?", first)
        self.assertNotIn(AT_RISK, first)        # nothing has run: the model has to spot the case by asking for the scan
        self.assertEqual({t["name"] for t in sent["tools"]}, {"scan_plants", "assess_risk", "check_plan", "find_options", "get_business_context", "explore"})
        self.assertIn("Never compute, estimate or round a number", sent["system"])
        for doc in self.box.context.always_documents():
            self.assertIn(doc["title"], sent["system"])

    def test_a_model_that_never_scans_gets_the_scan_from_the_code_so_no_open_case_is_lost(self):
        state = self.run_agent("What does safety stock mean here?", ScriptedModel(turn(text("Nothing more is needed."))))
        scan = [s for s in state["steps"] if s["tool"] == "scan_plants"]
        self.assertEqual([(s["chosen_by"], "result" in s) for s in scan], [("fixed rule", True)])
        self.assertTrue(any("did not ask for the scan" in n for n in state["notes"]))
        self.assertEqual(state["open_cases"], [AT_RISK])

    def test_a_model_that_needs_no_tool_ends_with_open_cases_listed_as_not_investigated(self):
        state = self.run_agent("What does safety stock mean here?", ScriptedModel(turn(text("Nothing more is needed."))))
        self.assertEqual(state["not_investigated"], [AT_RISK])
        self.assertEqual(state["ended_by"], "model finished")

    def test_several_calls_in_one_reply_are_answered_together_and_in_order(self):
        model = scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK}, "a"),
                             call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"}, "b")), turn(text("Done.")))
        state = self.run_agent("q", model)
        results = model.sent[2]["messages"][4]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["a", "b"])
        self.assertEqual([s["tool"] for s in state["steps"]], ["scan_plants", "assess_risk", "find_options"])

    def test_what_is_sent_back_to_the_model_is_valid_for_the_api(self):
        """No empty text blocks and a tool input that is always an object, whatever the model sent."""
        model = scanned(turn(text("  "), call("assess_risk", ["not", "an", "object"], "a")), turn(text("Done.")))
        state = self.run_agent("q", model)
        echoed = model.sent[2]["messages"][3]["content"]
        self.assertEqual([b["type"] for b in echoed], ["tool_use"])
        self.assertEqual(echoed[0]["input"], {})
        self.assertIn("error", state["steps"][1])

    def test_an_id_that_is_not_in_the_data_is_a_normal_result_not_a_misuse(self):
        model = scanned(turn(call("assess_risk", {"material_plant_id": "MP-9999-0000"})), turn(text("Done.")))
        state = self.run_agent("q", model)
        self.assertEqual(state["steps"][1]["result"]["found"], False)
        self.assertEqual(state["notes"], [])
        self.assertEqual(state["not_investigated"], [AT_RISK])

    def test_the_result_the_model_sees_is_what_the_tool_returned_without_internal_codes(self):
        model = scanned(turn(call("find_options", {"material_plant_id": AT_RISK, "kind": "transfers"})), turn(text("Done.")))
        state = self.run_agent("q", model)
        seen = json.loads(model.sent[2]["messages"][4]["content"][0]["content"])
        self.assertEqual(seen, model_view(model_result("assess_risk", state["steps"][1]["result"])))

    def test_the_model_never_sees_an_internal_code_in_any_result_it_is_sent(self):
        import re
        code = re.compile(r"\b(?:S[1-3]|Q[1-5]|BR-\d+|A\d{1,2}|P[1-7])\b")
        model = scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK}, "a"), call("check_plan", PLAN, "b")),
                        turn(text("Done.")))
        self.run_agent("q", model)
        sent = json.dumps(model.sent[2]["messages"] + model.sent[1]["messages"])
        self.assertIsNone(code.search(sent), code.search(sent) and sent[code.search(sent).start() - 30:code.search(sent).end() + 5])


class ProposeAndCheckTests(AgentTestCase):
    BAD = dict(PLAN, steps=[{"source_id": "MP-1020-8891", "quantity": 200}], fallback=[{"source_id": "V-2002", "quantity": 200}])

    def test_a_rejected_plan_is_shown_to_the_model_and_is_not_the_recommendation(self):
        model = scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK}, "a"), call("check_plan", self.BAD, "b")), turn(text("Done.")))
        state = self.run_agent("q", model)
        self.assertEqual(state["plans"], {})
        self.assertEqual(state["not_investigated"], [])         # assessed, so it is investigated; there is no plan
        sent = json.dumps(model.sent[2]["messages"])
        self.assertIn("at most 160", sent)
        self.assertIn("fix the violations", sent)

    def test_the_model_can_correct_a_rejected_plan_and_the_accepted_one_is_recorded(self):
        model = scanned(turn(call("check_plan", self.BAD, "b")), turn(call("check_plan", PLAN, "c")), turn(text("Done.")))
        state = self.run_agent("q", model)
        self.assertEqual([s["result"]["valid"] for s in state["steps"] if s["tool"] == "check_plan"], [False, True])
        self.assertEqual(state["plans"][AT_RISK]["plan"]["units_secured"], 200)
        self.assertEqual(state["plans"][AT_RISK]["proposed_by"], "model")

    def test_the_model_cannot_ask_for_the_fixed_rules_plan(self):
        model = scanned(turn(call("plan_resolution", {"material_plant_id": AT_RISK})), turn(text("Done.")))
        state = self.run_agent("q", model)
        step = state["steps"][1]
        self.assertIn("refused, nothing ran", step["error"])
        self.assertEqual(state["plans"], {})

    def test_a_valid_proposal_stops_the_fixed_rule_from_planning_the_case_again(self):
        model = scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK}, "a"), call("check_plan", PLAN, "b")), turn(text("Done.")),
                        LLMError("down"))
        state = self.run_agent("q", model)
        self.assertEqual([s["tool"] for s in state["steps"]].count("plan_resolution"), 0)

    def test_a_failure_after_only_a_rejected_proposal_leaves_the_planning_to_the_fixed_rule(self):
        model = scanned(turn(call("check_plan", self.BAD, "b")), LLMError("down"))
        state = self.run_agent("q", model)
        self.assertEqual(state["ended_by"], "fixed rule (model failed)")
        self.assertEqual(state["plans"][AT_RISK]["plan"]["units_secured"], 200)
        self.assertEqual([s["chosen_by"] for s in state["steps"] if s["tool"] == "plan_resolution"], ["fixed rule"])


class SafetyNetTests(AgentTestCase):
    def test_refused_calls_are_recorded_shown_to_the_model_and_counted(self):
        model = scanned(turn(call("no_such_tool", {})), turn(text("Done.")))
        state = self.run_agent("q", model)
        step = state["steps"][1]
        self.assertIn("refused, nothing ran", step["error"])
        self.assertNotIn("result", step)
        result = model.sent[2]["messages"][4]["content"][0]
        self.assertEqual(result["is_error"], True)
        self.assertIn("refused, nothing ran", result["content"])

    def test_bad_arguments_are_refused(self):
        for tool, arguments in (("assess_risk", {}), ("assess_risk", {"material_plant_id": 5}), ("find_options", {"material_plant_id": AT_RISK, "kind": "x"}),
                                ("assess_risk", {"material_plant_id": AT_RISK, "extra": "y"}), ("scan_plants", "not an object")):
            state = self.run_agent("q", scanned(turn(call(tool, arguments)), turn(text("Done."))))
            self.assertIn("error", state["steps"][1], (tool, arguments))

    def test_a_repeated_call_is_refused_and_not_run_again(self):
        model = scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK}, "a")),
                        turn(call("assess_risk", {"material_plant_id": AT_RISK}, "b")), turn(text("Done.")))
        state = self.run_agent("q", model)
        self.assertIn("repeated", state["steps"][2]["error"])
        self.assertIn("already ran", model.sent[3]["messages"][-1]["content"][0]["content"])
        self.assertEqual(sum(1 for s in state["steps"] if "result" in s and s["tool"] == "assess_risk"), 1)

    def test_the_model_may_not_repeat_the_scan(self):
        state = self.run_agent("q", scanned(turn(call("scan_plants", {}, "again")), turn(text("Done."))))
        self.assertIn("repeated", state["steps"][1]["error"])

    def test_after_three_misuses_the_fixed_rule_takes_over_and_says_so(self):
        model = ScriptedModel(turn(call("nope", {}, "a")), turn(call("nope", {}, "b")), turn(call("nope", {}, "c")))
        state = self.run_agent("q", model)
        self.assertEqual(state["ended_by"], "fixed rule (misused tools)")
        self.assertTrue(any("fixed rule finished" in n for n in state["notes"]))
        self.assertEqual(state["steps"][-1]["chosen_by"], "fixed rule")
        self.assertEqual(list(state["assessments"]), [AT_RISK])
        self.assertEqual(len(model.sent), 3, "no further model call after the takeover")

    def test_a_model_failure_at_the_start_or_midway_hands_over_to_the_fixed_rule(self):
        for replies in ([LLMError("the model service answered 529: overloaded", "http")],
                        [turn(call("find_options", {"material_plant_id": QUIET, "kind": "suppliers"})), LLMError("cut off", "truncated")]):
            state = self.run_agent("q", ScriptedModel(*replies))
            self.assertEqual(state["ended_by"], "fixed rule (model failed)")
            self.assertEqual(state["not_investigated"], [])
            self.assertTrue(any("could not be used" in n for n in state["notes"]))
            self.assertEqual(state["steps"][-1]["chosen_by"], "fixed rule")

    def test_the_fixed_rule_does_not_repeat_a_case_the_model_already_assessed_and_only_adds_the_plan(self):
        model = scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK})), LLMError("cut off", "truncated"))
        state = self.run_agent("q", model)
        self.assertEqual([(s["tool"], s["chosen_by"]) for s in state["steps"]],
                         [("scan_plants", "model"), ("assess_risk", "model"), ("plan_resolution", "fixed rule")])
        self.assertEqual(state["not_investigated"], [])

    def test_the_fixed_rule_adds_no_plan_for_a_case_the_assessment_says_needs_none(self):
        """A case whose assessment says no resolution is needed is not planned (the quiet material-plant is the stand-in here)."""
        agent = Agent(self.box)
        agent.state = {"steps": [{"tool": "assess_risk", "arguments": {"material_plant_id": AT_RISK}, "result": {"resolution_needed": False}}]}
        self.assertFalse(agent._needs_resolution(AT_RISK))
        self.assertTrue(agent._needs_resolution("MP-0000-0000"))

    def test_what_the_model_asks_for_decides_what_runs_so_a_narrow_question_gets_no_plan(self):
        """The loop does exactly what the model chooses: assess only, assess then plan, or a record lookup with no case work at all."""
        for calls, expected_tools, assessed, planned in (
                ([call("assess_risk", {"material_plant_id": AT_RISK})], ["scan_plants", "assess_risk"], [AT_RISK], []),
                ([call("assess_risk", {"material_plant_id": AT_RISK}, "a"), call("check_plan", PLAN, "b")],
                 ["scan_plants", "assess_risk", "check_plan"], [AT_RISK], [AT_RISK]),
                ([call("explore", {"object_type": "MaterialPlant", "field": "material_plant_id", "value": AT_RISK, "follow": ["hasApprovedVendors"]})],
                 ["scan_plants", "explore"], [], [])):
            state = self.run_agent("q", scanned(turn(*calls), turn(text("Done."))))
            self.assertEqual([s["tool"] for s in state["steps"]], expected_tools)
            self.assertEqual((list(state["assessments"]), list(state["plans"])), (assessed, planned))
            self.assertEqual(state["ended_by"], "model finished")
            self.assertEqual(state["not_investigated"], [] if assessed else [AT_RISK])

    def test_the_step_budget_ends_the_run_and_unanswered_calls_say_so(self):
        model = scanned(turn(call("find_options", {"material_plant_id": AT_RISK, "kind": "suppliers"}, "a"),
                             call("find_options", {"material_plant_id": AT_RISK, "kind": "transfers"}, "b"),
                             call("get_business_context", {"topic": "safety stock"}, "c")))
        state = self.run_agent("q", model, max_steps=3)
        self.assertEqual(len(state["steps"]), 3)
        self.assertEqual(state["ended_by"], "step budget")
        self.assertTrue(any("step budget" in n for n in state["notes"]))
        self.assertEqual(len(model.sent), 2, "no further model call once the budget is used")

    def test_the_budget_also_limits_the_fixed_rule_and_lists_what_it_could_not_reach(self):
        state = self.run_agent("q", None, max_steps=1)
        self.assertEqual([s["tool"] for s in state["steps"]], ["scan_plants"])
        self.assertEqual(state["not_investigated"], [AT_RISK])
        self.assertTrue(any("budget" in n for n in state["notes"]))

    def test_notes_list_real_fallbacks_only(self):
        state = self.run_agent("q", scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("Done."))))
        self.assertEqual(state["notes"], [])

    def test_every_step_says_who_chose_it(self):
        state = self.run_agent("q", scanned(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("Done."))))
        for step in state["steps"]:
            self.assertIn(step["chosen_by"], ("runs automatically", "model", "fixed rule"))
            self.assertTrue(step["reason"])

    def test_the_state_can_be_saved_as_json(self):
        state = self.run_agent("q", ScriptedModel(turn(call("assess_risk", {"material_plant_id": AT_RISK})), turn(text("Done."))))
        self.assertEqual(json.loads(json.dumps(state))["mode"], "model")


if __name__ == "__main__":
    unittest.main()

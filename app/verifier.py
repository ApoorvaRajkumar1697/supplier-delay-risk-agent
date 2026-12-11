"""The verifier: checks that a briefing is grounded in the tool results and complete. It never edits the text.

Every check is about the truth or the completeness of the briefing against the evidence the run holds, never about which tool the model chose
or how it got there. Truth: grounded_ids, grounded_dates, grounded_numbers, no_codes, plan_matches, verdicts, unknown_ids, absence_claims.
Completeness (what the customer requires a briefing to show, when the evidence for it exists): headline, open_cases, case_sections,
plan_sources. Support: unrun_sections (no section without evidence behind it).

Invariants (each failure names the invariant and the offending text):
  grounded_ids      every record id in the briefing appears in a tool result (or in the question)
  grounded_dates    every date and time appears in a tool result (or in the question)
  grounded_numbers  every number appears in a tool result (or in the question); a percentage may stand for a rate (94% for 0.94)
  no_codes          no internal code (signal, condition, rule, assumption or policy id) appears in prose
  headline          the briefing opens with a headline
  open_cases        every open case the scan found appears in the briefing
  case_sections     every investigated open case has the sections for the tools that ran on it (assessment, plan) and its evidence
  plan_sources      every source in a plan appears on a line with its quantity (and arrival date for a supplier)
  verdicts          the severity the briefing gives each material-plant agrees with the customer's definitions applied to the facts
  plan_matches      the recommended resolution and fallback name only sources the validated plan uses (or lists as further sources)
  unknown_ids       an id or plant the question names that is not in the data is stated as not in the data
  unrun_sections    a case has no section without evidence behind it: the shortfall and why come from the scan's facts or an assessment, the resolution only from a checked plan
  absence_claims    "not in the data" (or "not available") is written only when a tool result says so; not retrieved is not absent
Nothing here reads the question to decide what it is about: the question is only searched for exact id tokens.
"""
import re

ID = re.compile(r"\b(?:MP|V|PDOC|MREQ|EVT|PR|MAT)-[0-9]+(?:-[0-9]+)*\b")
DATETIME = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?Z?)?\b")
TIME = re.compile(r"(?<![\d:])\d{2}:\d{2}(?::\d{2})?(?![\d:])")
NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(%?)")
LIST_MARKER = re.compile(r"^(\s*(?:[-*]\s+)?)\d+[.)]\s", re.M)
ENUM_LABEL = re.compile(r"^(\s*[-*]\s+(?:Step|Source|Option|Plan))\s+\d{1,2}\b", re.M)       # "- Source 2, alternate supplier ...": a label, not a figure
CODE = re.compile(r"\b(?:S[1-3]|Q[1-5]|BR-\d{2}|P[1-7]|A(?:[1-9]|1\d|2[0-5]))\b")
SOURCE_ID = re.compile(r"\b(?:MP|V)-[0-9]+(?:-[0-9]+)*\b")
PLANT_REFERENCE = re.compile(r"\bplants?\s+(\d{3,5})\b", re.I)
NOT_IN_DATA = "not in the data"
ABSENCE = re.compile(r"\bnot (?:in the data|available|recorded|stated|provided)\b", re.I)
HEADLINE = "Headline"
CASE_SECTIONS = ["Shortfall", "Why it happened", "Recommended resolution", "Fallback", "Ruled out", "Evidence"]
ASSESSMENT_SECTIONS = ("Shortfall", "Why it happened")          # present when the risk of the case was assessed
PLAN_SECTIONS = ("Recommended resolution", "Fallback", "Ruled out")   # present when a resolution was planned


def sections_for(assessed, planned):
    """The sections a case's briefing needs, in order: those for the tools that ran, and always the evidence."""
    return [n for n in CASE_SECTIONS if n == "Evidence" or (assessed and n in ASSESSMENT_SECTIONS) or (planned and n in PLAN_SECTIONS)]


def _mask(text):
    """Remove ids, dates and times, so their digits are not read as quantities."""
    for pattern in (ID, DATETIME, TIME):
        text = pattern.sub(" ", text)
    return text


def numbers_in(text):
    """[(value, is_percent)] for the quantities written in the text, ignoring list markers, ids, dates and times."""
    text = ENUM_LABEL.sub(r"\1", LIST_MARKER.sub(r"\1", text))
    found = []
    for whole, fraction, percent in NUMBER.findall(_mask(text)):
        found.append((round(float(whole.replace(",", "") + (fraction or "")), 6), percent == "%"))
    return found


def _strings(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, str):
        yield value


def _numbers(value):
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        yield round(float(value), 6)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _numbers(v)
    elif isinstance(value, list):
        for v in value:
            yield from _numbers(v)


class Evidence:
    """Everything the tools returned (and the question), as the sets a briefing may draw on."""

    def __init__(self, results, question=""):
        texts = [s for r in results for s in _strings(r)] + [question]
        blob = "\n".join(texts)
        self.ids = set(ID.findall(blob))
        self.dates = {d for d in DATETIME.findall(blob)} | {d[:10] for d in DATETIME.findall(blob)}
        self.times = set(TIME.findall(blob)) | {t[:5] for t in TIME.findall(blob)}
        numbers = {n for r in results for n in _numbers(r)}
        numbers |= {abs(n) for n in numbers}                    # a signed value (slack -23, balance -60) is written as a magnitude in words ("23 days late")
        for text in texts:
            numbers.update(v for v, _ in numbers_in(text))
        self.numbers = numbers
        self.states_absence = NOT_IN_DATA in blob.lower()      # a tool result said plainly that something is not in the data

    def has_number(self, value, percent):
        if value in self.numbers:
            return True
        return percent and round(value / 100, 6) in self.numbers


def unknown_references(question, data):
    """Ids and plants the question names that the data does not hold, in the order they are written."""
    known = data.all_ids()
    found = []
    for match in re.finditer(r"%s|%s" % (ID.pattern, PLANT_REFERENCE.pattern), question or "", re.I):
        text = match.group(0)
        if ID.fullmatch(text.upper()):          # an id typed in lower case is the same id
            token = shown = text.upper()
        else:
            token = PLANT_REFERENCE.fullmatch(text).group(1)
            shown = "plant %s" % token
        if token not in known and shown not in found:
            found.append(shown)
    return found


def verify(markdown, state, data):
    """Check the briefing text against the run. Returns {"ok", "failures": [{"invariant", "detail"}], "checked": [names]}."""
    results = [s["result"] for s in state["steps"] if "result" in s]
    evidence = Evidence(results, state["question"])
    failures = []

    def fail(invariant, detail):
        failures.append({"invariant": invariant, "detail": detail})

    for token in sorted(set(ID.findall(markdown)) - evidence.ids):
        fail("grounded_ids", "%s is not in any tool result" % token)
    for token in sorted(set(DATETIME.findall(markdown))):
        if token not in evidence.dates and token[:10] not in evidence.dates:
            fail("grounded_dates", "%s is not in any tool result" % token)
    for token in sorted(set(TIME.findall(markdown)) - evidence.times):
        fail("grounded_dates", "the time %s is not in any tool result" % token)
    reported = set()
    for value, percent in numbers_in(markdown):
        if not evidence.has_number(value, percent) and (value, percent) not in reported:
            reported.add((value, percent))
            fail("grounded_numbers", "%s%s is not in any tool result" % ("%g" % value, "%" if percent else ""))
    code = CODE.search(_mask(markdown))
    if code:
        fail("no_codes", "the internal code %s appears in the text" % code.group(0))

    if not re.search(r"^#{1,3}\s+%s\b" % re.escape(HEADLINE), markdown, re.I | re.M):
        fail("headline", "the briefing has no '%s' heading" % HEADLINE)

    scan = state["scan"]
    open_cases = [c["material_plant_id"] for c in scan["cases"]] if scan else []
    for mp in open_cases:
        if mp not in markdown:
            fail("open_cases", "the open case %s is not in the briefing" % mp)
    for mp in open_cases:
        assessed, planned = state["assessments"].get(mp), state["plans"].get(mp)
        block = _block(markdown, mp)
        if block is not None:
            supported = set(sections_for(assessed, planned)) | (set(ASSESSMENT_SECTIONS) if scan and scan.get("facts") else set())
            for name in CASE_SECTIONS:
                if name not in supported and _sub(block, name) is not None:
                    fail("unrun_sections", "%s has a '%s' section but no tool result supports it" % (mp, name))
        if assessed is None and planned is None:
            continue
        if block is None:
            fail("case_sections", "%s was investigated but has no section of its own" % mp)
            continue
        for name in sections_for(assessed, planned):
            if _sub(block, name) is None:
                fail("case_sections", "%s has no '%s' section" % (mp, name))
        for heading, plan in (("Recommended resolution", (planned or {}).get("plan")), ("Fallback", (planned or {}).get("fallback"))):
            lines = _sub(block, heading) or []
            for step in (plan or {}).get("steps", []):
                if not any(_names_source(line, step) for line in lines):
                    fail("plan_sources", "%s: %s in '%s' is not next to its quantity%s" % (
                        mp, step["source_id"], heading, " and arrival date" if step["option"] == "alternate_supplier" else ""))

    for message in _verdict_problems(markdown, scan):
        fail("verdicts", message)

    for mp in open_cases:
        planned = state["plans"].get(mp)
        block = _block(markdown, mp)
        if not planned or block is None:
            continue
        sources = _plan_sources(mp, planned)
        for heading in ("Recommended resolution", "Fallback"):
            for token in sorted(set(SOURCE_ID.findall("\n".join(_sub(block, heading) or []))) - sources):
                fail("plan_matches", "%s: '%s' names %s, which the checked plan does not use" % (mp, heading, token))

    unknown = unknown_references(state["question"], data)
    if not evidence.states_absence:
        for line in markdown.splitlines():
            claim = ABSENCE.search(line)
            if claim and not any(token.lower() in line.lower() for token in unknown):      # the data layer itself says these ids do not exist
                fail("absence_claims", "'%s' is written but no tool result says anything is not in the data; what was not retrieved is not absent" % claim.group(0))
                break
    for token in unknown:
        if not any(token.lower() in line.lower() and NOT_IN_DATA in line.lower() for line in markdown.splitlines()):
            fail("unknown_ids", "%s is named in the question but the briefing does not say it is %s" % (token, NOT_IN_DATA))
    return {"ok": not failures, "failures": failures, "checked": CHECKED}


# What each check is called to a person reading a note or the page (the internal names stay in the code and in the repair message).
PLAIN_NAME = {"grounded_ids": "ids found in the tool results", "grounded_dates": "dates found in the tool results",
              "grounded_numbers": "figures found in the tool results", "no_codes": "no internal codes in the text",
              "headline": "a headline", "open_cases": "every open case covered", "case_sections": "each case's required sections",
              "plan_sources": "every recommended source with its quantity", "unknown_ids": "unknown ids reported as not in the data",
              "unrun_sections": "no section without evidence behind it", "plan_matches": "recommendation matches the checked plan", "verdicts": "severity matches the customer's definitions", "absence_claims": "nothing called absent unless a tool said so"}

CHECKED = ["grounded_ids", "grounded_dates", "grounded_numbers", "no_codes", "headline", "open_cases", "case_sections", "plan_sources", "plan_matches", "verdicts", "unknown_ids", "unrun_sections", "absence_claims"]


SEVERITY_IN_HEADING = re.compile(r"^##\s+(\S+?):.*\((critical|watch|quiet)\)\s*$", re.I)


def _verdict_problems(markdown, scan):
    """Where the briefing's call on a material-plant disagrees with the customer's definitions applied to the facts.

    The model decides from the facts which material-plants need action and how severe each is; the code applies the same definitions
    and rejects a call that contradicts them: a severity that is not the one the facts give, a case raised for a material-plant with no
    signal, or an open case listed as healthy. The scan holds both lists."""
    if not scan:
        return []
    severity = {c["material_plant_id"]: c["severity"] for c in scan["cases"]}
    quiet = {q["material_plant_id"] for q in scan["quiet"]}
    problems, lines = [], markdown.splitlines()
    for line in lines:
        found = SEVERITY_IN_HEADING.match(line)
        if not found:
            continue
        mp, said = found.group(1), found.group(2).lower()
        if mp in quiet:
            problems.append("%s has a case section labelled %s, but the facts show no signal (committed demand is covered and nothing else applies), so it belongs under Healthy material-plants" % (mp, said))
        elif mp in severity and said != severity[mp]:
            problems.append("%s is called %s but the customer's definition gives %s for these facts" % (mp, said, severity[mp]))
    healthy = _block_after(lines, "Healthy material-plants")
    for mp in sorted(severity):
        if any(re.match(r"^\s*[-*]\s+\W*%s\b" % re.escape(mp), line) for line in healthy):
            problems.append("%s is listed as healthy but the facts show a case (%s)" % (mp, severity[mp]))
    return problems


def _block_after(lines, heading):
    start = next((i for i, l in enumerate(lines) if re.match(r"^##\s+%s\b" % re.escape(heading), l, re.I)), None)
    if start is None:
        return []
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^##\s+", lines[i])), len(lines))
    return lines[start + 1:end]


def _plan_sources(mp, planned):
    """Every source a recommendation may name: the checked plan's and fallback's, the sources it lists as further options, the incumbent, the case itself."""
    allowed = {mp}
    for outcome in (planned.get("plan"), planned.get("fallback")):
        if outcome:
            allowed |= {s["source_id"] for s in outcome["steps"]}
            allowed |= {x["source_id"] for k in ("transfers", "suppliers") for x in outcome["further_sources"][k]}
    allowed |= {i["source_id"] for i in planned.get("last_resort_incumbent") or []}
    return allowed


def _block(markdown, mp):
    """The lines of the level-two section whose heading names this material-plant."""
    lines = markdown.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^##\s+", l) and mp in l), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^##\s+", lines[i])), len(lines))
    return lines[start + 1:end]


def _sub(block, name):
    """The lines of the level-three section with this name inside a case block, or None when it is missing."""
    start = next((i for i, l in enumerate(block) if re.match(r"^###\s+", l) and name.lower() in l.lower()), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(block)) if re.match(r"^###\s+", block[i])), len(block))
    return block[start + 1:end]


def _names_source(line, step):
    """The line names the source with its quantity in one sentence (and, for a supplier, its arrival date somewhere on the line)."""
    sentences = re.split(r"(?<=[.!?])\s+", line)
    if not any(step["source_id"] in sentence and any(value == float(step["quantity"]) for value, _ in numbers_in(sentence))
               for sentence in sentences):
        return False
    return step["option"] != "alternate_supplier" or step["expected_arrival"] in line

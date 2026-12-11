# Procurement risk briefing

## Headline
Yes. Plant 1010 has one critical case, Bearing Housing, Cast (MP-1010-8891, Frankfurt Assembly). High-priority requirements MREQ-7001 and MREQ-7002 are short by up to 200 EA from 2026-09-16 to 2026-09-25 because delivery PDOC-4500001234-10 from V-2001 Rheinmetall Components GmbH moved from 2026-09-11 to 2026-09-25 (event EVT-0006). Drive Shaft, Forged (MP-1010-8892) is quiet.

## MP-1010-8891: Bearing Housing, Cast at plant 1010 (critical)

### Shortfall
- Committed demand is uncovered from 2026-09-16, 12 days after the as-of date of 2026-09-04, and stays uncovered until 2026-09-25. The shortage peaks at up to 200 EA on 2026-09-18.
- Uncovered requirements, both High priority: MREQ-7001 (60 EA uncovered of 180 EA, due 2026-09-16) and MREQ-7002 (140 EA uncovered of 140 EA, due 2026-09-18).
- Projected balance, in order: start 120 EA on 2026-09-04; 2026-09-16 MREQ-7001 −180, balance −60; 2026-09-18 MREQ-7002 −140, balance −200; 2026-09-25 PDOC-4500001234-10 +400, balance 200.
- Stock is already below safety stock. On hand is 120 EA against a safety stock of 150 EA, so the gap existed on the as-of date before the slip. At the lowest balance the gap to safety stock is 350 EA.
- MREQ-7003 (60 EA, due 2026-09-30) is forecast demand. It is shown but not counted and does not justify spend.

### Why it happened
- Event EVT-0006 (2026-09-01) moved line PDOC-4500001234-10 from V-2001 later by 14 days, from 2026-09-11 to 2026-09-25. The stated reason is "Vendor capacity constraint".
- With the old date of 2026-09-11, the lowest balance would have been 120 EA on 2026-09-04 and there would have been no shortfall. The later date creates the 200 EA peak.
- V-2001 has an on-time delivery rate of 72%, below the 90% bar. The 400 EA open on this line is the only inbound supply for this material-plant. Without it the shortfall would start on 2026-09-16 and never return above zero.

### Evidence
EVT-0006, MP-1010-8891, MREQ-7001, MREQ-7002, MREQ-7003, PDOC-4500001234-10, V-2001

## Also needs attention
None.

## Assumptions
- "Near-term" demand is not defined (owner: Materials Planning Lead). The briefing counts every dated demand and inbound line, so both uncovered requirements are included.
- The projection consumes stock in due-date order (owner: Materials Planning Lead). Both uncovered requirements are High priority, so this does not change the verdict here.
- Severity is set by priority, not by the "near-term" wording (owner: Procurement Operations Manager). Because High-priority requirements are uncovered, the case is critical.
- The reliability bar is read as strictly above 90% is reliable (owner: Materials Planning Lead). V-2001 at 72% is below the bar under either reading, so this does not change the result.

## Healthy material-plants
- MP-1010-8892 (Drive Shaft, Forged, plant 1010): on hand 540 EA against a safety stock of 120 EA, with a lowest projected balance of 340 EA on 2026-09-20. Its one committed requirement is covered, so there is no shortfall. Evidence: MP-1010-8892, MREQ-7020, MREQ-7023, PDOC-4500001250-10.

## How this was produced

Mode: live: claude-haiku-5-5. Narrator: model. Briefing check: passed all 13 checks.

Context: the planner was given glossary.md, business_rules.yaml, risk_signals.yaml, agent_guide.md; the writer was given briefing_guide.md; fetched by topic during the run: risk_signals.yaml, glossary.md, briefing_guide.md, business_rules.yaml.

Budget: 4 of 10 tool steps used. Tokens, planner: 129526 in, 1106 out; writer: 19766 in, 4311 out. Ended by: model finished.

The 13 checks prove that figures, dates and ids exist in the tool results; they do not judge how a sentence reads.

### Steps

1. scan_plants() (model). Model asked: Start with the scan to find which material-plants at plant 1010 are open cases and what their facts are. Code answered: checked 5 material-plants: 1 open, 4 quiet.
2. assess_risk('MP-1010-8891') (model). Model asked: Get the line-by-line committed projection, the uncovered window and the moved line's detail for the critical case at plant 1010. Code answered: MP-1010-8891: critical, committed demand 200 EA short.
3. get_business_context('watch versus critical severity') (model). Model asked: Confirm the severity definition before grading the plant 1010 case. Code answered: 3 context file(s): Signals, quiet conditions and detection parameters, Glossary and how the quantities aggregate, How to write the briefing from the evidence.
4. get_business_context('not in the data') (model). Model asked: Check how to treat unknown items such as transfer lead time before writing the answer about plant 1010. Code answered: 3 context file(s): How to write the briefing from the evidence, The customer's rules, with the interview quotes, Glossary and how the quantities aggregate.
5. Model stopped: enough evidence (model). It said: Plant 1010 has evidence for a critical case at MP-1010-8891 and a quiet case at MP-1010-8892, so I have what I need.
6. Model wrote the briefing (model). From: the tool results above.
7. Code checked the briefing (code). Figures, dates, ids, sections: all 13 checks passed.

# Procurement risk briefing

## Headline
Critical: MP-1010-8891 (Bearing Housing, Cast at Frankfurt Assembly, plant 1010) has a peak shortfall of up to 200 EA from 2026-09-16 that leaves High-priority MREQ-7001 and MREQ-7002 uncovered. It comes from PDOC-4500001234-10 moving from 2026-09-11 to 2026-09-25 (EVT-0006). Cover it with 160 EA transferred from MP-1020-8891 (must arrive by 2026-09-16) and 40 EA from V-2002 (expected 2026-09-13).

## MP-1010-8891: Bearing Housing, Cast at Frankfurt Assembly (critical)

### Shortfall
- Up to 200 EA short, peaking on 2026-09-18, from 2026-09-16 until 2026-09-25 (9 days).
- Uncovered committed demand:
  - MREQ-7001, High priority, due 2026-09-16: 60 EA uncovered of 180 EA.
  - MREQ-7002, High priority, due 2026-09-18: 140 EA uncovered of 140 EA.
- Projection (start 120 EA on hand): 2026-09-16 MREQ-7001 −180 → −60; 2026-09-18 MREQ-7002 −140 → −200; 2026-09-25 PDOC-4500001234-10 +400 → 200.
- Lowest balance −200 on 2026-09-18, which is 350 EA below the safety stock of 150 EA. Stock has been below safety stock since 2026-09-04.
- Forecast MREQ-7003 (60 EA, 2026-09-30) is not counted.

### Why it happened
- Event EVT-0006 (2026-09-01T07:45:00Z) moved line PDOC-4500001234-10 from V-2001 Rheinmetall Components GmbH from 2026-09-11 to 2026-09-25, 14 days later. Stated reason: "Vendor capacity constraint".
- With the old date, the lowest balance was 120 on 2026-09-04 and there was no shortfall. The later date creates the shortfall.
- V-2001's on-time delivery rate is 72%, below the 90% bar. This line is the only open inbound line for this material-plant. Without it, the shortage would never return above zero.

### Recommended resolution
The need is 200 EA, which must arrive by 2026-09-16. The plan follows the customer's order (transfer first, then an approved alternate supplier) with no departure.
- Transfer: 160 EA from MP-1020-8891 (Leipzig Distribution), which must arrive by 2026-09-16. The sender's spare stock is 160 EA: its lowest balance is 220 on 2026-09-28, less its safety stock of 60 EA, with its forecast counted.
- Supplier: 40 EA from V-2002 (Bavaria Precision Parts AG), expected arrival 2026-09-13 (as-of date 2026-09-04 plus 9 days). On-time rate 94%, quality rating A.
- Balance after plan: the lowest balance is 0 on 2026-09-18. Safety stock is not held. It is held again from 2026-09-25. Holding it would need a further 150 EA. The only further source in the data is V-2002, which is already in the plan.
- The plan relies on items not in the data: the transfer lead time, and the capacity of V-2002. The transfer cost and the V-2002 price premium are also not in the data.

### Fallback
Supplier V-2002 alone, for 200 EA, expected 2026-09-13. It covers MREQ-7001 (60 EA) and MREQ-7002 (140 EA) and replaces the MP-1020-8891 transfer. It does not depend on the transfer lead time, but it relies on V-2002 capacity, which is not in the data. The lowest balance is again 0 on 2026-09-18, and safety stock is not held.

### Ruled out
- V-2001 Rheinmetall Components GmbH: it is the vendor whose delivery moved. Its on-time rate of 72% is not above the 90% bar. It would arrive on 2026-09-25, 9 days after the first uncovered date of 2026-09-16. It remains a last resort only. The data does not say whether it can offer an earlier date, and it is not needed.
- V-2003 Adriatic Castings d.o.o.: its on-time rate of 81% is not above the 90% bar, and its quality rating is B, not A. It would arrive on 2026-10-09, 23 days after the first uncovered date.

### Evidence
EVT-0006, MP-1010-8891, MP-1020-8891, MREQ-7001, MREQ-7002, MREQ-7003, PDOC-4500001234-10, V-2001, V-2002, V-2003

## Assumptions
- Transfer lead time between plants is not in the data, so it is unknown whether MP-1020-8891's 160 EA arrives by 2026-09-16. Owner: Materials Planning Lead.
- The capacity of V-2002 is not in the data. It is assumed able to supply 40 EA in the plan, or 200 EA in the fallback. Owner: Procurement Operations Manager.
- Sender spare stock counts the sender's own forecast demand and does not count its own inbound lines. Owner: Materials Planning Lead.
- The transfer cost and the V-2002 price premium are not in the data, so cost is not compared. Owner: Procurement Operations Manager.
- The plan covers the peak shortfall only. Holding the 150 EA safety stock is shown as a further quantity, not as part of the need. Owner: Materials Planning Lead.
- Unreliable vendors are read as those at or below 90% on-time, so V-2001 and V-2003 are not trusted on the critical path. Owner: Procurement Operations Manager.
- "Near-term" demand is not defined, so every dated demand is considered. Owner: Materials Planning Lead.

## Healthy material-plants
- MP-1010-8892 (Drive Shaft, Forged, Frankfurt Assembly): on hand 540 EA against safety stock 120 EA, lowest projected balance 340 on 2026-09-20, no committed shortfall. Evidence: MP-1010-8892, MREQ-7020, MREQ-7023, PDOC-4500001250-10.
- MP-1020-7400 (Hydraulic Seal Kit, Leipzig Distribution): on hand 900 EA against safety stock 200 EA, lowest projected balance 900 on 2026-09-04, no committed shortfall. Its open line from V-2005 (88%, below the bar) is not needed to cover demand. Evidence: MP-1020-7400, MREQ-7022, PDOC-4500001255-10.
- MP-1020-8891 (Bearing Housing, Cast, Leipzig Distribution): on hand 260 EA against safety stock 60 EA, lowest projected balance 260 on 2026-09-04, no committed shortfall. Its open line from V-2001 is not needed to cover demand. Evidence: MP-1020-8891, MREQ-7010, PDOC-4500001240-10.
- MP-1030-8892 (Drive Shaft, Forged, Munich Assembly): on hand 300 EA against safety stock 100 EA, lowest projected balance 180 on 2026-09-22, no committed shortfall. Evidence: MP-1030-8892, MREQ-7021.

## How this was produced

Mode: live: claude-haiku-5-5. Narrator: model. Briefing check: passed all 13 checks.

Context: the planner was given glossary.md, business_rules.yaml, risk_signals.yaml, agent_guide.md; the writer was given briefing_guide.md; fetched by topic during the run: nothing.

Budget: 5 of 10 tool steps used. Tokens, planner: 101788 in, 4291 out; writer: 16829 in, 7935 out. Ended by: model finished.

The 13 checks prove that figures, dates and ids exist in the tool results; they do not judge how a sentence reads.

### Steps

1. assess_risk('MP-1010-8891') (model). Model asked: Look up the named material-plant to get its shortfall, projection, moved dates and open lines before deciding on options. Code answered: MP-1010-8891: critical, committed demand 200 EA short.
2. scan_plants() (model). Model asked: Check where this material-plant sits among all open cases and whether any other case shares its material or vendors. Code answered: checked 5 material-plants: 1 open, 4 quiet.
3. find_options('MP-1010-8891', 'transfers') (model). Model asked: Find what the other plant holding the same material can spare above its safety stock, the first source in the customer's order. Code answered: MP-1010-8891 transfers: 1 eligible, 0 ruled out.
4. find_options('MP-1010-8891', 'suppliers') (model). Model asked: Find approved suppliers for this material-plant, their on-time rate, quality tier and arrival, to choose a reliable top-up and a fallback. Code answered: MP-1010-8891 suppliers: 1 eligible, 2 ruled out.
5. check_plan('MP-1010-8891', [{'source_id': 'MP-1020-8891', 'quantity': 160}, {'source_id': 'V-2002', 'quantity': 40}], [{'source_id': 'V-2002', 'quantity': 200}]) (model). Model asked: Cover the 200-unit peak shortfall: transfer the full 160 spare from Leipzig first (customer's order), then top up 40 from the approved reliable supplier arriving before 2026-09-16; fallback uses the supplier alone for the full 200. Code answered: MP-1010-8891: plan secures 200 of 200 EA, follows the stated order. Scores (the weighting is a proposal, not given by the customer; the customer's order decides between kinds): MP-1020-8891 0.82 (preference 1, coverage 0.8, reliability 1, time slack 0.5, cost 0.5); V-2002 0.73 (preference 0.67, coverage 1, reliability 0.94, time slack 0.25, cost 0.5). Weights: preference 0.3, coverage 0.25, reliability 0.2, time slack 0.15, cost 0.1.
6. Model stopped: enough evidence (model). It said: **Verdict: MP-1010-8891 (Bearing Housing, Cast, Frankfurt Assembly) is at risk, with critical severity.** Committed demand will go uncovered, and both uncovered requirements are High priority. Spending is justified. **How short and when** - Peak shortfall: 200 EA on 2026-09-18. - First shortage: 20.
7. Model wrote the briefing (model). From: the tool results above.
8. Code checked the briefing (code). Figures, dates, ids, sections: all 13 checks passed.

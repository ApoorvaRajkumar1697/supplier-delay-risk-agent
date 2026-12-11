# Procurement risk briefing

As of 2026-09-04. Question: Is plant 1010 at risk, and why?

## Headline

MP-1010-8891 (Bearing Housing, Cast, MAT-8891 at Frankfurt Assembly) is critical: committed demand is 200 EA short, first short on 2026-09-16. Checked 5 material-plants as of 2026-09-04: 1 open, 4 quiet.

## MP-1010-8891: Bearing Housing, Cast at Frankfurt Assembly (critical)

### Shortfall

Peak shortfall: 200 EA on 2026-09-18. Working: peak shortfall 200 = 0 - (-200), the lowest balance.
First short on 2026-09-16, 12 days after the as-of date.
Short from 2026-09-16 until it is back above zero on 2026-09-25 (9 days).
Committed demand left uncovered, highest priority first:
- MREQ-7001: 60 of 180 EA uncovered, High priority, due 2026-09-16.
- MREQ-7002: 140 of 140 EA uncovered, High priority, due 2026-09-18.
Safety stock is 150 EA and the lowest projected balance is -200 EA. Working: safety stock 150 - lowest balance -200 = 350 (never below 0).

### Why it happened

Rheinmetall Components GmbH (V-2001) moved the confirmed delivery date of PDOC-4500001234-10 from 2026-09-11 to 2026-09-25, 14 days later. Event EVT-0006, recorded 2026-09-01T07:45:00Z. Reason given: "Vendor capacity constraint".
With the old date 2026-09-11 the lowest projected balance would have been 120 EA. Working: lowest balance 120 on 2026-09-04 = on hand 120.
Stock is projected 350 EA below its safety stock of 150 EA. It was already below the safety stock on the as-of date. With the old date the gap would have been 30 EA.
Rheinmetall Components GmbH (V-2001) delivers on time 72% of the time, at or below the 90% reliability bar, and its open line PDOC-4500001234-10 (400 EA, due 2026-09-25) is what ends the shortfall: without it 200 EA would still be short at the end of the horizon, with it 0.

### Evidence

Records behind these figures: EVT-0006, MP-1010-8891, MREQ-7001, MREQ-7002, MREQ-7003, PDOC-4500001234-10, V-2001.

## Assumptions

- Open, Materials Planning Lead can answer: "Near-term" demand is not defined. Until then: Every dated demand and inbound line in the data is considered.
- Open, Procurement Operations Manager can answer: The interview describes the critical-path concern as "a vendor who misses half their dates", a colloquial extreme, and gives a bar only for a reliable supplier. Until then: The same bar is used for both, so a vendor not reliable enough to use as an alternate is also not trusted on the critical path.
- Open, Materials Planning Lead can answer: The projection consumes stock in due-date order, because a balance is date-based. Until then: The projection stays date-based.
- Open, Procurement Operations Manager can answer: The interview says "near-term committed demand"; its requirement notes say "near-term high-priority demand". Until then: Critical when any High-priority committed requirement is uncovered, in whole or part; spend is justified.
- Applied: Stock from an inbound line is usable on its confirmed delivery date.
- Applied: Forecast demand never raises a signal and is shown but not counted.
- Applied: On-hand stock is as of the as-of date, and no stock moves other than the inbound lines and demands in the data.

## Healthy material-plants

- MP-1010-8892 (Frankfurt Assembly, Drive Shaft, Forged) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. The inbound lines are already received. Nothing is awaited, so no delivery date can put the material-plant at risk. Lowest projected balance 340 EA against a safety stock of 120 EA. Working: lowest balance 340 on 2026-09-20 = on hand 540 - demand 200 (MREQ-7020 200).
- MP-1020-7400 (Leipzig Distribution, Hydraulic Seal Kit) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. The only demand that would pull stock down is forecast demand. It is shown but not counted. An open line from an unreliable vendor exists, but the material-plant does not depend on it. It is seen and not raised. Lowest projected balance 900 EA against a safety stock of 200 EA. Working: lowest balance 900 on 2026-09-04 = on hand 900.
- MP-1020-8891 (Leipzig Distribution, Bearing Housing, Cast) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. The only demand that would pull stock down is forecast demand. It is shown but not counted. An open line from an unreliable vendor exists, but the material-plant does not depend on it. It is seen and not raised. Lowest projected balance 260 EA against a safety stock of 60 EA. Working: lowest balance 260 on 2026-09-04 = on hand 260.
- MP-1030-8892 (Munich Assembly, Drive Shaft, Forged) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. Lowest projected balance 180 EA against a safety stock of 100 EA. Working: lowest balance 180 on 2026-09-22 = on hand 300 - demand 120 (MREQ-7021 120).

## How this was produced

Mode: offline: no model chose the steps. Narrator: template. Briefing check: passed all 13 checks.

Budget: 2 of 10 tool steps used; no model was called. Ended by: matcher (offline).

The 13 checks prove that figures, dates and ids exist in the tool results; they do not judge how a sentence reads.

### Steps

1. scan_plants() (code). Code ran it first: no model is set, so the run starts by checking all material-plants. Code answered: checked 5 material-plants: 1 open, 4 quiet.
2. assess_risk('MP-1010-8891') (offline matcher). Matcher asked: the question names this material-plant or its plant. Code answered: MP-1010-8891: critical, committed demand 200 EA short.
3. Template wrote the briefing (code). From: the tool results above; no model wrote the wording.
4. Code checked the briefing (code). Figures, dates, ids, sections: all 13 checks passed.

### Notes

- No model key is set, so no model read the question. A simple matcher recognised a question about plant 1010 and ran only the tools for it. The check of every material-plant still ran.

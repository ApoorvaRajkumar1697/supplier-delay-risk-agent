# Procurement risk briefing

As of 2026-09-04. Question: What should we do about MP-1010-8891?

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

### Recommended resolution

Need: 200 EA to cover the committed shortfall by 2026-09-16. Working: peak shortfall 200 = 0 - (-200), the lowest balance.
1. Transfer 160 EA from MP-1020-8891 (Leipzig Distribution). It must arrive by 2026-09-16, 12 days after the as-of date; the transfer lead time is not in the data. The sending plant can spare 160 EA above its own safety stock; that would be 200 EA if its own forecast were ignored. Working: lowest balance 220 on 2026-09-28 - safety stock 60 = 160 spare (never below 0).
2. Order 40 EA from V-2002 (Bavaria Precision Parts AG). Expected arrival 2026-09-13, 3 days before it is needed; on-time rate 94%, quality A; price premium and capacity are not in the data. Working: as-of date 2026-09-04 + 9 days lead time = 2026-09-13.
The plan secures 200 of the 200 EA needed.
The units go to the most urgent requirement first: MREQ-7001 60 EA, MREQ-7002 140 EA.
After the plan the lowest projected balance is 0 EA on 2026-09-18. Working: lowest balance 0 on 2026-09-18 = on hand 120 + inbound 200 (V-2002, MP-1020-8891) - demand 320 (MREQ-7001 180, MREQ-7002 140).
Safety stock of 150 EA is not held at the lowest point; 150 EA more would hold it. Stock is back at or above the safety stock from 2026-09-25. Working: safety stock 150 - lowest balance 0 = 150 (never below 0).
Sources that could supply it: V-2002 (Bavaria Precision Parts AG).
This plan relies on transfer lead time, which is not in the data.
This plan relies on supplier capacity, which is not in the data.
Scores (the weighting is a proposal, not given by the customer; the customer's order decides between kinds): MP-1020-8891 0.82 (preference 1, coverage 0.8, reliability 1, time slack 0.5, cost 0.5); V-2002 0.73 (preference 0.67, coverage 1, reliability 0.94, time slack 0.25, cost 0.5). Weights: preference 0.3, coverage 0.25, reliability 0.2, time slack 0.15, cost 0.1.

### Fallback

If MP-1020-8891 fails:
1. Order 200 EA from V-2002 (Bavaria Precision Parts AG). Expected arrival 2026-09-13, 3 days before it is needed; on-time rate 94%, quality A; price premium and capacity are not in the data. Working: as-of date 2026-09-04 + 9 days lead time = 2026-09-13.
The fallback secures 200 of the 200 EA needed.
After the plan the lowest projected balance is 0 EA on 2026-09-18. Working: lowest balance 0 on 2026-09-18 = on hand 120 + inbound 200 (V-2002) - demand 320 (MREQ-7001 180, MREQ-7002 140).
Safety stock of 150 EA is not held at the lowest point; 150 EA more would hold it. Stock is back at or above the safety stock from 2026-09-25. Working: safety stock 150 - lowest balance 0 = 150 (never below 0).
This plan relies on supplier capacity, which is not in the data.

### Ruled out

- V-2001 (Rheinmetall Components GmbH): it is the vendor whose delivery moved; its on-time rate 72% is not above the 90% bar; it would arrive on 2026-09-25, after the first uncovered date 2026-09-16.
- V-2003 (Adriatic Castings d.o.o.): its on-time rate 81% is not above the 90% bar; its quality rating B is not A; it would arrive on 2026-10-09, after the first uncovered date 2026-09-16.
- Asking Rheinmetall Components GmbH (V-2001) for an earlier date is a last resort: an earlier date is not in the data; it is not needed because the plan covers the need.

### Evidence

Records behind these figures: EVT-0006, MP-1010-8891, MP-1020-8891, MREQ-7001, MREQ-7002, MREQ-7003, PDOC-4500001234-10, V-2001, V-2002.

## Assumptions

- Open, Materials Planning Lead can answer: "Near-term" demand is not defined. Until then: Every dated demand and inbound line in the data is considered.
- Open, Procurement Operations Manager can answer: The interview describes the critical-path concern as "a vendor who misses half their dates", a colloquial extreme, and gives a bar only for a reliable supplier. Until then: The same bar is used for both, so a vendor not reliable enough to use as an alternate is also not trusted on the critical path.
- Open, Materials Planning Lead can answer: The projection consumes stock in due-date order, because a balance is date-based. Until then: The projection stays date-based.
- Open, Procurement Operations Manager can answer: The interview says "near-term committed demand"; its requirement notes say "near-term high-priority demand". Until then: Critical when any High-priority committed requirement is uncovered, in whole or part; spend is justified.
- Open, Materials Planning Lead can answer: Transfer lead time between plants is unknown. Until then: A transfer is planned as available but its arrival is unknown.
- Open, Procurement Operations Manager can answer: Transfer cost is unknown. Until then: Cost is not compared; the cost axis counts as neutral.
- Open, Procurement Operations Manager can answer: The price premium of an alternate supplier is unknown (the interview says a premium is acceptable but gives no amount). Until then: No premium is computed; the price is not compared.
- Open, Procurement Operations Manager can answer: The capacity of an alternate supplier is unknown, so it is assumed able to supply the quantity needed. Until then: An eligible supplier is allocated up to the quantity still needed.
- Open, Materials Planning Lead can answer: A sending plant's spare stock is the lowest point of its own projected balance over the horizon, minus its safety stock, never below zero. Until then: Time-phased, forecast counted, own inbound not counted.
- Open, Procurement Operations Manager can answer: The weights of the option score are a proposal, not given by the customer. Until then: Weights are set with the scorer and shown as a proposal.
- Open, Procurement Operations Manager can answer: Whether the incumbent vendor can offer an earlier date is not in the data. Until then: Reported as not in the data; used only as a last resort.
- Open, Materials Planning Lead can answer: A recommendation covers the peak committed shortfall (target A). Until then: Need is target A.
- Open, Materials Planning Lead can answer: An internal transfer counts as fully reliable (1.0 on the reliability axis of the option score), because it moves stock the company already holds. Until then: Every transfer scores 1.0 on reliability.
- Applied: Stock from an inbound line is usable on its confirmed delivery date.
- Applied: Forecast demand never raises a signal and is shown but not counted.
- Applied: On-hand stock is as of the as-of date, and no stock moves other than the inbound lines and demands in the data.
- Applied: A supplier's expected arrival is the as-of date plus its average lead time (the data has no lead time per order).
- Applied: The preferred order is rough in the interview notes; it is applied as the customer's order and any deviation is stated.
- Applied: A source that cannot arrive on or before the first uncovered date does not count as covering.

## Healthy material-plants

- MP-1010-8892 (Frankfurt Assembly, Drive Shaft, Forged) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. The inbound lines are already received. Nothing is awaited, so no delivery date can put the material-plant at risk. Lowest projected balance 340 EA against a safety stock of 120 EA. Working: lowest balance 340 on 2026-09-20 = on hand 540 - demand 200 (MREQ-7020 200).
- MP-1020-7400 (Leipzig Distribution, Hydraulic Seal Kit) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. The only demand that would pull stock down is forecast demand. It is shown but not counted. An open line from an unreliable vendor exists, but the material-plant does not depend on it. It is seen and not raised. Lowest projected balance 900 EA against a safety stock of 200 EA. Working: lowest balance 900 on 2026-09-04 = on hand 900.
- MP-1020-8891 (Leipzig Distribution, Bearing Housing, Cast) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. The only demand that would pull stock down is forecast demand. It is shown but not counted. An open line from an unreliable vendor exists, but the material-plant does not depend on it. It is seen and not raised. Lowest projected balance 260 EA against a safety stock of 60 EA. Working: lowest balance 260 on 2026-09-04 = on hand 260.
- MP-1030-8892 (Munich Assembly, Drive Shaft, Forged) is quiet. Committed demand is covered on every date and stock stays at or above safety stock. Lowest projected balance 180 EA against a safety stock of 100 EA. Working: lowest balance 180 on 2026-09-22 = on hand 300 - demand 120 (MREQ-7021 120).

## How this was produced

Mode: offline: no model chose the steps. Narrator: template. Briefing check: passed all 13 checks.

Budget: 3 of 10 tool steps used; no model was called. Ended by: matcher (offline).

The 13 checks prove that figures, dates and ids exist in the tool results; they do not judge how a sentence reads.

### Steps

1. scan_plants() (code). Code ran it first: no model is set, so the run starts by checking all material-plants. Code answered: checked 5 material-plants: 1 open, 4 quiet.
2. assess_risk('MP-1010-8891') (offline matcher). Matcher asked: the question names this material-plant or its plant. Code answered: MP-1010-8891: critical, committed demand 200 EA short.
3. plan_resolution('MP-1010-8891') (offline matcher). Matcher asked: the question asks what to do about it. Code answered: MP-1010-8891: need 200 EA, plan with 2 source(s) secures 200. Scores (the weighting is a proposal, not given by the customer; the customer's order decides between kinds): MP-1020-8891 0.82 (preference 1, coverage 0.8, reliability 1, time slack 0.5, cost 0.5); V-2002 0.73 (preference 0.67, coverage 1, reliability 0.94, time slack 0.25, cost 0.5). Weights: preference 0.3, coverage 0.25, reliability 0.2, time slack 0.15, cost 0.1.
4. Template wrote the briefing (code). From: the tool results above; no model wrote the wording.
5. Code checked the briefing (code). Figures, dates, ids, sections: all 13 checks passed.

### Notes

- No model key is set, so no model read the question. A simple matcher recognised a question about MP-1010-8891 asking what to do and ran only the tools for it. The check of every material-plant still ran.

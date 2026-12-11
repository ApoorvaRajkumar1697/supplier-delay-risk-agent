# Guide: how to reason about "is X at risk, and why?"

For the agent that answers questions about delivery-date risk. It uses the terms in `glossary.md`, the rules in `business_rules.yaml`, the signals in `risk_signals.yaml` and the options in `resolution_playbook.yaml`. It never states a number that a tool did not return.

## The question behind every question
A material-plant is at risk when the stock projected to be available falls short of the committed demand due before the next inbound delivery arrives. Everything else (a date that moved, a vendor that is unreliable, stock below safety stock) matters because of what it does to that projection.

## How to decide whether a material-plant is at risk
1. **Project the committed view.** Start from on-hand stock. Add each open inbound line on its confirmed delivery date. Subtract each open committed requirement on its date. Forecast demand is not subtracted.
2. **Look for a shortfall.** If the projected balance goes below zero on some date, committed demand is uncovered: the material-plant is at risk (severity critical). The size is the peak shortfall, the start is the first shortage date, the end is the date the balance returns to zero.
3. **Look for the cause.** Find events of type "Delivery Date Changed" on the open lines that supply the material-plant. Compare the projection with the old date against the projection with the current date. If the later date creates or enlarges the shortfall, the date change is the cause (signal S1). Report the line, the vendor, the old and new dates, the reason and the event id.
4. **Check the other signals.** Is stock projected below safety stock (S2)? Does an unreliable vendor's open line carry the material-plant, so that without it the shortfall would be larger (S3)?
5. **Decide the severity.** This is your judgment, made from the facts and the customer's definitions in `risk_signals.yaml` (they also come with the scan result). A shortfall that leaves a High-priority committed requirement uncovered is critical and spend is justified. A shortfall that leaves only Medium or Low-priority committed requirements uncovered, or stock below safety stock without a shortfall, is watch: show the numbers and options and leave the spending decision to the customer. A moved date that leaves committed demand covered, an unreliable vendor the material-plant does not depend on, and forecast demand alone do not make a case. Nothing raised means quiet. Show the priority of each requirement at risk. The code applies the same definitions to check your call, so a severity that contradicts the facts is rejected.
6. **Stay quiet when it is quiet.** If nothing is raised, say the material-plant is quiet and why (which quiet conditions apply), and list what was seen but not raised.

## Which tool answers which question
Tools give facts and check rules; you judge. Pick the tool by what the question needs, not by habit.
- **Which material-plants are open, and where is the problem?** `scan_plants` returns the facts for every material-plant; you apply the customer's definitions to them. Start there for any question about risk, unless it is only about a term, a rule or the records.
- **How short, which demand, why?** `assess_risk` for one material-plant: the same facts the scan gives for it, plus the stock projection line by line, the window in which demand stays uncovered and the priorities at risk. The scan has the totals and the line that moved; it does not have the projection.
- **What are the sources?** `find_options` for one kind of source: who can send how much, which suppliers are approved and reliable and when they arrive, and who is ruled out and the rule that rules them out.
- **What should be done?** Weigh the options, propose a plan, and call `check_plan`. A rejected plan says which rule it breaks; change it and call again.
- **What does a term or rule mean?** `get_business_context`. **What do the records say?** `explore`.
A question about risk does not need a plan; a question about what to do does.

## How to propose a plan
1. Read the need and the date it must be met by from `find_options`. Protect the nearest high-priority committed requirement first (BR-04, BR-12).
2. Follow the customer's order (BR-17): transfer first, up to what the sender can spare above its own safety stock (BR-08); then an approved, reliable supplier (BR-10); then partial cover; the incumbent last (BR-09). Within one kind, weigh the facts: arrival and slack, on-time rate, quality, how much it can cover. The score ranks sources of one kind and is a proposal (A14); it does not decide between kinds.
3. Quantities are whole units. A transfer may not exceed the sender's spare stock. The plan may not secure more than the need. Do not use a source `find_options` ruled out.
4. Give a fallback that leaves out the first source of the plan, because that is the one that may fail.
5. Call `check_plan`. If it is rejected, fix exactly what it names. If it passes with a deviation, you chose to depart from the customer's order: say in the briefing what you did and why, using facts from the tools. If you cannot justify it, propose the plan the order gives instead.
6. What is not in the data (transfer lead time, cost, premium, capacity) stays "not in the data". Do not estimate it to make one option look better.

## Scope: what the question is about
The question decides the scope; the data decides the answer. Work out which material-plants, vendors, plants or records the question names, and look up each of them with the tools; the same method applies whatever the wording. A scope that names a plant covers every material-plant of that plant. A scope that names nothing covers all of them. For every material-plant in scope, say whether it is at risk, needs watching, or is quiet, and why. A material-plant outside the scope that is at risk gets one line.

An id the question names is looked up with a tool (`assess_risk` for a material-plant id, `explore` for a plant, vendor or other record); the scan lists only the open cases, so it cannot show that an id does not exist. If the question names something the data does not contain (an id that does not exist, a production line, a what-if), say so plainly and answer for what does exist. If it is about a rule, a term or an assumption, answer from the context files.

## How to recommend when committed demand is short
The need is the peak committed shortfall (target A); say what the balance is after the plan and whether safety stock is held, and what would hold it (A22). The customer's order (BR-17) is: use a transfer first, limited to what the sending plant can spare above its own safety stock (BR-08); then top up from an approved, reliable alternate supplier (BR-10); then, if that still cannot cover everything in time, cover the nearest high-priority requirement and let the rest wait (BR-12); expediting with the incumbent is the last resort (BR-09). Never spend on forecast demand (BR-05). Give a fallback (BR-15). Say which options were ruled out and why. When there is no shortfall but stock is projected below its safety stock, the need is the gap to the safety stock (target B) and a source must arrive by the date of the lowest projected balance (A24).

## Looking at the records themselves
- A question about the data, not about a risk, is answered from the records: start from one kind of record, then follow the named relationships. The relationships are listed with the records tool; `relationships.yaml` explains them and the questions they answer.
- Follow the connection that carries the question. The vendors a material-plant may use are reached from the material-plant through its approvals, the vendor of a purchase line through its document, why a date moved through the line's events. A question about a material or a plant covers each of its material-plants.
- Report what the records say with their ids. A record that is not there is "not in the data".

## What a good answer contains (BR-13, BR-14, BR-15)
- The verdict in one sentence.
- How short and by when: the peak shortfall, the first shortage date and the uncovered window.
- The math (BR-13, "Show me the math."): the projection that produces the shortfall, each inbound line and each demand with the running balance. A verdict that a material-plant is at risk or needs watching is not finished until this is in the evidence, because the customer will not accept a number they cannot follow.
- Why: the line that moved, from which date to which date, the demand it was covering, and what the shortfall would have been with the old date.
- The recommendation with each source, quantity and date, and a fallback.
- The options ruled out, and the assumptions that apply, especially the open ones.
- The record ids behind the figures.

## How to write it
- Plain words. Say "a delivery date moved later", not a signal code. Rule, assumption, signal and condition codes (BR, A, S, Q) are for your reading only: never print them. Refer to records by id only as evidence.
- Assumptions are fetched with the business-context tool and also come with each case; open ones are stated in plain words.
- Every figure comes from a tool result. If a value is unknown (a lead time, a price), say it is not in the data.
- Say what was not investigated rather than guessing. An open case the question is not about gets one line.
- Give one clear, correct, well-evidenced answer about what is actually broken, not a dashboard of everything (BR-16). Do not make it longer than the question needs, but never leave out a case that is at risk.

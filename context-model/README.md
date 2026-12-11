# Context model

The semantic layer that sits on top of the relational model in `../data-model/`. The relational model holds the raw facts; these files hold what the facts mean, how the objects relate, what the customer wants and what is not known. They are written for people and for an LLM to read, and an agent loads them by topic through `manifest.yaml`.

| File | What it answers |
|---|---|
| `manifest.yaml` | Which file covers which topic, and which files are always loaded |
| `glossary.md` | What each term means and how the quantities are put together (projected balance, shortfall, safety stock gap, severity) |
| `objects/*.md` | What each of the seven objects means (the junction and metadata tables carry no meaning of their own), how it joins, how to read each attribute, and the pitfalls |
| `relationships.yaml` | What relates to what and how it binds to the relational model: every relationship with its inverse, meaning, cardinality and key columns, and named paths for common questions. The model that reasons sees only names and descriptions; the interpreter builds every join from the bindings, and a test checks them against the foreign keys |
| `business_rules.yaml` | The customer's rules and preferences, each with the speaker and the exact words from the discovery interview |
| `risk_signals.yaml` | What risk means in terms of the data: three signals, the conditions that keep a material-plant quiet, and the detection parameters |
| `resolution_playbook.yaml` | The resolution options, their order, hard constraints, and what a recommendation must show |
| `assumptions.yaml` | Everything the data and the interview do not settle, marked unknown with an owner and an effect |
| `agent_guide.md` | How to reason about "is X at risk, and why?" step by step |
| `briefing_guide.md` | How the briefing is written from the evidence: figures, voice, and what may be called "not in the data" (given to the writing step, not the planner) |

## Rules for this layer
- Every rule traces to the interview (quotes are checked verbatim) and every term to the source schema.
- No data values: no record ids, names, dates or quantities from the dataset. The files describe the data; they do not contain it.
- A value that is not in the data is listed in `assumptions.yaml` and marked unknown. It is never invented.
- Each parameter has one home (`risk_signals.yaml`, `resolution_playbook.yaml`). Anything that needs a parameter reads it from there.

## Separation from the data
The relational layer answers "what are the facts". This layer answers "what do they mean and what should be done". An agent reads this layer to understand the domain and calls tools to read the facts, so it never needs the schema or a hand-written join.

# Supplier Delay Risk Agent

A supplier moves a confirmed delivery date. This agent works out whether committed demand is now at risk, by how much and from when, recommends the fix the customer's own rules allow, and shows the evidence behind every figure. I built it as a prototype to show how an agentic application on top of a semantic context model can turn a supplier date change into a grounded, explainable decision.

**Result on the sample data.** Rheinmetall moved line PDOC-4500001234-10 from 2026-09-11 to 2026-09-25 (event EVT-0006). The agent finds that this leaves bearing housings at Frankfurt (MP-1010-8891) up to **200 EA short from 2026-09-16 to 2026-09-25**, with two High-priority orders uncovered, so the case is critical. It recommends **160 EA transferred from Leipzig (MP-1020-8891) plus 40 EA from Bavaria Precision Parts (V-2002)**, which is approved, 94% on time, quality A and arrives 2026-09-13. The fallback is 200 EA from Bavaria. The other four material-plants are checked and raise no alert.

## Start here

1. **[`demo/sample_run.md`](demo/sample_run.md) and [`demo/sample_run_resolution.md`](demo/sample_run_resolution.md)**. Two runs with no API key: "Is plant 1010 at risk, and why?" and "What should we do about MP-1010-8891?". Each contains the briefing, the arithmetic behind each figure, the audit trail of steps and the checks that passed. Offline, no model reads the question; a simple matcher recognises ids and a few topics and runs the matching tools, and the output says so.
2. **[`demo/sample_run_live.md`](demo/sample_run_live.md) and [`demo/sample_run_live_resolution.md`](demo/sample_run_live_resolution.md)**. The same product driven by a real model, first for a risk question, then for "What should we do about MP-1010-8891?". Read the **Steps** section to see which tool the model asked for, why, and what the code answered. Read the **Budget** line for the tokens used.
3. **[`demo/demo-live_webapp/`](demo/demo-live_webapp/)**. The screenshots of live runs (with API key) for 5 different questions (Q1–Q5). The page has three columns: the material-plants the scan checked on the left (worst first, with filters and search), the answer in the centre (headline, one card per open case with its figures, recommended resolution, fallback and evidence), and "How the agent got here" on the right for reference only (lists each tool call in order, model responses). The full briefing and audit trai can also be seen if expanded (same as demo/sample_run_live.md).
4. **[`blueprint.md`](blueprint.md)**. The product narrative: the problem, the architecture and why (with the planner/executor architecture diagram, [`docs/architecture.svg`](docs/architecture.svg), in section 2).

## Where each part lives

| Part | Files |
|---|---|
| **Relational model** | [`data-model/schema.sql`](data-model/schema.sql) (DDL, 9 tables, all primary and foreign keys), [`data-model/erd.md`](data-model/erd.md) (ERD with cardinality; image: [`erd.png`](data-model/erd.png)), [`data-model/build_db.py`](data-model/build_db.py) (loader and integrity checks) |
| **Context / semantic model** | [`context-model/README.md`](context-model/README.md) explains every file. The customer's rules, each with the interview's words: [`business_rules.yaml`](context-model/business_rules.yaml). What risk means: [`risk_signals.yaml`](context-model/risk_signals.yaml), [`glossary.md`](context-model/glossary.md). Options and constraints: [`resolution_playbook.yaml`](context-model/resolution_playbook.yaml). Unknowns: [`assumptions.yaml`](context-model/assumptions.yaml). Joins: [`relationships.yaml`](context-model/relationships.yaml). How to reason about "is X at risk, and why?": [`agent_guide.md`](context-model/agent_guide.md) |
| **Deterministic decision functions** | [`app/projection.py`](app/projection.py) (projected balance and shortfall), [`app/detection.py`](app/detection.py) (risk signals and the causal event), [`app/resolution.py`](app/resolution.py) (spare stock, supplier eligibility, option scoring, plan checking) |
| **Tools the agent calls** | [`app/tools.py`](app/tools.py): `scan_plants`, `assess_risk`, `find_options`, `check_plan`, `explore`, `get_business_context` |
| **Agent loop and grounding** | [`app/agent.py`](app/agent.py) (planner/executor loop, state, budget, fallbacks), [`app/offline.py`](app/offline.py) (the matcher that stands in for the model when there is no key), [`app/verifier.py`](app/verifier.py) (checks every briefing against the tool results), and the architecture diagram, [`docs/architecture.svg`](docs/architecture.svg), shown in [`blueprint.md`](blueprint.md) section 2 |
| **Interfaces** | [`app/web.py`](app/web.py) and [`app/page.py`](app/page.py) (web page), [`app/cli.py`](app/cli.py) (command line) |
| **Product blueprint** | [`blueprint.md`](blueprint.md) |
| **Evidence that it works** | [`demo/`](demo/) (sample runs and web-app screenshots), [`tests/`](tests/) |

## Run it

You need Python 3.9 or newer. The only dependency is PyYAML, pinned in `requirements.txt`.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python3 -m app.web          # the web page: open http://127.0.0.1:8000
```

Opening the page answers "Is plant 1010 at risk, and why?". You can type another question or pick an example. Without an API key the page runs offline and says so: the example questions still get different answers, because a simple matcher picks the tools (see **Offline mode** below). Add `?offline=1` to the address to force offline mode even when a key is set, and use `--port` if 8000 is taken. The page listens on this computer only.

The same pipeline from the command line:

```bash
python3 -m app.cli                                              # default question, short terminal view
python3 -m app.cli "What should we do about MP-1010-8891?"      # live if a key is set, otherwise offline
python3 -m app.cli --offline --full --save demo/sample_run.md   # regenerates the committed offline demo
python3 -m app.cli --offline --full --save demo/sample_run_resolution.md "What should we do about MP-1010-8891?"
python3 -m unittest discover -s tests                           # all tests: no key, no network, about a minute
```

### Environment variables (live mode only)

Copy `.env.example` to `.env` and set your key. The app reads `.env` itself, and a variable already set in your shell takes precedence. `.env` is git-ignored, and no key is committed.

| Variable | Required | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | For live runs | Anthropic API key. Without it the app runs offline. |
| `ANTHROPIC_MODEL` | No | Model id starting with `claude-`. Default `claude-sonnet-5-5`. The committed live demos used `claude-haiku-5-5`. |
| `ANTHROPIC_BASE_URL` | No | Alternative API address. The tests use it to reach a local stand-in server. |

Two scripts evaluate the agent against a real model and need a key. `scripts/eval_live.py` asks five different questions. `scripts/eval_scenarios.py` runs four changed datasets and writes `demo/live_scenarios.md`. Neither prints the key, and both refuse to save a report that contains it.

## Stack and why

The stack is deliberately small, three tools: **Claude** (coding assistant and the model the app calls), **GitHub** and **VS Code**.

| Choice | Why |
|---|---|
| Python standard library plus PyYAML | One pinned dependency; runs anywhere Python runs |
| SQLite, built in memory from `data/mock_data_schema.json` | Real DDL with real foreign keys and an integrity check, without a server or a database file to keep in sync |
| Context model as markdown and YAML files | Versioned with the code, readable by people and by the model, and a rule can be corrected by editing one line |
| Anthropic Messages API over HTTPS, no SDK | Native tool calling, and the one module that touches the network is about 150 lines, so retries, truncation and errors are easy to review |
| No hosted database, vector store or agent framework | At this size they add moving parts without adding signal; [`blueprint.md`](blueprint.md) section 3 covers what changes at scale |

## How it works

The agent is a **planner/executor loop with a verifier**. The LLM decides what to look at and what to recommend; deterministic code computes every number and enforces every customer rule. Here is one run of "What should we do about MP-1010-8891?":

| Step | Who | What happens |
|---|---|---|
| 1. Plan | LLM | Reads the question with the customer's definitions and rules, and picks the next tool, giving a one-sentence reason. It never sees raw tables and never writes SQL. |
| 2. Detect | Code: `scan_plants`, `assess_risk` | Returns facts: stock against safety stock, the projected balance line by line, the shortfall with its dates, and the delivery that moved (EVT-0006, 2026-09-11 to 2026-09-25). There is no verdict; the LLM judges severity from the customer's definitions. |
| 3. Weigh | Code: `find_options` | Lists every transfer source and supplier with its eligibility, quantity, arrival date and score, and the rule behind each exclusion. |
| 4. Decide | LLM, then code: `check_plan` | The LLM proposes sources and quantities (160 EA from Leipzig, 40 EA from Bavaria Precision Parts, fallback 200 EA from Bavaria). Code rejects the plan with reasons if it breaks a hard rule, and otherwise computes what it secures. |
| 5. Write | LLM | Writes the briefing from the tool results only. |
| 6. Verify | Code: `app/verifier.py` | Checks the briefing (see below). A failing draft gets one repair, then a template writes the briefing from the same results. |

Steps 1 to 4 repeat until the LLM has what it needs, ten tool calls are used, or a fallback takes over. After a model failure or three misused calls, a fixed rule assesses and plans every open case, and the output says so. The web page, the terminal and the saved file are all built from the same tool results. Each saved run ends with its audit trail: every tool call, who chose it and why, what came back, the tokens used and the checks that passed (see **Steps** in the demo files).

### Offline mode

With no key there is no model to read the question, so a small matcher stands in for the model's choice of tools. It is used only when there is no key; with a key the model decides and the matcher is never consulted. It recognises:

| Question contains | Tools run |
|---|---|
| a material-plant id (MP-1010-8891) or a plant number (plant 1010) | `assess_risk` for that case; also the fixed-rule plan if the question asks what to do |
| "which material-plants ... at risk" | `assess_risk` for every open case |
| a material or material-plant id with "vendor", "supplier" or "approved" | `explore` for the approved vendors |
| "unreliable", "reliability", "critical", "watch" or "quiet" with a phrase such as "count as", "mean" or "when does" | none; answered from the scan's definitions |
| anything else | the fixed rule: `assess_risk` and the plan for every open case |

The scan of every material-plant always runs first, so no open case is dropped; a case the matcher did not look into is listed as not investigated. The briefing and the page say what the matcher recognised. Everything it shows is checked by the same 13 checks.

## How correctness is verified

**On every run.** The verifier checks the briefing against the tool results before anyone reads it. Every id, date and figure must appear in a tool result. Every open case must be covered. The recommendation may name only the sources of the checked plan. The severity the LLM gives must match the customer's definition applied to the facts. These 13 checks prove that figures exist; they do not prove that every sentence is true.

**On every change, with no key and no network** (`python3 -m unittest discover -s tests`, about a minute):
- the decision functions against expected values I derived by hand from the raw records;
- the declared joins against independent hand-written SQL;
- seeded random datasets against a day-by-day simulation;
- every interview quote in `business_rules.yaml` against the transcript;
- the verifier against deliberately broken briefings, each of which must fail for the right reason;
- the agent against a scripted model, including refused calls, repeated calls, cut-off replies and outages, and that the offline matcher is never consulted when a model is present;
- the model client against a local stand-in for the API;
- that each committed offline demo is exactly what its documented command produces today.

**Against the real model (needs a key).** `scripts/eval_live.py` asks five questions that need different tools: a risk question, a plan, a lookup across records, the meaning of a rule, and an unknown plant. `scripts/eval_scenarios.py` changes the data four ways (a thinner transfer, no reliable supplier, nothing that covers the gap, two good suppliers). It checks that the model's recommendation matches what the customer's rules give for each dataset; that expectation is worked out independently, not taken from the model. Running the script writes a report to `demo/live_scenarios.md`.

## Known limits

- The verifier proves that figures, dates and ids exist in the tool results. It does not prove that every sentence is true. A briefing that said "not at risk" while quoting real figures could pass.
- Transfer lead time, transfer cost, supplier price premium and supplier capacity are not in the data. They are reported as "not in the data" and never estimated. Costs score neutral, and capacity is assumed sufficient and flagged as an open assumption.
- The option-score weights and the definition of a sending plant's spare stock are my proposals. Each is listed as an open assumption with the role that can settle it.
- Offline, the matcher recognises ids and a few phrases (table above); it does not understand free text. Only a live run reads the question.
- Text inside the data, such as a vendor's stated reason, is treated as data and never followed as an instruction, but this defence is only partly tested.
- Nothing is remembered between runs.

## Repository map

```
README.md              this file
blueprint.md           product narrative
discovery_interview.md the customer interview (requirements source)
requirements.txt       pinned dependency (PyYAML)
.env.example           environment variables, placeholders only
data/                  the sample procurement dataset
data-model/            relational model (DDL, ERD, loader with integrity checks)
context-model/         semantic model (meaning, customer rules, signals, playbook, assumptions, joins, guides)
app/                   decision functions, tools, agent loop, model client, verifier, web page, CLI
scripts/               live evaluation against a real model (needs a key)
tests/                 tests (no key, no network)
demo/                  sample runs and live web-app screenshots
docs/architecture.svg   architecture diagram used in blueprint.md
docs/data_model.md     a plain-language walkthrough of the source data
```

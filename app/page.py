"""The web page: the same results as the terminal and the saved briefing, shown as cards. Nothing here computes or decides: every
figure is read from the tool results in the run, and nothing reads the question. The look follows the design of the project.
"""
import datetime
import hashlib
import html
import re
from pathlib import Path
from urllib.parse import quote_plus

from app.briefing import flow
from app.verifier import HEADLINE

e = html.escape

CSS = """
:root{--bg:#EDF1F6;--card:#fff;--panel:#F5F7FA;--line:#DDE3EC;--text:#14213D;--muted:#566176;--red:#B93E0B;--amber:#7A5200;--green:#0B6B63;--ink:#14213D;--blue:#2B44A8}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 "Hanken Grotesk",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
a{color:var(--blue)}a:hover{color:var(--ink)}
.bar{background:#fff;border-bottom:1px solid var(--line)}.barin{max-width:1400px;margin:0 auto;padding:10px 28px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
.brand{display:flex;gap:10px;align-items:center;font-weight:700;font-size:16px;margin:0}.brand svg{flex:none}
form{display:flex;gap:10px;flex-wrap:wrap;align-items:center;flex:1 1 420px;margin:0}
input[type=text]{flex:1 1 300px;padding:11px 14px;border-radius:10px;border:1px solid #C9D2DF;background:var(--panel);color:var(--text);font-size:15px}
input[type=text]:focus{outline:2px solid var(--blue);background:#fff}
button{padding:11px 20px;border-radius:10px;border:0;background:#1F2A5A;color:#fff;font-size:15px;font-weight:600;cursor:pointer;min-height:44px}
button:hover{background:#2B44A8}
label{color:var(--muted);font-size:13px}.meta{display:flex;gap:8px;flex-wrap:wrap;font-size:13px;font-weight:600}
.pill{border-radius:999px;padding:5px 12px;background:var(--panel);border:1px solid var(--line);color:var(--muted)}.pill.on{background:#E3F3F0;border-color:#E3F3F0;color:var(--green)}.pill.warn{background:#FFF8E6;border-color:#F1D99B;color:var(--amber)}
th{text-align:left;font-size:11px;font-weight:600;color:var(--muted);text-transform:capitalize;padding:4px 16px 4px 0;vertical-align:bottom}
td.fld{padding-right:16px;vertical-align:top}
.layout{max-width:1400px;margin:0 auto;padding:22px 28px 60px;display:flex;flex-wrap:wrap;gap:20px;align-items:flex-start}
.main{flex:1 1 520px;min-width:0}.left{flex:0 1 260px;min-width:230px}.right{flex:0 1 290px;min-width:250px}
.chips{margin:0 0 16px;display:flex;gap:6px;flex-wrap:wrap}
.chips a{color:var(--muted);background:#fff;border:1px solid var(--line);border-radius:999px;padding:4px 12px;font-size:13px;text-decoration:none}
.chips a:hover{color:var(--ink);border-color:#C9D2DF}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:22px;margin-bottom:16px;box-shadow:0 6px 20px rgba(20,33,61,.05);overflow-x:auto}
.slim{display:flex;gap:12px;align-items:center;padding:14px 18px}.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}
.top .brand{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.badge{font-size:12px;font-weight:700;padding:4px 10px;border-radius:999px;border:1px solid}
.b-red{color:var(--red);border-color:#F3C9B5;background:#FDEEE6}.b-amber{color:var(--amber);border-color:#F1D99B;background:#FFF8E6}
.b-green{color:var(--green);border-color:#BFE3DD;background:#E3F3F0}.b-grey{color:var(--muted);border-color:var(--line);background:var(--panel)}
h2{font-family:Georgia,"Iowan Old Style","Palatino Linotype",serif;font-weight:600;font-size:26px;line-height:1.2;letter-spacing:-.01em;margin:0 0 8px}
h3{font-size:15px;margin:0 0 8px}p{margin:0 0 12px}.muted{color:var(--muted)}.small{font-size:12.5px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin:14px 0 12px}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}.tile .k{font-size:12px;color:var(--muted)}.tile .v{font-size:26px;font-weight:700;margin-top:4px}.tile .s{font-size:12px;color:var(--muted);margin-top:2px}.tile .v.sm{font-size:19px;line-height:1.3;margin-top:8px}
.red{color:var(--red)}.amber{color:var(--amber)}.green{color:var(--green)}
table{width:100%;border-collapse:collapse;margin:6px 0}td{padding:9px 0;border-bottom:1px solid var(--line)}td.n{text-align:right;white-space:nowrap;padding-left:14px}
th{font-size:12px;font-weight:600;color:var(--muted);text-align:left;padding:6px 16px 8px 0;border-bottom:1px solid var(--line)}th.n{text-align:right;padding-left:14px}tr:last-child td{border-bottom:0}.bal{color:var(--muted);padding-left:16px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px;margin:8px 0;overflow-x:auto}
.sect{margin-top:22px;padding-top:18px;border-top:1px solid var(--line)}
.decide{background:var(--ink);color:#fff;border-radius:16px;padding:20px 22px;margin:16px 0 0;box-shadow:0 12px 28px rgba(20,33,61,.22)}
.decide h3{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:#9FB0D6;margin:0 0 12px}
.decide .muted,.decide .dim{color:#C9D4EC}.decide .green{color:#7FD6CB}.decide .amber{color:#F1D99B}.decide .opt{margin:14px 0}.decide .opt b{font-size:16px;font-weight:600}
.order{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:0 0 14px;background:var(--panel)}
.order .ot{font-size:12.5px;color:var(--muted);margin-bottom:8px}.order ol{list-style:none;margin:0;padding:0;counter-reset:o}
.order li{display:flex;gap:10px;padding:7px 0;border-top:1px solid var(--line);counter-increment:o}.order li:first-child{border-top:0}
.order .num{flex:none;width:22px;height:22px;border-radius:50%;border:1px solid #C9D2DF;background:#fff;text-align:center;line-height:20px;font-size:12px;color:var(--muted)}
.order .num::before{content:counter(o)}.order .txt{display:block;margin-bottom:4px}.order .badge{margin-right:8px;white-space:nowrap}
.opt{display:flex;gap:10px;margin:12px 0}.ico{width:22px;flex:none;text-align:center}
.opt b{display:block}
details{margin-top:8px}summary{cursor:pointer;color:var(--muted)}.sect details{margin-top:12px}.sect>h3{margin-bottom:4px}.why td{vertical-align:top}.why td.role{white-space:nowrap;padding-right:14px;font-weight:600}.why .sub{display:block;margin-top:2px}
.md{background:#fff;border:1px solid var(--line);border-radius:12px;padding:6px 18px 14px;font-size:14px;line-height:1.5}.md h2{font-family:inherit;font-size:17px;margin:18px 0 6px}.md h3{font-size:15px;margin:14px 0 4px}.md h4{font-size:14px;margin:12px 0 4px}.md p{margin:6px 0}.md .li{margin:3px 0}.md hr{border:0;border-top:1px solid var(--line);margin:14px 0}.md code{font-size:12.5px;color:var(--muted);overflow-wrap:anywhere}.md .tbl{overflow-x:auto}.md th,.md td{padding:6px 10px 6px 0;text-align:left;vertical-align:top;font-size:12.5px;border-bottom:1px solid var(--line)}
.box{background:#fff;border:1px solid var(--line);border-radius:16px;padding:16px 18px;margin-bottom:14px}
.rk{font-size:12px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--muted);margin-bottom:10px}
.mp{display:block;background:#fff;border:1px solid var(--line);border-radius:12px;padding:11px 14px;margin-bottom:8px;text-decoration:none;color:var(--text)}
.mp:hover{border-color:#C9D2DF}.mp.sel{border:2px solid var(--blue);background:#EEF1FC;padding:10px 13px}
.mp .st{display:flex;gap:6px;align-items:center;font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase}.dot{width:8px;height:8px;border-radius:50%;display:inline-block;background:currentColor}.mp b{display:block;margin-top:2px}
.nb{white-space:nowrap}.sbar{display:flex;height:12px;border-radius:6px;overflow:hidden;margin:0 0 10px;background:var(--line)}.sbar i{display:block;min-width:4px;background:currentColor}.sbar .amber{color:#D9A21B}\n.rc{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 10px}.chip{font:inherit;font-size:13px;color:var(--muted);background:#fff;border:1px solid var(--line);border-radius:999px;padding:4px 12px;cursor:pointer}.chip:hover{border-color:#C9D2DF;color:var(--ink)}.chip.on{background:var(--ink);border-color:var(--ink);color:#fff}\n.rl .list{max-height:calc(100vh - 280px);min-height:240px;overflow:auto;padding-right:4px}
.rf{width:100%;padding:8px 10px;border-radius:8px;border:1px solid #C9D2DF;background:var(--panel);font-size:13px;margin:0 0 8px}
.steps{list-style:none;margin:0;padding:0;counter-reset:s}.step{counter-increment:s;padding:0 0 10px 0;margin:0 0 10px;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.step:last-child{border-bottom:0;margin-bottom:0;padding-bottom:0}
.step .sh{display:flex;gap:8px;align-items:flex-start;margin-bottom:4px}.step .sh>b,.step .sh>code{flex:1 1 0;min-width:0;line-height:22px}.step .byl{margin:0 0 4px 30px}.step .sn{flex:none;width:22px;height:22px;border-radius:50%;background:var(--ink);color:#fff;text-align:center;line-height:22px;font-size:12px;font-weight:700}
.step .sn::before{content:counter(s)}.step code{font-size:13px;font-weight:700;overflow-wrap:anywhere}.step .small{margin-top:2px}.step .lab{font-weight:700;color:var(--ink)}
.by{font-size:11px;font-weight:700;border-radius:999px;padding:2px 8px;white-space:nowrap}.by.model{background:#E3F3F0;color:var(--green)}.by.fixed{background:var(--panel);border:1px solid var(--line);color:var(--muted)}
@media(max-width:1000px){.main{order:1}.left{order:2;flex-basis:100%}.right{order:3;flex-basis:100%}}
@media(max-width:600px){.tiles{grid-template-columns:repeat(2,1fr)}.tile .v{font-size:24px}.tile .v.sm{font-size:17px}table{font-size:13px}th.n{padding-left:6px}td.n{white-space:normal;padding-left:8px}.bal{padding-left:8px}.layout{padding:16px 14px 48px}.barin{padding:10px 14px}}
"""

EXAMPLES = ["Which material-plants are at risk?", "Is plant 1010 at risk, and why?", "What should we do about MP-1010-8891?",
            "Which vendors are approved for material MAT-8891?", "When does a supplier count as unreliable?", "Is plant 9999 at risk?"]

TYPE_LABEL = {"ProductionOrder": "Production order", "SalesOrder": "Firm sales order", "Forecast": "Forecast"}
TYPE_WORD = {"ProductionOrder": "production", "SalesOrder": "sales"}
TIERS = (("critical", "red"), ("watch", "amber"), ("quiet", "green"))
PREFERRED_ORDER = [      # the customer's order, in the words of the discovery interview notes
    "Stock transfer from a plant with genuine surplus — never dropping the sending plant below its own safety stock",
    "Expedite via an alternate, already-approved, reliable supplier (strong on-time record + top quality tier) for whatever the transfer can't cover",
    "Partial/split coverage of the urgent piece",
    "Expedite with the incumbent only as a last resort, because their reliability is poor",
]
AXES = (("preference", "Preference"), ("coverage", "Coverage"), ("reliability", "Reliability"), ("time_slack", "Time"), ("cost", "Cost"))


def day(iso):
    if not iso:
        return "no date in the data"
    x = datetime.date.fromisoformat(iso)
    return "%d %s" % (x.day, x.strftime("%b"))


def long_day(iso):
    x = datetime.date.fromisoformat(iso)
    return "%d %s" % (x.day, x.strftime("%B %Y"))


ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def plain_dates(text):
    """Dates in a tool's sentence, written the way the rest of the page writes them (25 Sep); the year is in the as-of date."""
    return ISO_DATE.sub(lambda m: day(m.group(1)), str(text))


def n(x):
    return "%g" % x if isinstance(x, (int, float)) else str(x)


def signed(x):
    """A number with a real minus sign, the same way everywhere on the page."""
    return "−" + n(abs(x)) if isinstance(x, (int, float)) and x < 0 else n(x)


def pct(rate):
    return "%g%%" % round(rate * 100, 1)


def href(question, offline=False):
    """A link that asks a question. `offline=1` is added only when offline mode was forced, so a live run has a clean URL."""
    return "?q=" + quote_plus(question) + ("&amp;offline=1" if offline else "")


def shell(inner, badge, tone):
    return ('<div class="card"><div class="top"><div class="brand">Risk check</div>'
            '<span class="badge b-%s">%s</span></div>%s</div>' % (tone, e(badge), inner))


def banner(text, tone="grey", badge="Answer"):
    return '<div class="card slim"><span class="badge b-%s">%s</span><span>%s</span></div>' % (tone, e(badge), e(text))


def _list(items):
    """'a', 'a and b', 'a, b and c'."""
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _missing(planned, kind):
    """The sentence naming what the data lacks for one kind of step, read from the plan's own list; empty when nothing is missing."""
    items = [x["item"] for x in planned["not_in_the_data"] if kind in x["matters_to_steps"]]
    sentence = "%s %s not in the data." % (_list(items), "is" if len(items) == 1 else "are") if items else ""
    return sentence[:1].upper() + sentence[1:]


def _reasons(option):
    """Why an option was ruled out: a supplier carries a list of reasons, a transfer one reason."""
    return [plain_dates(r) for r in option.get("reasons") or ([option["reason"]] if option.get("reason") else [])]


# ------------------------------------------------------------------------------------------------------------------ lookups
def _label(name):
    """A column heading from a field name: words, the first capitalised, a trailing 'days' read as the unit."""
    text = name.replace("_", " ")
    text = text[:-5] + " (days)" if text.endswith(" days") else text
    text = " ".join("ID" if w == "id" else w for w in text.split(" "))
    return text[:1].upper() + text[1:]


def _cell(name, value):
    """A field of a record as text. A rate between 0 and 1 reads as a percentage, as everywhere else on the page."""
    if value is None:
        return ""
    if name.endswith("_rate") and isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
        return pct(value)
    return str(value)


def headline_lines(result):
    """The Headline section of the checked briefing (the model's or the template's), without the not-in-data notes, as plain lines."""
    text, lines, inside = result["markdown"], [], False
    for raw in text.splitlines():
        if raw.startswith("## "):
            if inside:
                break
            inside = raw[3:].strip() == HEADLINE
            continue
        if inside and raw.strip():
            lines.append(raw.strip().replace("**", ""))
    skip = set(result["brief"].not_in_data)
    return [x for x in lines if x not in skip] or list(result["brief"].headline)


def lookup_card(step, units=None):
    """What a find_options, explore or business-context call returned, as a small table. Read from the tool result."""
    tool, result = step["tool"], step["result"]
    if tool == "get_business_context":
        found = [d["path"] for d in result["documents"]]
        text = ("Context lookup: retrieved %s for the topic '%s'." % (", ".join(found), step["arguments"].get("topic", "")) if found
                else "Context lookup: no context file matches the topic '%s'." % step["arguments"].get("topic", ""))
        return banner(text, "grey", "Lookup")
    if tool == "explore":
        if not result.get("found", True):
            return banner(result["message"][:1].upper() + result["message"][1:] + ".", "grey", "Lookup")
        followed = result.get("followed", [])
        title = followed[-1]["description"].rstrip(".") if followed else "%s records" % result["object_type"]
        columns = result["fields"]
        head = "<tr><th>For</th>%s</tr>" % "".join("<th>%s</th>" % e(_label(c)) for c in columns)
        rows, previous = "", None
        for r in result["results"]:
            label = "" if r["path"][0] == previous else r["path"][0]      # each starting record is named once, on its first row
            previous = r["path"][0]
            rows += '<tr><td class="fld"><b>%s</b></td>%s</tr>' % (e(label), "".join(
                '<td class="fld muted small">%s</td>' % e(_cell(c, r["record"].get(c))) for c in columns))
        more = '<p class="small muted">More records exist than are shown.</p>' if result["truncated"] else ""
        return ('<div class="card"><div class="top"><div class="brand">%s</div><span class="badge b-grey">Lookup</span></div>'
                '<p class="muted small">%s %s reached, read from the stored data.</p><table>%s%s</table>%s</div>'
                % (e(title), n(result["count"]), "record" if result["count"] == 1 else "records", head, rows or '<tr><td class="muted">Nothing reached.</td></tr>', more))
    if not result.get("found", True):
        return banner(result["message"], "amber", "Not in the data")
    mp = result["material_plant_id"]
    unit = (units or {}).get(mp, "")
    if result["kind"] == "suppliers":
        title, sub = "Supplier check for %s" % mp, "The approved suppliers and whether each can be used."
        rows = "".join(
            '<tr><td><b>%s</b> (%s)</td><td class="n">%s on-time</td><td class="n">quality %s</td><td class="n">expected %s</td>'
            '<td class="n green">Eligible</td></tr>' % (e(v["vendor"]), e(v["source_id"]), pct(v["on_time_delivery_rate"]), e(v["quality_rating"]),
                                                       day(v["expected_arrival"])) for v in result["eligible"])
        rows += "".join(
            '<tr><td><b>%s</b> (%s)<div class="muted small">%s</div></td><td class="n">%s on-time</td><td class="n">quality %s</td>'
            '<td class="n">expected %s</td><td class="n amber">Not eligible</td></tr>' % (
                e(v["vendor"]), e(v["source_id"]), e("; ".join(_reasons(v))), pct(v["on_time_delivery_rate"]), e(v["quality_rating"]),
                day(v["expected_arrival"])) for v in result["ruled_out"])
    else:
        title = "Transfer sources for %s" % mp
        sub = "Other plants that hold this material and what each can send without going below its own safety stock."
        rows = "".join(
            '<tr><td><b>%s</b> (%s)</td><td class="n green">%s %s can be sent</td><td class="n bal">on hand %s %s, safety stock %s %s</td></tr>' % (
                e(s["plant"]), e(s["source_id"]), n(s["available"]), e(unit), n(s["sender_on_hand"]), e(unit), n(s["sender_safety_stock"]), e(unit))
            for s in result["eligible"])
        rows += "".join('<tr><td><b>%s</b> (%s)</td><td class="n muted">cannot send</td><td class="n bal">%s</td></tr>' % (
            e(s.get("plant", s["source_id"])), e(s["source_id"]), e("; ".join(_reasons(s)))) for s in result["ruled_out"])
        rows = rows or '<tr><td class="muted">No other plant holds this material.</td></tr>'
    return ('<div class="card"><div class="top"><div class="brand">%s</div><span class="badge b-grey">Lookup</span></div>'
            '<p class="muted small">%s</p><table>%s</table></div>' % (e(title), e(sub), rows))


# ------------------------------------------------------------------------------------------------------------------- the plan
def order_card(planned, unit):
    """The four options in the customer's order, each marked with what the plan did with it (read from the plan, never typed)."""
    p, ruled = planned["plan"], planned["ruled_out"]
    transfers = [s for s in p["steps"] if s["option"] == "transfer"]
    orders = [s for s in p["steps"] if s["option"] != "transfer"]
    if transfers:
        one = ("green", "Used", ", ".join("%s %s from %s" % (n(s["quantity"]), e(unit), e(s["plant"])) for s in transfers))
    elif ruled["transfers"]:
        one = ("amber", "Not possible", "; ".join(e(x) for x in _reasons(ruled["transfers"][0])) or "no transfer is possible")
    else:
        one = ("grey", "Not available", "no other plant can spare units above its own safety stock")
    if orders:
        two = ("green", "Used", ", ".join("%s %s from %s" % (n(s["quantity"]), e(unit), e(s["vendor"])) for s in orders))
    elif p["need_closed"]:
        two = ("grey", "Not needed", "the transfer covers the need")
    else:
        two = ("amber", "Not available", "no approved, reliable supplier can arrive in time")
    if p["need_closed"]:
        three = ("grey", "Not needed", "the plan covers all committed demand")
    else:
        three = ("amber", "Applies", "%s %s of committed demand stay uncovered" % (n(p["remaining_gap_units"]), e(unit)))
    lr = planned["last_resort_incumbent"]
    four = (("grey", "Last resort, not used", "%s, on-time rate %s" % (e(lr[0]["vendor"]), pct(lr[0]["on_time_delivery_rate"]))) if lr
            else ("grey", "Not applicable", "there is no delayed line to expedite"))
    rows = "".join('<li><span class="num"></span><div><span class="txt">%s</span><span class="badge b-%s">%s</span>'
                   '<span class="muted small">%s</span></div></li>' % (e(text), tone, e(label), detail)
                   for text, (tone, label, detail) in zip(PREFERRED_ORDER, (one, two, three, four)))
    return '<div class="order"><div class="ot">Preferred resolution order (roughly)</div><ol>%s</ol></div>' % rows


def _names(planned):
    """source id -> how to name it, read from the plan and what was ruled out."""
    names = {}
    for outcome in (planned["plan"], planned["fallback"]):
        for s in (outcome or {}).get("steps", []):
            names[s["source_id"]] = ("Transfer from %s" % s["plant"]) if s["option"] == "transfer" else ("Order from %s" % s["vendor"])
    return names


def decision_card(planned, unit, as_of, explained=True):
    """The recommendation first: what to do and what to do if it fails."""
    p, fb = planned["plan"], planned["fallback"]
    out = ['<div class="decide"><h3>Recommended resolution</h3>']
    if p["steps"]:
        out.append('<p class="small dim">Do these together: they secure %s %s of the %s %s of committed demand that is short.</p>' % (
            n(p["units_secured"]), e(unit), n(planned["need"]["units"]), e(unit)))
    for i, s in enumerate(p["steps"], 1):
        if s["option"] == "transfer":
            due = s["must_arrive_by"]
            needed = "Needed by %s%s; keeps" % (e(day(due)), " (on or before the as-of date, so this is already late)" if due <= as_of else "") if due else "Keeps"
            out.append('<div class="opt"><span class="ico green">✓</span><div><b>Step %d: Transfer %s %s from %s (%s)</b>'
                       '<span class="muted">%s the sender at or above its own safety stock. %s'
                       '</span></div></div>' % (i, n(s["quantity"]), e(unit), e(s["plant"]), e(s["source_id"]), needed, e(_missing(planned, "transfer"))))
        else:
            q = s.get("quality_rating")
            out.append('<div class="opt"><span class="ico green">✓</span><div><b>Step %d: Order %s %s from %s (%s)</b>'
                       '<span class="muted">Approved supplier%s, %s on-time delivery, expected %s%s. '
                       '%s</span></div></div>' % (
                           i, n(s["quantity"]), e(unit), e(s["vendor"]), e(s["source_id"]), ", quality " + e(q) if q else "",
                           pct(s["on_time_delivery_rate"]), e(day(s["expected_arrival"])),
                           " (%s days before the first shortage)" % n(s["slack_days"]) if s.get("slack_days") is not None else "",
                           e(_missing(planned, "alternate_supplier"))))
    waits = "" if p["need_closed"] else ", ".join(c["requirement_id"] for c in p["coverage"] if c["still_uncovered"])
    if not p["steps"]:
        out.append('<p class="muted">No transfer or approved reliable supplier can cover this in time. %s %s of committed demand stay uncovered%s.</p>' % (
            n(p["remaining_gap_units"]), e(unit), ": " + e(waits) if waits else ""))
    elif not p["need_closed"]:
        out.append('<div class="opt"><span class="ico amber">◐</span><div><b>Partial coverage</b><span class="muted">%s %s of committed demand stay uncovered%s. '
                   'A deliberate split with extra receiving and admin work.</span></div></div>' % (
                       n(p["remaining_gap_units"]), e(unit), ": " + e(waits) + (" wait" if "," in waits else " waits") if waits else ""))
    for departure in planned.get("deviations") or []:
        out.append('<div class="opt"><span class="ico amber">⚠</span><div><b>Departs from the stated order</b><span class="muted">%s. %s</span></div></div>' % (
            e(departure), "The model's reason is in the written briefing." if explained
            else "No reason was written: the model's draft did not pass the check, so a template wrote the briefing."))
    if planned["lower_priority_served_first"]:
        out.append('<div class="opt"><span class="ico amber">⚠</span><div><b>Check this split</b><span class="muted">The date-based projection covers %s '
                   'although a higher-priority requirement stays uncovered; holding stock back for it is the planner\'s decision.</span></div></div>'
                   % e(", ".join(planned["lower_priority_served_first"])))
    if fb and fb["steps"]:
        parts = "; ".join("%s %s %s from %s (%s)" % ("transfer" if s["option"] == "transfer" else "order", n(s["quantity"]), e(unit),
                                                     e(s["plant"] if s["option"] == "transfer" else s["vendor"]), e(s["source_id"])) for s in fb["steps"])
        out.append('<div class="opt"><span class="ico">↻</span><div><b>If that fails: %s</b><span class="muted">%s</span></div></div>' % (
            parts, "This alone covers the need." if fb["need_closed"] else "%s %s would stay uncovered." % (n(fb["remaining_gap_units"]), e(unit))))
    elif fb is not None:
        out.append('<div class="opt"><span class="ico">↻</span><div><b>If that fails: no other source is available</b>%s</div></div>' % (
            '<span class="muted">The last resort is to expedite with the incumbent.</span>' if planned["last_resort_incumbent"] else ""))
    elif planned["fallback_statement"] and p["steps"]:
        out.append('<div class="opt"><span class="ico">↻</span><div><b>If that fails</b><span class="muted">%s</span></div></div>' % e(planned["fallback_statement"]))
    top_up = p["balance_after_plan"]["further_units_to_hold_safety_stock"] if p["steps"] and p["need_closed"] else 0
    if top_up > 0:
        out.append('<p class="small dim">Optional: a further %s %s would also hold the %s %s safety stock.</p>' % (
            n(top_up), e(unit), n(p["balance_after_plan"]["safety_stock"]), e(unit)))
    return "".join(out) + "</div>"


def _role_of(planned, unit):
    """source id -> what the plan does with it: 'Step 1: 160 EA', 'Fallback: 200 EA' (read from the plan)."""
    roles = {}
    for i, st in enumerate(planned["plan"]["steps"], 1):
        roles.setdefault(st["source_id"], []).append("Step %d: %s %s" % (i, n(st["quantity"]), unit))
    for st in (planned["fallback"] or {}).get("steps", []):
        roles.setdefault(st["source_id"], []).append("Fallback: %s %s" % (n(st["quantity"]), unit))
    return roles


def _facts(st, unit, first_shortage=True):
    """One line of the facts that made a source usable, with the cross-plant note for a transfer."""
    if st["option"] == "transfer":
        out = "Can spare %s %s: %s" % (n(st["sender_spare_stock"]), e(unit), e(plain_dates(st["spare_caption"])))
        naive = st["alternative_figures"]["spare_ignoring_its_forecast"]
        if naive != st["sender_spare_stock"]:
            out += ('<span class="sub amber">⚠ Cross-plant: counting its own forecast demand it can spare %s %s, not the %s %s it would show without it.</span>'
                    % (n(st["sender_spare_stock"]), e(unit), n(naive), e(unit)))
        return out
    slack = " (%s days before the first shortage)" % n(st["slack_days"]) if st.get("slack_days") is not None else ""
    return "%s on time · quality %s · arrives %s%s" % (pct(st["on_time_delivery_rate"]), e(st["quality_rating"]), e(day(st["expected_arrival"])), slack)


def why_section(planned, unit):
    """Every source that was considered, once: what the plan does with it, the facts or the reason it was not used, and its score."""
    roles, scores = _role_of(planned, unit), {o["source_id"]: o["total"] for o in planned["option_scores"]}
    shown, rows = {}, []
    for outcome in (planned["plan"], planned["fallback"]):
        for st in (outcome or {}).get("steps", []):
            shown.setdefault(st["source_id"], st)
    for sid, st in shown.items():
        name = ("Transfer from %s" % st["plant"]) if st["option"] == "transfer" else ("Order from %s" % st["vendor"])
        rows.append('<tr><td class="role">%s</td><td><b>%s</b> (%s)<span class="sub muted small">%s</span></td><td class="n">%s</td></tr>' % (
            e("; ".join(roles[sid])), e(name), e(sid), _facts(st, unit), "%.2f" % scores[sid] if sid in scores else ""))
    for kind in ("transfers", "suppliers"):
        for r in planned["ruled_out"][kind]:
            who = r.get("vendor") or r.get("plant") or r["source_id"]
            rows.append('<tr><td class="role muted">Not used</td><td><b>%s</b> (%s)<span class="sub muted small">%s</span></td><td class="n"></td></tr>' % (
                e(who), e(r["source_id"]), e("; ".join(_reasons(r)))))
    out = ['<h3>Why this plan</h3>']
    if rows:
        out.append('<p class="small muted">Steps follow the customer\'s order: a transfer first, then an approved reliable supplier for what is left. '
                   'The score only ranks options of the same kind.</p><div class="panel"><table class="why"><tr><th>Role</th><th>Source</th><th class="n">Score</th></tr>%s</table></div>'
                   % "".join(rows))
    for lr in planned["last_resort_incumbent"]:
        out.append('<p class="small muted">Last resort only: expedite with %s (on-time rate %s); an earlier date is not in the data.</p>' % (
            e(lr["vendor"]), pct(lr["on_time_delivery_rate"])))
    out.append("<details><summary>How the scores are made, and the customer's order</summary>%s</details>" % _method(planned, unit))
    return "".join(out)


def _method(planned, unit):
    """The customer's four rules marked with what the plan did, and how each score is built (the weights are a proposal)."""
    out, scores, names = [order_card(planned, unit)], planned["option_scores"], _names(planned)
    if scores:
        w = planned["scoring"]["weights"]
        transfer = ("A transfer scores %.2f on reliability, %s. " % (planned["scoring"]["transfer_reliability"], planned["scoring"]["transfer_reliability_basis"])
                    if any(o["option"] == "transfer" for o in scores) and "transfer_reliability" in planned["scoring"] else "")
        cost = planned["scoring"]["cost_basis"].rstrip(".")
        out.append(('<p class="small muted">Option score (0 to 1, higher is better). Weights: %s. Cost: ' + e(cost[:1].lower() + cost[1:]).replace("%", "%%") + '. '
                    + e(transfer).replace("%", "%%") + 'The weights are a proposal to confirm.</p>'
                   '<div class="panel"><table><tr><th>Option</th>%s<th class="n">Score</th></tr>%s</table></div>') % (
                       ", ".join("%s %.2f" % (label.lower(), w[key]) for key, label in AXES),
                       "".join('<th class="n">%s</th>' % label for _, label in AXES),
                       "".join('<tr><td>%s (%s)</td>%s<td class="n"><b>%.2f</b></td></tr>' % (
                           e(names.get(o["source_id"], o["option"].replace("_", " ").capitalize())), e(o["source_id"]),
                           "".join('<td class="n">%.2f</td>' % o["axes"][key] for key, _ in AXES), o["total"]) for o in scores)))
        for kind, rb in planned["scoring"]["robustness"].items():
            if rb:
                out.append('<p class="small muted">Robustness: %s %s the best %s under %s of the %d weightings checked%s.</p>' % (
                    e(rb["best"]), "stays" if rb["best_stays_best"] else "does not stay", kind[:-1],
                    "all" if rb["best_stays_best"] else "some", rb["variants_checked"],
                    "" if rb["best_stays_best"] else " (it changes under " + e(", ".join(rb["changes_under"])) + ")"))
    return "".join(out)


# ------------------------------------------------------------------------------------------------------------------- the case
def evidence_table(case, unit):
    """The projection that produces the shortfall: stock, each inbound line and each demand, with the running balance."""
    proj, vendors = case["projection"], {c["vendor_id"]: c["vendor_name"] for c in case["causes"]}
    vendors.update({s["vendor_id"]: s["vendor_name"] for s in case["signals"] if s.get("vendor_name")})
    rows = ['<tr><td>Available stock</td><td class="n">%s %s</td><td class="n bal">balance %s</td></tr>' % (
        e(signed(proj["start_balance"])), e(unit), e(signed(proj["start_balance"])))]
    for s in proj["steps"]:
        if s["kind"] == "demand":
            label = "%s %s · %s · %s priority" % (TYPE_LABEL.get(s["requirement_type"], s["requirement_type"]), s["id"], day(s["date"]), s["priority"])
        else:
            vendor = vendors.get(s.get("vendor_id"))
            label = "Inbound %s%s · %s" % (s["id"], " (%s)" % vendor if vendor else "", day(s["date"]))
        change = "+" + n(s["change"]) if s["change"] > 0 else "−" + n(abs(s["change"]))
        rows.append('<tr><td>%s</td><td class="n">%s %s</td><td class="n bal">balance %s</td></tr>' % (
            e(label), e(change), e(unit), e(signed(s["balance_after"]))))
    rows.append('<tr><td><b>Uncovered committed demand (worst point)</b></td><td class="n red"><b>%s %s</b></td><td></td></tr>' % (
        n(case["peak_shortfall"]), e(unit)))
    return "<table>" + "".join(rows) + "</table>"


def _summary(case):
    mat = "%s (%s)" % (e(case["material_id"]), e(case["material_description"]))
    short = case["first_shortage_date"]
    slips = case.get("causes") or []
    if short and slips:
        s1 = next((s for s in case["signals"] if s["signal"] == "S1"), None)
        creates = s1 is not None and s1["counterfactual"]["peak_shortfall_before"] == 0
        kinds = sorted({TYPE_WORD[s["requirement_type"]] for s in case["projection"]["steps"]
                        if s["kind"] == "demand" and s["balance_after"] < 0 and s["requirement_type"] in TYPE_WORD})
        return "A confirmed supplier delivery delay on line %s (%s) %s %s of %s%s" % (
            e(slips[0]["line_id"]), e(slips[0]["vendor_name"]), "creates" if creates else "worsens", "a shortage" if creates else "the shortage", mat,
            ", affecting committed %s demand." % " and ".join(kinds) if kinds else ".")
    if short:
        return "Committed demand for %s is projected to go uncovered." % mat
    return "Stock of %s is projected below its safety stock, but committed demand is still covered, so no spend is justified." % mat


def _tile(label, value, cls="v", sub=""):
    return '<div class="tile"><div class="k">%s</div><div class="%s">%s</div>%s</div>' % (label, cls, value, '<div class="s">%s</div>' % sub if sub else "")


def _cause_line(case):
    """Who moved which line and why, with the vendor's on-time rate once; a vendor flagged on the critical path but not the cause gets its own line."""
    out, named = [], set()
    rates = {x["vendor_id"]: x["on_time_delivery_rate"] for x in case["signals"] if x["signal"] == "S3"}
    for c in case["causes"]:
        named.add(c["vendor_id"])
        rate = " Its on-time rate is %s." % pct(rates[c["vendor_id"]]) if c["vendor_id"] in rates else ""
        out.append("%s (%s) moved %s from %s to %s (%s). Reason given: %s.%s" % (
            e(c["vendor_name"]), e(c["vendor_id"]), e(c["line_id"]), e(day(c["old_date"])), e(day(c["new_date"])), e(c["event_id"]),
            e(c["reason"] or "not recorded"), rate))
    for x in case["signals"]:
        if x["signal"] == "S3" and x["vendor_id"] not in named:
            out.append("Vendor risk: %s (%s) is on the critical path, on-time rate %s." % (e(x["vendor_name"]), e(x["vendor_id"]), pct(x["on_time_delivery_rate"])))
    return "".join('<p class="small muted">%s</p>' % x for x in out)


def case_card(triage, assessed, planned, as_of, offline=False, rejected=None, explained=True):
    """The full card for one investigated case: the numbers, who moved what, the recommendation, the evidence, why that plan.
    A case that was only assessed shows no plan; one that was only planned shows no evidence. Each fact appears once."""
    crit = triage["severity"] == "critical"
    unit = triage["unit"]
    title = ("Critical shortage detected at Plant %s (%s)" if crit else "Needs watching: Plant %s (%s)") % (triage["plant_id"], triage["plant_name"])
    case = assessed["assessment"] if assessed else None
    mat = "%s (%s)" % (e(triage["material_id"]), e(triage["material_description"]))
    short = triage["first_shortage_date"]
    head = ["<h2>%s</h2>" % e(title)]
    if not short:
        head.append("<p>%s</p>" % (_summary(case) if case else "Stock of %s is projected below its safety stock." % mat))
    evidence = []
    p = planned["plan"] if planned and planned.get("resolution_needed") else None
    if short:
        d = case["days_until_first_shortage"] if case else None
        w = case["uncovered_window"] if case else None
        tiles = [_tile("Shortfall", "%s %s" % (n(triage["peak_shortfall"]), e(unit)), "v red", "peak, %s" % e(day(case["peak_date"])) if case else ""),
                 _tile("First shortage", e(day(short)), "v", ("already short" if d == 0 else "in %s days" % n(d)) if case else "")]
        if case:
            if case["causes"]:
                tiles.append(_tile("Delivery delay", "%s days" % n(case["causes"][0]["days_later"])))
            tiles.append(_tile("Covered again", e(day(w["to"])) if not w["open_ended"] else "no recovery date", "v" if not w["open_ended"] else "v sm",
                               "after %s days short" % n(w["days"]) if not w["open_ended"] else "none in the data"))
        head.append('<div class="tiles">%s</div>' % "".join(tiles))
        if case:
            head.append(_cause_line(case))
            evidence.append("<h3>Evidence and calculation</h3>" + evidence_table(case, unit))
    elif case:
        s2 = next((x for x in case["signals"] if x["signal"] == "S2"), None)
        if s2:
            head.append('<p class="muted">Safety stock %s %s; projected below it from %s. Committed demand is covered.</p>' % (
                n(s2["safety_stock"]), e(unit), e(day(s2["first_date_below_safety_stock"]))))
    if assessed and short and assessed.get("forecast_not_counted"):
        evidence.append('<p class="small muted">Not counted, forecast and not committed demand: %s.</p>' % "; ".join(
            "%s (%s %s, %s)" % (e(d["requirement_id"]), n(d["quantity"]), e(unit), e(day(d["date"]))) for d in assessed["forecast_not_counted"]))
    decision, why = [], []
    if p:
        decision = [decision_card(planned, unit, as_of, explained)]
        why = ['<div class="sect">' + why_section(planned, unit) + "</div>"]
    elif planned and not planned.get("resolution_needed"):
        head.append('<p class="small muted">%s</p>' % e(planned.get("message", "No resolution is needed.")))
    if assessed and assessed.get("resolution_needed") and planned is None and rejected:
        head.append('<div class="opt"><span class="ico amber">⚠</span><div><b>No plan was accepted</b><span class="muted">The plan the model proposed was '
                    'rejected by the rule check: %s. No recommendation is shown for this case.</span></div></div>' % e("; ".join(rejected)))
    elif assessed and assessed.get("resolution_needed") and planned is None:
        head.append('<p class="small muted">No resolution was asked for. <a href="%s">What should we do about %s?</a></p>' % (
            href("What should we do about %s?" % triage["material_plant_id"], offline), e(triage["material_plant_id"])))
    ev_html = '<div class="sect">' + "".join(evidence) + "</div>" if evidence else ""
    return shell("".join(head + decision) + ev_html + "".join(why), "Action required" if crit else "Watch", "red" if crit else "amber")


def elsewhere_line(triage, offline=False):
    """An open case the question was not about, found by the code's safety scan: one quiet line, not a risk card."""
    unit = triage["unit"]
    what = ("committed demand is short from %s, by up to %s %s" % (day(triage["first_shortage_date"]), n(triage["peak_shortfall"]), unit)
            if triage["first_shortage_date"] else "stock is projected below its safety stock of %s %s" % (n(triage["safety_stock"]), unit))
    return ('<p class="small muted">Open case elsewhere, not part of this question: Plant %s (%s) is %s, %s. <a href="%s">Ask about plant %s</a>.</p>' % (
        e(triage["plant_id"]), e(triage["plant_name"]), e(triage["severity"]), e(what),
        href("Is plant %s at risk, and why?" % triage["plant_id"], offline), e(triage["plant_id"])))


def compact_card(triage, offline=False, also=True):
    unit = triage["unit"]
    what = ("committed demand is short from %s, by up to %s %s" % (e(day(triage["first_shortage_date"])), n(triage["peak_shortfall"]), e(unit))
            if triage["first_shortage_date"] else "stock is projected below its safety stock of %s %s" % (n(triage["safety_stock"]), e(unit)))
    return shell('<p>%s needs attention: Plant %s (%s) is %s, %s. <a class="muted" href="%s">Ask about plant %s</a> for the details.</p>' % (
        "Also" if also else "This", e(triage["plant_id"]), e(triage["plant_name"]), e(triage["severity"]), what,
        href("Is plant %s at risk, and why?" % triage["plant_id"], offline), e(triage["plant_id"])),
        triage["severity"].capitalize(), "red" if triage["severity"] == "critical" else "amber")


RAIL_JS = ("var r=this.closest('.rl');if(this.dataset.f){r.dataset.f=this.dataset.f}else{r.dataset.q=this.value}"
           "var f=r.dataset.f||'all',q=(r.dataset.q||'').toLowerCase(),a=r.querySelectorAll('a.mp'),n=0,i,c,ok;"
           "for(i=0;a.length>i;i++){c=a[i];ok=f=='all'||c.dataset.st==f;"
           "if(ok){ok=(c.children[1].textContent+' '+c.children[2].textContent).toLowerCase().indexOf(q)!=-1}"
           "c.style.display=ok?'':'none';if(ok){n++}}"
           "c=r.querySelectorAll('button.chip');for(i=0;c.length>i;i++){ok=c[i].dataset.f==f;"
           "c[i].className='chip'+(ok?' on':'');c[i].setAttribute('aria-pressed',ok)}"
           "r.querySelector('.rempty').hidden=n>0")
LOGO = ('<svg width="24" height="24" viewBox="0 0 26 26" fill="none" stroke="#14213D" stroke-width="1.8" aria-hidden="true">'
        '<path d="M13 2.5 22 7.75v10.5L13 23.5 4 18.25V7.75z"/><path d="M13 8v10M8.5 10.5 13 13l4.5-2.5" stroke="#B93E0B"/></svg>')



# ------------------------------------------------------------------------------------------------------------------ the answer
def render_state(result, offline=False):
    """The result cards for one run. Every figure comes from the tool results; nothing here reads the question."""
    state, brief = result["state"], result["brief"]
    scan = state["scan"]
    if scan is None:
        return banner(" ".join(brief.headline) + " " + " ".join(result["notes"]), "grey", "No result")
    spoken = " ".join(headline_lines(result)).lower()       # a not-in-the-data notice the answer already says is not shown twice
    cards = [banner("%s is not in the data; the answer covers what does exist." % x.split(" is ")[0], "amber", "Not in the data")
             for x in brief.not_in_data if not (x.split(" is ")[0].lower() in spoken and "not in the data" in spoken)]
    # The banner colour follows only the cases this run looked into; an answer about something else is not painted by the portfolio.
    looked_at = set(state["assessments"]) | set(state["plans"])
    severities = {c["severity"] for c in scan["cases"] if c["material_plant_id"] in looked_at}
    tone = "red" if "critical" in severities else "amber" if "watch" in severities else "green" if looked_at else "grey"
    cards += [banner(plain_dates(line), tone, "Answer") for line in headline_lines(result)]
    if result["mode"] == "offline":
        matched = state.get("matched")
        cards.append(banner("No model is running, so no model read your question: a simple matcher recognised %s and ran only the tools for it. "
                            "Set a model key to have the question read." % matched["said"] if matched else
                            "No model is running, so the same fixed-rule check of every open case is shown whatever the question. "
                            "Set a model key to have the question read.", "grey", "Offline"))
    for lookup in brief.lookups:                              # a rule question answered from the scan's definitions; vendor lookups have their own table below
        if lookup["kind"] == "topic":
            cards.append('<div class="card"><div class="top"><div class="brand">%s</div><span class="badge b-grey">Customer rule</span></div>%s</div>' % (
                e(lookup["title"]), "".join("<p>%s</p>" % e(line[2:] if line.startswith("- ") else line) for line in lookup["lines"])))
    units = {c["material_plant_id"]: c["unit"] for c in scan["cases"] + scan["quiet"]}
    context_read = []                                        # the context files read, once each, in the order first read
    for step in state["steps"]:
        if step["tool"] == "get_business_context" and "result" in step:
            context_read += [d.get("title") or d["path"] for d in step["result"]["documents"] if (d.get("title") or d["path"]) not in context_read]
    if context_read:
        cards.append(banner("Context read: %s." % ", ".join(context_read), "grey", "Lookup"))
    stated = " ".join(brief.not_in_data)                      # a not-found lookup the answer already states is not shown a second time
    # A supplier or transfer lookup for a case that has an accepted plan is not shown again: the plan's own table has those facts.
    cards += [lookup_card(s, units) for s in state["steps"] if "result" in s and s["tool"] in ("find_options", "explore")
              and not (s["tool"] == "find_options" and s["result"].get("material_plant_id") in state["plans"])
              and not (s["tool"] == "explore" and not s["result"].get("found", True) and str(s["arguments"].get("value", "")) in stated)]
    rejections = {}                                         # the reasons of the model's last rejected plan, per case
    for step in state["steps"]:
        r = step.get("result") or {}
        if step["tool"] == "check_plan" and r.get("found") and not r.get("valid"):
            rejections[step["arguments"]["material_plant_id"]] = [" ".join(str(v).split()) for v in r.get("violations") or [r.get("message", "")]]
        elif step["tool"] == "check_plan" and r.get("valid"):
            rejections.pop(step["arguments"]["material_plant_id"], None)
    scan_by_rule = any(s["tool"] == "scan_plants" and s.get("chosen_by") == "fixed rule" for s in state["steps"]) and not looked_at
    for case in scan["cases"]:
        mp = case["material_plant_id"]
        assessed, planned = state["assessments"].get(mp), state["plans"].get(mp)
        if assessed is None and planned is None:
            cards.append(elsewhere_line(case, offline) if scan_by_rule and result["mode"] != "offline"
                         else compact_card(case, offline, also=bool(looked_at)))
        else:
            cards.append(case_card(case, assessed, planned, scan["as_of"], offline, rejections.get(mp), result["narrator"] != "template"))
    if not scan["cases"]:
        cards.append(shell("<h2>All clear</h2><p>No material-plant is at risk. Nothing needs action.</p>", "No action", "green"))
    planned_any = any(p.get("resolution_needed") for p in state["plans"].values())
    if not result["verification"]["ok"]:
        cards.append('<p class="small muted">The written briefing did not pass the check; the cards come straight from the tool results.</p>')
    missing = []                                            # what the data lacks, from each plan's own list, each item once
    for p in state["plans"].values():
        missing += [x["item"] for x in p.get("not_in_the_data", []) if p.get("resolution_needed") and x["item"] not in missing]
    if planned_any and missing:
        cards.append('<p class="small muted">Not in the data: %s. Confirm these before acting.</p>' % e(_list(missing)))
    return "".join(cards)


def page(question="", offline=False, body="", left="", right="", meta=""):
    chips = "".join('<a href="%s">%s</a>' % (href(c, offline), e(c)) for c in EXAMPLES)
    if not body:
        body = '<div class="card"><h2>Ask about delivery-date risk</h2><p class="muted">Type a question above or pick an example.</p></div>'
    rails = lambda cls, inner: '<aside class="%s">%s</aside>' % (cls, inner) if inner else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Supplier Delay Risk Agent</title><style>%s</style></head><body>'
            '<div class="bar"><div class="barin"><h1 class="brand">%sSupplier Delay Risk Agent</h1>'
            '<form><input type="text" name="q" aria-label="Your question" value="%s" placeholder="Is plant 1010 at risk, and why?" autofocus>'
            '<label><input type="checkbox" name="offline" value="1" %s> Force offline mode (no model)</label>'
            '<button>Ask</button></form><div class="meta">%s</div></div></div>'
            '<div class="layout">%s<main class="main"><div class="chips">%s</div>%s</main>%s</div>'
            '<p class="small muted" style="text-align:center;padding-bottom:24px">Code version %s</p></body></html>' % (
                CSS, LOGO, e(question, quote=True), "checked" if offline else "", meta, rails("left", left), chips, body, rails("right", right), code_version()))


def code_version():
    """A short hash of the code the page is running, so a stale server is visible."""
    digest = hashlib.sha1()
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:8]


def model_state(result):
    """'offline', 'live' (the model chose steps or wrote the briefing) or 'failed' (a model was configured but did none of the work)."""
    if result["mode"] == "offline":
        return "offline"
    chose = any(s["chosen_by"] == "model" for s in result["state"]["steps"])
    wrote = result["narrator"].startswith("model")
    return "live" if chose or wrote else "failed"


def meta_pills(result):
    """The as-of date and what the model did, read from the run."""
    label, tone = {"offline": ("Offline: no model", ""), "live": ("Live model", " on"),
                   "failed": ("Model call failed: fallback used", " warn")}[model_state(result)]
    as_of = result["state"]["scan"]["as_of"] if result["state"]["scan"] else None
    return ('<span class="pill">Data as of %s</span>' % e(long_day(as_of)) if as_of else "") + '<span class="pill%s">%s</span>' % (tone, label)


# One handler for the filter chips and the search box. It only shows and hides the links that are already on the page.
def plant_rail(result, offline=False):
    """The left rail: a status bar, filter chips (a tier with none is not shown), a search box, and every material-plant the scan looked
    at, worst first. The material-plants the run investigated are marked selected. A case links to a risk question for its plant, a
    quiet material-plant to a status question about it."""
    state = result["state"]
    scan = state["scan"]
    if not scan:
        return ""
    investigated = set(state["assessments"]) | set(state["plans"])
    rows = [(c["severity"], c) for c in scan["cases"]] + [("quiet", q) for q in scan["quiet"]]
    if not rows:
        return '<p class="small muted">No material-plants in the data.</p>'
    rows.sort(key=lambda t: (0 if t[0] == "critical" else 1 if t[0] == "watch" else 2, t[1]["material_plant_id"] not in investigated))

    def item(r, tier, tone, question):
        sel = r["material_plant_id"] in investigated
        return ('<a class="mp%s" data-st="%s" href="%s"%s><span class="st %s"><i class="dot %s"></i>%s</span><b>%s</b>'
                '<span class="muted small">%s (%s) · %s</span></a>' % (
                    " sel" if sel else "", tier, href(question, offline), ' aria-current="true"' if sel else "", tone, tone, e(tier),
                    e(r["plant_name"]), e(r["material_id"]), e(r["material_description"]), e(r["material_plant_id"])))
    count = {tier: sum(1 for t, _ in rows if t == tier) for tier, _ in TIERS}
    items = "".join(item(r, tier, dict(TIERS)[tier], "What is the status of %s?" % r["material_plant_id"] if tier == "quiet"
                         else "Is plant %s at risk, and why?" % r["plant_id"]) for tier, r in rows)
    shown = [(tier, tone) for tier, tone in TIERS if count[tier]]
    label = ", ".join("%d %s" % (count[tier], tier) for tier, _ in shown) + " of %d material-plants" % len(rows)
    bar = "".join('<i class="%s" style="flex:%d"></i>' % (tone, count[tier]) for tier, tone in shown)
    chips = [("all", "All %d" % len(rows))] + [(tier, "%s %d" % (tier.capitalize(), count[tier])) for tier, _ in shown]
    chips = "".join('<button type="button" class="chip%s" data-f="%s" aria-pressed="%s" onclick="%s">%s</button>' % (
        " on" if f == "all" else "", f, "true" if f == "all" else "false", RAIL_JS, text) for f, text in chips)
    return ('<div class="rl"><div class="sbar" role="img" aria-label="%s">%s</div><div class="rc">%s</div>'
            '<input type="search" class="rf" placeholder="Search plant, material or id" aria-label="Search the material-plants" oninput="%s">'
            '<div class="list">%s</div><p class="small muted rempty" hidden>No material-plant matches.</p>'
            '<p class="small muted">Quiet means checked and nothing to raise, to avoid alert fatigue.</p></div>' % (label, bar, chips, RAIL_JS, items))


def _rail_lines(step):
    """The lines a step shows in the right rail. A step the model asked for shows what it asked and what it was sent back, in that order;
    any other tool step shows who asked and what the code answered. The other steps keep their own lines."""
    lines = step["lines"]
    if not step.get("tool"):
        return lines
    return [lines[0], ("Model received:", step["received"])] if step.get("received") is not None else lines


def trust_rail(result):
    """The right rail: who did what, in order, and what each step found. The check result and the notes are in the full briefing."""
    model = (result["model"] or {}).get("model", "")
    chip = {"code": ("fixed", "Code"), "rule": ("fixed", "Fixed rule"), "matcher": ("fixed", "Offline matcher"), "model": ("model", "Model · %s" % model if model else "Model")}
    items = ""
    for st in flow(result):
        lines = _rail_lines(st)
        # A tool step reads in order, the ask first, and the last line (what came back) is the one that stands out; other steps stand out at the top.
        emphasised = len(lines) - 1 if st.get("tool") else 0
        body = "".join('<div class="small%s"><span class="lab">%s</span> %s</div>' % ("" if i == emphasised else " muted", e(label), e(text))
                       for i, (label, text) in enumerate(lines))
        title = "<code>%s</code>" % e(st["title"]).replace("(", "(<wbr>") if st.get("tool") else "<b>%s</b>" % e(st["title"])
        items += ('<li class="step"><div class="sh"><span class="sn"></span>%s</div><div class="byl"><span class="by %s">%s</span></div>%s</li>' % (
            title, chip[st["who"]][0], e(chip[st["who"]][1]), body))
    return '<div class="box"><div class="rk">How the agent got here</div><ol class="steps">%s</ol></div>' % items


BOLD, CODE, TABLE_RULE, NUMBERED = (re.compile(r"\*\*(.+?)\*\*"), re.compile(r"`([^`]+)`"),
                                    re.compile(r"^\|[-| :]+\|$"), re.compile(r"^\d+\. "))


def inline(s):
    """Escape first, then add bold and code, so nothing from a model draft can inject HTML."""
    return CODE.sub(r"<code>\1</code>", BOLD.sub(r"<b>\1</b>", e(s)))


def md_to_html(text):
    """The small subset of markdown that the transcript uses: headings, paragraphs, bullets, numbered items, tables, rules."""
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        indent = len(raw) - len(raw.lstrip())
        if not s:
            pass
        elif s == "---":
            out.append("<hr>")
        elif s.startswith("#"):
            level = len(s) - len(s.lstrip("#"))
            out.append(f"<h{min(level + 1, 4)}>{inline(s.lstrip('#').strip())}</h{min(level + 1, 4)}>")
        elif s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not TABLE_RULE.match(lines[i].strip()):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], rows[1:]
            out.append('<div class="tbl"><table><tr>' + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body) + "</table></div>")
            continue
        elif s.startswith("- ") or NUMBERED.match(s):
            mark = "•" if s.startswith("- ") else ""
            out.append(f'<div class="li" style="margin-left:{indent * 6}px">{mark} {inline(s[2:] if mark else s)}</div>')
        else:
            out.append(f'<p style="margin-left:{indent * 6}px">{inline(s)}</p>')
        i += 1
    return "".join(out)



"""The offline matcher: what stands in for the model's choice of tools when there is no model.

With a model, the model reads the question and chooses the tools, and this module is never used. Without one, nothing can read the
question, so a small matcher looks for what it can recognise: ids that exist in the data, a few words that ask for action or for
approved vendors, and two topics whose answers are already in the scan (the reliability bar and the severity definitions). It chooses
nothing about the facts: it only picks which of the existing tools to run. A question it does not recognise gets None, and the agent
runs the fixed rule on every open case, as before. The scan of all material-plants always runs first, so no open case is dropped; a
case the matcher did not look into is listed as not investigated.
"""
import re

from app.verifier import PLANT_REFERENCE

MATERIAL_PLANT = re.compile(r"\bMP-\d+-\d+\b", re.I)
MATERIAL = re.compile(r"\bMAT-\d+\b", re.I)
ACTION = re.compile(r"\b(?:do|fix|resolve|resolution|recommend\w*|plan|options?|action|cover|handle|mitigate|act|next)\b", re.I)
VENDORS = re.compile(r"\b(?:vendors?|suppliers?|approved)\b", re.I)
OVERVIEW = re.compile(r"\bwhich\b.*\b(?:material-plants?|plants?|materials?|cases)\b.*\b(?:risk|critical|short|trouble)\b", re.I)
DEFINITION = re.compile(r"\b(?:mean|means|meaning|count as|counts as|definition|define|defined|when does|what is|what's|rule|rules)\b", re.I)
TOPICS = (("reliability", re.compile(r"\b(?:unreliable|reliable|reliability|on-time|on time)\b", re.I)),
          ("severity", re.compile(r"\b(?:critical|watch|quiet|severity)\b", re.I)))


def _unique(items):
    seen = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def route(question, scan):
    """What to run for a question, or None when nothing in it is recognised.

    Returns {"assess": [material-plant ids], "plan": bool, "explore": [argument dicts for explore], "topics": [names], "said": text}.
    """
    if not scan:
        return None
    question = question or ""
    everything = scan["cases"] + scan["quiet"]
    known = {c["material_plant_id"] for c in everything}
    materials = {c["material_id"] for c in everything}
    plants = {str(c["plant_id"]) for c in everything}
    named_mps = _unique(m.upper() for m in MATERIAL_PLANT.findall(question) if m.upper() in known)
    named_materials = _unique(m.upper() for m in MATERIAL.findall(question) if m.upper() in materials)
    named_plants = _unique(p for p in PLANT_REFERENCE.findall(question) if p in plants)
    recognised = []
    found = {"assess": [], "plan": False, "explore": [], "topics": []}

    if VENDORS.search(question) and (named_materials or named_mps):
        for material in named_materials:
            found["explore"].append({"object_type": "MaterialPlant", "field": "material_id", "value": material, "follow": ["hasApprovedVendors"]})
            recognised.append("material " + material)
        for mp in named_mps:
            found["explore"].append({"object_type": "MaterialPlant", "field": "material_plant_id", "value": mp, "follow": ["hasApprovedVendors"]})
            recognised.append(mp)
        found["said"] = "a question about the approved vendors of " + " and ".join(recognised)
        return found

    cases_of = lambda plant: [c["material_plant_id"] for c in scan["cases"] if str(c["plant_id"]) == plant]
    targets = list(named_mps)
    for plant in named_plants:
        targets += cases_of(plant)
        recognised.append("plant " + plant)
    recognised = list(named_mps) + recognised
    if targets or named_plants:
        found["assess"] = _unique(targets)
        found["plan"] = bool(ACTION.search(question))
        found["said"] = "a question about " + " and ".join(recognised) + (" asking what to do" if found["plan"] else "")
        return found

    if OVERVIEW.search(question):
        found["assess"] = [c["material_plant_id"] for c in scan["cases"]]
        found["plan"] = bool(ACTION.search(question))
        found["said"] = "a question about which material-plants are at risk" + (" asking what to do" if found["plan"] else "")
        return found

    if DEFINITION.search(question):
        topics = [name for name, pattern in TOPICS if pattern.search(question)]
        if topics:
            found["topics"] = topics
            found["said"] = "a question about what the customer's rules say on " + " and ".join(topics)
            return found
    return None

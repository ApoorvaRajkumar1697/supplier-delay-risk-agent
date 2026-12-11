"""Tests for the context layer: structure, traceability to the interview and the schema, and the absence of data values."""
import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = ROOT / "context-model"
SOURCE = json.loads((ROOT / "data" / "mock_data_schema.json").read_text(encoding="utf-8"))
INTERVIEW = (ROOT / "discovery_interview.md").read_text(encoding="utf-8")


def squash(text):
    """Markdown emphasis removed and whitespace collapsed, so a quote can be compared with the interview."""
    return re.sub(r"\s+", " ", text.replace("*", "")).strip()


def load(name):
    return yaml.safe_load((CONTEXT / name).read_text(encoding="utf-8"))


def context_files():
    return sorted(p for p in CONTEXT.rglob("*") if p.is_file() and not p.name.startswith("."))


def text_of(path):
    return Path(path).read_text(encoding="utf-8")


RULES = load("business_rules.yaml")["rules"]
ASSUMPTIONS = load("assumptions.yaml")["assumptions"]
SIGNALS = load("risk_signals.yaml")
PLAYBOOK = load("resolution_playbook.yaml")
MANIFEST = load("manifest.yaml")
RELATIONSHIPS = load("relationships.yaml")


class StructureTests(unittest.TestCase):
    def test_every_yaml_file_parses(self):
        for path in context_files():
            if path.suffix == ".yaml":
                self.assertIsInstance(yaml.safe_load(text_of(path)), dict, path.name)

    def test_the_manifest_lists_every_context_file_and_only_those(self):
        listed = {f["path"] for f in MANIFEST["files"]}
        on_disk = {str(p.relative_to(CONTEXT)) for p in context_files()} - {"manifest.yaml", "README.md"}
        self.assertEqual(listed, on_disk)

    def test_manifest_entries_are_complete(self):
        for f in MANIFEST["files"]:
            self.assertIn(f["load"], ("always", "narrator", "on_demand"), f["path"])
            self.assertTrue(f["title"] and f["topics"], f["path"])
            self.assertTrue((CONTEXT / f["path"]).is_file(), f["path"])

    def test_the_always_loaded_files_fit_the_budget_with_room_for_evidence(self):
        size = sum(len(text_of(CONTEXT / f["path"])) for f in MANIFEST["files"] if f["load"] == "always")
        self.assertLess(size, MANIFEST["always_budget_chars"])
        self.assertLess(size, 0.8 * MANIFEST["always_budget_chars"], "keep room: the budget is not for filling")

    def test_the_context_has_a_readme(self):
        self.assertTrue((CONTEXT / "README.md").is_file())


class RuleTests(unittest.TestCase):
    @staticmethod
    def roles():
        """Speaker label -> role, read from the interview's participant list (the role is the words before a comma or a bracket)."""
        found = re.findall(r"^- \*\*(\w+)\*\*\s*[—-]\s*(.+)$", INTERVIEW, re.M)
        return {label: re.split(r",| \(", role)[0].strip() for label, role in found}

    def speaker_of(self, quote):
        """Who said the quote in the interview, as a role: the last speaker label before it, or the SE notes after the notes heading."""
        text = squash(INTERVIEW)
        at = text.find(squash(quote))
        if at < 0:
            return None
        notes_at = text.find("Requirements captured")
        if notes_at != -1 and at > notes_at:
            return "SE notes"
        roles = self.roles()
        labels = list(re.finditer(r"\b(%s):" % "|".join(map(re.escape, roles)), text[:at]))
        if not labels:
            return None
        label = labels[-1].group(1)
        return "SE" if label == "SE" else roles[label]

    def test_every_quote_appears_verbatim_in_the_interview(self):
        text = squash(INTERVIEW)
        for rule in RULES:
            for quote in rule["quotes"]:
                self.assertIn(squash(quote["text"]), text, f"{rule['id']}: {quote['text'][:60]}")

    def test_every_quote_has_the_right_speaker(self):
        for rule in RULES:
            for quote in rule["quotes"]:
                self.assertEqual(self.speaker_of(quote["text"]), quote["speaker"], f"{rule['id']}: {quote['text'][:60]}")

    def test_each_rule_is_complete_and_ids_are_unique(self):
        ids = [r["id"] for r in RULES]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, [f"BR-{i:02d}" for i in range(1, len(ids) + 1)])
        for rule in RULES:
            self.assertIn(rule["kind"], ("detect", "protect", "resolve", "avoid", "trust", "scope"), rule["id"])
            self.assertTrue(rule["rule"].strip() and rule["quotes"], rule["id"])
            self.assertTrue(set(rule["applies_to"]) <= {"detection", "projection", "eligibility", "allocation", "briefing"}, rule["id"])

    def test_the_interviews_requirement_notes_are_all_covered(self):
        """Each of the four resolution steps and each trust requirement in the SE notes has a rule."""
        kinds = {r["kind"] for r in RULES}
        self.assertTrue({"detect", "protect", "resolve", "avoid", "trust", "scope"} <= kinds)
        text = " ".join(r["rule"] for r in RULES).lower()
        for needle in ("transfer", "alternate", "partial", "incumbent", "forecast", "alert fatigue", "fallback", "safety stock"):
            self.assertIn(needle, text, needle)

    def test_the_reliability_bar_traces_to_the_interview(self):
        bar = SIGNALS["parameters"]["on_time_bar"]
        self.assertEqual(round(bar * 100), 90)
        br10 = next(r for r in RULES if r["id"] == "BR-10")
        self.assertTrue(any("ninety percent" in q["text"] for q in br10["quotes"]))

    def test_the_resolution_order_equals_the_rule(self):
        br17 = next(r for r in RULES if r["id"] == "BR-17")
        self.assertEqual(br17["parameter"], "resolution_order")
        self.assertEqual(PLAYBOOK["parameters"]["resolution_order"], ["transfer", "alternate_supplier", "partial_split", "incumbent_expedite"])
        quote = br17["quotes"][0]["text"]
        positions = [quote.find(k) for k in ("stock transfer", "alternate", "partial/split", "incumbent")]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn(-1, positions)

    def test_every_rule_parameter_exists_in_a_parameter_block(self):
        known = set(SIGNALS["parameters"]) | set(PLAYBOOK["parameters"])
        for rule in RULES:
            if "parameter" in rule:
                self.assertIn(rule["parameter"], known, rule["id"])


class AssumptionTests(unittest.TestCase):
    def test_each_assumption_is_complete(self):
        ids = [a["id"] for a in ASSUMPTIONS]
        self.assertEqual(ids, [f"A{i}" for i in range(1, len(ids) + 1)])
        for a in ASSUMPTIONS:
            self.assertIn(a["status"], ("open", "applied"), a["id"])
            self.assertIn(a["source"], ("not_in_data", "interview_ambiguous", "convention"), a["id"])
            self.assertIn(a["owner"], ("Materials Planning Lead", "Procurement Operations Manager"), a["id"])
            for field in ("statement", "default", "effect"):
                self.assertTrue(str(a[field]).strip(), f"{a['id']} {field}")
            self.assertTrue(a["rule_ids"], a["id"])

    def test_shown_when_uses_only_the_situations_the_code_computes(self):
        closed = {"always", "unreliable_vendor_line", "reliability_bar", "uncovered_demand", "case_raised", "overdue_demand", "overdue_inbound",
                  "partially_covered_demand",
                  "case_resolved", "transfer_considered", "suppliers_considered", "plan_uses_transfer", "plan_uses_supplier",
                  "incumbent_named", "safety_goal"}
        for a in ASSUMPTIONS:
            self.assertLessEqual(set(a.get("shown_when", [])), closed, a["id"])

    def test_every_unknown_in_the_playbook_is_an_assumption(self):
        ids = {a["id"] for a in ASSUMPTIONS}
        for item in PLAYBOOK["unknown"]:
            self.assertIn(item["assumption"], ids, item["item"])

    def test_every_value_missing_from_the_data_is_marked_unknown(self):
        """The interview mentions a premium, capacity and lead times; the data has none of them, so each must be an assumption."""
        text = " ".join(a["statement"].lower() for a in ASSUMPTIONS)
        for needle in ("transfer lead time", "transfer cost", "premium", "capacity", "near-term"):
            self.assertIn(needle, text, needle)
        attributes = {a.lower() for spec in SOURCE["objects"].values() for a in spec["attributes"]}
        for missing in ("transferleadtime", "transfercost", "premium", "capacity"):
            self.assertNotIn(missing, attributes)


class ReferenceTests(unittest.TestCase):
    """Every rule, assumption, signal and quiet-condition id that any context file mentions must exist."""

    def ids_mentioned(self, pattern):
        found = {}
        for path in context_files():
            for token in re.findall(pattern, text_of(path)):
                found.setdefault(token, set()).add(path.name)
        return found

    def test_rule_ids_resolve(self):
        known = {r["id"] for r in RULES}
        for token, files in self.ids_mentioned(r"\bBR-\d{2}\b").items():
            self.assertIn(token, known, f"{token} in {files}")

    def test_assumption_ids_resolve(self):
        known = {a["id"] for a in ASSUMPTIONS}
        for token, files in self.ids_mentioned(r"\bA\d{1,2}\b").items():
            self.assertIn(token, known, f"{token} in {files}")

    def test_signal_and_quiet_ids_resolve(self):
        signals = {s["id"] for s in SIGNALS["signals"]}
        quiet = {q["id"] for q in SIGNALS["quiet_conditions"]}
        for token, files in self.ids_mentioned(r"\bS\d\b").items():
            self.assertIn(token, signals, f"{token} in {files}")
        for token, files in self.ids_mentioned(r"\bQ\d\b").items():
            self.assertIn(token, quiet, f"{token} in {files}")

    def test_every_rule_is_used_somewhere_and_every_assumption_is_used(self):
        """A rule or assumption that nothing refers to is dead weight."""
        blob = "\n".join(text_of(p) for p in context_files() if p.name not in ("business_rules.yaml", "assumptions.yaml"))
        refs = blob + json.dumps([r.get("notes", "") for r in RULES]) + json.dumps([a["rule_ids"] for a in ASSUMPTIONS])
        for rule in RULES:
            self.assertIn(rule["id"], refs + json.dumps(SIGNALS) + json.dumps(PLAYBOOK), rule["id"])
        used = set(re.findall(r"\bA\d{1,2}\b", blob + json.dumps(RULES)))
        for a in ASSUMPTIONS:
            self.assertIn(a["id"], used, a["id"])

    def test_signals_cite_existing_rules(self):
        known = {r["id"] for r in RULES}
        for s in SIGNALS["signals"]:
            self.assertTrue(set(s["rule_ids"]) <= known, s["id"])
        for o in PLAYBOOK["options"]:
            self.assertTrue(set(o["rule_ids"]) <= known, o["id"])

    def test_assumptions_cite_existing_rules(self):
        known = {r["id"] for r in RULES}
        for a in ASSUMPTIONS:
            self.assertTrue(set(a["rule_ids"]) <= known, a["id"])


class ParameterTests(unittest.TestCase):
    def test_parameters_use_the_vocabulary_of_the_source_schema(self):
        demand = SOURCE["objects"]["MaterialRequirements"]["attributes"]
        line = SOURCE["objects"]["PurchaseDocumentLine"]["attributes"]
        vendor = SOURCE["objects"]["Vendor"]["attributes"]
        p = SIGNALS["parameters"]
        self.assertTrue(set(p["committed_demand_types"]) <= set(demand["requirementType"]["enum"]))
        self.assertTrue(set(p["forecast_demand_types"]) <= set(demand["requirementType"]["enum"]))
        self.assertFalse(set(p["committed_demand_types"]) & set(p["forecast_demand_types"]))
        self.assertEqual(set(p["committed_demand_types"]) | set(p["forecast_demand_types"]), set(demand["requirementType"]["enum"]))
        self.assertTrue(set(p["open_demand_statuses"]) <= set(demand["status"]["enum"]))
        self.assertTrue(set(p["open_inbound_line_statuses"]) <= set(line["lineStatus"]["enum"]))
        self.assertIn("Received", set(line["lineStatus"]["enum"]) - set(p["open_inbound_line_statuses"]))
        self.assertIn(p["required_quality_rating"], vendor["qualityRating"]["enum"])
        self.assertEqual(p["priority_order"], demand["priority"]["enum"], "highest first, as the schema lists them")
        self.assertIn(p["critical_priority"], p["priority_order"])
        self.assertEqual(sorted(p["case_order"]), sorted(["severity", "first_uncovered_date", "material_plant_id"]))

    def test_the_on_time_bar_is_a_proper_rate(self):
        bar = SIGNALS["parameters"]["on_time_bar"]
        self.assertIsInstance(bar, float)
        self.assertTrue(0 < bar < 1)

    def test_the_scoring_weights_are_a_flagged_proposal_over_the_declared_axes(self):
        scoring = PLAYBOOK["scoring"]
        self.assertEqual(scoring["weights_status"], "proposal")
        self.assertEqual(set(scoring["weights"]), set(scoring["axes"]))
        self.assertAlmostEqual(sum(scoring["weights"].values()), 1.0)
        self.assertEqual(set(scoring["axis_meaning"]), set(scoring["axes"]))

    def test_the_signals_and_severities_are_the_documented_ones(self):
        self.assertEqual([s["id"] for s in SIGNALS["signals"]], ["S1", "S2", "S3"])
        self.assertEqual([q["id"] for q in SIGNALS["quiet_conditions"]], ["Q1", "Q2", "Q3", "Q4", "Q5"])
        self.assertEqual(set(SIGNALS["severity"]), {"critical", "watch", "none"})

    def test_the_interview_watch_list_is_the_signal_list(self):
        names = " ".join(s["name"].lower() for s in SIGNALS["signals"])
        for needle in ("moved later", "safety stock", "unreliable vendor"):
            self.assertIn(needle, names)


class ObjectTests(unittest.TestCase):
    def test_every_object_type_has_a_file(self):
        for object_type in list(SOURCE["objects"]) + ["Event"]:
            self.assertTrue((CONTEXT / "objects" / f"{object_type}.md").is_file(), object_type)

    def test_every_attribute_is_explained(self):
        for object_type, spec in SOURCE["objects"].items():
            text = text_of(CONTEXT / "objects" / f"{object_type}.md")
            for attribute in spec["attributes"]:
                self.assertIn(f"`{attribute}`", text, f"{object_type}.{attribute}")
        text = text_of(CONTEXT / "objects" / "Event.md")
        for attribute in SOURCE["events"]["schema"]:
            self.assertIn(f"`{attribute}`", text, f"Event.{attribute}")

    def test_every_enum_value_is_explained(self):
        for object_type, spec in SOURCE["objects"].items():
            text = text_of(CONTEXT / "objects" / f"{object_type}.md")
            for attribute, meta in spec["attributes"].items():
                for value in meta.get("enum", []):
                    self.assertIn(value, text, f"{object_type}.{attribute}={value}")

    def test_no_invented_attribute_names(self):
        """Any camelCase name in backticks must be a source attribute, an event payload key, or an object or type name."""
        allowed = {a for spec in SOURCE["objects"].values() for a in spec["attributes"]}
        allowed |= set(SOURCE["events"]["schema"])
        allowed |= {k for e in SOURCE["events"]["records"] for k in e["attributes"]}
        allowed |= set(SOURCE["objects"]) | {"Event", "MaterialRequirements"}
        allowed |= {v for spec in SOURCE["objects"].values() for meta in spec["attributes"].values() for v in meta.get("enum", [])}
        for path in context_files():
            if path.suffix != ".md":
                continue
            for name in re.findall(r"`([A-Za-z]+)`", text_of(path)):
                if re.search(r"[a-z][A-Z]", name):
                    self.assertIn(name, allowed, f"{name} in {path.name}")

    def test_every_activity_in_the_data_is_listed(self):
        text = text_of(CONTEXT / "objects" / "Event.md")
        listing = next(line for line in text.splitlines() if line.startswith("**Activities in the data"))
        for activity in sorted({e["activity"] for e in SOURCE["events"]["records"]}):
            self.assertIn(f'"{activity}"', listing, activity)
        listed = set(re.findall(r'"([^"]+)"', listing))
        self.assertEqual(listed, {e["activity"] for e in SOURCE["events"]["records"]}, "the list must not name an activity the data lacks")

    def test_every_event_payload_key_is_explained(self):
        text = text_of(CONTEXT / "objects" / "Event.md")
        for key in sorted({k for e in SOURCE["events"]["records"] for k in e["attributes"]}):
            self.assertIn(key, text, key)


class RelationshipTests(unittest.TestCase):
    def test_declared_relationships_equal_the_source(self):
        mine = {(r["from"], r["to"], r["type"], r["cardinality"], r["via"]) for r in RELATIONSHIPS["declared"]}
        theirs = {(r["from"], r["to"], r["type"], r["cardinality"], r["via"]) for r in SOURCE["relationships"]}
        self.assertEqual(mine, theirs)

    def test_each_declared_relationship_states_its_table_join(self):
        for r in RELATIONSHIPS["declared"]:
            self.assertIn("=", r["table_join"]) if r["cardinality"] == "many-to-one" else self.assertIn("junction", r["table_join"])
            self.assertTrue(r["description"] and r["inverse_description"], r["type"])

    def test_the_table_joins_use_real_columns(self):
        """Every table.column named in a join exists in the relational model."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_db", ROOT / "data-model" / "build_db.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        conn = module.build_db()
        try:
            columns = {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
                       for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        for r in RELATIONSHIPS["declared"]:
            if r["cardinality"] == "many-to-one":
                for table, column in re.findall(r"(\w+)\.(\w+)", r["table_join"]):
                    self.assertIn(column, columns.get(table, set()), f"{table}.{column}")


class NoDataValueTests(unittest.TestCase):
    """The context layer describes the data; it must not contain it."""

    @staticmethod
    def forbidden():
        words = set()
        for spec in SOURCE["objects"].values():
            for record in spec["records"]:
                for attribute, value in record.items():
                    if isinstance(value, list):
                        words.update(value)
                    elif isinstance(value, str) and (attribute.endswith("Id") or attribute in
                            ("name", "plantName", "materialDescription") or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
                        words.add(value)
        for event in SOURCE["events"]["records"]:
            words.update({event["eventId"], event["timestamp"]})
            words.update(v for v in event["attributes"].values() if isinstance(v, str))
        words |= {SOURCE["metadata"]["asOfDate"], SOURCE["metadata"]["name"]}
        return sorted(w for w in words if len(w) >= 4)

    def test_no_record_value_appears_in_a_context_file(self):
        forbidden = self.forbidden()
        self.assertGreater(len(forbidden), 50, "the check must actually cover the records")
        for path in context_files():
            text = text_of(path)
            for word in forbidden:
                self.assertIsNone(re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text),
                                  f"data value {word!r} found in {path.relative_to(CONTEXT)}")

    def test_the_check_catches_a_leak(self):
        self.assertIn("MP-1010-8891", self.forbidden())
        self.assertIn("2026-09-25", self.forbidden())
        self.assertIn("Rheinmetall Components GmbH", self.forbidden())


class AgentGuideTests(unittest.TestCase):
    def test_the_guide_covers_the_core_question(self):
        text = text_of(CONTEXT / "agent_guide.md").lower()
        for needle in ("projected balance" if "projected balance" in text else "project the committed view",
                       "shortfall", "delivery date changed", "quiet", "fallback", "not in the data"):
            self.assertIn(needle, text, needle)

    def test_the_glossary_defines_the_terms_the_signals_use(self):
        text = text_of(CONTEXT / "glossary.md").lower()
        for term in ("projected balance", "committed demand", "forecast demand", "safety stock", "shortfall", "counterfactual",
                     "as-of date", "severity", "quiet", "on-time delivery rate", "spare stock", "open inbound line"):
            self.assertIn(term, text, term)


class ConsistencyTests(unittest.TestCase):
    """Rule text, parameters and assumptions must agree. These check structure and values, not wording."""

    def rule(self, rule_id):
        return next(r for r in RULES if r["id"] == rule_id)

    def assumption(self, assumption_id):
        return next(a for a in ASSUMPTIONS if a["id"] == assumption_id)

    def test_the_bar_has_one_home(self):
        """The number lives in risk_signals.yaml only; rules, assumptions, the glossary and the guide refer to it as the bar."""
        bar = SIGNALS["parameters"]["on_time_bar"]
        forms = {str(bar), "%.2f" % bar, "%.1f" % bar, "%d%%" % round(bar * 100)}
        for name in ("business_rules.yaml", "assumptions.yaml", "glossary.md", "agent_guide.md", "resolution_playbook.yaml"):
            text = text_of(CONTEXT / name)
            for form in forms:
                self.assertNotRegex(text, r"(?<![\d.])%s(?![\d])" % re.escape(form), f"{name} repeats the bar as {form}")

    def test_the_near_term_window_is_not_invented(self):
        """The interview gives no number for near-term; null means no cut-off, and the assumption that says so exists."""
        self.assertIn("near_term_window_days", SIGNALS["parameters"])
        self.assertIsNone(SIGNALS["parameters"]["near_term_window_days"])
        self.assertEqual(self.assumption("A5")["status"], "open")

    def test_the_resolution_order_is_the_options_in_order(self):
        order = PLAYBOOK["parameters"]["resolution_order"]
        self.assertEqual(order, [o["id"] for o in PLAYBOOK["options"]])
        self.assertEqual(len(set(order)), len(order))

    def test_the_event_names_the_detection_reads_exist_in_the_data(self):
        """A typo in the activity or payload attribute would make detection silently see no moved dates."""
        from app.data import Dataset
        data = Dataset()
        self.addCleanup(data.close)
        parameters = SIGNALS["parameters"]
        events = data.events(activity=parameters["date_change_activity"])
        self.assertTrue(events)
        for event in events:
            self.assertIn(parameters["old_date_attribute"], event["attributes"])
            self.assertIn(parameters["new_date_attribute"], event["attributes"])

    def test_every_parameter_is_a_value_not_a_sentence(self):
        """A parameter is a number, a flag, a name from a closed set or a list of such names. Behaviour belongs in policies."""
        option_ids = {o["id"] for o in PLAYBOOK["options"]}
        for source in (SIGNALS["parameters"], PLAYBOOK["parameters"]):
            for name, value in source.items():
                items = value if isinstance(value, list) else [value]
                for item in items:
                    self.assertIsInstance(item, (bool, int, float, str, type(None)), name)
                    if isinstance(item, str):
                        pattern = r"^[A-Za-z_ ]+$" if name == "date_change_activity" else r"^[A-Za-z_]+$"   # an activity name is a name from the data, with spaces
                        self.assertRegex(item, pattern, f"{name} holds prose: {item}")
        self.assertTrue(set(PLAYBOOK["parameters"]["resolution_order"]) <= option_ids)
        for flag in ("sender_keeps_safety_stock", "sender_spare_counts_forecast", "sender_spare_counts_own_inbound"):
            self.assertIsInstance(PLAYBOOK["parameters"][flag], bool, flag)

    def test_every_policy_cites_rules_and_assumptions_that_exist(self):
        rules, assumptions = {r["id"] for r in RULES}, {a["id"] for a in ASSUMPTIONS}
        ids = [p["id"] for p in PLAYBOOK["policies"]]
        self.assertEqual(ids, [f"P{i}" for i in range(1, len(ids) + 1)])
        for policy in PLAYBOOK["policies"]:
            self.assertTrue(policy["text"].strip(), policy["id"])
            self.assertTrue(policy["rule_ids"] or policy["assumption_ids"], policy["id"])
            self.assertTrue(set(policy["rule_ids"]) <= rules, policy["id"])
            self.assertTrue(set(policy["assumption_ids"]) <= assumptions, policy["id"])

    def test_every_sensitivity_and_unknown_is_listed_once(self):
        self.assertEqual(len(PLAYBOOK["sensitivities"]), len(set(PLAYBOOK["sensitivities"])))
        items = [u["item"] for u in PLAYBOOK["unknown"]]
        self.assertEqual(len(items), len(set(items)))

    def test_the_judgement_calls_the_interview_leaves_open_are_open(self):
        """Marking one applied would hide a customer decision from the briefing."""
        for assumption_id in ("A5", "A7", "A10", "A11", "A20", "A22"):
            self.assertEqual(self.assumption(assumption_id)["status"], "open", assumption_id)

    def test_the_context_does_not_claim_a_test_that_does_not_exist_yet(self):
        for name in ("README.md", "risk_signals.yaml", "resolution_playbook.yaml"):
            self.assertNotRegex(text_of(CONTEXT / name), r"(?i)a test (checks|keeps) that (the )?(code|tools)", name)

    def test_an_assumption_marked_as_not_in_the_dataset_is_really_not_in_the_dataset(self):
        """A claim about the data is checked against the data, so the flag cannot go stale."""
        as_of = SOURCE["metadata"]["asOfDate"]
        demands = SOURCE["objects"]["MaterialRequirements"]["records"]
        lines = SOURCE["objects"]["PurchaseDocumentLine"]["records"]
        open_lines = [l for l in lines if l["lineStatus"] in SIGNALS["parameters"]["open_inbound_line_statuses"]]
        exercised = {
            "A12": any(d["status"] == "PartiallyCovered" for d in demands),
            "A19": any(d["requirementDate"] < as_of and d["status"] in SIGNALS["parameters"]["open_demand_statuses"] for d in demands),
            "A23": any(l["confirmedDeliveryDate"] < as_of for l in open_lines),
        }
        flagged = {a["id"] for a in ASSUMPTIONS if a.get("in_dataset") is False}
        self.assertEqual(flagged, set(exercised), "the flagged assumptions and the checked ones must be the same set")
        for assumption_id, present in exercised.items():
            self.assertFalse(present, f"{assumption_id} is flagged as not in the dataset but the data contains it")

    def test_the_forecast_is_never_counted_toward_the_need_or_a_signal(self):
        self.assertFalse(set(SIGNALS["parameters"]["committed_demand_types"]) & set(SIGNALS["parameters"]["forecast_demand_types"]))
        self.assertTrue(PLAYBOOK["parameters"]["sender_spare_counts_forecast"], "A10 lets a sender's forecast limit its spare")
        self.assertFalse(PLAYBOOK["parameters"]["sender_spare_counts_own_inbound"], "A10: a sender does not rely on its own late inbound")


if __name__ == "__main__":
    unittest.main()

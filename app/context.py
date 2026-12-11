"""Read access to the context layer: parameters, policies, assumptions, rules and retrieval by topic.

Parameters have one home, the context files. Anything that needs the reliability bar or the resolution order asks this module;
no value is repeated in code. Retrieval takes a topic chosen by the caller (the model, through a tool) and matches it against
the manifest; this module never sees or reads a user's question.
"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTEXT_DIR = ROOT / "context-model"


def _yaml(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class ContextStore:
    def __init__(self, root=None):
        self.root = Path(root) if root else CONTEXT_DIR
        self.manifest = _yaml(self.root / "manifest.yaml")
        self.signals = _yaml(self.root / "risk_signals.yaml")
        self.playbook = _yaml(self.root / "resolution_playbook.yaml")
        self.rules = {r["id"]: r for r in _yaml(self.root / "business_rules.yaml")["rules"]}
        self.assumptions = {a["id"]: a for a in _yaml(self.root / "assumptions.yaml")["assumptions"]}

    # --- parameters and policies
    def parameter(self, name):
        """A parameter from the risk signals or the resolution playbook. Unknown names raise: a typo must not become a default."""
        for block in (self.signals["parameters"], self.playbook["parameters"]):
            if name in block:
                return block[name]
        raise KeyError(f"unknown parameter: {name}")

    def parameters(self):
        merged = dict(self.signals["parameters"])
        merged.update(self.playbook["parameters"])
        return merged

    def policies(self):
        return list(self.playbook["policies"])

    def constraints(self):
        return list(self.playbook["constraints"])

    # --- rules and assumptions
    def rule(self, rule_id):
        return self.rules[rule_id]

    def assumption(self, assumption_id):
        return self.assumptions[assumption_id]

    def assumptions_shown_when(self, active):
        """Ids of the assumptions written for any of the situations in `active` (see `shown_when` in assumptions.yaml)."""
        active = set(active)
        return sorted((a["id"] for a in self.assumptions.values() if active & set(a.get("shown_when", []))), key=lambda i: int(i[1:]))

    def assumptions_for(self, ids):
        """The assumptions with these ids, in id order; an unknown id raises."""
        return [self.assumptions[i] for i in sorted(set(ids), key=lambda s: int(s[1:]))]

    # --- documents
    def read(self, relative_path):
        return (self.root / relative_path).read_text(encoding="utf-8")

    def files(self):
        return list(self.manifest["files"])

    def always_documents(self):
        return [self._document(f) for f in self.manifest["files"] if f["load"] == "always"]

    def narrator_documents(self):
        """The files written for the step that writes the briefing."""
        return [self._document(f) for f in self.manifest["files"] if f["load"] == "narrator"]

    def _document(self, entry, limit=None):
        text = self.read(entry["path"])
        truncated = False
        if limit is not None and len(text) > limit:
            cut = text[:limit]
            boundary = cut.rfind("\n\n")
            text = (cut[:boundary] if boundary > limit // 2 else cut).rstrip() + "\n\n[cut: the file continues]"
            truncated = True
        return {"path": entry["path"], "title": entry["title"], "text": text, "truncated": truncated}

    def retrieve(self, topic, budget_chars=12000):
        """Files whose topics best match `topic`, best first, within a character budget.

        Returns {"documents": [...], "topics_available": [...]}. When nothing matches, documents is empty and the available
        topics are listed so the caller can ask again. The first document is always returned whole unless it alone exceeds the
        budget, in which case it is cut at a paragraph boundary and marked.
        """
        wanted = _words(topic)
        scored = []
        for entry in self.manifest["files"]:
            score = 0
            for phrase in entry["topics"]:
                phrase_words = _words(phrase)
                if phrase_words and phrase_words <= wanted:
                    score += 2 * len(phrase_words)
                elif phrase_words & wanted:
                    score += len(phrase_words & wanted)
            score += len(_words(entry["title"]) & wanted) * 0.5
            if score > 0:
                scored.append((score, entry))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["path"]))
        documents, used = [], 0
        for _, entry in scored:
            room = budget_chars - used
            if room <= 200:
                break
            doc = self._document(entry, limit=room)
            documents.append(doc)
            used += len(doc["text"])
        available = sorted({t for f in self.manifest["files"] for t in f["topics"]})
        return {"documents": documents, "topics_available": available}

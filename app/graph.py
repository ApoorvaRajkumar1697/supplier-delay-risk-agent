"""The relationship graph: every join in the system is built here, from the declarations in context-model/relationships.yaml.

The semantic layer says what relates to what and binds each relationship to the columns of the relational model (names, inverses, meaning,
key columns, named paths). This module is the one interpreter: it turns a chain of relationship names into one parameterised SELECT with
JOINs. The model that reasons sees only names and descriptions, never a column. No join is written anywhere else in the code, so adding or
correcting a relationship is an edit to the YAML. Everything that reaches the SQL text (a table, a column, a relationship) comes from
the declarations and the database schema and is checked against them when the graph loads; the only values that come from outside
(an id, a filter value, a row limit) are bound parameters.

The graph is read-only and holds no business rule: which lines are open, which demand is committed and so on are rules, applied by
the tools. It only knows how objects are connected.
"""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RELATIONSHIPS_FILE = ROOT / "context-model" / "relationships.yaml"
ANY = None      # the source of a polymorphic relationship: it can start from any object


class GraphError(Exception):
    """A relationship, object, field or path that is not in the graph. The message says what is, so a caller can correct itself."""


def _plain(value):
    return int(value) if isinstance(value, float) and value.is_integer() else value


class Relation:
    """One step between two objects, in one direction."""

    def __init__(self, name, source, target, kind, keys, cardinality, reverse, description=""):
        self.name, self.source, self.target, self.kind = name, source, target, kind
        self.keys, self.cardinality, self.reverse, self.description = keys, cardinality, reverse, description


class Graph:
    def __init__(self, spec, objects, columns):
        """spec: the loaded relationships file. objects: {object: (table, key column)}. columns: {table: [column names]}."""
        self.objects, self.columns = dict(objects), columns
        self.relations, self.paths = {}, {}
        self._declare(spec)
        self._check_columns()
        self._read_paths(spec)

    @classmethod
    def load(cls, conn, objects, path=None):
        with open(str(path or RELATIONSHIPS_FILE), encoding="utf-8") as handle:
            spec = yaml.safe_load(handle)
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        columns = {t: [row[1] for row in conn.execute('PRAGMA table_info("%s")' % t)] for t in tables}
        return cls(spec, objects, columns)

    # --------------------------------------------------------------------------------------------------------------- the declarations
    def _add(self, relation):
        if relation.name in self.relations:
            raise GraphError("the relationship name '%s' is declared twice" % relation.name)
        self.relations[relation.name] = relation

    def _declare(self, spec):
        inverse_cardinality = {"many-to-one": "one-to-many", "one-to-many": "many-to-one", "many-to-many": "many-to-many"}
        for r in spec["declared"]:
            keys = r["keys"]
            kind = "junction" if "junction" in keys else "foreign_key"
            self._add(Relation(r["type"], r["from"], r["to"], kind, keys, r["cardinality"], False, r.get("description", "")))
            self._add(Relation(r["inverse"], r["to"], r["from"], kind, keys, inverse_cardinality[r["cardinality"]], True,
                               r.get("inverse_description", "")))
        for r in spec.get("additional", []):
            source = ANY if r["kind"] == "polymorphic" else r["from"]
            self._add(Relation(r["name"], source, r["to"], r["kind"], r["keys"], r["cardinality"], False, r.get("description", "")))
        for relation in self.relations.values():
            for end in (relation.source, relation.target):
                if end is not ANY and end not in self.objects:
                    raise GraphError("the relationship '%s' names an object that does not exist: %s" % (relation.name, end))

    def _check_columns(self):
        def need(table, column, relation):
            if column not in self.columns.get(table, []):
                raise GraphError("the relationship '%s' names %s.%s, which is not in the relational model" % (relation, table, column))
        for r in self.relations.values():
            k = r.keys
            if r.kind == "foreign_key":
                need(self.objects[r.source][0] if not r.reverse else self.objects[r.target][0], k["from"], r.name)
                need(self.objects[r.target][0] if not r.reverse else self.objects[r.source][0], k["to"], r.name)
            elif r.kind == "junction":
                for column in (k["from"], k["to"]):
                    need(k["junction"], column, r.name)
            elif r.kind == "same_attribute":
                table = self.objects[r.source][0]
                need(table, k["attribute"], r.name)
                need(table, k["exclude"], r.name)
            elif r.kind == "polymorphic":
                table = self.objects[r.target][0]
                need(table, k["type_column"], r.name)
                need(table, k["id_column"], r.name)
            else:
                raise GraphError("the relationship '%s' has an unknown kind '%s'" % (r.name, r.kind))

    def _read_paths(self, spec):
        for d in spec.get("derived", []):
            if "steps" not in d:
                continue
            self.walk(d["from"], d["steps"])           # a path that does not resolve is an error at load, not at the first question
            if d["name"] in self.paths:
                raise GraphError("the path name '%s' is declared twice" % d["name"])
            self.paths[d["name"]] = {"from": d["from"], "steps": list(d["steps"]), "question": d["question"]}

    # ------------------------------------------------------------------------------------------------------------------ navigation
    def relations_from(self, obj):
        """The relationships that can be followed from an object, by name."""
        return [r for r in self.relations.values() if r.source == obj or r.source is ANY]

    def walk(self, start, steps):
        """The relations a chain of names resolves to, checked step by step. Raises GraphError with what can be followed instead."""
        if start not in self.objects:
            raise GraphError("'%s' is not an object. Objects: %s" % (start, ", ".join(sorted(self.objects))))
        current, relations = start, []
        for name in steps:
            relation = self.relations.get(name)
            if relation is None or not (relation.source == current or relation.source is ANY):
                options = ", ".join(sorted(r.name for r in self.relations_from(current)))
                raise GraphError("'%s' cannot be followed from %s. From %s you can follow: %s" % (name, current, current, options or "nothing"))
            relations.append(relation)
            current = relation.target
        return relations

    def path(self, name):
        """(start object, steps) of a named path."""
        p = self.paths[name]
        return p["from"], p["steps"]

    def end_of(self, start, steps):
        relations = self.walk(start, steps)
        return relations[-1].target if relations else start

    def fields(self, obj):
        return list(self.columns[self.objects[obj][0]])

    def chain(self, conn, start, field, value, steps, limit=None):
        """Follow the steps from the objects whose field equals the value (all of them when field is None).

        Returns (rows, truncated). Each row is a list with one dict per object along the way: the start, then each step's target.
        One SELECT with the joins built from the declarations; the value and the limit are bound parameters."""
        relations = self.walk(start, steps)
        if field is not None and field not in self.fields(start):
            raise GraphError("%s has no field '%s'. Fields: %s" % (start, field, ", ".join(self.fields(start))))
        objects = [start] + [r.target for r in relations]
        tables = [self.objects[o][0] for o in objects]
        select = ", ".join('h%d."%s" AS h%d__%d' % (i, column, i, n)
                           for i, table in enumerate(tables) for n, column in enumerate(self.columns[table]))
        sql, params = ['SELECT %s FROM "%s" h0' % (select, tables[0])], []
        for i, relation in enumerate(relations, 1):
            clause, more = self._join(relation, i, objects[i - 1], tables[i])
            sql.append(clause)
            params += more
        if field is not None:
            sql.append('WHERE CAST(h0."%s" AS TEXT) = ?' % field)
            params.append(str(value))
        sql.append("ORDER BY " + ", ".join("h%d.rowid" % i for i in range(len(tables))))
        if limit is not None:
            sql.append("LIMIT ?")
            params.append(limit + 1)
        cursor = conn.execute(" ".join(sql), params)
        found = [tuple(row) for row in cursor.fetchall()]
        rows = []
        for values in found[:limit] if limit is not None else found:
            at, row = 0, []
            for obj, table in zip(objects, tables):
                width = len(self.columns[table])
                record = {c: _plain(v) for c, v in zip(self.columns[table], values[at:at + width])}
                if "attributes" in record and obj == "Event":
                    record["attributes"] = json.loads(record["attributes"])
                row.append(record)
                at += width
            rows.append(row)
        return rows, limit is not None and len(found) > limit

    def _join(self, relation, i, previous_object, table):
        """The JOIN clause (and its bound parameters) that takes hop i-1 to hop i."""
        k, prev, nxt = relation.keys, "h%d" % (i - 1), "h%d" % i
        if relation.kind == "foreign_key":
            # declared A -> B: A holds keys.from, B holds keys.to. Forward joins B to A's column; the inverse joins A to B's column.
            target_column, previous_column = (k["from"], k["to"]) if relation.reverse else (k["to"], k["from"])
            return 'JOIN "%s" %s ON %s."%s" = %s."%s"' % (table, nxt, nxt, target_column, prev, previous_column), []
        if relation.kind == "junction":
            a, b = ("to", "from") if relation.reverse else ("from", "to")
            junction = "j%d" % i
            return ('JOIN "%s" %s ON %s."%s" = %s."%s" JOIN "%s" %s ON %s."%s" = %s."%s"' % (
                k["junction"], junction, junction, k[a], prev, self.objects[previous_object][1],
                table, nxt, nxt, self.objects[relation.target][1], junction, k[b])), []
        if relation.kind == "same_attribute":
            return 'JOIN "%s" %s ON %s."%s" = %s."%s" AND %s."%s" <> %s."%s"' % (
                table, nxt, nxt, k["attribute"], prev, k["attribute"], nxt, k["exclude"], prev, k["exclude"]), []
        return ('JOIN "%s" %s ON %s."%s" = ? AND %s."%s" = %s."%s"' % (
            table, nxt, nxt, k["type_column"], nxt, k["id_column"], prev, self.objects[previous_object][1])), [previous_object]

    # --------------------------------------------------------------------------------------------------------------------- for a reader
    def describe(self):
        """The objects (with key and fields) and the relationships that can be followed from each, as text for the model."""
        lines = ["Objects and their fields:"]
        for obj in sorted(self.objects):
            lines.append("- %s (key %s): %s" % (obj, self.objects[obj][1], ", ".join(self.fields(obj))))
        lines.append("Relationships you can follow (name -> target, how many):")
        for obj in sorted(self.objects):
            own = [r for r in self.relations.values() if r.source == obj]
            if own:
                lines.append("- from %s: %s" % (obj, "; ".join("%s -> %s (%s): %s" % (r.name, r.target, r.cardinality, r.description) for r in own)))
        for r in self.relations.values():
            if r.source is ANY:
                lines.append("- from any object: %s -> %s (%s): %s" % (r.name, r.target, r.cardinality, r.description))
        if self.paths:
            lines.append("Named paths for common questions (start object, then the names to follow in order):")
            for name, p in sorted(self.paths.items()):
                lines.append("- %s: %s Start from %s, follow [%s]." % (name, p["question"], p["from"], ", ".join(p["steps"])))
        return "\n".join(lines)

    def describe_steps(self, start, steps):
        """The plain description of each relationship followed, in order (for a person reading a result)."""
        return [{"name": r.name, "description": r.description} for r in self.walk(start, steps)]

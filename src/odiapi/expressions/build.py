"""Snapshot rows -> contract `Expression` objects with scoped binding and explicit quality (ADR 0023).

Binding uses ODI reference rows (`REF_KEY` of the placeholder) and the owner's scope; text matching is never
authoritative. Nothing is evaluated. Missing, empty and present texts stay different states.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from typing import Any

from odiapi.contracts import (
    LIMITS, Dimension, ExprNode, Expression, Origin, Quality, Reason, State, Validation,
)
from odiapi.expressions.parse import parse_expression, walk

_BOOLEAN_OPERATORS = {"=", "<>", ">", ">=", "<", "<=", "AND", "OR", "NOT", "LIKE", "IS", "IN", "BETWEEN"}
_PLAIN = {"literal", "null", "column", "operator", "cast", "case"}


def _bind(node: ExprNode, rows: dict[str, list[dict[str, Any]]], attr_ids: set[int], ns: str,
          reasons: set[Reason], counters: Counter) -> ExprNode:
    children = tuple(_bind(c, rows, attr_ids, ns, reasons, counters) for c in node.children)
    if node.kind in {"column", "variable"} and node.value and node.value.startswith("R") and node.value[1:].isdigit():
        found = rows.get(node.value, [])
        if not found:
            reasons.add(Reason.UNBOUND_REFERENCE)
            counters["unbound"] += 1
            return replace(node, children=children)
        if len(found) > 1:
            reasons.add(Reason.AMBIGUOUS_REFERENCE)
            counters["ambiguous"] += 1
            return replace(node, children=children)
        ref = found[0]
        if ref.get("attr_id") is not None:
            attr = int(ref["attr_id"])
            if attr not in attr_ids:
                reasons.add(Reason.DANGLING_ATTRIBUTE_REFERENCE)
                counters["dangling"] += 1
            counters["bound"] += 1
            return replace(node, kind="column" if node.kind == "column" else "variable",
                           binding=f"{ns}:attribute:{attr}", children=children)
        if ref.get("object_ref") is not None:
            counters["bound"] += 1
            return replace(node, kind="object" if node.kind == "column" else "variable",
                           binding=f"{ns}:object:{int(ref['object_ref'])}", children=children)
        if ref.get("comp_ref") is not None:
            counters["bound"] += 1
            return replace(node, kind="object", binding=f"{ns}:component:{int(ref['comp_ref'])}", children=children)
        reasons.add(Reason.UNBOUND_REFERENCE)
        counters["unbound"] += 1
    return replace(node, children=children) if children != node.children else node


def _inferred_type(tree: ExprNode | None) -> str | None:
    if tree is None:
        return None
    if tree.kind == "cast":
        return tree.value
    if tree.kind == "operator" and tree.value in _BOOLEAN_OPERATORS:
        return "boolean"
    if tree.kind == "literal" and tree.value:
        return "string" if tree.value.startswith("'") else "boolean" if tree.value.upper() in {"TRUE", "FALSE"} \
            else "numeric"
    return None


def build_expressions(snapshot: Any, namespace: str = "odi", dialect_hints: dict[int, str] | None = None
                      ) -> list[Expression]:
    """One `Expression` per stored expression of the snapshot, ordered by id. `dialect_hints` maps an expression id
    to a dialect only when technology evidence exists; without it no dialect is claimed."""
    rows = sorted(snapshot.detail.get("expression_text", ()), key=lambda r: int(r["id"]))
    refs: dict[int, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in snapshot.references:
        refs[int(r["expr_id"])][str(r.get("ref_key"))].append(r)
    attrs = {int(a["id"]): a for a in snapshot.attributes}
    attr_ids = set(attrs)
    types = {int(t["id"]): t for t in snapshot.detail.get("attribute_types", ())}
    out: list[Expression] = []
    for row in rows:
        eid = int(row["id"])
        state = str(row.get("raw_state") or "missing")
        text, parsed = row.get("text"), row.get("parsed_text")
        attr_id = int(row["attr_id"]) if row.get("attr_id") is not None else None
        prop_id = int(row["prop_id"]) if row.get("prop_id") is not None else None
        owner = f"{namespace}:attribute:{attr_id}" if attr_id is not None else \
            f"{namespace}:property:{prop_id}" if prop_id is not None else ""
        scope = ""
        if attr_id in attrs:
            scope = f"{namespace}:mapping:{int(attrs[attr_id]['mapping_id'])}"
        reasons: set[Reason] = set()
        counters: Counter = Counter()
        tree = None
        dialect = None
        evidence: tuple[str, ...] = ()
        too_large = int(row.get("text_length") or 0) > LIMITS.max_expression_bytes
        source = parsed if parsed else text
        if state == "present" and not too_large and source:
            result = parse_expression(source, (dialect_hints or {}).get(eid))
            tree, dialect, evidence = result.tree, result.dialect, result.dialect_evidence
            reasons.update(result.reasons)
            if tree is not None:
                if parsed:
                    tree = _bind(tree, refs.get(eid, {}), attr_ids, namespace, reasons, counters)
                    placeholders = {n.value for n in walk(result.tree) if n.kind in {"column", "variable"}
                                    and (n.value or "").startswith("R")}
                    extra = set(refs.get(eid, {})) - {str(p) for p in placeholders}
                    if extra:
                        reasons.add(Reason.AMBIGUOUS_REFERENCE)          # reference rows the text does not use
                        counters["unused_reference_rows"] = len(extra)
                else:
                    reasons.add(Reason.UNBOUND_REFERENCE)                # raw text only: names are not bindings
        elif too_large:
            reasons.add(Reason.EXPRESSION_TOO_LARGE)

        states: dict[Dimension, State] = {}
        states[Dimension.CAPTURE] = (State.KNOWN if state in {"present", "empty"} and not too_large
                                     else State.PARTIAL if too_large else State.UNKNOWN)
        if state != "present":
            states[Dimension.PARSING] = State.NOT_APPLICABLE
            states[Dimension.BINDING] = State.NOT_APPLICABLE
        else:
            nodes = list(walk(tree)) if tree is not None else []
            unsupported = any(n.kind == "unsupported" for n in nodes)
            if tree is not None:
                states[Dimension.PARSING] = State.PARTIAL if unsupported else State.KNOWN
            elif Reason.UNKNOWN_DIALECT in reasons:
                states[Dimension.PARSING] = State.PARTIAL                # it parses, but not to one meaning
            elif reasons & {Reason.PARSE_ERROR, Reason.EXPRESSION_TOO_LARGE}:
                states[Dimension.PARSING] = State.UNSUPPORTED
            else:
                states[Dimension.PARSING] = State.UNKNOWN
            wanted = [n for n in nodes if n.kind in {"column", "variable", "object"}
                      and (n.value or "").startswith("R")]
            if tree is None:
                states[Dimension.BINDING] = State.UNKNOWN
            elif not parsed:
                states[Dimension.BINDING] = State.UNKNOWN if any(n.kind == "column" for n in nodes) \
                    else State.NOT_APPLICABLE
            elif not wanted and not any(n.binding for n in nodes):
                states[Dimension.BINDING] = State.NOT_APPLICABLE
            else:
                bad = counters["unbound"] + counters["ambiguous"] + counters["dangling"]
                states[Dimension.BINDING] = State.KNOWN if not bad else State.PARTIAL
            kinds = {n.kind for n in nodes}
            states[Dimension.SEMANTIC_COVERAGE] = (State.UNKNOWN if tree is None else
                                                   State.UNSUPPORTED if tree.kind == "unsupported" else
                                                   State.KNOWN if kinds <= _PLAIN and not unsupported
                                                   else State.PARTIAL)
        declared = None
        if attr_id in types:
            t = types[attr_id]
            declared = t.get("internal_type") or t.get("external_type") or t.get("source_type")
        inferred = _inferred_type(tree)
        states[Dimension.TYPE_DIALECT] = State.PARTIAL if (declared or inferred) else State.UNKNOWN
        out.append(Expression(
            id=f"{namespace}:expression:{eid}", origin=Origin.SOURCE, raw_state=state, owner=owner, scope=scope,
            raw=text if state == "present" else None, parsed_source=parsed if parsed else None,
            branch=f"cp:{int(row['cp_id'])}" if row.get("cp_id") is not None else None,
            tree=tree, dialect=dialect, dialect_evidence=evidence, original_type=declared, inferred_type=inferred,
            quality=Quality.of(states, reasons, Validation.PENDING)))
    return out


def summarize(expressions: list[Expression]) -> dict[str, int]:
    """Counts by reason and by raw state: vocabulary keys only, safe for the outgoing contract (W12)."""
    counts: Counter = Counter()
    for e in expressions:
        counts["total"] += 1
        for r in e.quality.reasons:
            counts[r.value] += 1
    return dict(sorted(counts.items()))

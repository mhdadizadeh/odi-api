"""Derivation of column lineage from exact-layer rows by the rules of the catalog (ADR 0012, 0014).

Pure functions over extractor rows. Every fact carries `(rule id, rule version, evidence)`; evidence is a tuple of
`(ODI table, primary key)` pairs. A component type no rule covers is reported as opaque, never skipped silently.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from odiapi.contracts import Reason, legacy_completeness
from odiapi.derive.catalog import Rule
from odiapi.semantics.build import role_of

Evidence = tuple[tuple[str, int], ...]

DIRECT_RULE = "edge.direct.attribute-expression"
PASS_RULE = "edge.direct.pass-through"
CONDITION_RULE = "edge.indirect.condition"
TARGET_RULE = "role.target.integration-km"


def _truthy(value: Any) -> bool:
    return str(value).strip().upper() in {"1", "Y", "T", "TRUE"}


def _is_storage(comp: Mapping[str, Any]) -> bool:
    return _truthy(comp.get("is_storage")) or str(comp.get("comp_type", "")).upper() == "DATASTORE"


@dataclass(frozen=True)
class AttributeEdge:
    source_attr: int
    target_attr: int
    subtype: str                      # identity | transformation
    rule: str
    rule_version: int
    evidence: Evidence


@dataclass(frozen=True)
class ColumnRef:
    """A column of a datastore in a mapping: exact when `column_id` is known, otherwise scoped to its attribute."""
    table_id: int | None
    column_id: int | None
    name: str | None
    attribute_id: int
    mapping_id: int
    component_id: int = 0

    @property
    def exact(self) -> bool:
        return self.column_id is not None


@dataclass(frozen=True)
class ColumnEdge:
    source: ColumnRef
    target: ColumnRef | None           # None: the whole target dataset (indirect)
    target_component: int
    kind: str                          # direct | indirect
    subtype: str                       # identity | transformation | <property name>
    rule: str
    rule_version: int
    evidence: Evidence
    mapping_id: int
    role: str = "unclassified"        # filter_predicate | join_predicate | having_predicate | grouping | ...


@dataclass(frozen=True)
class DatasetEdge:
    """Dataset -> dataset flow that no column edge explains (ADR 0014): kept visible, never dropped."""
    source_component: int
    target_component: int
    mapping_id: int
    reason: str                        # opaque_component | no_column_trace
    basis: str                         # marker | structure (the target set came from the marker or from the shape)
    via: tuple[int, ...]               # component ids the data passes through


@dataclass
class Derived:
    attribute_edges: list[AttributeEdge] = field(default_factory=list)
    column_edges: list[ColumnEdge] = field(default_factory=list)
    completeness: dict[tuple[int, int], str] = field(default_factory=dict)   # (mapping, target attribute) -> status
    reasons: dict[tuple[int, int], frozenset[str]] = field(default_factory=dict)   # why a status is not complete
    targets: dict[int, set[int]] = field(default_factory=dict)               # mapping -> marked target components
    role_unknown_mappings: set[int] = field(default_factory=set)
    dataset_edges: list[DatasetEdge] = field(default_factory=list)
    target_refs: dict[tuple[int, int], ColumnRef] = field(default_factory=dict)   # (mapping, attribute) -> column
    components: dict[int, Mapping[str, Any]] = field(default_factory=dict)
    forward: dict[int, set[int]] = field(default_factory=dict)
    attribute_incoming: dict[int, list[AttributeEdge]] = field(default_factory=dict)   # the provenance DAG
    leaf_trace: dict[int, dict[int, tuple[bool, Any]]] = field(default_factory=dict)   # attr -> leaf -> (identity, edge)
    component_coverage: Counter = field(default_factory=Counter)             # (type, "rule id" | "opaque") -> n
    counters: Counter = field(default_factory=Counter)

    def provenance(self, target_attr: int, leaf: int, limit: int = 500) -> tuple[AttributeEdge, ...]:
        """Every attribute edge on any path from `leaf` to `target_attr`, taken from the shared DAG (no path
        enumeration). `ColumnEdge.evidence` shows one sample path; this is the whole derivation, bounded by `limit`."""
        seen, stack, found = {target_attr}, [target_attr], []
        while stack and len(found) < limit:
            for edge in self.attribute_incoming.get(stack.pop(), ()):
                src = edge.source_attr
                if src != leaf and leaf not in self.leaf_trace.get(src, {}):
                    continue
                found.append(edge)
                if src not in seen:
                    seen.add(src)
                    stack.append(src)
        return tuple(found[:limit])

    def path(self, source: int, target: int) -> tuple[int, ...]:
        """Components between two datastores of a mapping (shortest, through non-storage components)."""
        queue, seen = deque([(source, ())]), {source}
        while queue:
            node, via = queue.popleft()
            for nxt in self.forward.get(node, ()):
                if nxt in seen or nxt not in self.components:
                    continue
                seen.add(nxt)
                if nxt == target:
                    return via
                if not _is_storage(self.components[nxt]):
                    queue.append((nxt, via + (nxt,)))
        return ()

    def report(self) -> dict[str, Any]:
        """Counts only (no names): what the rules covered and how complete the target columns are."""
        by_rule: Counter = Counter(e.rule for e in self.column_edges)
        return {
            "attribute_edges": len(self.attribute_edges),
            "column_edges": len(self.column_edges),
            "column_edges_by_rule": dict(sorted(by_rule.items())),
            "column_edges_by_kind": dict(sorted(Counter(e.kind for e in self.column_edges).items())),
            "dataset_edges": len(self.dataset_edges),
            "dataset_edges_by_reason": dict(sorted(Counter(e.reason for e in self.dataset_edges).items())),
            "unresolved_source_columns": sum(1 for e in self.column_edges if not e.source.exact),
            "completeness": dict(sorted(Counter(self.completeness.values()).items())),
            "completeness_reasons": dict(sorted(Counter(r for rs in self.reasons.values() for r in rs).items())),
            "component_coverage": {f"{t}:{r}": n for (t, r), n in sorted(self.component_coverage.items())},
            "mappings_role_unknown": len(self.role_unknown_mappings),
            "mappings_with_several_targets": sum(1 for t in self.targets.values() if len(t) > 1),
            "counters": dict(sorted(self.counters.items())),
        }


def derive(components: Iterable[Mapping[str, Any]], attributes: Iterable[Mapping[str, Any]],
           expressions: Iterable[Mapping[str, Any]], references: Iterable[Mapping[str, Any]],
           properties: Iterable[Mapping[str, Any]], connections: Iterable[Mapping[str, Any]],
           physical_nodes: Iterable[Mapping[str, Any]], rules: Mapping[str, Rule],
           columns: Any | None = None) -> Derived:
    out = Derived()
    comps = {int(c["comp_id"]): c for c in components}
    ctype = {cid: str(c["comp_type"]).upper() for cid, c in comps.items()}

    def covering(rule_id: str) -> frozenset[str]:
        r = rules.get(rule_id)
        return r.component_types if r else frozenset()

    direct_types, pass_types = covering(DIRECT_RULE), covering(PASS_RULE)
    cond_types, target_types = covering(CONDITION_RULE), covering(TARGET_RULE)

    # -- coverage: every component instance has a rule or is opaque --------------------------------------------
    for cid, t in ctype.items():
        names = [rid for rid, types in ((DIRECT_RULE, direct_types), (PASS_RULE, pass_types),
                                        (CONDITION_RULE, cond_types), (TARGET_RULE, target_types)) if t in types]
        for rid in names or ["opaque"]:
            out.component_coverage[(t, rid)] += 1

    attrs = {int(a["id"]): a for a in attributes}
    by_attr_expr: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    by_prop_expr: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for e in expressions:
        if e.get("attr_id") is not None:
            by_attr_expr[int(e["attr_id"])].append(e)
        elif e.get("prop_id") is not None:
            by_prop_expr[int(e["prop_id"])].append(e)
    refs_of: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for r in references:
        refs_of[int(r["expr_id"])].append(r)

    # -- direct edges between attributes -----------------------------------------------------------------------
    # Inputs are visited in id order, so the result does not depend on the order the extractors returned rows.
    incoming: dict[int, list[AttributeEdge]] = defaultdict(list)
    rule = rules.get(DIRECT_RULE)
    local: dict[int, set[str]] = defaultdict(set)   # attribute -> why its own expressions cannot be fully traced
    for attr_id in sorted(attrs):
        a = attrs[attr_id]
        t = ctype.get(int(a["comp_id"]), "")
        for e in sorted(by_attr_expr.get(attr_id, ()), key=lambda x: int(x["id"])):
            if _truthy(e.get("is_empty")):
                out.counters["empty_expressions"] += 1
                continue
            rs = sorted(refs_of.get(int(e["id"]), []), key=lambda r: int(r["id"]))
            source_attrs = [r for r in rs if r.get("attr_id") is not None]
            object_refs = sum(1 for r in rs if r.get("object_ref") is not None)
            comp_refs = sum(1 for r in rs if r.get("comp_ref") is not None)
            out.counters["object_references"] += object_refs
            out.counters["component_references"] += comp_refs
            if rule is None or t not in direct_types:
                continue
            if comp_refs:
                local[attr_id].add(Reason.COMPONENT_REFERENCE.value)
            if not source_attrs:
                # no column dependency is not a proof of a literal: it can be a variable, a function, an object
                # or something the extractors do not show (Q-03)
                local[attr_id].add(Reason.OBJECT_REFERENCE.value if object_refs else Reason.NO_COLUMN_DEPENDENCY.value)
                continue
            subtype = "identity" if _truthy(e.get("is_identity")) and len(source_attrs) == 1 else "transformation"
            for r in source_attrs:
                src = int(r["attr_id"])
                if src not in attrs:
                    out.counters["dangling_attribute_references"] += 1
                    local[attr_id].add(Reason.DANGLING_ATTRIBUTE_REFERENCE.value)
                    continue
                edge = AttributeEdge(src, attr_id, subtype, rule.id, rule.version,
                                     (("SNP_MAP_EXPR", int(e["id"])), ("SNP_MAP_EXPR_REF", int(r["id"]))))
                out.attribute_edges.append(edge)
                incoming[attr_id].append(edge)
    for edges in incoming.values():
        edges.sort(key=lambda x: x.evidence)

    # pass-through components must not own attributes (reported, not hidden)
    for a in attrs.values():
        if ctype.get(int(a["comp_id"])) in pass_types:
            out.counters["pass_through_with_attributes"] += 1

    # -- leaves of every attribute (memoised, cycle-safe) ------------------------------------------------------
    memo: dict[int, dict[int, tuple[bool, Any]]] = {}   # attr -> {leaf attr: (identity only, first edge to it)}
    cyclic: set[int] = set()

    def leaves(start: int) -> dict[int, tuple[bool, Any]]:
        """Source attributes of `start` through direct edges, post-order with memo (no path enumeration)."""
        visiting: set[int] = set()
        stack: list[tuple[int, bool]] = [(start, False)]
        while stack:
            node, done = stack.pop()
            if node in memo:
                continue
            if not done:
                if node in visiting:
                    continue
                visiting.add(node)
                stack.append((node, True))
                for edge in incoming.get(node, ()):
                    if edge.source_attr not in memo and edge.source_attr not in visiting:
                        stack.append((edge.source_attr, False))
                continue
            result: dict[int, tuple[bool, Any]] = {}
            ins = incoming.get(node)
            if not ins:
                result[node] = (True, None)
            else:
                for edge in ins:
                    sub = memo.get(edge.source_attr)
                    if sub is None:                      # back edge of a cycle
                        out.counters["attribute_cycles"] += 1
                        cyclic.add(node)
                        continue
                    for leaf, (ident, _) in sub.items():
                        value = ident and edge.subtype == "identity"
                        if leaf in result:
                            result[leaf] = (result[leaf][0] and value, result[leaf][1])
                        else:
                            result[leaf] = (value, edge)     # the first edge in id order carries the sample path
            memo[node] = result
            visiting.discard(node)
        return memo[start]

    for attr_id in sorted(incoming):
        leaves(attr_id)
    for attr_id in cyclic:
        local[attr_id].add(Reason.ATTRIBUTE_CYCLE.value)

    # -- what cannot be traced reaches every dependent output, through any number of hops (Q-01..Q-03) ----------
    consumers: dict[int, set[int]] = defaultdict(set)
    for e in out.attribute_edges:
        consumers[e.source_attr].add(e.target_attr)
    inherited: dict[int, set[str]] = {k: set(v) for k, v in local.items()}
    pending = list(inherited)
    while pending:
        node = pending.pop()
        for nxt in consumers.get(node, ()):
            have = inherited.setdefault(nxt, set())
            if not inherited[node] <= have:
                have |= inherited[node]
                pending.append(nxt)
    out.attribute_incoming, out.leaf_trace = dict(incoming), memo

    def sample_evidence(attr_id: int, leaf: int) -> Evidence:
        """Evidence rows of one real path from the target attribute down to `leaf` (a sample, see `provenance`)."""
        evidence: Evidence = ()
        node = attr_id
        for _ in range(len(attrs) + 1):
            if node == leaf:
                break
            edge = memo[node][leaf][1]
            evidence += edge.evidence
            node = edge.source_attr
        return evidence + (("SNP_MAP_ATTR", attr_id), ("SNP_MAP_ATTR", leaf))

    def column_of(attr_id: int) -> ColumnRef | None:
        a = attrs[attr_id]
        if ctype.get(int(a["comp_id"])) not in {"DATASTORE"} or (a.get("ref_id") is None and not a.get("ref_guid")
                                                                  and not a.get("ref_name")):
            return None
        comp = comps[int(a["comp_id"])]
        table_id = comp.get("table_id")
        column_id, name = None, a.get("ref_name")
        if columns is not None:
            hit = (columns.by_id.get(int(a["ref_id"])) if a.get("ref_id") is not None else None) \
                or (columns.by_guid.get(str(a["ref_guid"])) if a.get("ref_guid") else None) \
                or (columns.by_name.get((int(table_id), str(name))) if table_id is not None and name else None)
            if hit is not None:
                column_id, name = int(hit["id"]), hit.get("name", name)
                table_id = int(hit["table_id"])
        return ColumnRef(int(table_id) if table_id is not None else None, column_id,
                         str(name) if name is not None else None, attr_id, int(a["mapping_id"]),
                         int(a["comp_id"]))

    # -- targets by the marker rule ----------------------------------------------------------------------------
    marked: dict[int, set[int]] = defaultdict(set)
    marker_rule = rules.get(TARGET_RULE)
    marker_comps = {int(n["component_id"]) for n in physical_nodes
                    if n.get("component_id") is not None and n.get("integration_km") is not None}
    mappings = {int(c["mapping_id"]) for c in comps.values()}
    for cid in marker_comps:
        c = comps.get(cid)
        if c is not None and marker_rule is not None and ctype[cid] in target_types:
            marked[int(c["mapping_id"])].add(cid)
    out.targets = dict(marked)
    out.role_unknown_mappings = {m for m in mappings if m not in marked}

    # -- column edges: every target datastore attribute traced to its source columns ---------------------------
    # Quality is three separate questions: were the dependencies all found (dependency coverage), do the source
    # columns resolve, does the target column resolve. Any "no" withdraws `complete`; the reasons say which.
    for attr_id in sorted(attrs):
        a = attrs[attr_id]
        if ctype.get(int(a["comp_id"])) != "DATASTORE":
            continue
        own = inherited.get(attr_id, set())
        if not incoming.get(attr_id) and not own:
            continue                                  # a plain source column, or an unmapped one: nothing derived
        mapping_id = int(a["mapping_id"])
        target = column_of(attr_id)
        reasons = set(own)
        produced = False
        if incoming.get(attr_id):
            for leaf, (ident, _) in sorted(leaves(attr_id).items()):
                col = column_of(leaf)
                if col is not None:
                    produced = True
                    out.column_edges.append(ColumnEdge(
                        source=col, target=target, target_component=int(a["comp_id"]), kind="direct",
                        subtype="identity" if ident else "transformation", rule=DIRECT_RULE,
                        rule_version=rule.version if rule else 0,
                        evidence=sample_evidence(attr_id, leaf), mapping_id=mapping_id))
                    if not col.exact:
                        reasons.add(Reason.UNRESOLVED_SOURCE_COLUMN.value)
                elif inherited.get(leaf):
                    continue                          # the reason is already carried by the leaf itself
                else:
                    if ctype.get(int(attrs[leaf]["comp_id"])) not in direct_types:
                        reasons.add(Reason.OPAQUE_COMPONENT.value)
                    else:
                        reasons.add(Reason.UNRESOLVED_LEAF.value)
                    out.counters["unresolved_leaves"] += 1
            if not produced and not reasons:
                reasons.add(Reason.NO_TRACEABLE_SOURCE.value)
        if target is None or not target.exact:
            reasons.add(Reason.UNRESOLVED_TARGET_COLUMN.value)
        out.completeness[(mapping_id, attr_id)] = legacy_completeness(reasons)
        if reasons:
            out.reasons[(mapping_id, attr_id)] = frozenset(reasons)
        if target is not None:
            out.target_refs[(mapping_id, attr_id)] = target

    # -- indirect edges: conditions of a component reach the marked targets downstream ------------------------
    prop_comp = {int(p["id"]): (int(p["comp_id"]) if p.get("comp_id") is not None else None, p.get("name"))
                 for p in properties}
    forward: dict[int, set[int]] = defaultdict(set)
    for cn in connections:
        forward[int(cn["from_comp"])].add(int(cn["to_comp"]))

    def downstream_targets(start: int, mapping: int) -> set[int]:
        seen, queue, hit = {start}, deque([start]), set()
        while queue:
            for nxt in forward.get(queue.popleft(), ()):
                if nxt in seen:
                    continue
                seen.add(nxt)
                queue.append(nxt)
                if nxt in marked.get(mapping, ()):
                    hit.add(nxt)
        return hit

    cond = rules.get(CONDITION_RULE)
    seen_edges: set[tuple] = set()
    for prop_id, exprs in sorted(by_prop_expr.items()):
        comp_id, name = prop_comp.get(prop_id, (None, None))
        if comp_id is None or comp_id not in comps:
            out.counters["property_expressions_without_component"] += len(exprs)
            continue
        if cond is None or ctype[comp_id] not in cond_types:
            out.counters["property_expressions_on_opaque_components"] += len(exprs)
            continue
        mapping = int(comps[comp_id]["mapping_id"])
        if mapping in out.role_unknown_mappings:
            out.counters["conditions_without_target_role"] += len(exprs)
            continue
        targets = downstream_targets(comp_id, mapping)
        for e in sorted(exprs, key=lambda x: int(x["id"])):
            for r in sorted(refs_of.get(int(e["id"]), ()), key=lambda x: int(x["id"])):
                if r.get("attr_id") is None or int(r["attr_id"]) not in attrs:
                    continue
                for leaf in leaves(int(r["attr_id"])) or {int(r["attr_id"]): True}:
                    col = column_of(leaf)
                    if col is None:
                        continue
                    for tgt in targets:
                        key = (col.attribute_id, tgt, str(name))
                        if key in seen_edges:
                            continue
                        seen_edges.add(key)
                        out.column_edges.append(ColumnEdge(
                            source=col, target=None, target_component=tgt, kind="indirect",
                            subtype=str(name), rule=cond.id, rule_version=cond.version,
                            evidence=(("SNP_MAP_PROP", prop_id), ("SNP_MAP_EXPR", int(e["id"])),
                                      ("SNP_MAP_EXPR_REF", int(r["id"]))), mapping_id=mapping,
                            role=role_of(ctype[comp_id], name)))
    out.components, out.forward = comps, dict(forward)
    covered = {(e.source.component_id, e.target_component) for e in out.column_edges}
    backward: dict[int, set[int]] = defaultdict(set)
    for a, bs in forward.items():
        for b in bs:
            backward[b].add(a)
    opaque_types = {t for (t, r) in out.component_coverage if r == "opaque"} | {
        t for t in set(ctype.values()) if not any(t in types for types in
                                                  (direct_types, pass_types, cond_types, target_types))}
    by_mapping: dict[int, list[int]] = defaultdict(list)
    for cid, c in comps.items():
        by_mapping[int(c["mapping_id"])].append(cid)
    for mapping_id, cids in by_mapping.items():
        storage = [cid for cid in cids if _is_storage(comps[cid])]
        if mapping_id in marked:
            targets, basis = marked[mapping_id], "marker"
        else:
            targets = {cid for cid in storage if backward.get(cid) and not forward.get(cid)}
            basis = "structure"
        for tgt in sorted(targets):
            seen, queue, found = {tgt}, deque([(tgt, ())]), {}
            while queue:
                node, via = queue.popleft()
                for prev in backward.get(node, ()):
                    if prev in seen or prev not in comps:
                        continue
                    seen.add(prev)
                    if _is_storage(comps[prev]):
                        found[prev] = via
                    else:
                        queue.append((prev, (prev,) + via))
            for src, via in sorted(found.items()):
                if src == tgt or (src, tgt) in covered:
                    continue
                reason = "opaque_component" if any(ctype.get(v) in opaque_types for v in via) else "no_column_trace"
                out.dataset_edges.append(DatasetEdge(src, tgt, mapping_id, reason, basis, via))
    return out

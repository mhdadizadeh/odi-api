"""Table level as a projection of the derived store (ADR 0014, 0019).

This module is the only place that constructs `TableEdge`; `tests/test_architecture.py` enforces it. A table edge
exists because a column edge (direct or indirect) explains it, or as an `opaque` dataset edge that keeps a flow
the rules cannot explain visible.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from odiapi.derive import Derived
from odiapi.lineage.tables import TableEdge, TableLineage, node_for


def project_tables(derived: Derived, now: dt.datetime | None = None) -> TableLineage:
    comps = derived.components
    lineage = TableLineage(built_at=(now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           mappings=len({c["mapping_id"] for c in comps.values()}))
    grouped: dict[tuple, dict[str, Any]] = {}

    def add(src: int, tgt: int, mapping_id: int, basis: str, rule: str | None, via: tuple[int, ...]) -> None:
        if src not in comps or tgt not in comps:
            return
        s, t = node_for(comps[src]), node_for(comps[tgt])
        if s.key == t.key:
            return
        ident = (s.key, t.key, mapping_id)
        entry = grouped.get(ident)
        if entry is None:
            lineage.nodes.setdefault(s.key, s)
            lineage.nodes.setdefault(t.key, t)
            grouped[ident] = {"src": src, "tgt": tgt, "basis": basis, "rules": set(), "via": via,
                              "resolved": s.resolved and t.resolved, "s": s, "t": t}
            entry = grouped[ident]
        if rule:
            entry["rules"].add(rule)
        if basis == "derived":                 # a derived explanation outranks an opaque one
            entry["basis"] = "derived"
            entry["via"] = entry["via"] or via

    for e in derived.column_edges:
        add(e.source.component_id, e.target_component, e.mapping_id, "derived", e.rule,
            derived.path(e.source.component_id, e.target_component))
    for d in derived.dataset_edges:
        add(d.source_component, d.target_component, d.mapping_id, "opaque", None, d.via)

    for (source, target, mapping_id), g in grouped.items():
        names = tuple(str(comps[c]["comp_name"]) for c in g["via"] if c in comps)
        confidence = "opaque" if g["basis"] == "opaque" else "resolved" if g["resolved"] else "name-only"
        lineage.edges.append(TableEdge(source=source, target=target, mapping_id=mapping_id,
                                       mapping_name=str(comps[g["src"]].get("mapping_name", "")),
                                       confidence=confidence, via=names, rules=tuple(sorted(g["rules"]))))
    lineage.edges.sort(key=lambda e: (e.source, e.target, e.mapping_id))
    for e in lineage.edges:
        lineage._out[e.source].append(e)
        lineage._in[e.target].append(e)
    return lineage

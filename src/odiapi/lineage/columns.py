"""Column-level view of the derived store (R3, R4): nodes are columns, flows are the direct column edges.

Pure data structure built from a `Derived` result; the same facts feed the table projection, so a flow shown here
can never contradict the table view (ADR 0014).
"""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from odiapi.derive import Derived
from odiapi.exact import ColumnIndex

_RANK = {"complete": 0, "partial": 1, "opaque": 2}


@dataclass(frozen=True)
class ColumnNode:
    key: str                        # MODEL.TABLE.COLUMN, or ?<mapping>.<attribute>.<name> when unresolved
    table_key: str | None           # MODEL.TABLE
    table_id: int | None
    column_id: int | None
    name: str
    resolved: bool


@dataclass(frozen=True)
class ColumnFlow:
    source: str
    target: str                     # a column key (direct) or a table key (indirect)
    kind: str                       # direct | indirect
    subtype: str                    # identity | transformation | property name
    mapping_id: int
    mapping_name: str
    rules: tuple[str, ...]


@dataclass
class ColumnSubgraph:
    root: str
    direction: str
    depth: int
    nodes: list[ColumnNode]
    flows: list[ColumnFlow]
    truncated: bool = False


@dataclass
class ColumnLineage:
    nodes: dict[str, ColumnNode] = field(default_factory=dict)
    flows: list[ColumnFlow] = field(default_factory=list)
    completeness: dict[str, str] = field(default_factory=dict)          # target column key -> worst status
    _in: dict[str, list[ColumnFlow]] = field(default_factory=lambda: defaultdict(list), repr=False)
    _out: dict[str, list[ColumnFlow]] = field(default_factory=lambda: defaultdict(list), repr=False)
    _by_table: dict[int, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list), repr=False)
    _indirect_in: dict[str, list[ColumnFlow]] = field(default_factory=lambda: defaultdict(list), repr=False)

    @classmethod
    def build(cls, derived: Derived, columns: ColumnIndex, table_keys: Mapping[int, str]) -> "ColumnLineage":
        """`table_keys` maps a table id to its table node key (`MODEL.TABLE`)."""
        out = cls()
        comps = derived.components

        def node(ref) -> ColumnNode:
            if ref.exact:
                col = columns.by_id[ref.column_id]
                tid = int(col["table_id"])
                tkey = table_keys.get(tid)
                key = f"{tkey}.{col['name']}" if tkey else f"?{ref.mapping_id}.{ref.attribute_id}.{col['name']}"
                return ColumnNode(key, tkey, tid, ref.column_id, str(col["name"]), tkey is not None)
            name = ref.name or "?"
            return ColumnNode(f"?{ref.mapping_id}.{ref.attribute_id}.{name}", None, ref.table_id, None, name, False)

        grouped: dict[tuple, dict[str, Any]] = {}
        for e in derived.column_edges:
            src = node(e.source)
            out.nodes.setdefault(src.key, src)
            mapping_name = str(comps.get(e.target_component, {}).get("mapping_name", ""))
            if e.kind == "direct" and e.target is not None:
                tgt = node(e.target)
                out.nodes.setdefault(tgt.key, tgt)
                target_key = tgt.key
            else:
                tcomp = comps.get(e.target_component, {})
                tid = tcomp.get("table_id")
                target_key = table_keys.get(int(tid)) if tid is not None else None
                if target_key is None:
                    continue
            ident = (src.key, target_key, e.kind, e.subtype, e.mapping_id)
            entry = grouped.setdefault(ident, {"rules": set(), "mapping_name": mapping_name})
            entry["rules"].add(e.rule)
        for (s, t, kind, subtype, mapping_id), g in grouped.items():
            flow = ColumnFlow(s, t, kind, subtype, mapping_id, g["mapping_name"], tuple(sorted(g["rules"])))
            out.flows.append(flow)
            if kind == "direct":
                out._out[s].append(flow)
                out._in[t].append(flow)
            else:
                out._indirect_in[t].append(flow)
        out.flows.sort(key=lambda f: (f.source, f.target, f.mapping_id, f.kind, f.subtype))

        for (mapping_id, attr_id), status in derived.completeness.items():
            ref = derived.target_refs.get((mapping_id, attr_id))
            if ref is None:
                continue
            n = node(ref)
            out.nodes.setdefault(n.key, n)
            if _RANK[status] >= _RANK.get(out.completeness.get(n.key, "complete"), 0):
                out.completeness[n.key] = status

        for col in columns.by_id.values():
            out._by_table[int(col["table_id"])].append(col)
        return out

    # -- queries -----------------------------------------------------------------------------------------------
    def columns_of(self, table_id: int, table_key: str) -> list[dict[str, Any]]:
        rows = []
        for col in sorted(self._by_table.get(table_id, ()), key=lambda c: (c.get("position") or 0, str(c["name"]))):
            key = f"{table_key}.{col['name']}"
            rows.append({"key": key, "name": str(col["name"]), "column_id": int(col["id"]),
                         "completeness": self.completeness.get(key),
                         "sources": len(self._in.get(key, ())), "targets": len(self._out.get(key, ()))})
        return rows

    def resolve_key(self, key: str) -> str:
        if key in self.nodes:
            return key
        matches = [k for k in self.nodes if k.upper() == key.upper()]
        if len(matches) == 1:
            return matches[0]
        raise KeyError(key)

    def stats(self) -> dict[str, Any]:
        counts = {s: sum(1 for v in self.completeness.values() if v == s) for s in _RANK}
        return {"columns_with_flows": len({f.source for f in self.flows if f.kind == "direct"}
                                          | {f.target for f in self.flows if f.kind == "direct"}),
                "column_flows": sum(1 for f in self.flows if f.kind == "direct"),
                "dataset_conditions": sum(1 for f in self.flows if f.kind == "indirect"),
                "target_columns": counts}

    def upstream(self, key: str, depth: int = 3, max_edges: int = 2000) -> ColumnSubgraph:
        return self._walk(key, depth, self._in, lambda f: f.source, "upstream", max_edges)

    def downstream(self, key: str, depth: int = 3, max_edges: int = 2000) -> ColumnSubgraph:
        return self._walk(key, depth, self._out, lambda f: f.target, "downstream", max_edges)

    def conditions_of(self, table_key: str) -> list[ColumnFlow]:
        """Columns whose values select or join the rows of a table (indirect, dataset level)."""
        return list(self._indirect_in.get(table_key, ()))

    def _walk(self, key, depth, index, other, direction, max_edges) -> ColumnSubgraph:
        try:
            key = self.resolve_key(key)
        except KeyError:                      # a column without any flow is a valid, empty answer
            pass
        seen_nodes, seen_flows = {key}, {}
        frontier, truncated = deque([(key, 0)]), False
        while frontier and not truncated:
            current, level = frontier.popleft()
            if level >= depth:
                continue
            for f in index.get(current, ()):
                ident = (f.source, f.target, f.mapping_id, f.subtype)
                if ident in seen_flows:
                    continue
                if len(seen_flows) >= max_edges:
                    truncated = True
                    break
                seen_flows[ident] = f
                nxt = other(f)
                if nxt not in seen_nodes:
                    seen_nodes.add(nxt)
                    frontier.append((nxt, level + 1))
        nodes = [self.nodes[k] for k in sorted(seen_nodes) if k in self.nodes]
        if key not in self.nodes:
            nodes.insert(0, ColumnNode(key, key.rpartition(".")[0] or None, None, None, key.rpartition(".")[2], True))
        return ColumnSubgraph(key, direction, depth, nodes,
                              sorted(seen_flows.values(), key=lambda f: (f.source, f.target, f.mapping_id)), truncated)

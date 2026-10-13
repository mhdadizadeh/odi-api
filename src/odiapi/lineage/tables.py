"""Table-level lineage: data types and queries. Edges are created only by `lineage/projection.py` (ADR 0014)."""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

@dataclass(frozen=True)
class TableNode:
    """A datastore of the repository (ADR 0013): `key` is `MODEL_CODE.TABLE`, unique by two ODI unique keys.

    A reference that no step of the resolution chain resolves is a node of its own, scoped to its mapping and
    component (`?<mapping id>.<component id>.<name>`); it is never merged with another node.
    """
    key: str
    model_code: str | None      # the ODI model code (the qualified name of a datastore starts with it)
    name: str
    resolved: bool
    table_id: int | None = None     # SNP_TABLE.I_TABLE
    mapping_id: int | None = None   # set only for an unresolved node


@dataclass(frozen=True)
class TableEdge:
    source: str
    target: str
    mapping_id: int
    mapping_name: str
    confidence: str     # "resolved": derived, both ends exact; "name-only": derived, an end unresolved; "opaque"
    via: tuple[str, ...] = ()   # names of the components the data flows through (joins, filters...)
    rules: tuple[str, ...] = () # rule ids of the column edges behind this edge (empty for an opaque edge)


@dataclass
class Subgraph:
    root: str
    direction: str
    depth: int
    nodes: list[TableNode]
    edges: list[TableEdge]
    truncated: bool = False


@dataclass
class TableLineage:
    nodes: dict[str, TableNode] = field(default_factory=dict)
    edges: list[TableEdge] = field(default_factory=list)
    built_at: str = ""
    mappings: int = 0
    _out: dict[str, list[TableEdge]] = field(default_factory=lambda: defaultdict(list), repr=False)
    _in: dict[str, list[TableEdge]] = field(default_factory=lambda: defaultdict(list), repr=False)

    # -- queries ----------------------------------------------------------------------------------------------
    def search(self, text: str, limit: int = 50) -> list[TableNode]:
        needle = text.strip().upper()
        hits = [n for n in self.nodes.values() if needle in n.key.upper()]
        hits.sort(key=lambda n: (not n.key.upper().endswith("." + needle), n.key))
        return hits[:limit]

    def resolve_key(self, key: str) -> str:
        """The node key for user input: exact match, else the only node equal ignoring letter case."""
        if key in self.nodes:
            return key
        matches = [k for k in self.nodes if k.upper() == key.upper()]
        if len(matches) == 1:
            return matches[0]
        raise KeyError(key)

    def upstream(self, key: str, depth: int = 3, max_edges: int = 2000) -> Subgraph:
        return self._walk(key, depth, self._in, lambda e: e.source, "upstream", max_edges)

    def downstream(self, key: str, depth: int = 3, max_edges: int = 2000) -> Subgraph:
        return self._walk(key, depth, self._out, lambda e: e.target, "downstream", max_edges)

    def stats(self) -> dict[str, Any]:
        return {"built_at": self.built_at, "mappings": self.mappings, "tables": len(self.nodes),
                "unresolved_tables": sum(1 for n in self.nodes.values() if not n.resolved),
                "edges": len(self.edges),
                "name_only_edges": sum(1 for e in self.edges if e.confidence == "name-only"),
                "opaque_edges": sum(1 for e in self.edges if e.confidence == "opaque")}

    def _walk(self, key: str, depth: int, index: Mapping[str, list[TableEdge]], other, direction: str,
              max_edges: int) -> Subgraph:
        key = self.resolve_key(key)
        seen_nodes = {key}
        seen_edges: dict[tuple, TableEdge] = {}
        frontier = deque([(key, 0)])
        truncated = False
        while frontier:
            current, level = frontier.popleft()
            if level >= depth:
                continue
            for edge in index.get(current, ()):
                ident = (edge.source, edge.target, edge.mapping_id)
                if ident in seen_edges:
                    continue
                if len(seen_edges) >= max_edges:
                    truncated = True
                    break
                seen_edges[ident] = edge
                nxt = other(edge)
                if nxt not in seen_nodes:
                    seen_nodes.add(nxt)
                    frontier.append((nxt, level + 1))
            if truncated:
                break
        return Subgraph(root=key, direction=direction, depth=depth,
                        nodes=[self.nodes[k] for k in sorted(seen_nodes)],
                        edges=sorted(seen_edges.values(), key=lambda e: (e.source, e.target, e.mapping_id)),
                        truncated=truncated)


def node_for(comp: Mapping[str, Any]) -> TableNode:
    """Component rows come from `odiapi.exact.resolve_components`: `table_id` is set when a reference resolved."""
    if comp.get("table_id") is not None:
        model_code, name = str(comp["model_code"]), str(comp["table_name"])
        return TableNode(key=f"{model_code}.{name}", model_code=model_code, name=name, resolved=True,
                         table_id=int(comp["table_id"]))
    name = str(comp["comp_name"]).strip()
    mapping_id = int(comp["mapping_id"])
    return TableNode(key=f"?{mapping_id}.{int(comp['comp_id'])}.{name}", model_code=None, name=name,
                     resolved=False, mapping_id=mapping_id)

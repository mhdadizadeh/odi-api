"""Semantic-model and graph contracts (ADR 0021): expression, operation, workflow step, physical binding, profile
result and the renderer-neutral graph. Standard library only; no parser, HTTP or UI types appear here."""
from __future__ import annotations

from dataclasses import dataclass

from odiapi.contracts.core import Evidence, Origin, Quality

NODE_KINDS = frozenset({"literal", "null", "column", "variable", "object", "function", "operator", "cast", "case",
                        "aggregate", "window", "subquery", "unsupported"})
RAW_STATES = frozenset({"present", "empty", "missing"})
PORT_DIRECTIONS = frozenset({"in", "out"})
PLACEMENTS = frozenset({"configured", "observed"})
GRAPH_KINDS = frozenset({"odi_object", "operation", "dataset", "column", "workflow_step", "expression", "opaque"})
EDGE_KINDS = frozenset({"direct", "indirect", "control", "contains", "reference"})


@dataclass(frozen=True)
class ExprNode:
    """One node of an ordered syntax tree. Operand order is the order of `children`; `a-b` is not `b-a`."""
    kind: str
    value: str | None = None             # operator symbol, function name or literal text
    children: tuple["ExprNode", ...] = ()
    raw: str | None = None               # source text kept for `unsupported` nodes
    binding: str | None = None           # `SourceId.id` of the bound object, when ODI references establish it


@dataclass(frozen=True)
class Expression:
    id: str
    origin: Origin
    raw_state: str                       # present | empty | missing (a missing text is not an empty one)
    owner: str
    scope: str
    raw: str | None = None               # the text unchanged
    parsed_source: str | None = None     # the text ODI stored after its own parsing, when it exists
    branch: str | None = None
    tree: ExprNode | None = None
    dialect: str | None = None
    dialect_evidence: tuple[str, ...] = ()
    original_type: str | None = None
    inferred_type: str | None = None
    quality: Quality = Quality()
    evidence: Evidence | None = None


@dataclass(frozen=True)
class Port:
    name: str
    direction: str
    position: int


@dataclass(frozen=True)
class Operation:
    id: str
    origin: Origin
    kind: str
    ports: tuple[Port, ...] = ()
    inputs: tuple[str, ...] = ()             # ordered
    outputs: tuple[str, ...] = ()
    field_expressions: tuple[str, ...] = ()
    predicates: tuple[str, ...] = ()
    grouping: tuple[str, ...] = ()
    ordering: tuple[str, ...] = ()
    write_intent: str | None = None
    unsupported: tuple[str, ...] = ()        # parameter names kept but not interpreted
    parameters: tuple[tuple[str, str], ...] = ()   # (name, raw value) of interpreted-as-parameter properties; 1.1
    quality: Quality = Quality()
    evidence: Evidence | None = None


@dataclass(frozen=True)
class WorkflowStep:
    id: str
    origin: Origin
    raw_type: str
    position: int
    on_success: str | None = None
    on_failure: str | None = None
    invokes: str | None = None
    unsupported: tuple[str, ...] = ()
    parameters: tuple[tuple[str, str], ...] = ()   # retry and exit settings kept as stored; 1.2
    quality: Quality = Quality()
    evidence: Evidence | None = None


@dataclass(frozen=True)
class PhysicalBinding:
    logical: str                             # `SourceId.id`
    placement: str                           # configured | observed: never mixed
    namespace: str
    schema: str | None
    table: str | None
    context: str | None = None
    catalog: str | None = None
    column: str | None = None
    quality: Quality = Quality()
    evidence: Evidence | None = None


@dataclass(frozen=True)
class ProfileResult:
    standard: str
    version: str
    profile: str
    supported: tuple[str, ...] = ()
    omissions: tuple[str, ...] = ()
    losses: tuple[str, ...] = ()
    extensions: tuple[str, ...] = ()
    reverse_links: tuple[tuple[str, str], ...] = ()    # (exported item, origin id), many to many


@dataclass(frozen=True)
class GraphPort:
    id: str
    name: str
    direction: str


@dataclass(frozen=True)
class GraphNode:
    id: str
    kind: str
    label: str                               # display text only: never an identity
    group: str | None = None
    ports: tuple[GraphPort, ...] = ()
    quality: Quality | None = None
    source_id: str | None = None


@dataclass(frozen=True)
class GraphEdge:
    id: str
    source: str
    target: str
    kind: str
    source_port: str | None = None
    target_port: str | None = None
    label: str | None = None
    quality: Quality | None = None


@dataclass(frozen=True)
class Graph:
    """Renderer-neutral subgraph: no field is specific to a drawing library (serial plan section 5a)."""
    snapshot_id: str
    root: str | None
    nodes: tuple[GraphNode, ...] = ()
    edges: tuple[GraphEdge, ...] = ()
    truncated: bool = False
    hidden_nodes: int = 0
    hidden_edges: int = 0

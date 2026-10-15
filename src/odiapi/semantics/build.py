"""Operation semantics per component family (ADR 0024). Pure functions over a `SourceSnapshot` and its expressions.

Only property encodings established by evidence get a role; every other property is retained by name as
unsupported. `FAMILIES` is the loss matrix: what each family interprets and what it does not.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from odiapi.contracts import (
    Dimension, Evidence, EvidenceRef, Expression, Operation, Origin, Port, Quality, Reason, State, Validation, worse,
)

FILTER, JOIN, HAVING, GROUPING, ORDERING, UNCLASSIFIED = (
    "filter_predicate", "join_predicate", "having_predicate", "grouping", "ordering", "unclassified")


@dataclass(frozen=True)
class Family:
    kind: str
    status: str                                   # interpreted | partial | generic
    roles: dict[str, str]                         # property definition name -> role
    parameters: tuple[str, ...] = ()              # property names whose value is kept as a raw parameter
    retained: tuple[str, ...] = ()                # known names kept but not interpreted
    loss: tuple[str, ...] = ()                    # what this handler does not interpret
    production_observed: bool = False


_GENERIC_LOSS = ("component-specific properties", "semantics of the transformation")

FAMILIES: dict[str, Family] = {f.kind.upper(): f for f in (
    Family("datastore", "interpreted", {}, loss=("storage and loading options",), production_observed=True),
    Family("expression", "interpreted", {}, production_observed=True),
    Family("filter", "interpreted", {"FILTER_CONDITION": FILTER}, production_observed=True),
    Family("join", "partial", {"JOIN_CONDITION": JOIN}, ("JOIN_TYPE",),
           ("DERIVED_FROM", "DERIVED_JOINS", "JOIN_SOURCE_ORDER"),
           ("join type meaning", "derived join structure", "source order encoding"), True),
    Family("lookup", "partial", {"JOIN_CONDITION": JOIN}, (),
           ("DERIVED_FROM", "DERIVED_JOINS", "JOIN_SOURCE_ORDER"),
           ("lookup cardinality", "no-match behaviour", "default row handling"), True),
    Family("aggregate", "partial", {"HAVING": HAVING, "MANUAL GROUP BY CLAUSE": GROUPING}, (), (),
           ("grouping function per attribute", "automatic group by"), True),
    Family("set", "partial", {}, (), (), ("set operator variant", "branch order meaning"), True),
    Family("sorter", "generic", {}, (), (), ("sort keys and direction (property name not established)",), True),
    Family("distinct", "generic", {}, (), (), _GENERIC_LOSS, True),
    Family("outputsignature", "generic", {}, (), (), _GENERIC_LOSS, True),
    Family("pivot", "generic", {}, (), (), _GENERIC_LOSS + ("pivot keys and value mapping",), True),
    Family("unpivot", "generic", {}, (), (), _GENERIC_LOSS + ("unpivot keys and value mapping",), True),
    Family("subqueryfilter", "generic", {}, (), (), _GENERIC_LOSS + ("subquery predicate",), True),
)}


def role_of(comp_type: str, property_name: str | None) -> str:
    family = FAMILIES.get(str(comp_type).upper())
    if family is None or property_name is None:
        return UNCLASSIFIED
    return family.roles.get(str(property_name), UNCLASSIFIED)


def family_matrix() -> list[dict[str, Any]]:
    """The loss matrix as plain data (documentation and tests)."""
    return [{"kind": f.kind, "status": f.status, "production_observed": f.production_observed,
             "interpreted_properties": sorted(f.roles) + list(f.parameters), "retained": list(f.retained),
             "not_interpreted": list(f.loss)} for f in sorted(FAMILIES.values(), key=lambda f: f.kind)]


def _port_key(cp: dict[str, Any]) -> tuple:
    return (int(cp.get("cp_order") or 0), int(cp.get("cp_pos") or 0), int(cp["id"]))


def build_operations(snapshot: Any, expressions: list[Expression], namespace: str = "odi",
                     derived: Any | None = None) -> list[Operation]:
    """One `Operation` per component, ordered by component id."""
    comps = {int(c["comp_id"]): c for c in snapshot.components}
    cps = snapshot.detail.get("connection_points", ())
    ends = snapshot.detail.get("connection_ends", ())
    cps_of: dict[int, list[dict[str, Any]]] = defaultdict(list)
    cp_comp: dict[int, int] = {}
    for cp in cps:
        cps_of[int(cp["comp_id"])].append(cp)
        cp_comp[int(cp["id"])] = int(cp["comp_id"])
    upstream: dict[int, list[tuple[int, int, int]]] = defaultdict(list)     # comp -> [(input cp order, cp, from comp)]
    downstream: dict[int, list[int]] = defaultdict(list)
    if ends and cps:
        order = {int(cp["id"]): _port_key(cp) for cp in cps}
        for e in ends:
            if e.get("start_cp_id") is None or e.get("end_cp_id") is None:
                continue                      # a connection without both ends is not an input relation
            s, t = int(e["start_cp_id"]), int(e["end_cp_id"])
            if s in cp_comp and t in cp_comp:
                upstream[cp_comp[t]].append((order[t], t, cp_comp[s]))      # type: ignore[arg-type]
                downstream[cp_comp[s]].append(cp_comp[t])
    else:
        for c in snapshot.connections:
            upstream[int(c["to_comp"])].append(((0, 0, 0), 0, int(c["from_comp"])))        # type: ignore[arg-type]
            downstream[int(c["from_comp"])].append(int(c["to_comp"]))

    attr_comp = {int(a["id"]): int(a["comp_id"]) for a in snapshot.attributes}
    position = {int(t["id"]): (int(t["position"]) if str(t.get("position") or "").lstrip("-").isdigit() else 0)
                for t in snapshot.detail.get("attribute_types", ())}
    props = {int(p["id"]): p for p in snapshot.properties}
    values_of: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for v in snapshot.detail.get("property_values", ()):
        if v.get("comp_id") is not None:
            values_of[int(v["comp_id"])].append(v)
    marked = {int(n["component_id"]) for n in snapshot.physical_nodes
              if n.get("component_id") is not None and n.get("integration_km") is not None}
    field_of: dict[int, list[tuple[tuple, str]]] = defaultdict(list)
    role_exprs: dict[tuple[int, str], list[str]] = defaultdict(list)
    quality_of: dict[int, list[Quality]] = defaultdict(list)
    prop_names: dict[int, set[str]] = defaultdict(set)
    for e in expressions:
        eid = int(e.id.rsplit(":", 1)[1])
        if e.owner.startswith(f"{namespace}:attribute:"):
            attr = int(e.owner.rsplit(":", 1)[1])
            comp = attr_comp.get(attr)
            if comp is not None:
                field_of[comp].append(((position.get(attr, 0), attr, eid), e.id))
                quality_of[comp].append(e.quality)
        elif e.owner.startswith(f"{namespace}:property:"):
            prop = int(e.owner.rsplit(":", 1)[1])
            p = props.get(prop)
            if p is not None and p.get("comp_id") is not None:
                comp = int(p["comp_id"])
                role = role_of(comps.get(comp, {}).get("comp_type", ""), p.get("name"))
                role_exprs[(comp, role)].append(e.id)
                quality_of[comp].append(e.quality)
    for p in props.values():
        if p.get("comp_id") is not None and p.get("name"):
            prop_names[int(p["comp_id"])].add(str(p["name"]))

    out: list[Operation] = []
    for cid in sorted(comps):
        c = comps[cid]
        ctype = str(c["comp_type"]).upper()
        family = FAMILIES.get(ctype)
        ports = tuple(Port(str(cp.get("name") or ""), "in" if str(cp.get("direction")).upper().startswith("I")
                           else "out", i) for i, cp in enumerate(sorted(cps_of.get(cid, ()), key=_port_key)))
        inputs = tuple(f"{namespace}:operation:{src}" for _, _, src in sorted(upstream.get(cid, ())))
        outputs = tuple(dict.fromkeys(f"{namespace}:operation:{dst}" for dst in sorted(set(downstream.get(cid, ())))))
        fields = tuple(eid for _, eid in sorted(field_of.get(cid, ())))
        interpreted = set(family.roles) | set(family.parameters) if family else set()
        names = prop_names.get(cid, set())
        unsupported = tuple(sorted(n for n in names if n not in interpreted))
        parameters = tuple((str(v["definition_name"]), str(v["value"])) for v in sorted(
            values_of.get(cid, ()), key=lambda v: int(v["id"]))
            if family and v.get("definition_name") in family.parameters and v.get("value_state") == "present")
        reasons: list[Reason] = []
        states = {Dimension.CAPTURE: State.KNOWN}
        if family is None:
            states[Dimension.SEMANTIC_COVERAGE] = State.UNSUPPORTED
            reasons.append(Reason.OPAQUE_COMPONENT)
        else:
            states[Dimension.SEMANTIC_COVERAGE] = {"interpreted": State.KNOWN, "partial": State.PARTIAL,
                                                   "generic": State.UNKNOWN}[family.status]
            if unsupported:
                reasons.append(Reason.PROPERTY_ENCODING_UNKNOWN)
                if states[Dimension.SEMANTIC_COVERAGE] is State.KNOWN:
                    states[Dimension.SEMANTIC_COVERAGE] = State.PARTIAL
        binding: State | None = None
        parsing: State | None = None
        reason_set = set(reasons)
        for q in quality_of.get(cid, ()):
            state = dict(q.states).get(Dimension.BINDING, State.NOT_APPLICABLE)
            binding = state if binding is None else worse(binding, state)
            pstate = dict(q.states).get(Dimension.PARSING, State.NOT_APPLICABLE)
            parsing = pstate if parsing is None else worse(parsing, pstate)
            reason_set |= set(q.reasons)
        if binding is not None:
            states[Dimension.BINDING] = binding
        states[Dimension.PARSING] = parsing if parsing is not None else State.NOT_APPLICABLE
        if derived is not None:        # lineage coverage: is this component type covered by a rule of the derivation
            rules = {rule for (kind, rule) in derived.component_coverage if kind == ctype}
            states[Dimension.LINEAGE_COVERAGE] = State.KNOWN if rules - {"opaque"} else State.UNSUPPORTED
        merged = Quality.of(states, reason_set, Validation.PENDING)
        ev = Evidence(f"op.{ctype.lower()}", 1, (EvidenceRef("SNP_MAP_COMP", str(cid)),))
        out.append(Operation(
            id=f"{namespace}:operation:{cid}", origin=Origin.DERIVED, kind=ctype.lower(), ports=ports,
            inputs=inputs, outputs=outputs, field_expressions=fields,
            predicates=tuple(role_exprs.get((cid, FILTER), []) + role_exprs.get((cid, JOIN), [])
                             + role_exprs.get((cid, HAVING), [])),
            grouping=tuple(role_exprs.get((cid, GROUPING), ())), ordering=tuple(role_exprs.get((cid, ORDERING), ())),
            write_intent=("write" if cid in marked else "read") if ctype == "DATASTORE" else None,
            unsupported=unsupported, parameters=parameters, quality=merged, evidence=ev))
    return out

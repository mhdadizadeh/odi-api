"""Typed read service over the semantic model (ADR 0025). Every route needs a session; detail routes need the
snapshot id they were discovered under, so a client can never mix two snapshots. Source text (labels, expressions)
is returned only to authenticated callers and never appears in URLs, errors or logs."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Query

from odiapi.contracts import (
    CONTRACT_VERSION, LIMITS, ContractError, Dimension, Graph, GraphEdge, GraphNode, GraphPort, Quality, Reason,
    State, Validation, decode_cursor, encode_cursor, to_dict, version_string,
)
from odiapi.profiles import column_lineage_events, expressions_to_plan
from odiapi.snapshot import StaleSnapshot



def _order(value: Any) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 10**9


def native_fields(detail: dict[str, Any], ids: dict[str, str]
                  ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int], str]:
    """Stored attributes per shown component, ordered by port order and stored position; nothing is inferred.

    An attribute whose connection point is not a port of a shown component is not placed. The type is the stored
    data-server type text when present, else the stored internal type text, both uninterpreted."""
    if "attribute_types" not in detail or "connection_points" not in detail:
        return {}, {}, "not_collected"
    ports = {str(cp["id"]): cp for cp in detail["connection_points"] if str(cp.get("comp_id")) in ids}
    rows: dict[str, list[tuple[Any, Any]]] = {}
    for a in detail["attribute_types"]:
        cp = ports.get(str(a.get("cp_id")))
        if cp is not None:
            rows.setdefault(ids[str(cp["comp_id"])], []).append((cp, a))
    fields, truncated = {}, {}
    for cid, items in rows.items():
        items.sort(key=lambda r: (_order(r[0].get("cp_order")), _order(r[0].get("cp_pos")), _order(r[0]["id"]),
                                  _order(r[1].get("position")), _order(r[1]["id"])))
        if len(items) > LIMITS.max_page_size:
            truncated[cid] = len(items) - LIMITS.max_page_size
        fields[cid] = [{"name": str(a.get("name") or ""), "type": a.get("external_type") or a.get("internal_type"),
                        "position": a.get("position"), "port": str(cp.get("name") or ""),
                        "direction": "in" if str(cp.get("direction") or "").upper().startswith("I") else "out"}
                       for cp, a in items[:LIMITS.max_page_size]]
    return fields, truncated, "available"

def representation_router(lineage: Any, current_user: Callable[..., str],
                          configured_default: str = "") -> APIRouter:
    router = APIRouter(prefix="/api/model", tags=["model"], dependencies=[Depends(current_user)])

    def model_of(snapshot: str):
        try:
            return lineage.model(snapshot)
        except StaleSnapshot:
            raise HTTPException(status_code=409, detail="snapshot is no longer available; reload from the current one") \
                from None

    @router.get("/capabilities")
    def capabilities() -> dict[str, Any]:
        info = lineage.published().source.info
        return {"contract_version": version_string(CONTRACT_VERSION),
                "limits": to_dict(LIMITS),
                "snapshot_capabilities": list(info.capabilities),
                "vocabulary": {"dimensions": [d.value for d in Dimension], "states": [s.value for s in State],
                               "reasons": [r.value for r in Reason], "validation": [v.value for v in Validation]}}

    @router.get("/snapshot")
    def snapshot() -> dict[str, Any]:
        source = lineage.published().source
        return {"info": to_dict(source.info), "counts": dict(sorted(source.counts.items())),
                "missing": {k: list(v) for k, v in sorted(source.missing.items())}, "notes": list(source.notes),
                "last_refresh_error": lineage.info()["last_refresh_error"]}

    @router.get("/mappings")
    def mappings(snapshot: str = Query(..., min_length=1, max_length=100), q: str = Query("", max_length=200),
                 limit: int = Query(50, ge=1, le=LIMITS.max_page_size), cursor: str = Query("", max_length=400)
                 ) -> dict[str, Any]:
        model = model_of(snapshot)
        context = q.casefold()
        cursor_context = sha256(context.encode()).hexdigest()
        try:
            start = decode_cursor(cursor, snapshot, cursor_context) if cursor else 0
        except ContractError as err:
            raise HTTPException(status_code=409, detail=str(err)) from None
        items = [{"id": mid, "name": m["name"], "operations": m["operations"]}
                 for mid, m in sorted(model.mappings.items())
                 if not context or context in m["name"].casefold()]
        page = items[start:start + limit]
        more = start + limit < len(items)
        return {"snapshot_id": snapshot, "items": page, "total": len(items),
                "next_cursor": encode_cursor(snapshot, start + limit, cursor_context) if more else None}

    def _quality(q: Quality) -> dict[str, Any]:
        return to_dict(q)

    @router.get("/mapping-source")
    def mapping_source(snapshot: str = Query(..., min_length=1, max_length=100),
                       mapping: int = Query(..., ge=0)) -> dict[str, Any]:
        """Native components and explicit evidence links; never infer origins from display names."""
        model = model_of(snapshot)
        if mapping not in model.mappings:
            raise HTTPException(status_code=404, detail="unknown mapping")
        source = lineage.get(snapshot).source
        components = sorted((c for c in source.components if int(c["mapping_id"]) == mapping),
                            key=lambda c: int(c["comp_id"]))
        shown = components[:LIMITS.max_graph_nodes]
        ids = {str(c["comp_id"]): f"{model.namespace}:component:{c['comp_id']}" for c in shown}
        ports_of: dict[str, list[dict[str, Any]]] = {}
        for cp in source.detail.get("connection_points", ()):
            ports_of.setdefault(str(cp["comp_id"]), []).append(cp)

        def native_ports(comp_id: Any) -> tuple[GraphPort, ...]:
            rows = sorted(ports_of.get(str(comp_id), ()), key=lambda p: (int(p.get("cp_order") or 0),
                                                                          int(p.get("cp_pos") or 0), int(p["id"])))
            return tuple(GraphPort(f"{ids[str(comp_id)]}#{p['id']}", str(p.get("name") or ""),
                                   "in" if str(p.get("direction") or "").upper().startswith("I") else "out")
                         for p in rows[:LIMITS.max_page_size])

        nodes = tuple(GraphNode(ids[str(c["comp_id"])], "odi_object", str(c.get("comp_name") or ""),
                                ports=native_ports(c["comp_id"]), source_id=ids[str(c["comp_id"])]) for c in shown)
        edges = tuple(GraphEdge(f"{model.namespace}:connection:{c['conn_id']}",
                                ids[str(c["from_comp"])], ids[str(c["to_comp"])], "direct")
                      for c in sorted(source.connections, key=lambda c: int(c["conn_id"]))
                      if str(c["from_comp"]) in ids and str(c["to_comp"]) in ids)
        links = sorted({(ids[ref.key], op.id) for op in model.operations_of(mapping) if op.evidence
                        for ref in op.evidence.inputs if ref.table == "SNP_MAP_COMP" and ref.key in ids})
        hidden_edges = max(0, len(edges) - LIMITS.max_graph_edges)
        graph = Graph(snapshot, nodes[0].id if nodes else None, nodes, edges[:LIMITS.max_graph_edges],
                      len(components) > len(shown) or hidden_edges > 0, len(components) - len(shown), hidden_edges)
        fields, truncated, availability = native_fields(source.detail, ids)
        return {"graph": to_dict(graph),
                "components": [{"id": ids[str(c["comp_id"])], "type": str(c.get("comp_type") or "unknown")}
                               for c in shown],
                "origin_links": [{"source_id": src, "operation_id": op} for src, op in links],
                "fields": fields, "fields_truncated": truncated, "fields_availability": availability}

    @router.get("/graph")
    def graph(snapshot: str = Query(..., min_length=1, max_length=100), mapping: int = Query(..., ge=0)
              ) -> dict[str, Any]:
        model = model_of(snapshot)
        if mapping not in model.mappings:
            raise HTTPException(status_code=404, detail="unknown mapping")
        ops = model.operations_of(mapping)
        shown = ops[:LIMITS.max_graph_nodes]
        ids = {o.id for o in shown}
        nodes = tuple(GraphNode(
            id=o.id, kind="operation", label=f"{model.labels.get(o.id, '')} ({o.kind})", source_id=o.id,
            ports=tuple(GraphPort(f"{o.id}#{p.position}", p.name, p.direction) for p in o.ports), quality=o.quality)
            for o in shown)
        edges, seen = [], set()
        for o in shown:
            for src in o.inputs:
                key = (src, o.id)
                if src in ids and key not in seen:
                    seen.add(key)
                    edges.append(GraphEdge(f"{src}->{o.id}", src, o.id, "direct"))
        hidden_edges = max(0, len(edges) - LIMITS.max_graph_edges)
        edges = edges[:LIMITS.max_graph_edges]
        g = Graph(snapshot, shown[0].id if shown else None, nodes, tuple(edges),
                  truncated=len(ops) > len(shown) or hidden_edges > 0,
                  hidden_nodes=len(ops) - len(shown), hidden_edges=hidden_edges)
        return to_dict(g)

    @router.get("/operations")
    def operation(snapshot: str = Query(..., min_length=1, max_length=100),
                  id: str = Query(..., min_length=1, max_length=200)) -> dict[str, Any]:
        model = model_of(snapshot)
        op = model.operations.get(id)
        if op is None:
            raise HTTPException(status_code=404, detail="unknown operation")
        return {"snapshot_id": snapshot, "label": model.labels.get(id, ""), "mapping_id": model.mapping_of.get(id),
                "datastore_id": model.table_of.get(id), "operation": to_dict(op),
                "labels": {oid: model.labels.get(oid, "") for oid in (*op.inputs, *op.outputs)}}

    @router.get("/expressions")
    def expression(snapshot: str = Query(..., min_length=1, max_length=100),
                   id: str = Query(..., min_length=1, max_length=200)) -> dict[str, Any]:
        model = model_of(snapshot)
        ex = model.expressions.get(id)
        if ex is None:
            raise HTTPException(status_code=404, detail="unknown expression")
        return {"snapshot_id": snapshot, "operation_id": model.operation_of.get(id), "expression": to_dict(ex)}

    @router.get("/evidence")
    def evidence(snapshot: str = Query(..., min_length=1, max_length=100),
                 id: str = Query(..., min_length=1, max_length=200)) -> dict[str, Any]:
        model = model_of(snapshot)
        item = model.operations.get(id) or model.expressions.get(id)
        if item is None:
            raise HTTPException(status_code=404, detail="unknown item")
        return {"snapshot_id": snapshot, "id": id, "origin": item.origin.value,
                "evidence": to_dict(item.evidence) if item.evidence else None}


    @router.get("/contexts")
    def contexts(snapshot: str = Query(..., min_length=1, max_length=100)) -> dict[str, Any]:
        topo = model_of(snapshot).topology
        default = topo.default_context()
        return {"snapshot_id": snapshot, "default": default.code if default else None,
                "items": [{"id": c.id, "code": c.code, "name": c.name, "is_default": c.is_default}
                          for c in sorted(topo.contexts.values(), key=lambda c: c.id)]}

    @router.get("/physical")
    def physical(snapshot: str = Query(..., min_length=1, max_length=100),
                 context: str = Query("", max_length=100), table_id: int = Query(..., ge=0)) -> dict[str, Any]:
        model = model_of(snapshot)
        ctx, source = model.topology.context(context or None, configured_default or None)
        if context and ctx is None:
            raise HTTPException(status_code=404, detail="unknown context")
        table = model.tables.get(table_id)
        if table is None:
            raise HTTPException(status_code=404, detail="unknown datastore")
        view = model.physical(ctx.code if ctx else None, configured_default or None)
        return {"snapshot_id": snapshot, "context": ctx.code if ctx else None, "context_source": source,
                "binding": to_dict(view["bindings"][table_id])}

    @router.get("/physical/merges")
    def merges(snapshot: str = Query(..., min_length=1, max_length=100),
               context: str = Query("", max_length=100)) -> dict[str, Any]:
        model = model_of(snapshot)
        ctx, source = model.topology.context(context or None, configured_default or None)
        if context and ctx is None:
            raise HTTPException(status_code=404, detail="unknown context")
        view = model.physical(ctx.code if ctx else None, configured_default or None)
        shown = view["merges"][:LIMITS.max_page_size]
        counts: dict[str, int] = {}
        for b in view["bindings"].values():
            key = "resolved" if b.namespace else "unresolved"
            counts[key] = counts.get(key, 0) + 1
        return {"snapshot_id": snapshot, "context": view["context"], "context_source": source, "counts": counts,
                "merges": shown, "truncated": len(view["merges"]) > len(shown)}


    @router.get("/packages")
    def packages(snapshot: str = Query(..., min_length=1, max_length=100),
                 limit: int = Query(100, ge=1, le=LIMITS.max_page_size)) -> dict[str, Any]:
        wf = model_of(snapshot).workflow
        rows = [{"id": pid, "name": p["name"], "steps": len(wf.package_steps.get(pid, []))}
                for pid, p in sorted(wf.packages.items())]
        return {"snapshot_id": snapshot, "items": rows[:limit], "total": len(rows), "truncated": len(rows) > limit}

    @router.get("/inventory")
    def inventory(snapshot: str = Query(..., min_length=1, max_length=100)) -> dict[str, Any]:
        wf = model_of(snapshot).workflow
        counters = {k: v for k, v in wf.inventory.items() if not k.startswith("_")}
        return {"snapshot_id": snapshot, "kinds": counters, "step_reasons": wf.inventory.get("_reasons", {})}

    @router.get("/workflow")
    def workflow(snapshot: str = Query(..., min_length=1, max_length=100), package: int = Query(..., ge=0)
                 ) -> dict[str, Any]:
        wf = model_of(snapshot).workflow
        if package not in wf.packages:
            raise HTTPException(status_code=404, detail="unknown package")
        ids = wf.package_steps.get(package, [])[:LIMITS.max_graph_nodes]
        known = set(ids)
        source_steps = {f"{model_of(snapshot).namespace}:step:{s['id']}": s
                        for s in lineage.get(snapshot).source.detail.get('wf_steps', ())}
        nodes = tuple(GraphNode(id=i, kind="workflow_step", label=str(source_steps.get(i, {}).get('name') or
                                wf.steps[i].raw_type or "step"), source_id=i,
                                quality=wf.steps[i].quality) for i in ids)
        edges = []
        for i in ids:
            step = wf.steps[i]
            for kind, target in (("success", step.on_success), ("failure", step.on_failure)):
                if target and target in known:
                    edges.append(GraphEdge(f"{i}-{kind}->{target}", i, target, "control", label=kind))
        total = len(wf.package_steps.get(package, []))
        g = Graph(snapshot, ids[0] if ids else None, nodes, tuple(edges[:LIMITS.max_graph_edges]),
                  truncated=total > len(ids) or len(edges) > LIMITS.max_graph_edges,
                  hidden_nodes=total - len(ids), hidden_edges=max(0, len(edges)-LIMITS.max_graph_edges))
        return {"package": {"id": package, "name": wf.packages[package]["name"]}, "graph": to_dict(g),
                "steps": [to_dict(wf.steps[i]) for i in ids]}


    @router.get("/export/openlineage")
    def export_openlineage(snapshot: str = Query(..., min_length=1, max_length=100),
                           context: str = Query("", max_length=100)) -> dict[str, Any]:
        """Local-only profile export (ADR 0029): real names, never part of a return file."""
        model = model_of(snapshot)
        published = lineage.get(snapshot)
        ctx, source = model.topology.context(context or None, configured_default or None)
        if context and ctx is None:
            raise HTTPException(status_code=404, detail="unknown context")
        view = model.physical(ctx.code if ctx else None, configured_default or None)
        out = column_lineage_events(published.derived, view["bindings"], published.source.info.acquired_to)
        events = out["events"][:LIMITS.max_page_size]
        return {"snapshot_id": snapshot, "context": view["context"], "context_source": source, "events": events,
                "profile": out["profile"], "skipped": out["skipped"], "truncated": len(out["events"]) > len(events)}

    @router.get("/export/substrait")
    def export_substrait(snapshot: str = Query(..., min_length=1, max_length=100), mapping: int = Query(..., ge=0)
                         ) -> dict[str, Any]:
        """Substrait expression subset of one mapping (ADR 0029); unsupported expressions are listed, not approximated."""
        model = model_of(snapshot)
        if mapping not in model.mappings:
            raise HTTPException(status_code=404, detail="unknown mapping")
        detail = lineage.get(snapshot).source.detail
        types = {f"odi:attribute:{int(t['id'])}": (t.get("internal_type") or t.get("external_type") or t.get("source_type"))
                 for t in detail.get("attribute_types", ())}
        items = [{"id": eid, "output": e.owner, "tree": e.tree, "column_types": types,
                  "table": model.mappings[mapping]["name"]}
                 for eid, e in model.expressions.items()
                 if e.tree is not None and model.mapping_of.get(model.operation_of.get(eid)) == mapping]
        shown = items[:LIMITS.max_page_size]
        out = expressions_to_plan(shown)
        return {"snapshot_id": snapshot, "mapping_id": mapping, **out, "truncated": len(items) > len(shown)}

    return router

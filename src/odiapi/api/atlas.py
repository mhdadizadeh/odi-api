"""Atlas: the whole repository as collapsed containers that open level by level (ADR 0036).

Pure functions over the hierarchy nodes of `browse.hierarchy_items` and the semantic model. A container summary is an
inventory of its descendants (counts, status distribution, number of recorded limits); it is never a score. Mappings
without components in the snapshot are `no_content`, not complete and not empty.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from odiapi.contracts import Dimension

SHOWN = ("project", "folder", "mapping")
ARTIFACTS = ("package", "variable", "function", "procedure")
RANK = {"known": 0, "partial": 1, "unknown": 2, "unsupported": 3}


def mapping_stats(model: Any) -> dict[int, dict[str, Any]]:
    """Per mapping: operation count, worst semantic coverage and number of recorded limits (reasons)."""
    stats: dict[int, dict[str, Any]] = {}
    for mid, m in model.mappings.items():
        stats[mid] = {"operations": m["operations"], "status": "known", "review": 0}
    for oid, op in model.operations.items():
        mid = model.mapping_of.get(oid)
        if mid is None or mid not in stats:
            continue
        state = op.quality.get(Dimension.SEMANTIC_COVERAGE).value
        if RANK.get(state, 2) > RANK[stats[mid]["status"]]:
            stats[mid]["status"] = state if state in RANK else "unknown"
        stats[mid]["review"] += len(op.quality.reasons)
    for eid, ex in model.expressions.items():
        mid = model.mapping_of.get(model.operation_of.get(eid))
        if mid in stats:
            stats[mid]["review"] += len(ex.quality.reasons)
    return stats


@dataclass
class AtlasIndex:
    nodes: dict[str, dict[str, Any]]
    children: dict[str, list[str]] = field(default_factory=dict)
    summary: dict[str, dict[str, Any]] = field(default_factory=dict)
    stats: dict[int, dict[str, Any]] = field(default_factory=dict)
    links: dict[tuple[int, int], list[str]] = field(default_factory=dict)
    flow_stats: dict[str, int] = field(default_factory=dict)


def _blank() -> dict[str, Any]:
    return {"mappings": 0, "with_content": 0, "operations": 0, "artifacts": 0, "review": 0, "statuses": Counter()}


def build_index(nodes: dict[str, dict[str, Any]], stats: dict[int, dict[str, Any]]) -> AtlasIndex:
    index = AtlasIndex(nodes=nodes, stats=stats)
    for ident, node in nodes.items():
        if node["kind"] in SHOWN:
            index.children.setdefault(node["browse_parent"] or "", []).append(ident)
    for key in index.children:
        index.children[key].sort(key=lambda i: ({"project": 0, "folder": 1, "mapping": 2}[nodes[i]["kind"]],
                                               nodes[i]["name"].casefold(), i))
    index.summary = {ident: _blank() for ident, n in nodes.items() if n["kind"] in ("project", "folder")}
    for ident, node in nodes.items():
        kind = node["kind"]
        if kind != "mapping" and kind not in ARTIFACTS:
            continue
        mid = int(ident.rsplit(":", 1)[1]) if kind == "mapping" else None
        st = stats.get(mid) if mid is not None else None
        seen, parent = set(), node["browse_parent"]
        while parent and parent not in seen and parent in index.summary:
            seen.add(parent)
            acc = index.summary[parent]
            if kind == "mapping":
                acc["mappings"] += 1
                if st:
                    acc["with_content"] += 1
                    acc["operations"] += st["operations"]
                    acc["review"] += st["review"]
                    acc["statuses"][st["status"]] += 1
                else:
                    acc["statuses"]["no_content"] += 1
            else:
                acc["artifacts"] += 1
            parent = nodes[parent]["browse_parent"]
    return index


def _status(statuses: Counter) -> str:
    content = [s for s in statuses if s in RANK]
    return max(content, key=lambda s: RANK[s]) if content else "no_content"


def item(index: AtlasIndex, ident: str) -> dict[str, Any]:
    node = index.nodes[ident]
    kind = node["kind"]
    if kind == "mapping":
        mid = int(ident.rsplit(":", 1)[1])
        st = index.stats.get(mid)
        return {"id": ident, "kind": kind, "name": node["name"], "expandable": bool(st), "mapping_id": mid,
                "relation_state": node["relation_state"],
                "counts": {"operations": st["operations"] if st else 0},
                "status": st["status"] if st else "no_content", "review": st["review"] if st else 0}
    s = index.summary.get(ident, _blank())
    return {"id": ident, "kind": kind, "name": node["name"], "relation_state": node["relation_state"],
            "expandable": bool(index.children.get(ident)),
            "counts": {k: s[k] for k in ("mappings", "with_content", "operations", "artifacts")},
            "statuses": dict(sorted(s["statuses"].items())), "status": _status(s["statuses"]), "review": s["review"]}


def path_of(index: AtlasIndex, ident: str) -> list[dict[str, str]]:
    out, seen, current = [], set(), index.nodes[ident]["browse_parent"]
    while current and current not in seen:
        seen.add(current)
        out.append({"id": current, "name": index.nodes[current]["name"], "kind": index.nodes[current]["kind"]})
        current = index.nodes[current]["browse_parent"]
    return list(reversed(out))


def search(index: AtlasIndex, q: str, limit: int) -> list[dict[str, Any]]:
    needle = q.casefold()
    hits = [i for i, n in index.nodes.items() if n["kind"] in SHOWN and needle in n["name"].casefold()]
    hits.sort(key=lambda i: (index.nodes[i]["name"].casefold(), i))
    return [{"id": i, "kind": index.nodes[i]["kind"], "name": index.nodes[i]["name"],
             "path": [p["id"] for p in path_of(index, i)]} for i in hits[:limit]]


def operations_of(model: Any, mapping_id: int, limit: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    ops = model.operations_of(mapping_id)
    shown = ops[:limit]
    ids = {o.id for o in shown}
    items = [{"id": o.id, "kind": "operation", "name": model.labels.get(o.id, ""), "op_kind": o.kind,
              "expandable": False, "mapping_id": mapping_id, "ports": len(o.ports),
              "status": o.quality.get(Dimension.SEMANTIC_COVERAGE).value, "review": len(o.quality.reasons)}
             for o in shown]
    edges = [{"id": f"{src}->{o.id}", "source": src, "target": o.id} for o in shown for src in o.inputs if src in ids]
    return items, edges, len(ops) > len(shown)


# -- workflow lens (ADR 0037): containment and stored control flow, never execution order ---------------------------------
LOAD_PLANS = "odi:load_plans"


@dataclass
class WorkflowIndex:
    children: dict[str, list[str]] = field(default_factory=dict)
    summary: dict[str, dict[str, Any]] = field(default_factory=dict)
    package_stats: dict[str, dict[str, Any]] = field(default_factory=dict)


def _wf_blank() -> dict[str, Any]:
    return {"packages": 0, "steps": 0, "review": 0, "statuses": Counter()}


def build_workflow_index(index: AtlasIndex, workflow: Any) -> WorkflowIndex:
    out = WorkflowIndex()
    nodes = index.nodes
    for ident, node in nodes.items():
        if node["kind"] in ("project", "folder", "package"):
            out.children.setdefault(node["browse_parent"] or "", []).append(ident)
    for key in out.children:
        out.children[key].sort(key=lambda i: ({"project": 0, "folder": 1, "package": 2}[nodes[i]["kind"]],
                                             nodes[i]["name"].casefold(), i))
    out.summary = {i: _wf_blank() for i, n in nodes.items() if n["kind"] in ("project", "folder")}
    for ident, node in nodes.items():
        if node["kind"] != "package":
            continue
        pid = int(ident.rsplit(":", 1)[1])
        steps = [workflow.steps[s] for s in workflow.package_steps.get(pid, ())]
        status, review = "no_content", 0
        if steps:
            status = "known"
            for s in steps:
                state = s.quality.get(Dimension.SEMANTIC_COVERAGE).value
                if RANK.get(state, 2) > RANK[status]:
                    status = state if state in RANK else "unknown"
                review += len(s.quality.reasons)
        out.package_stats[ident] = {"steps": len(steps), "status": status, "review": review}
        seen, parent = set(), node["browse_parent"]
        while parent and parent not in seen and parent in out.summary:
            seen.add(parent)
            acc = out.summary[parent]
            acc["packages"] += 1
            acc["steps"] += len(steps)
            acc["review"] += review
            acc["statuses"][status] += 1
            parent = nodes[parent]["browse_parent"]
    return out


def workflow_item(index: AtlasIndex, wf: WorkflowIndex, ident: str) -> dict[str, Any]:
    node = index.nodes[ident]
    if node["kind"] == "package":
        st = wf.package_stats[ident]
        return {"id": ident, "kind": "package", "name": node["name"], "relation_state": node["relation_state"],
                "expandable": st["steps"] > 0, "counts": {"steps": st["steps"]}, "status": st["status"],
                "review": st["review"]}
    s = wf.summary.get(ident, _wf_blank())
    return {"id": ident, "kind": node["kind"], "name": node["name"], "relation_state": node["relation_state"],
            "expandable": bool(wf.children.get(ident)),
            "counts": {"packages": s["packages"], "steps": s["steps"]},
            "statuses": dict(sorted(s["statuses"].items())), "status": _status(s["statuses"]), "review": s["review"]}


def load_plans_item(plans: list[dict[str, Any]], steps_of: dict[int, list[dict[str, Any]]]) -> dict[str, Any]:
    n = sum(len(steps_of.get(int(p["id"]), ())) for p in plans)
    return {"id": LOAD_PLANS, "kind": "load_plans", "name": "Load plans", "relation_state": "stored_parent_keys",
            "expandable": bool(plans), "counts": {"load_plans": len(plans), "steps": n}, "statuses": {},
            "status": "known", "review": 0}


def _lp_status(row: dict[str, Any]) -> str:
    if not row.get("scenario_name"):
        return "known"
    return "known" if row.get("scenario_resolved") else "partial"


def load_plan_items(plans: list[dict[str, Any]], steps_of: dict[int, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out = []
    for p in sorted(plans, key=lambda r: (str(r.get("name") or "").casefold(), int(r["id"]))):
        rows = steps_of.get(int(p["id"]), ())
        worst = max((RANK[_lp_status(r)] for r in rows), default=0)
        out.append({"id": f"odi:load_plan:{p['id']}", "kind": "load_plan", "name": str(p.get("name") or ""),
                    "expandable": bool(rows), "counts": {"steps": len(rows)}, "relation_state": "stored_parent_keys",
                    "status": [k for k, v in RANK.items() if v == worst][0] if rows else "no_content", "review": 0})
    return out


def load_plan_step_items(plan_id: int, parent_step: int | None, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Children of a load plan (parent_step None) or of one of its steps, in stored order. Stored containment only."""
    ids = {int(r["id"]) for r in rows}
    kids_of: dict[Any, list[dict[str, Any]]] = {}
    for r in rows:
        parent = int(r["parent_id"]) if r.get("parent_id") is not None else None
        if parent is not None and parent not in ids:
            parent = None                       # a missing parent is shown at the top, marked below
        kids_of.setdefault(parent, []).append(r)
    out = []
    for r in sorted(kids_of.get(parent_step, ()), key=lambda r: (int(r.get("position") or 0), int(r["id"]))):
        orphan = r.get("parent_id") is not None and int(r["parent_id"]) not in ids
        out.append({"id": f"odi:load_plan_step:{r['id']}", "kind": "load_plan_step", "name": str(r.get("name") or ""),
                    "raw_type": str(r.get("raw_type") or ""), "enabled": r.get("enabled"),
                    "scenario": r.get("scenario_name"),
                    "relation_state": "missing_parent" if orphan else "stored_parent_keys",
                    "expandable": bool(kids_of.get(int(r["id"]))), "counts": {"steps": len(kids_of.get(int(r["id"]), ()))},
                    "status": _lp_status(r), "plan_id": plan_id, "review": 0})
    return out


def package_steps(workflow: Any, detail: dict[str, Any], index: AtlasIndex, package_id: int,
                  limit: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Steps of one package in stored order with success/failure successors; each step names what it invokes."""
    rows = {f"odi:step:{r['id']}": r for r in detail.get("wf_steps", ())}
    names = {"procedure": {f"odi:procedure:{r['id']}": r.get("name") for r in detail.get("wf_procedures", ())},
             "variable": {f"odi:variable:{r['id']}": r.get("name") for r in detail.get("wf_variables", ())}}
    ids = workflow.package_steps.get(package_id, [])
    shown = ids[:limit]
    items, edges = [], []
    for sid in shown:
        s = workflow.steps[sid]
        kind = s.invokes.split(":")[1] if s.invokes else None
        target = None
        if s.invokes:
            target = index.nodes.get(s.invokes, {}).get("name") if kind == "mapping" else names.get(kind, {}).get(s.invokes)
        items.append({"id": sid, "kind": "step", "name": str(rows.get(sid, {}).get("name") or ""),
                      "raw_type": s.raw_type, "invokes": s.invokes, "invokes_name": target, "expandable": False,
                      "position": s.position, "status": s.quality.get(Dimension.SEMANTIC_COVERAGE).value,
                      "review": len(s.quality.reasons), "package_id": package_id})
        for label, nxt in (("ok", s.on_success), ("ko", s.on_failure)):
            if nxt and nxt in shown:
                edges.append({"id": f"{sid}->{nxt}:{label}", "source": sid, "target": nxt, "label": label})
    return items, edges, len(ids) > len(shown)


# -- dataflow overlay (ADR 0038): links between mappings through datasets that both ends resolve exactly -----------------
def mapping_links(tables: Any) -> tuple[dict[tuple[int, int], list[str]], dict[str, int]]:
    """Writer mapping -> reader mapping through one resolved dataset. Name-only and opaque edges never form a link."""
    writers: dict[str, set[int]] = {}
    readers: dict[str, set[int]] = {}
    stats = {"resolved_edges": 0, "name_only_edges": 0, "opaque_edges": 0}
    for e in tables.edges:
        if e.confidence == "resolved":
            stats["resolved_edges"] += 1
            writers.setdefault(e.target, set()).add(int(e.mapping_id))
            readers.setdefault(e.source, set()).add(int(e.mapping_id))
        elif e.confidence == "opaque":
            stats["opaque_edges"] += 1
        else:
            stats["name_only_edges"] += 1
    links: dict[tuple[int, int], list[str]] = {}
    for dataset, ws in writers.items():
        for w in ws:
            for r in readers.get(dataset, ()):
                if w != r:
                    links.setdefault((w, r), []).append(dataset)
    for pair in links:
        links[pair].sort()
    stats["linked_mapping_pairs"] = len(links)
    stats["shared_datasets"] = len({d for ds in links.values() for d in ds})
    return links, stats


def _chain(index: AtlasIndex, mapping_id: int) -> list[str]:
    ident = f"odi:mapping:{mapping_id}"
    out, seen = [], set()
    while ident and ident in index.nodes and ident not in seen:
        seen.add(ident)
        out.append(ident)
        ident = index.nodes[ident]["browse_parent"]
    return out


def flows_between(index: AtlasIndex, visible: set[str], max_edges: int) -> dict[str, Any]:
    """Aggregate resolved mapping links onto the visible nodes: each mapping belongs to its nearest visible ancestor."""
    agg: dict[tuple[str, str], dict[str, Any]] = {}
    inside = outside = 0
    for (w, r), datasets in index.links.items():
        wo = next((i for i in _chain(index, w) if i in visible), None)
        ro = next((i for i in _chain(index, r) if i in visible), None)
        if wo is None or ro is None:
            outside += 1
        elif wo == ro:
            inside += 1
        else:
            a = agg.setdefault((wo, ro), {"links": 0, "datasets": set()})
            a["links"] += 1
            a["datasets"].update(datasets)
    rows = sorted(agg.items())
    edges = [{"id": f"flow:{s}->{t}", "source": s, "target": t, "links": a["links"], "datasets": len(a["datasets"]),
              "sample": sorted(a["datasets"])[:3]} for (s, t), a in rows[:max_edges]]
    return {"edges": edges, "inside": inside, "outside": outside, "truncated": len(rows) > max_edges,
            "stats": index.flow_stats}


def flow_detail(index: AtlasIndex, source: str, target: str, limit: int) -> dict[str, Any]:
    items, total = [], 0
    for (w, r), datasets in sorted(index.links.items()):
        if source in _chain(index, w) and target in _chain(index, r):
            total += 1
            if len(items) < limit:
                items.append({"writer": {"id": f"odi:mapping:{w}", "name": index.nodes.get(f"odi:mapping:{w}", {}).get("name", "")},
                              "reader": {"id": f"odi:mapping:{r}", "name": index.nodes.get(f"odi:mapping:{r}", {}).get("name", "")},
                              "datasets": datasets[:5], "dataset_count": len(datasets)})
    return {"items": items, "total": total, "truncated": total > len(items)}

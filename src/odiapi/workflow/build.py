"""Workflow model (ADR 0027): package steps as control flow, plus an inventory of registered objects.

Control flow is never mixed with data lineage: a retry loop is a cycle here and a defect there. Raw step types are
kept verbatim and not interpreted; an invocation is resolved only through the foreign key the step stores.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from odiapi.contracts import (
    Dimension, Evidence, EvidenceRef, Origin, Quality, Reason, State, Validation, WorkflowStep,
)

INVENTORY_KINDS = ("project", "folder", "package", "step", "variable", "function", "procedure", "scenario",
                   "load_plan", "load_plan_step", "mapping")


@dataclass
class WorkflowModel:
    steps: dict[str, WorkflowStep] = field(default_factory=dict)
    package_steps: dict[int, list[str]] = field(default_factory=dict)       # package id -> ordered step ids
    packages: dict[int, dict[str, Any]] = field(default_factory=dict)
    inventory: dict[str, dict[str, int]] = field(default_factory=dict)      # kind -> counters
    load_plan_steps: dict[int, list[dict[str, Any]]] = field(default_factory=dict)


def _s(v: Any) -> str | None:
    return None if v is None or str(v).strip() == "" else str(v)


def _int(v: Any) -> int | None:
    try:
        return int(v) if v is not None and str(v).strip() != "" else None
    except (TypeError, ValueError):
        return None


def build_workflow(snapshot: Any, namespace: str = "odi") -> WorkflowModel:
    d = snapshot.detail
    out = WorkflowModel()
    mapping_ids = {int(c["mapping_id"]) for c in snapshot.components}
    variables = {int(v["id"]) for v in d.get("wf_variables", ())}
    procedures = {int(p["id"]) for p in d.get("wf_procedures", ())}
    steps = sorted(d.get("wf_steps", ()), key=lambda s: (int(s["package_id"] or 0), int(s.get("position") or 0),
                                                         int(s["id"])))
    step_ids = {int(s["id"]) for s in steps}
    step_package = {int(s['id']): s['package_id'] for s in steps}
    for pk in d.get("wf_packages", ()):
        out.packages[int(pk["id"])] = {"name": str(pk.get("name") or ""), "folder_id": _int(pk.get("folder_id"))}

    for s in steps:
        sid = int(s["id"])
        reasons: list[Reason] = []
        invokes, unsupported = None, []
        parameters: list[tuple[str, str]] = []
        for key, known, kind in (("mapping_id", mapping_ids, "mapping"), ("procedure_id", procedures, "procedure"),
                                 ("variable_id", variables, "variable")):
            ref = _int(s.get(key))
            if ref is None:
                continue
            if ref in known:
                invokes = invokes or f"{namespace}:{kind}:{ref}"
            else:
                reasons.append(Reason.UNBOUND_REFERENCE)
                invokes = invokes or None
        for key in ("interface_id", "model_id"):
            if _int(s.get(key)) is not None:
                unsupported.append(key)                       # legacy or model-level operation: not interpreted
        invocation_refs = [(key, _int(s.get(key))) for key in ('mapping_id', 'procedure_id', 'variable_id')
                           if _int(s.get(key)) is not None]
        if len(invocation_refs) > 1:
            invokes = None
            unsupported.append('multiple_invocation_references')
            parameters.extend((key, str(value)) for key, value in invocation_refs)
            reasons.append(Reason.PROPERTY_ENCODING_UNKNOWN)
        for key in ("retry_count", "retry_interval", "variable_operation", "context_code", "ok_exit", "ko_exit"):
            if _s(s.get(key)) is not None:
                parameters.append((key, str(s[key])))
        nxt = {}
        for key in ("ok_next_step", "ko_next_step"):
            target = _int(s.get(key))
            if target is not None and target in step_ids and step_package[target] == s['package_id']:
                nxt[key] = f"{namespace}:step:{target}"
            elif target is not None:
                reasons.append(Reason.UNBOUND_REFERENCE)
        states = {Dimension.CAPTURE: State.KNOWN,
                  Dimension.SEMANTIC_COVERAGE: State.PARTIAL if (unsupported or invokes is None or reasons) else State.KNOWN}
        if invokes is None and not unsupported and not any(_int(s.get(k)) is not None for k in
                                                           ("mapping_id", "procedure_id", "variable_id")):
            reasons.append(Reason.PROPERTY_ENCODING_UNKNOWN)       # nothing the step stores says what it runs
        step = WorkflowStep(
            id=f"{namespace}:step:{sid}", origin=Origin.DERIVED, raw_type=str(s.get("raw_type") or ""),
            position=int(s.get("position") or 0), on_success=nxt.get("ok_next_step"),
            on_failure=nxt.get("ko_next_step"), invokes=invokes, unsupported=tuple(sorted(unsupported)),
            parameters=tuple(sorted(parameters)),
            quality=Quality.of(states, set(reasons), Validation.PENDING),
            evidence=Evidence("workflow.step-foreign-keys", 1, (EvidenceRef("SNP_STEP", str(sid)),)))
        out.steps[step.id] = step
        out.package_steps.setdefault(int(s["package_id"]), []).append(step.id)

    scen_keys = {(str(s.get("name")), str(s.get("version"))) for s in d.get("wf_scenarios", ())}
    for lp in d.get("wf_load_plan_steps", ()):
        row = dict(lp)
        if row.get("scenario_name"):
            row["scenario_resolved"] = (str(row["scenario_name"]), str(row.get("scenario_version"))) in scen_keys
        out.load_plan_steps.setdefault(int(lp["load_plan_id"]), []).append(row)

    # -- inventory: represented / interpreted / opaque / unavailable are separate counters --------------------
    def count(kind: str, rows, interpreted: int = 0, opaque: int = 0) -> None:
        n = len(rows)
        dataset = {'step': 'wf_steps', 'load_plan_step': 'wf_load_plan_steps'}.get(kind, 'wf_'+kind+'s')
        out.inventory[kind] = {"represented": n, "interpreted": interpreted, "opaque": opaque,
                               "unavailable": int(dataset in getattr(snapshot, 'missing', {}))}

    count("project", d.get("wf_projects", ()), len(d.get("wf_projects", ())))
    count("folder", d.get("wf_folders", ()), len(d.get("wf_folders", ())))
    count("package", d.get("wf_packages", ()), len(d.get("wf_packages", ())))
    resolved = sum(1 for s in out.steps.values() if s.invokes or s.on_success or s.on_failure)
    count("step", steps, resolved, len(steps) - resolved)
    count("variable", d.get("wf_variables", ()), len(d.get("wf_variables", ())))
    count("function", d.get("wf_functions", ()), 0, len(d.get("wf_functions", ())))      # bodies not read
    count("procedure", d.get("wf_procedures", ()), 0, len(d.get("wf_procedures", ())))   # bodies not read
    count("scenario", d.get("wf_scenarios", ()), len(d.get("wf_scenarios", ())))
    count("load_plan", d.get("wf_load_plans", ()), len(d.get("wf_load_plans", ())))
    lp_all = d.get("wf_load_plan_steps", ())
    lp_ok = sum(1 for r in lp_all if r.get("scenario_name") and
                (str(r["scenario_name"]), str(r.get("scenario_version"))) in scen_keys)
    count("load_plan_step", lp_all, lp_ok, len(lp_all) - lp_ok)
    registered = d.get("wf_mappings")
    if registered is None:
        out.inventory["mapping"] = {"represented": len(mapping_ids), "interpreted": len(mapping_ids), "opaque": 0,
                                    "unavailable": 0}
    else:   # stored mappings; interpreted = those whose components are in the snapshot
        ids = {int(m["id"]) for m in registered}
        out.inventory["mapping"] = {"represented": len(ids), "interpreted": len(ids & mapping_ids),
                                    "opaque": len(ids - mapping_ids), "unavailable": 0}
    out.inventory["_reasons"] = dict(Counter(r.value for s in out.steps.values() for r in s.quality.reasons))
    return out

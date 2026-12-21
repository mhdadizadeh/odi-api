"""Builds a `SourceSnapshot`: every extractor is read once, through the read-only reader (ADR 0022).

Optional detail datasets are skipped when the structure lacks their columns (the capability list says which);
required datasets raise. Reconciliation counts orphans and duplicates instead of hiding them.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any
from uuid import uuid4

from odiapi import extract
from odiapi.catalog import SAVED_CATALOG
from odiapi.catalog.check import check_requirements
from odiapi.contracts import Consistency, Reason, SnapshotInfo, version_string
from odiapi.derive.catalog import load_rules
from odiapi.exact import load_column_index, load_table_index, resolve_components
from odiapi.snapshot.model import SourceSnapshot

CORE = (("components", "flow_components"), ("attributes", "exact_attributes"),
        ("expressions", "exact_expressions"), ("references", "exact_expression_references"),
        ("properties", "exact_properties"), ("connections", "flow_connections"),
        ("physical_nodes", "exact_physical_nodes"))
DETAIL = (("expression_text", "detail_expressions"), ("attribute_types", "detail_attribute_types"),
          ("connection_points", "detail_connection_points"), ("connection_ends", "detail_connections"),
          ("property_values", "detail_property_values"), ("column_details", "detail_columns"),
          ("contexts", "exact_contexts"), ("logical_schemas", "exact_logical_schemas"),
          ("physical_schemas", "exact_physical_schemas"), ("data_servers", "exact_data_servers"),
          ("schema_contexts", "exact_schema_contexts"),
          ("wf_projects", "workflow_projects"), ("wf_folders", "workflow_folders"),
          ("wf_packages", "workflow_packages"), ("wf_steps", "workflow_steps"),
          ("wf_variables", "workflow_variables"), ("wf_functions", "workflow_functions"),
          ("wf_function_impls", "workflow_function_impls"), ("wf_procedures", "workflow_procedures"),
          ("wf_scenarios", "workflow_scenarios"), ("wf_load_plans", "workflow_load_plans"),
          ("wf_load_plan_steps", "workflow_load_plan_steps"), ("wf_mappings", "workflow_mappings"),
          ("body_header", "body_text_header"), ("body_mtxt", "body_mtxt"), ("body_exp", "body_exp_text"),
          ("body_ref_procedures", "body_ref_procedures"), ("body_ref_function_impls", "body_ref_function_impls"),
          ("body_ref_functions", "body_ref_functions"), ("body_ref_variables", "body_ref_variables"))


class SnapshotError(Exception):
    """The snapshot could not be built; the previous published snapshot stays in use."""


class SnapshotCancelled(SnapshotError):
    pass


class SnapshotTimeout(SnapshotError):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _duplicates(rows, key: str) -> int:
    ids = [r[key] for r in rows if r.get(key) is not None]
    return len(ids) - len(set(ids))


def reconcile(data: Mapping[str, list]) -> dict[str, int]:
    """Orphan and duplicate counts between datasets (numbers only)."""
    comp_ids = {int(c["comp_id"]) for c in data["components"]}
    attr_ids = {int(a["id"]) for a in data["attributes"]}
    expr_ids = {int(e["id"]) for e in data["expressions"]}
    prop_ids = {int(p["id"]) for p in data["properties"]}
    out = {
        "attributes_without_component": sum(1 for a in data["attributes"] if int(a["comp_id"]) not in comp_ids),
        "expressions_without_owner": sum(1 for e in data["expressions"]
                                         if not ((e.get("attr_id") is not None and int(e["attr_id"]) in attr_ids)
                                                 or (e.get("prop_id") is not None and int(e["prop_id"]) in prop_ids))),
        "references_without_expression": sum(1 for r in data["references"] if int(r["expr_id"]) not in expr_ids),
        "connections_with_unknown_component": sum(1 for c in data["connections"]
                                                  if int(c["from_comp"]) not in comp_ids
                                                  or int(c["to_comp"]) not in comp_ids),
        "duplicate_components": _duplicates(data["components"], "comp_id"),
        "duplicate_attributes": _duplicates(data["attributes"], "id"),
        "duplicate_expressions": _duplicates(data["expressions"], "id"),
        "duplicate_references": _duplicates(data["references"], "id"),
    }
    return out


def build_snapshot(reader: Any, *, detail: bool = True, structure: Mapping[str, Any] | None = None,
                   now: Callable[[], dt.datetime] = _now, cancel: Callable[[], bool] | None = None,
                   max_seconds: float | None = None, require_consistency: bool = False) -> SourceSnapshot:
    """Reads every dataset once. `cancel` and `max_seconds` are checked between datasets."""
    if structure is None:
        structure = json.loads(SAVED_CATALOG.read_text())
    started, t0 = now(), time.monotonic()
    notes: list[str] = []

    def checkpoint() -> None:
        if cancel is not None and cancel():
            raise SnapshotCancelled("cancelled")
        if max_seconds is not None and time.monotonic() - t0 > max_seconds:
            raise SnapshotTimeout("time budget exhausted")

    consistency = Consistency.BEST_EFFORT
    with contextlib.ExitStack() as stack:
        session = getattr(reader, "consistent", None)
        if session is not None:
            try:
                stack.enter_context(session())
                consistency = Consistency.CONSISTENT
            except Exception:  # noqa: BLE001 - fall back to labelled best effort
                notes.append(Reason.SNAPSHOT_BEST_EFFORT.value)
        else:
            notes.append(Reason.SNAPSHOT_BEST_EFFORT.value)
        if require_consistency and consistency is not Consistency.CONSISTENT:
            raise SnapshotError("a consistent read was required and is not available")

        data: dict[str, list] = {}
        missing: dict[str, tuple[str, ...]] = {}
        capabilities: list[str] = []
        tables = load_table_index(reader)
        checkpoint()
        columns = load_column_index(reader, tables)
        for name, extractor_name in CORE:
            checkpoint()
            extractor = extract.get(extractor_name)
            gaps = check_requirements(structure, extractor.requires).reasons()
            if gaps:
                raise SnapshotError(f"required dataset {name} is not available: {'; '.join(gaps)}")
            data[name] = extract.run_all(extractor, reader)
        detail_rows: dict[str, tuple[dict[str, Any], ...]] = {}
        if detail:
            for name, extractor_name in DETAIL:
                checkpoint()
                extractor = extract.get(extractor_name)
                gaps = check_requirements(structure, extractor.requires).reasons()
                if gaps:
                    missing[name] = tuple(gaps)
                    continue
                detail_rows[name] = tuple(extract.run_all(extractor, reader))
                capabilities.append(name)
        components = resolve_components(data["components"], tables)
    finished = now()

    counts: dict[str, int] = {f"rows_{k}": len(v) for k, v in data.items()}
    counts.update({f"rows_{k}": len(v) for k, v in detail_rows.items()})
    counts.update(reconcile({**data, "components": components}))
    rule_ids = ";".join(f"{r.id}@{r.version}" for r in sorted(load_rules().values(), key=lambda r: r.id))
    info = SnapshotInfo(
        snapshot_id=f"snap-{started.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex}",
        schema_version=str(structure.get("fingerprint", "")),
        model_version=version_string(),
        rule_catalog_version=hashlib.sha256(rule_ids.encode()).hexdigest()[:8],
        acquired_from=_iso(started), acquired_to=_iso(finished), consistency=consistency,
        capabilities=tuple(sorted(["core"] + capabilities)))
    return SourceSnapshot(
        info=info, tables=tables, columns=columns, components=tuple(components),
        attributes=tuple(data["attributes"]), expressions=tuple(data["expressions"]),
        references=tuple(data["references"]), properties=tuple(data["properties"]),
        connections=tuple(data["connections"]), physical_nodes=tuple(data["physical_nodes"]),
        detail=detail_rows, missing=missing, counts=counts, notes=tuple(notes))

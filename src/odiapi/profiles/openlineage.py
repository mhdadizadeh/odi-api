"""OpenLineage column-lineage job events from the derived store (ADR 0029, prototype).

One adapter over the single semantic derivation: it never re-reads or re-interprets ODI. The export holds real
names, so it is local-only (never a return-file member). Design-time facts become job events without a run; no run
is invented. Output is validated in tests against the pinned artifacts in `docs/standards/openlineage-1.53.0`
(core spec 2-0-2, column lineage facet 1-2-0).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from odiapi.contracts import ProfileResult, to_dict

ROLE_TO_INDIRECT = {"filter_predicate": "FILTER", "having_predicate": "FILTER", "join_predicate": "JOIN",
                    "grouping": "GROUP_BY", "ordering": "SORT"}
PRODUCER = "urn:odiapi"
SPEC_VERSION = "2-0-2"
FACET_VERSION = "1-2-0"
SCHEMA_URL = f"https://openlineage.io/spec/{SPEC_VERSION}/OpenLineage.json#/$defs/JobEvent"
FACET_SCHEMA_URL = (f"https://openlineage.io/spec/facets/{FACET_VERSION}/ColumnLineageDatasetFacet.json"
                    "#/$defs/ColumnLineageDatasetFacet")


def dataset_of(binding: Any) -> tuple[str, str] | None:
    """(namespace, name) of a bound datastore, or None when its context link could not be followed."""
    if binding is None or not binding.namespace or not binding.table:
        return None
    name = f"{binding.schema}.{binding.table}" if binding.schema else binding.table
    return binding.namespace, name


def column_lineage_events(derived: Any, bindings: dict[int, Any], event_time: str) -> dict[str, Any]:
    """Job events per mapping with the columnLineage facet on every target dataset."""
    comps = derived.components
    per_mapping: dict[int, dict[tuple[str, str], dict[str, Any]]] = defaultdict(lambda: defaultdict(
        lambda: {"fields": defaultdict(list), "dataset": []}))
    links: list[tuple[str, str]] = []
    skipped = {"unresolved_dataset": 0, "unresolved_column": 0}

    def source_ref(edge: Any) -> dict[str, Any] | None:
        ds = dataset_of(bindings.get(edge.source.table_id))
        if ds is None or edge.source.name is None:
            skipped["unresolved_dataset" if ds is None else "unresolved_column"] += 1
            return None
        return {"namespace": ds[0], "name": ds[1], "field": edge.source.name}

    for e in derived.column_edges:
        if e.kind == "direct" and e.target is not None:
            target = dataset_of(bindings.get(e.target.table_id))
            if target is None or e.target.name is None:
                skipped["unresolved_dataset" if target is None else "unresolved_column"] += 1
                continue
            src = source_ref(e)
            if src is None:
                continue
            src["transformations"] = [{"type": "DIRECT", "subtype": e.subtype.upper(), "masking": False}]
            per_mapping[e.mapping_id][target]["fields"][e.target.name].append(src)
            for table, key in e.evidence:
                if table == "SNP_MAP_EXPR":
                    links.append((f"{target[0]}/{target[1]}.{e.target.name}", f"{table}:{key}"))
        elif e.kind == "indirect":
            tcomp = comps.get(e.target_component, {})
            target = dataset_of(bindings.get(tcomp.get("table_id")))
            src = source_ref(e)
            if target is None or src is None:
                continue
            src["transformations"] = [{"type": "INDIRECT", "subtype": ROLE_TO_INDIRECT.get(e.role, "FILTER"),
                                       "masking": False}]
            per_mapping[e.mapping_id][target]["dataset"].append(src)

    names = {int(c["mapping_id"]): str(c.get("mapping_name") or "") for c in comps.values()}
    events = []
    for mapping_id, targets in sorted(per_mapping.items()):
        outputs = []
        for (namespace, name), parts in sorted(targets.items()):
            fields = {f: {"inputFields": srcs} for f, srcs in sorted(parts["fields"].items())}
            outputs.append({"namespace": namespace, "name": name, "facets": {"columnLineage": {
                "_producer": PRODUCER, "_schemaURL": FACET_SCHEMA_URL,
                "fields": fields, "dataset": parts["dataset"]}}})
        events.append({"eventTime": event_time, "producer": PRODUCER, "schemaURL": SCHEMA_URL,
                       "job": {"namespace": "odiapi", "name": names.get(mapping_id, str(mapping_id))},
                       "inputs": [], "outputs": outputs})
    profile = ProfileResult(
        standard="openlineage", version=f"{SPEC_VERSION}+facet-{FACET_VERSION} (repo tag 1.53.0)",
        profile="column-lineage-job-events",
        supported=("direct column lineage: identity and transformation",
                   "indirect dataset lineage: filter, join, group by (from operation roles)"),
        omissions=("run events", "expression text", "operation structure", "types"),
        losses=("namespace is the ODI data server identity, not scheme://host:port",
                "transformation descriptions are omitted", "unresolved datasets and columns are skipped and counted",
                "producer is a URN, not a repository URL"),
        extensions=(), reverse_links=tuple(links))
    return {"events": events, "profile": to_dict(profile), "skipped": skipped}

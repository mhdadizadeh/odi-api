"""Physical view per context (ADR 0013, 0026): logical datastore -> (namespace, catalog, schema, table).

Pure functions over topology rows. The context is always an explicit argument; nothing is merged by display name;
a link that cannot be followed is an unresolved binding with a reason code, never a guess. A historical session
context is never used as mapping configuration.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from odiapi.contracts import (
    Dimension, Evidence, EvidenceRef, PhysicalBinding, Quality, Reason, State, Validation,
)
from odiapi.exact.resolve import ExactTable


@dataclass(frozen=True)
class Context:
    id: int
    code: str
    name: str
    is_default: bool


class Topology:
    def __init__(self, contexts: Iterable[Mapping[str, Any]], logical_schemas: Iterable[Mapping[str, Any]],
                 physical_schemas: Iterable[Mapping[str, Any]], data_servers: Iterable[Mapping[str, Any]],
                 schema_contexts: Iterable[Mapping[str, Any]]) -> None:
        self.contexts = {int(c["id"]): Context(int(c["id"]), str(c["code"]), str(c.get("name") or ""),
                                               str(c.get("is_default")).strip().upper() in {"1", "Y", "T", "TRUE"})
                         for c in contexts}
        self.by_code = {c.code: c for c in self.contexts.values()}
        self.lschemas: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in logical_schemas:
            self.lschemas[str(row["name"])].append(dict(row))
        self.pschemas = {int(p["id"]): dict(p) for p in physical_schemas}
        self.servers = {int(s["id"]): dict(s) for s in data_servers}
        self.links: dict[tuple[int, int], list[int]] = defaultdict(list)
        for link in schema_contexts:
            self.links[(int(link["context_id"]), int(link["logical_schema_id"]))].append(int(link["physical_schema_id"]))

    def default_context(self) -> Context | None:
        flagged = [c for c in self.contexts.values() if c.is_default]
        return flagged[0] if len(flagged) == 1 else None

    def context(self, selector: str | int | None, configured_default: str | None = None) -> tuple[Context | None, str]:
        """Resolve an explicit selector (code or id), else the configured default, else the repository default."""
        if selector not in (None, ""):
            ctx = self.by_code.get(str(selector)) or (self.contexts.get(int(selector)) if str(selector).isdigit()
                                                      else None)
            return ctx, "parameter"
        if configured_default:
            return self.by_code.get(configured_default), "configured"
        return self.default_context(), "repository_default"


def bind_table(table: ExactTable, logical_schema_name: str | None, topology: Topology, context: Context | None,
               namespace: str = "odi") -> PhysicalBinding:
    """The physical binding of one datastore in one context, or an unresolved one with reasons."""
    logical = f"{namespace}:datastore:{table.table_id}"
    reasons: list[Reason] = []
    pschema: dict[str, Any] | None = None
    server: dict[str, Any] | None = None
    if context is None:
        reasons.append(Reason.CONTEXT_UNRESOLVED)
    else:
        candidates = topology.lschemas.get(str(logical_schema_name), []) if logical_schema_name else []
        if len(candidates) != 1:
            reasons.append(Reason.CONTEXT_UNRESOLVED if not candidates else Reason.AMBIGUOUS_REFERENCE)
        else:
            targets = topology.links.get((context.id, int(candidates[0]["id"])), [])
            if len(targets) != 1:
                reasons.append(Reason.CONTEXT_UNRESOLVED if not targets else Reason.AMBIGUOUS_REFERENCE)
            else:
                pschema = topology.pschemas.get(targets[0])
                if pschema is None:
                    reasons.append(Reason.CONTEXT_UNRESOLVED)
                else:
                    server = topology.servers.get(int(pschema["data_server_id"])) \
                        if pschema.get("data_server_id") is not None else None
                    if server is None:
                        reasons.append(Reason.CONTEXT_UNRESOLVED)
    resolved = pschema is not None and server is not None
    states = {Dimension.BINDING: State.KNOWN if resolved else State.UNKNOWN}
    ev = Evidence("physical.context-schema", 1, (EvidenceRef("SNP_TABLE", str(table.table_id)),)
                  + ((EvidenceRef("SNP_PSCHEMA", str(pschema["id"])),) if pschema else ()))
    return PhysicalBinding(
        logical=logical, placement="configured",
        namespace=f"{namespace}:dataserver:{int(server['id'])}" if server else "",
        schema=(pschema or {}).get("schema_name"), table=table.resource_name or table.name,
        context=context.code if context else None, catalog=(pschema or {}).get("catalog_name"),
        quality=Quality.of(states, reasons, Validation.PENDING), evidence=ev if resolved else None)


def physical_view(tables: Mapping[int, ExactTable], model_lschema: Mapping[int, str | None], topology: Topology,
                  context: Context | None, namespace: str = "odi") -> dict[str, Any]:
    """Bindings for every datastore in one context, plus the physical-key merges (several datastores that
    share one physical table), each with its provenance."""
    bindings: dict[int, PhysicalBinding] = {}
    by_key: dict[tuple, list[int]] = defaultdict(list)
    for tid in sorted(tables):
        t = tables[tid]
        b = bind_table(t, model_lschema.get(t.model_id), topology, context, namespace)
        bindings[tid] = b
        if b.namespace and b.table:
            by_key[(b.namespace, b.catalog, b.schema, b.table)].append(tid)
    merges = [{"key": {"namespace": k[0], "catalog": k[1], "schema": k[2], "table": k[3]}, "datastores": ids}
              for k, ids in sorted(by_key.items(), key=lambda kv: kv[1]) if len(ids) > 1]
    return {"context": context.code if context else None, "bindings": bindings, "merges": merges}

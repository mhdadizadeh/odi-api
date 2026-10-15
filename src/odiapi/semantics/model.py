"""The semantic model of one snapshot: bound expressions and operations, indexed for the read service."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from odiapi.contracts import Expression, Operation
from odiapi.exact import Topology, physical_view
from odiapi.workflow import WorkflowModel, build_workflow
from odiapi.expressions import build_expressions
from odiapi.semantics.build import build_operations


@dataclass
class SemanticModel:
    snapshot_id: str
    namespace: str
    expressions: dict[str, Expression] = field(default_factory=dict)
    operations: dict[str, Operation] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)             # operation id -> component name
    mapping_of: dict[str, int] = field(default_factory=dict)         # operation id -> mapping id
    table_of: dict[str, int] = field(default_factory=dict)           # operation id -> datastore id
    operation_of: dict[str, str] = field(default_factory=dict)       # expression id -> operation id
    mappings: dict[int, dict[str, Any]] = field(default_factory=dict)  # mapping id -> {name, operations}
    topology: Any = None
    tables: dict[int, Any] = field(default_factory=dict)
    model_lschema: dict[int, Any] = field(default_factory=dict)
    _physical: dict[str, Any] = field(default_factory=dict, repr=False)
    workflow: WorkflowModel | None = None

    @classmethod
    def build(cls, snapshot: Any, namespace: str = "odi", derived: Any | None = None) -> "SemanticModel":
        expressions = build_expressions(snapshot, namespace)
        operations = build_operations(snapshot, expressions, namespace, derived)
        model = cls(snapshot.snapshot_id, namespace, {e.id: e for e in expressions}, {o.id: o for o in operations})
        d = snapshot.detail
        model.topology = Topology(d.get("contexts", ()), d.get("logical_schemas", ()),
                                  d.get("physical_schemas", ()), d.get("data_servers", ()),
                                  d.get("schema_contexts", ()))
        model.tables = dict(snapshot.tables.by_id)
        model.workflow = build_workflow(snapshot, namespace)
        model.model_lschema = dict(snapshot.tables.model_lschema)
        for c in snapshot.components:
            oid = f"{namespace}:operation:{int(c['comp_id'])}"
            mapping = int(c["mapping_id"])
            model.labels[oid] = str(c.get("comp_name") or "")
            model.mapping_of[oid] = mapping
            if c.get("table_id") is not None:
                model.table_of[oid] = int(c["table_id"])
            entry = model.mappings.setdefault(mapping, {"name": str(c.get("mapping_name") or ""), "operations": 0})
            entry["operations"] += 1
        for o in operations:
            for eid in o.field_expressions + o.predicates + o.grouping + o.ordering:
                model.operation_of[eid] = o.id
        return model

    def physical(self, context_code: str | None, configured_default: str | None = None) -> dict[str, Any]:
        """Physical view for a context (cached per context code)."""
        key = context_code or ""
        if key not in self._physical:
            ctx, _ = self.topology.context(context_code, configured_default)
            self._physical[key] = physical_view(self.tables, self.model_lschema, self.topology, ctx, self.namespace)
        return self._physical[key]

    def operations_of(self, mapping_id: int) -> list[Operation]:
        return [o for oid, o in sorted(self.operations.items(), key=lambda kv: int(kv[0].rsplit(":", 1)[1]))
                if self.mapping_of.get(oid) == mapping_id]

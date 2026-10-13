"""Reference resolution on the exact layer (ADR 0013): numeric id, then GUID, then (model code, table name).

Pure functions over extractor rows, so every case is testable without a database. A reference that fails every
step is reported as unresolved with a reason and stays scoped to its mapping; nothing is merged by name.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None and str(value).strip() != "" else None
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class ExactTable:
    """A datastore row of the repository with its model; `origin` names the ODI row it mirrors."""
    table_id: int
    model_id: int
    model_code: str
    name: str
    resource_name: str | None
    guid: str | None

    @property
    def origin(self) -> tuple[str, int]:
        return ("SNP_TABLE", self.table_id)

    @property
    def display(self) -> str:
        return f"{self.model_code}.{self.name}"


@dataclass(frozen=True)
class Resolution:
    table: ExactTable | None
    resolved_by: str | None        # "id" | "guid" | "name"; None when unresolved
    reason: str | None             # when unresolved: no_reference_key | unknown_model | unknown_table | ambiguous_name
    by_id: bool = False
    by_guid: bool = False
    by_name: bool = False
    conflict: bool = False         # id and GUID resolve to different tables


class TableIndex:
    def __init__(self, models: Iterable[Mapping[str, Any]], datastores: Iterable[Mapping[str, Any]]) -> None:
        models = list(models)
        codes = {int(m["id"]): str(m["code"]) for m in models}
        self.model_lschema = {int(m["id"]): m.get("logical_schema") for m in models}
        self.model_codes = set(codes.values())
        self.by_id: dict[int, ExactTable] = {}
        self.by_guid: dict[str, ExactTable] = {}
        self.by_name: dict[tuple[str, str], ExactTable] = {}
        for d in datastores:
            model_id = int(d["model_id"])
            if model_id not in codes:
                continue
            table = ExactTable(table_id=int(d["id"]), model_id=model_id, model_code=codes[model_id],
                               name=str(d["name"]), resource_name=d.get("resource_name"), guid=d.get("guid"))
            self.by_id[table.table_id] = table
            if table.guid:
                self.by_guid[str(table.guid)] = table
            self.by_name[(table.model_code, table.name)] = table

    def __len__(self) -> int:
        return len(self.by_id)

    def resolve(self, ref_id: Any, guid: Any, qualified_name: Any) -> Resolution:
        by_id = self.by_id.get(_int(ref_id)) if _int(ref_id) is not None else None
        by_guid = self.by_guid.get(str(guid)) if guid not in (None, "") else None
        matches, model_prefix = self._by_qualified_name(qualified_name)
        conflict = by_id is not None and by_guid is not None and by_id.table_id != by_guid.table_id
        flags = dict(by_id=by_id is not None, by_guid=by_guid is not None, by_name=len(matches) >= 1,
                     conflict=conflict)
        if by_id is not None:
            return Resolution(by_id, "id", None, **flags)
        if by_guid is not None:
            return Resolution(by_guid, "guid", None, **flags)
        if len(matches) == 1:
            return Resolution(matches[0], "name", None, **flags)
        if len(matches) > 1:
            return Resolution(None, None, "ambiguous_name", **flags)
        if not qualified_name and _int(ref_id) is None and guid in (None, ""):
            return Resolution(None, None, "no_reference_key", **flags)
        return Resolution(None, None, "unknown_table" if model_prefix else "unknown_model", **flags)

    def resolve_name(self, qualified_name: Any) -> ExactTable | None:
        matches, _ = self._by_qualified_name(qualified_name)
        return matches[0] if len(matches) == 1 else None

    def _by_qualified_name(self, qualified_name: Any) -> tuple[list[ExactTable], bool]:
        """Every split of `a.b.c` at a dot into (model code, table name) that names a datastore."""
        text = str(qualified_name or "")
        found: list[ExactTable] = []
        model_prefix = False
        for pos, char in enumerate(text):
            if char != ".":
                continue
            code, table = text[:pos], text[pos + 1:]
            if code in self.model_codes:
                model_prefix = True
            hit = self.by_name.get((code, table))
            if hit is not None:
                found.append(hit)
        return found, model_prefix


def resolve_components(components: Iterable[Mapping[str, Any]], index: TableIndex) -> list[dict[str, Any]]:
    """Copy of the flow component rows with the exact table of every datastore reference.

    Adds `table_id`, `model_code`, `table_name`, `resolved_by` (resolved) or `unresolved_reason` (not resolved);
    rows without a datastore reference are returned unchanged.
    """
    out: list[dict[str, Any]] = []
    for c in components:
        row = dict(c)
        if c.get("ref_kind") == "IDataStore":
            r = index.resolve(c.get("ref_id"), c.get("ref_guid"), c.get("datastore"))
            if r.table is not None:
                row.update(table_id=r.table.table_id, model_code=r.table.model_code, table_name=r.table.name,
                           resolved_by=r.resolved_by)
            else:
                row.update(unresolved_reason=r.reason)
        out.append(row)
    return out


class ColumnIndex:
    """Columns by id, GUID and (table id, column name), for column references (used from Phase 4C)."""

    def __init__(self, columns: Iterable[Mapping[str, Any]], tables: TableIndex) -> None:
        self.tables = tables
        self.by_id: dict[int, Mapping[str, Any]] = {}
        self.by_guid: dict[str, Mapping[str, Any]] = {}
        self.by_name: dict[tuple[int, str], Mapping[str, Any]] = {}
        for c in columns:
            self.by_id[int(c["id"])] = c
            if c.get("guid"):
                self.by_guid[str(c["guid"])] = c
            self.by_name[(int(c["table_id"]), str(c["name"]))] = c

    def resolve(self, ref_id: Any, guid: Any, qualified_name: Any) -> Resolution:
        """Same chain as datastores; the name step reads `<model code>.<table>.<column>` [H]."""
        by_id = self.by_id.get(_int(ref_id)) if _int(ref_id) is not None else None
        by_guid = self.by_guid.get(str(guid)) if guid not in (None, "") else None
        by_name = None
        text = str(qualified_name or "")
        if "." in text:
            table_part, _, column = text.rpartition(".")
            table = self.tables.resolve_name(table_part)
            if table is not None:
                by_name = self.by_name.get((table.table_id, column))
        conflict = by_id is not None and by_guid is not None and by_id["id"] != by_guid["id"]
        flags = dict(by_id=by_id is not None, by_guid=by_guid is not None, by_name=by_name is not None,
                     conflict=conflict)
        hit, how = ((by_id, "id") if by_id is not None else (by_guid, "guid") if by_guid is not None
                    else (by_name, "name") if by_name is not None else (None, None))
        if hit is None:
            return Resolution(None, None, "unknown_column", **flags)
        table = self.tables.by_id.get(int(hit["table_id"]))
        return Resolution(table, how, None, **flags)

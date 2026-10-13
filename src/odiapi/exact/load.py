"""Loads the exact layer from the repository and reports how its references resolve (counts only)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from odiapi import extract
from odiapi.db.reader import RepositoryReader
from odiapi.exact.resolve import ColumnIndex, Resolution, TableIndex


def load_table_index(reader: RepositoryReader) -> TableIndex:
    models = extract.run_all(extract.get("exact_models"), reader)
    datastores = extract.run_all(extract.get("exact_datastores"), reader)
    return TableIndex(models, datastores)


def load_column_index(reader: RepositoryReader, tables: TableIndex) -> ColumnIndex:
    return ColumnIndex(extract.run_all(extract.get("exact_columns"), reader), tables)


def tally(resolutions: Iterable[Resolution]) -> dict[str, int]:
    """Counts that equal the feedback probes `p_ref_resolution` and `p_qualified_name_lookup` (tested)."""
    count: Counter[str] = Counter()
    for r in resolutions:
        count["references"] += 1
        count["by_id"] += r.by_id
        count["by_guid"] += r.by_guid
        count["by_id_or_guid"] += r.by_id or r.by_guid
        count["by_name"] += r.by_name
        count["id_guid_conflicts"] += r.conflict
        if r.resolved_by:
            count["resolved"] += 1
            count[f"resolved_by_{r.resolved_by}"] += 1
        else:
            count["unresolved"] += 1
            count[f"unresolved_{r.reason}"] += 1
    return dict(sorted(count.items()))


def resolution_report(reader: RepositoryReader, include_columns: bool = True) -> dict[str, Any]:
    """Resolution of every datastore and column reference of the repository; numbers only, no names."""
    tables = load_table_index(reader)
    refs = extract.run_all(extract.get("exact_references"), reader, {"kind": "IDataStore"})
    report: dict[str, Any] = {
        "models_and_datastores": len(tables),
        "datastore_references": tally(tables.resolve(r["ref_id"], r["ref_guid"], r["qualified_name"]) for r in refs),
    }
    if include_columns:
        columns = load_column_index(reader, tables)
        refs = extract.run_all(extract.get("exact_references"), reader, {"kind": "IColumn"})
        report["column_references"] = tally(
            columns.resolve(r["ref_id"], r["ref_guid"], r["qualified_name"]) for r in refs)
    return report


def merged_by_name(components: Iterable[Mapping[str, Any]]) -> int:
    """Number of exact nodes that would be shared by two unresolved components; always 0 by construction."""
    scopes = Counter((c["mapping_id"], c["comp_id"]) for c in components if "unresolved_reason" in c)
    return sum(1 for n in scopes.values() if n > 1)

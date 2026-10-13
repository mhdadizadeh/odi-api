"""The immutable source snapshot. Rows are the extractors' rows; nothing is interpreted here."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from odiapi.contracts import SnapshotInfo
from odiapi.exact import ColumnIndex, TableIndex


@dataclass(frozen=True)
class SourceSnapshot:
    info: SnapshotInfo
    tables: TableIndex
    columns: ColumnIndex
    components: tuple[dict[str, Any], ...]
    attributes: tuple[dict[str, Any], ...]
    expressions: tuple[dict[str, Any], ...]
    references: tuple[dict[str, Any], ...]
    properties: tuple[dict[str, Any], ...]
    connections: tuple[dict[str, Any], ...]
    physical_nodes: tuple[dict[str, Any], ...]
    detail: dict[str, tuple[dict[str, Any], ...]] = field(default_factory=dict)   # dataset name -> rows
    missing: dict[str, tuple[str, ...]] = field(default_factory=dict)             # optional dataset -> reasons
    counts: dict[str, int] = field(default_factory=dict)                          # rows, orphans, duplicates
    notes: tuple[str, ...] = ()                                                   # reason codes of the build

    @property
    def snapshot_id(self) -> str:
        return self.info.snapshot_id

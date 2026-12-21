"""Holds the published lineage state; builds it lazily from one source snapshot and refreshes on request."""
from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from odiapi.catalog.introspect import build_catalog
from odiapi.db.reader import RepositoryReader
from odiapi.derive import Derived, derive_from_snapshot
from odiapi.lineage.columns import ColumnLineage
from odiapi.lineage.projection import project_tables
from odiapi.lineage.tables import TableLineage
from odiapi.semantics import SemanticModel
from odiapi.snapshot import SnapshotStore, SourceSnapshot, build_snapshot


@dataclass(frozen=True)
class Published:
    """Everything one build produced, published together: a reader never sees two different snapshots."""
    source: SourceSnapshot
    derived: Derived
    tables: TableLineage
    columns: ColumnLineage


class LineageService:
    """One build reads the source once and derives the column store once; table and column views are
    projections of it (ADR 0014, 0022)."""

    def __init__(self, reader: RepositoryReader, *, database: str | None = None) -> None:
        self._reader = reader
        self._database = database
        self._store: SnapshotStore[Published] = SnapshotStore(self._build, lambda p: p.source.snapshot_id)
        self._models: OrderedDict[str, SemanticModel] = OrderedDict()
        self._model_lock = threading.Lock()

    def published(self) -> Published:
        return self._store.current()

    def snapshot(self) -> TableLineage:
        return self.published().tables

    def columns(self) -> ColumnLineage:
        return self.published().columns

    def refresh(self) -> TableLineage:
        return self._store.refresh().tables

    def loaded(self) -> bool:
        return self._store.loaded()

    def get(self, snapshot_id: str) -> Published:
        return self._store.get(snapshot_id)

    def model(self, snapshot_id: str | None = None) -> SemanticModel:
        """Semantic model of the current or of a retained snapshot (built once per snapshot, lazily)."""
        published = self.published() if snapshot_id is None else self.get(snapshot_id)
        sid = published.source.snapshot_id
        with self._model_lock:
            built = self._models.get(sid)
            if built is None:
                built = SemanticModel.build(published.source, derived=published.derived)
                self._models[sid] = built
                while len(self._models) > 2:
                    self._models.popitem(last=False)
            return built

    def info(self) -> dict[str, Any]:
        p = self.published()
        i = p.source.info
        return {"snapshot_id": i.snapshot_id, "consistency": i.consistency.value,
                "acquired_to": i.acquired_to, "last_refresh_error": self._store.last_error}

    def _build(self) -> Published:
        structure = build_catalog(self._reader, self._database) if self._database else None
        source = build_snapshot(self._reader, structure=structure)
        derived = derive_from_snapshot(source)
        table_keys = {t.table_id: t.display for t in source.tables.by_id.values()}
        return Published(source, derived, project_tables(derived),
                         ColumnLineage.build(derived, source.columns, table_keys))

"""Loads the rows the derivation needs (keyset-paged) and runs it; `derive_report` returns counts only."""
from __future__ import annotations

from typing import Any

from odiapi.db.reader import RepositoryReader
from odiapi.derive.catalog import load_rules
from odiapi.derive.engine import Derived, derive


def derive_from_snapshot(snapshot: Any) -> Derived:
    """The derivation over an already built `SourceSnapshot`; reads nothing."""
    return derive(
        components=snapshot.components, attributes=snapshot.attributes, expressions=snapshot.expressions,
        references=snapshot.references, properties=snapshot.properties, connections=snapshot.connections,
        physical_nodes=snapshot.physical_nodes, rules=load_rules(), columns=snapshot.columns)


def derive_with_indexes(reader: RepositoryReader):
    """The derivation plus the table and column indexes it used (the views need both)."""
    from odiapi.snapshot import build_snapshot

    snapshot = build_snapshot(reader, detail=False)
    return derive_from_snapshot(snapshot), snapshot.tables, snapshot.columns


def derive_from_repository(reader: RepositoryReader) -> Derived:
    return derive_with_indexes(reader)[0]


def derive_report(reader: RepositoryReader) -> dict[str, Any]:
    return derive_from_repository(reader).report()

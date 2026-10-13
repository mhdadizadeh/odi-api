"""A stand-in for the ODI repository: the catalog structure in SQLite, every text column filled with a canary.

It lets the feedback probes run without a database server. The MySQL statements are translated with sqlglot;
the same read-only guard as in `RepositoryReader` is applied first.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from typing import Any

import sqlglot

from odiapi.db.guard import assert_read_only

MARK = "Qz7CANARYqZ7MARKERx9"
_NUMERIC = ("int", "bigint", "smallint", "tinyint", "mediumint", "decimal", "numeric", "double", "float")
_PYFORMAT = re.compile(r"%\((\w+)\)s")


class SqliteRepository:
    def __init__(self, catalog: Mapping[str, Any], overrides: Mapping[tuple[str, str], list] | None = None,
                 rows: int = 3) -> None:
        overrides = overrides or {}
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.canaries: set[str] = set()
        for table, spec in catalog["tables"].items():
            columns = spec["columns"]
            ddl = ", ".join(f'"{c["name"]}"' for c in columns)
            self.db.execute(f'CREATE TABLE "{table}" ({ddl})')
            for n in range(1, rows + 1):
                values = []
                for c in columns:
                    value = overrides.get((table, c["name"]), [None] * rows)[n - 1]
                    if value is None:
                        value = n if c["type"].startswith(_NUMERIC) else f"{MARK}{n}_{table}_{c['name']}"
                    if isinstance(value, str) and MARK in value:
                        self.canaries.add(value)
                    values.append(value)
                self.db.execute(f'INSERT INTO "{table}" VALUES ({", ".join("?" * len(values))})', values)

    def query(self, sql: str, params: Mapping[str, Any] | None = None, max_rows: int | None = None) -> list[dict]:
        assert_read_only(sql)
        text = sqlglot.transpile(_PYFORMAT.sub(r"__P_\1__", sql), read="mysql", write="sqlite")[0]
        text = re.sub(r"__P_(\w+)__", r":\1", text)
        text = text.replace("SUBSTRING(", "SUBSTR(")      # older SQLite knows only the short name
        return [dict(r) for r in self.db.execute(text, dict(params or {})).fetchall()]

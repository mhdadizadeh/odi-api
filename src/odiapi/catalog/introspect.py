"""Build a machine-readable catalog of the ODI repository *structure* (no row content).

The catalog is the foundation of the knowledge layer: extractors are written against it,
and a fingerprint of it detects schema drift between development and production.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any

from odiapi.db.reader import RepositoryReader


def build_catalog(reader: RepositoryReader, schema: str) -> dict[str, Any]:
    q = lambda sql: reader.query(sql, (schema,))  # noqa: E731

    tables: dict[str, dict[str, Any]] = {}
    for r in q("SELECT table_name AS t, table_rows AS n FROM information_schema.tables "
               "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name"):
        tables[r["t"]] = {"columns": [], "primary_key": [], "unique_keys": {},
                          "foreign_keys": [], "referenced_by": [], "approx_rows": int(r["n"] or 0)}

    for r in q("SELECT table_name AS t, column_name AS c, ordinal_position AS pos, column_type AS ty, "
               "is_nullable AS nl, column_default AS d, character_set_name AS cs, extra AS ex "
               "FROM information_schema.columns WHERE table_schema = %s ORDER BY table_name, ordinal_position"):
        if r["t"] in tables:
            tables[r["t"]]["columns"].append({
                "name": r["c"], "type": r["ty"], "nullable": r["nl"] == "YES",
                "default": r["d"], "extra": r["ex"] or None})

    keys = defaultdict(lambda: defaultdict(list))
    for r in q("SELECT k.table_name AS t, k.constraint_name AS cn, c.constraint_type AS ct, k.column_name AS col "
               "FROM information_schema.key_column_usage k JOIN information_schema.table_constraints c "
               "ON c.constraint_schema = k.constraint_schema AND c.table_name = k.table_name "
               "AND c.constraint_name = k.constraint_name "
               "WHERE k.table_schema = %s AND c.constraint_type IN ('PRIMARY KEY','UNIQUE') "
               "ORDER BY k.table_name, k.constraint_name, k.ordinal_position"):
        keys[r["t"]][(r["ct"], r["cn"])].append(r["col"])
    for t, groups in keys.items():
        for (ctype, cname), cols in groups.items():
            if t not in tables:
                continue
            if ctype == "PRIMARY KEY":
                tables[t]["primary_key"] = cols
            else:
                tables[t]["unique_keys"][cname] = cols

    fks = defaultdict(lambda: {"cols": [], "ref_cols": []})
    for r in q("SELECT k.table_name AS t, k.constraint_name AS cn, k.column_name AS col, "
               "k.referenced_table_name AS rt, k.referenced_column_name AS rc, "
               "r.delete_rule AS dr "
               "FROM information_schema.key_column_usage k JOIN information_schema.referential_constraints r "
               "ON r.constraint_schema = k.constraint_schema AND r.constraint_name = k.constraint_name "
               "AND r.table_name = k.table_name "
               "WHERE k.table_schema = %s AND k.referenced_table_name IS NOT NULL "
               "ORDER BY k.table_name, k.constraint_name, k.ordinal_position"):
        e = fks[(r["t"], r["cn"])]
        e.update(table=r["t"], name=r["cn"], ref_table=r["rt"], on_delete=r["dr"])
        e["cols"].append(r["col"])
        e["ref_cols"].append(r["rc"])
    for e in fks.values():
        tables[e["table"]]["foreign_keys"].append(
            {"name": e["name"], "columns": e["cols"], "ref_table": e["ref_table"],
             "ref_columns": e["ref_cols"], "on_delete": e["on_delete"]})
        if e["ref_table"] in tables:
            tables[e["ref_table"]]["referenced_by"].append(
                {"table": e["table"], "columns": e["cols"], "ref_columns": e["ref_cols"]})

    catalog: dict[str, Any] = {"schema": schema, "tables": tables}
    catalog["fingerprint"] = fingerprint(catalog)
    return catalog


def fingerprint(catalog: dict[str, Any]) -> str:
    """Stable hash of structure only (tables, column names/types, keys); row counts excluded."""
    parts = []
    for name in sorted(catalog["tables"]):
        t = catalog["tables"][name]
        cols = ",".join(f"{c['name']}:{c['type']}" for c in t["columns"])
        fks = ";".join(sorted(f"{','.join(f['columns'])}>{f['ref_table']}({','.join(f['ref_columns'])})"
                              for f in t["foreign_keys"]))
        parts.append(f"{name}|{cols}|pk={','.join(t['primary_key'])}|fk={fks}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def dump(catalog: dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(catalog, fh, indent=1, sort_keys=True, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    import sys

    from odiapi.config import RepositorySettings

    settings = RepositorySettings.load()
    from odiapi.catalog import SAVED_CATALOG

    out = sys.argv[1] if len(sys.argv) > 1 else str(SAVED_CATALOG)
    with RepositoryReader(settings) as rd:
        cat = build_catalog(rd, settings.database)
    dump(cat, out)
    print(f"{len(cat['tables'])} tables, "
          f"{sum(len(t['foreign_keys']) for t in cat['tables'].values())} FKs, "
          f"fingerprint {cat['fingerprint'][:16]} -> {out}")

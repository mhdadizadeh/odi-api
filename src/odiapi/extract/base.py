"""Extractor definition, registry and runner."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from odiapi.catalog.check import Requires, check_requirements
from odiapi.catalog.sensitive import assert_no_credential_columns
from odiapi.db.guard import assert_read_only, parse_select
from odiapi.db.reader import RepositoryReader
from sqlglot import exp

MAX_LIMIT = 1000
DEFAULT_LIMIT = 100


class ExtractorError(Exception):
    """Bad parameters or unknown extractor (a client error, not a repository error)."""


@dataclass(frozen=True)
class Param:
    name: str
    type: type = str            # str | int
    required: bool = False
    description: str = ""
    default: Any = None


@dataclass(frozen=True)
class Extractor:
    """One named read. `sql` is a single SELECT with `%(name)s` placeholders and an ORDER BY.

    Optional filters use the static pattern `(%(p)s IS NULL OR col = %(p)s)` so the SQL text never changes.
    """
    name: str
    title: str
    description: str
    sql: str
    requires: Requires
    params: tuple[Param, ...] = ()
    keyset: str | None = None   # result column (ascending integer key) for keyset paging of bulk loads

    def __post_init__(self) -> None:
        assert_read_only(self.sql)
        assert_no_credential_columns(self.sql)
        root = parse_select(self.sql)
        if not isinstance(root, exp.Select) or root.args.get("order") is None:
            raise ValueError(f"extractor {self.name}: needs one SELECT with ORDER BY (stable paging)")
        if root.args.get("limit") is not None or root.args.get("offset") is not None:
            raise ValueError(f"extractor {self.name}: LIMIT/OFFSET are added by the runner")
        if self.keyset is not None:
            aliases = {e.alias_or_name for e in root.expressions}
            if self.keyset not in aliases or "%(_after)s" not in self.sql:
                raise ValueError(f"extractor {self.name}: keyset needs the column in SELECT and a `%(_after)s` filter")


@dataclass
class Page:
    items: list[dict[str, Any]]
    limit: int
    offset: int
    has_more: bool
    extractor: str = ""
    notes: list[str] = field(default_factory=list)


REGISTRY: dict[str, Extractor] = {}


def register(extractor: Extractor) -> Extractor:
    if extractor.name in REGISTRY:
        raise ValueError(f"duplicate extractor name: {extractor.name}")
    REGISTRY[extractor.name] = extractor
    return extractor


def get(name: str) -> Extractor:
    try:
        return REGISTRY[name]
    except KeyError:
        raise ExtractorError(f"unknown extractor: {name}") from None


def availability(live_catalog: Mapping[str, Any]) -> dict[str, list[str]]:
    """Map extractor name -> list of unmet requirements (empty list means available)."""
    return {n: check_requirements(live_catalog, e.requires).reasons() for n, e in REGISTRY.items()}


def _coerce(extractor: Extractor, raw: Mapping[str, Any]) -> dict[str, Any]:
    known = {p.name: p for p in extractor.params}
    unknown = set(raw) - set(known)
    if unknown:
        raise ExtractorError(f"unknown parameter(s): {', '.join(sorted(unknown))}")
    values: dict[str, Any] = {}
    for p in extractor.params:
        value = raw.get(p.name, p.default)
        if value in (None, ""):
            if p.required:
                raise ExtractorError(f"missing required parameter: {p.name}")
            values[p.name] = None
            continue
        try:
            values[p.name] = p.type(value)
        except (TypeError, ValueError):
            raise ExtractorError(f"parameter {p.name} must be {p.type.__name__}") from None
    return values


def run(extractor: Extractor, reader: RepositoryReader, params: Mapping[str, Any] | None = None,
        limit: int = DEFAULT_LIMIT, offset: int = 0) -> Page:
    if not 1 <= limit <= MAX_LIMIT:
        raise ExtractorError(f"limit must be between 1 and {MAX_LIMIT}")
    if offset < 0:
        raise ExtractorError("offset must be >= 0")
    values = _coerce(extractor, params or {})
    if extractor.keyset:
        values["_after"] = None
    paged = f"{extractor.sql.rstrip().rstrip(';')} LIMIT %(_limit)s OFFSET %(_offset)s"
    rows = reader.query(paged, {**values, "_limit": limit + 1, "_offset": offset}, max_rows=limit + 1)
    return Page(items=rows[:limit], limit=limit, offset=offset, has_more=len(rows) > limit,
                extractor=extractor.name)


def run_all(extractor: Extractor, reader: RepositoryReader, params: Mapping[str, Any] | None = None,
            page_size: int = MAX_LIMIT, max_pages: int = 2000) -> list[dict[str, Any]]:
    """Read every page of an extractor (set-based loads for lineage). Bounded to avoid runaway reads.

    An extractor with a `keyset` is read by `key > last key` (no OFFSET rescans; stable while rows change).
    """
    items: list[dict[str, Any]] = []
    if extractor.keyset:
        values = _coerce(extractor, params or {})
        sql = f"{extractor.sql.rstrip().rstrip(';')} LIMIT %(_limit)s"
        after: Any = None
        for _ in range(max_pages):
            rows = reader.query(sql, {**values, "_after": after, "_limit": page_size}, max_rows=page_size)
            items.extend(rows)
            if len(rows) < page_size:
                return items
            after = rows[-1][extractor.keyset]
        raise ExtractorError(f"{extractor.name}: more than {max_pages * page_size} rows")
    for page_no in range(max_pages):
        page = run(extractor, reader, params, page_size, page_no * page_size)
        items.extend(page.items)
        if not page.has_more:
            return items
    raise ExtractorError(f"{extractor.name}: more than {max_pages * page_size} rows")


def referenced_structure(sql: str) -> dict[str, set[str]]:
    """Tables and (resolvable) columns a SELECT touches; used to keep `requires` honest in tests."""
    root = parse_select(sql)
    alias_to_table: dict[str, str] = {}
    for t in root.find_all(exp.Table):
        alias_to_table[t.alias_or_name] = t.name
    out: dict[str, set[str]] = {t: set() for t in alias_to_table.values()}
    single = next(iter(out)) if len(out) == 1 else None
    for col in root.find_all(exp.Column):
        table = alias_to_table.get(col.table) if col.table else single
        if table:
            out[table].add(col.name)
    return out

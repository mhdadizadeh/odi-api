"""Static SQL guard: only a single, plain SELECT may reach the repository.

This is one of several independent layers (DB grants, READ ONLY session, timeouts, GET-only API).
It is deliberately conservative: anything it cannot positively classify as a read is rejected.
See docs/adr/0002-read-only-defense-in-depth.md.
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

FORBIDDEN_FUNCTIONS = {
    "SLEEP", "BENCHMARK", "GET_LOCK", "RELEASE_LOCK", "IS_FREE_LOCK", "IS_USED_LOCK",
    "LOAD_FILE", "MASTER_POS_WAIT", "SYS_EXEC", "SYS_EVAL",
}

FORBIDDEN_NODES = (
    exp.Into, exp.Lock, exp.Insert, exp.Update, exp.Delete,
    exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Set,
)

_PLACEHOLDER = re.compile(r"%\(\w+\)s|%s")


class ReadOnlyViolation(Exception):
    """Raised when a statement is not a safe read."""


def parse_select(sql: str) -> exp.Expression:
    """Parse `sql` (driver placeholders allowed) and return its single root expression."""
    probe = _PLACEHOLDER.sub("?", sql)
    if ":=" in probe:
        raise ReadOnlyViolation("variable assignment is not allowed")
    try:
        statements = sqlglot.parse(probe, read="mysql")
    except SqlglotError as err:
        raise ReadOnlyViolation(f"cannot parse statement: {err}") from err
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise ReadOnlyViolation("exactly one statement is allowed")
    return statements[0]


def assert_read_only(sql: str) -> None:
    if not sql or not sql.strip():
        raise ReadOnlyViolation("empty statement")
    root = parse_select(sql)
    if not isinstance(root, (exp.Select, exp.Union, exp.Subquery)):
        raise ReadOnlyViolation(f"only SELECT is allowed, got {type(root).__name__}")
    for node in root.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise ReadOnlyViolation(f"forbidden construct: {type(node).__name__}")
        if isinstance(node, (exp.Func, exp.Anonymous)):
            name = (node.name or node.sql_name()).upper()
            if name in FORBIDDEN_FUNCTIONS:
                raise ReadOnlyViolation(f"forbidden function: {name}")

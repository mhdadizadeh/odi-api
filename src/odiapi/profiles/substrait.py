"""Substrait expression subset from the semantic expression tree (ADR 0029).

One adapter over contract `ExprNode` trees; it never re-reads or re-interprets ODI. Supported: integer, decimal and
string literals, column references (as fields of a named-table read) and the arithmetic functions add, subtract,
multiply, divide over same-typed i64 or fp64 operands. Everything else is reported as unsupported with a reason, never
approximated. The result holds real names: local-only, never a return-file member. Tests validate the plan
structurally against the pinned `docs/standards/substrait-v0.104.0` proto and function files.
"""
from __future__ import annotations

import re
from typing import Any

from odiapi.contracts import ExprNode, ProfileResult, Reason, to_dict

URN = "extension:io.substrait:functions_arithmetic"
VERSION = (0, 104, 0)
OPERATORS = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide"}
_INT = {"INTEGER", "INT", "BIGINT", "SMALLINT", "TINYINT"}
_FLOAT = {"DOUBLE", "FLOAT", "REAL", "DECIMAL", "NUMERIC", "NUMBER"}
_STRING = {"VARCHAR", "VARCHAR2", "NVARCHAR", "CHAR", "STRING", "TEXT", "CLOB"}


class Unsupported(Exception):
    def __init__(self, reason: Reason, detail: str = "") -> None:
        super().__init__(detail or reason.value)
        self.reason = reason


def substrait_kind(declared: str | None) -> str | None:
    """Substrait type kind for a declared ODI type text; None when it is not one of the mapped families."""
    if not declared:
        return None
    word = re.split(r"[^A-Za-z0-9_]", str(declared).strip().upper(), maxsplit=1)[0]
    if word in _INT:
        return "i64"
    if word in _FLOAT:
        return "fp64"
    if word in _STRING:
        return "string"
    return None


def _type(kind: str, nullable: bool) -> dict[str, Any]:
    return {kind: {"nullability": "NULLABILITY_NULLABLE" if nullable else "NULLABILITY_REQUIRED"}}


class _Builder:
    def __init__(self, column_types: dict[str, str]) -> None:
        self.column_types = column_types
        self.fields: list[tuple[str, str]] = []                # (binding, kind)
        self.functions: dict[str, int] = {}                    # signature -> anchor

    def field(self, binding: str, kind: str) -> int:
        for i, (b, _) in enumerate(self.fields):
            if b == binding:
                return i
        self.fields.append((binding, kind))
        return len(self.fields) - 1

    def conv(self, node: ExprNode) -> tuple[dict[str, Any], str, bool]:
        """(expression, type kind, nullable)"""
        if node.kind == "literal" and node.value is not None:
            text = node.value
            if re.fullmatch(r"-?\d+", text):
                return {"literal": {"i64": text}}, "i64", False
            if re.fullmatch(r"-?\d+\.\d+", text):
                return {"literal": {"fp64": float(text)}}, "fp64", False
            if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
                return {"literal": {"string": text[1:-1].replace("''", "'")}}, "string", False
            raise Unsupported(Reason.UNSUPPORTED_SYNTAX, "literal form")
        if node.kind == "column":
            if not node.binding:
                raise Unsupported(Reason.UNBOUND_REFERENCE)
            kind = substrait_kind(self.column_types.get(node.binding))
            if kind is None:
                raise Unsupported(Reason.TYPE_UNKNOWN)
            idx = self.field(node.binding, kind)
            return {"selection": {"directReference": {"structField": {"field": idx}}, "rootReference": {}}}, kind, True
        if node.kind == "operator" and node.value in OPERATORS and len(node.children) == 2:
            left, right = (self.conv(c) for c in node.children)
            if left[1] != right[1] or left[1] not in {"i64", "fp64"}:
                raise Unsupported(Reason.TYPE_UNKNOWN, "operands need a cast")
            kind = left[1]
            nullable = left[2] or right[2]
            sig = f"{OPERATORS[node.value]}:{kind}_{kind}"
            anchor = self.functions.setdefault(sig, len(self.functions) + 1)
            return {"scalarFunction": {"functionReference": anchor, "outputType": _type(kind, nullable),
                                       "arguments": [{"value": left[0]}, {"value": right[0]}]}}, kind, nullable
        raise Unsupported(Reason.UNSUPPORTED_SYNTAX, node.kind)


def expressions_to_plan(items: list[dict[str, Any]]) -> dict[str, Any]:
    """items: {"id", "output", "tree": ExprNode, "column_types": {binding: declared type text}, "table": name}."""
    plans, unsupported = [], []
    for item in items:
        b = _Builder(item.get("column_types", {}))
        try:
            expression, kind, nullable = b.conv(item["tree"])
        except Unsupported as err:
            unsupported.append({"id": item["id"], "reason": err.reason.value})
            continue
        n = len(b.fields)
        extensions = [{"extensionFunction": {"extensionUrnReference": 1, "functionAnchor": anchor, "name": sig}}
                      for sig, anchor in sorted(b.functions.items(), key=lambda kv: kv[1])]
        plans.append({"id": item["id"], "plan": {
            "version": {"majorNumber": VERSION[0], "minorNumber": VERSION[1], "patchNumber": VERSION[2],
                        "producer": "odiapi"},
            "extensionUrns": [{"extensionUrnAnchor": 1, "urn": URN}] if extensions else [],
            "extensions": extensions,
            "relations": [{"root": {"names": [item["output"]], "input": {"project": {
                "common": {"emit": {"outputMapping": [n]}},
                "input": {"read": {
                    "baseSchema": {"names": [b for b, _ in b.fields],
                                   "struct": {"types": [_type(k, True) for _, k in b.fields],
                                              "nullability": "NULLABILITY_REQUIRED"}},
                    "namedTable": {"names": [str(item.get("table", "t"))]}}},
                "expressions": [expression]}}}}]}})
    profile = ProfileResult(
        standard="substrait", version="v0.104.0", profile="expression-subset",
        supported=("integer, decimal and string literals", "column references as read fields",
                   "add, subtract, multiply, divide over same-typed i64 or fp64"),
        omissions=("casts", "comparison and logic", "case", "functions other than arithmetic", "aggregates and windows",
                   "joins, filters and other relations", "plans beyond one project over one named table"),
        losses=("declared ODI types map to i64, fp64 or string: width, precision, scale and charset are lost",
                "NUMBER, DECIMAL and NUMERIC are mapped to fp64", "all columns are declared nullable",
                "expressions with a cast need a type decision and are reported unsupported"),
        extensions=(), reverse_links=tuple((p["id"], item["id"]) for p, item in zip(plans, items)))
    return {"plans": plans, "unsupported": unsupported, "profile": to_dict(profile)}

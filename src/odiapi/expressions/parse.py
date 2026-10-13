"""Expression text -> ordered syntax tree (ADR 0023). The only module that touches sqlglot objects.

Source text is never rewritten in stored evidence: ODI placeholders, variables and substitution tags are replaced by
inert identifiers only for the parser, and come back as typed nodes. Unsupported syntax becomes an explicit
`unsupported` node that keeps its raw text; nothing is replaced by an invented equivalent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import sqlglot
from sqlglot import exp

from odiapi.contracts import LIMITS, ExprNode, Reason

PARSER_VERSION = f"sqlglot-{sqlglot.__version__}"
DIALECTS = ("oracle", "hive", "mysql", "trino")      # candidates; success never identifies a dialect (H-08)

_REF = re.compile(r"@\{(R\d+)\}")                     # attribute / column placeholder
_VAR_REF = re.compile(r"#\{(R\d+)\}")                 # variable placeholder
_TAG = re.compile(r"<[%?@$].*?[%?@$]>", re.S)         # ODI substitution method calls
_HASH_VAR = re.compile(r"(?<![\w:])#[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?")
_TOKEN = re.compile(r"^__odi_(ref|var|tag|hash)_(\w+)__$")

_BINARY = {exp.Add: "+", exp.Sub: "-", exp.Mul: "*", exp.Div: "/", exp.Mod: "%", exp.EQ: "=", exp.NEQ: "<>",
           exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<=", exp.And: "AND", exp.Or: "OR",
           exp.DPipe: "||", exp.Like: "LIKE", exp.Is: "IS"}
_UNARY = {exp.Neg: "-", exp.Not: "NOT"}


@dataclass(frozen=True)
class ParseResult:
    tree: ExprNode | None
    dialect: str | None                      # set only when the caller names one and it parsed
    dialect_evidence: tuple[str, ...]        # dialects that parsed the text identically
    reasons: tuple[Reason, ...]
    refs: tuple[str, ...] = ()               # placeholder keys found in the text, in order of appearance


def _protect(text: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """Swap ODI constructs for inert identifiers; `tokens` maps identifier -> (kind, raw or key)."""
    tokens: dict[str, tuple[str, str]] = {}

    def keep(kind: str, raw: str, ident: str) -> str:
        tokens[ident] = (kind, raw)
        return ident

    n = 0

    def tag(m: re.Match) -> str:
        nonlocal n
        n += 1
        return keep("tag", m.group(0), f"__odi_tag_{n}__")

    text = _TAG.sub(tag, text)
    text = _REF.sub(lambda m: keep("ref", m.group(1), f"__odi_ref_{m.group(1)}__"), text)
    text = _VAR_REF.sub(lambda m: keep("var", m.group(1), f"__odi_var_{m.group(1)}__"), text)

    def hashvar(m: re.Match) -> str:
        nonlocal n
        n += 1
        return keep("hash", m.group(0), f"__odi_hash_{n}__")

    return _HASH_VAR.sub(hashvar, text), tokens


def _ident(part: exp.Expression) -> str:
    name = part.name if hasattr(part, "name") else str(part)
    return f'"{name}"' if getattr(part, "args", {}).get("quoted") else name


def _convert(node: exp.Expression, tokens: dict[str, tuple[str, str]]) -> ExprNode:
    if isinstance(node, exp.Paren):
        return _convert(node.this, tokens)
    if isinstance(node, exp.Column) and not node.table:
        token = tokens.get(node.name)
        if token is not None:
            kind, raw = token
            if kind == "ref":
                return ExprNode("column", raw)
            if kind == "var":
                return ExprNode("variable", raw)
            if kind == "hash":
                return ExprNode("variable", raw)
            return ExprNode("unsupported", raw=raw)
    if isinstance(node, exp.Column):
        return ExprNode("column", ".".join(_ident(p) for p in node.parts))
    if isinstance(node, exp.Null):
        return ExprNode("null")
    if isinstance(node, (exp.Literal, exp.Boolean)):
        return ExprNode("literal", node.sql())
    if isinstance(node, exp.Star):
        return ExprNode("column", "*")
    for cls, symbol in _BINARY.items():
        if type(node) is cls:
            return ExprNode("operator", symbol, (_convert(node.this, tokens), _convert(node.expression, tokens)))
    for cls, symbol in _UNARY.items():
        if type(node) is cls:
            return ExprNode("operator", symbol, (_convert(node.this, tokens),))
    if isinstance(node, exp.In):
        items = [_convert(node.this, tokens)] + [_convert(e, tokens) for e in node.expressions]
        if node.args.get("query") is not None:
            return ExprNode("subquery", raw=node.sql())
        return ExprNode("operator", "IN", tuple(items))
    if isinstance(node, exp.Between):
        return ExprNode("operator", "BETWEEN", tuple(_convert(node.args[k], tokens) for k in ("this", "low", "high")))
    if isinstance(node, exp.Case):
        parts: list[ExprNode] = []
        operand = node.args.get("this")
        if operand is not None:
            parts.append(_convert(operand, tokens))
        for branch in node.args.get("ifs") or ():
            parts.append(_convert(branch.this, tokens))
            parts.append(_convert(branch.args["true"], tokens))
        if node.args.get("default") is not None:
            parts.append(_convert(node.args["default"], tokens))
        return ExprNode("case", "case_operand" if operand is not None else "case", tuple(parts))
    if isinstance(node, (exp.Cast, exp.TryCast)):
        return ExprNode("cast", node.args["to"].sql(), (_convert(node.this, tokens),))
    if isinstance(node, exp.Window):
        children = [_convert(node.this, tokens)]
        if node.args.get("partition_by"):
            children.append(ExprNode("operator", "PARTITION BY",
                                     tuple(_convert(p, tokens) for p in node.args["partition_by"])))
        order = node.args.get("order")
        if order is not None:
            keys = []
            for item in order.expressions:
                key = _convert(item.this, tokens) if isinstance(item, exp.Ordered) else _convert(item, tokens)
                keys.append(ExprNode("operator", "DESC", (key,)) if item.args.get("desc") else key)
            children.append(ExprNode("operator", "ORDER BY", tuple(keys)))
        if node.args.get("spec") is not None:
            children.append(ExprNode("unsupported", raw=node.args["spec"].sql()))
        return ExprNode("window", "window", tuple(children))
    if isinstance(node, (exp.Subquery, exp.Select)):
        return ExprNode("subquery", raw=node.sql())
    if isinstance(node, (exp.Parameter, exp.Placeholder)):
        return ExprNode("variable", node.sql())
    if isinstance(node, exp.AggFunc):
        return ExprNode("aggregate", node.sql_name(), tuple(_convert(c, tokens) for c in node.iter_expressions()))
    if isinstance(node, exp.Anonymous):
        return ExprNode("function", node.name, tuple(_convert(c, tokens) for c in node.expressions))
    if isinstance(node, exp.Func):
        return ExprNode("function", node.sql_name(), tuple(_convert(c, tokens) for c in node.iter_expressions()))
    return ExprNode("unsupported", raw=node.sql())


def depth(node: ExprNode) -> int:
    return 1 + max((depth(c) for c in node.children), default=0)


def walk(node: ExprNode):
    yield node
    for c in node.children:
        yield from walk(c)


def _merge(trees: list[ExprNode]) -> tuple[ExprNode, bool] | None:
    """Trees of several dialects that differ only in the canonical text of a cast type: keep the shape, drop the
    type text (it is dialect-canonical, not source text). Any other difference means no common meaning."""
    first = trees[0]
    if any(t.kind != first.kind or len(t.children) != len(first.children) for t in trees):
        return None
    if first.kind != "cast" and any(t.value != first.value or t.raw != first.raw for t in trees):
        return None
    lost = first.kind == "cast" and any(t.value != first.value for t in trees)
    children = []
    for i in range(len(first.children)):
        merged = _merge([t.children[i] for t in trees])
        if merged is None:
            return None
        children.append(merged[0])
        lost = lost or merged[1]
    return ExprNode(first.kind, None if lost and first.kind == "cast" else first.value, tuple(children),
                    first.raw, first.binding), lost


def _parse_one(protected: str, dialect: str) -> exp.Expression:
    root = sqlglot.parse_one("SELECT " + protected, read=dialect)
    if not isinstance(root, exp.Select) or len(root.expressions) != 1 or root.args.get("from"):
        raise ValueError("not a single expression")
    return root.expressions[0]


@lru_cache(maxsize=20000)
def parse_expression(text: str, dialect_hint: str | None = None) -> ParseResult:
    """Parse one expression text. Cached by (text, hint) for the life of the process; the parser version is part
    of the module state. Never raises."""
    if len(text) > LIMITS.max_expression_bytes:
        return ParseResult(None, None, (), (Reason.EXPRESSION_TOO_LARGE,))
    protected, tokens = _protect(text)
    refs = tuple(m.group(1) for m in _REF.finditer(text)) + tuple(m.group(1) for m in _VAR_REF.finditer(text))
    candidates = (dialect_hint,) if dialect_hint else DIALECTS
    trees: dict[str, ExprNode] = {}
    for dialect in candidates:
        try:
            tree = _convert(_parse_one(protected, dialect), tokens)
        except RecursionError:
            return ParseResult(None, None, (), (Reason.EXPRESSION_TOO_LARGE,), refs)
        except Exception:  # noqa: BLE001 - any parser failure is a state, not an error of the product
            continue
        trees[dialect] = tree
    if not trees:
        return ParseResult(None, None, (), (Reason.PARSE_ERROR,), refs)
    distinct = {t for t in trees.values()}
    type_unknown = False
    if len(distinct) > 1:
        merged = _merge(list(trees.values()))
        if merged is None:                   # the dialects give different meanings: no tree is claimed
            return ParseResult(None, None, tuple(sorted(trees)), (Reason.UNKNOWN_DIALECT,), refs)
        tree, type_unknown = merged
        distinct = {tree}
    tree = next(iter(distinct))
    if depth(tree) > LIMITS.max_expression_depth:
        return ParseResult(None, None, tuple(sorted(trees)), (Reason.EXPRESSION_TOO_LARGE,), refs)
    reasons = ((Reason.UNSUPPORTED_SYNTAX,) if any(n.kind == "unsupported" for n in walk(tree)) else ()) + \
        ((Reason.TYPE_UNKNOWN,) if type_unknown else ())
    return ParseResult(tree, dialect_hint if dialect_hint in trees else None, tuple(sorted(trees)), reasons, refs)

"""Expressions (ADR 0023): tree structure, operand order, scoped binding, explicit uncertainty. Invented data only."""
from types import SimpleNamespace

import pytest

from odiapi.contracts import Dimension, ExprNode, LIMITS, Reason, State, to_json, validate_document, envelope
from odiapi.expressions import build_expressions, parse_expression, summarize


def sx(n: ExprNode) -> str:
    """Compact s-expression of a tree: structure and operand order, bindings shown after '@'."""
    tag = n.value if n.value is not None else n.kind
    if n.kind == "unsupported":
        return f"!{n.raw}"
    suffix = f"@{n.binding.rsplit(':', 1)[-1]}" if n.binding else ""
    if not n.children:
        return f"{tag}{suffix}"
    return f"({tag}{suffix} " + " ".join(sx(c) for c in n.children) + ")"


def tree(text, dialect=None):
    r = parse_expression(text, dialect)
    assert r.tree is not None, r.reasons
    return sx(r.tree)


# -- precedence, operand order, unary, parentheses ---------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("a + b", "(+ a b)"),
    ("a * b", "(* a b)"),
    ("a + b * c", "(+ a (* b c))"),
    ("(a + b) * c", "(* (+ a b) c)"),
    ("a - b", "(- a b)"),
    ("b - a", "(- b a)"),
    ("a / b", "(/ a b)"),
    ("a - b - c", "(- (- a b) c)"),
    ("-a", "(- a)"),
    ("NOT a = b", "(NOT (= a b))"),
])
def test_precedence_operand_order_and_quoting(text, expected):
    assert tree(text) == expected


def test_dialect_dependent_meaning_gives_no_tree_unless_a_dialect_is_named():
    # a double quote is an identifier in Oracle and a string in MySQL; `||` is concatenation or OR
    for text, oracle in (('"Mixed Case" + t."Col"', '(+ "Mixed Case" t."Col")'), ("a || 'x'", "(|| a 'x')")):
        r = parse_expression(text)
        assert r.tree is None and r.reasons == (Reason.UNKNOWN_DIALECT,) and len(r.dialect_evidence) >= 2
        assert tree(text, "oracle") == oracle


def test_cast_type_text_is_dialect_canonical_so_it_is_dropped_when_dialects_disagree():
    r = parse_expression("CAST(a AS VARCHAR(10))")
    assert sx(r.tree) == "(cast a)" and Reason.TYPE_UNKNOWN in r.reasons
    assert tree("CAST(a AS VARCHAR(10))", "oracle") == "(VARCHAR(10) a)"


def test_operators_and_operand_order_make_different_trees():
    assert len({tree(t) for t in ("a + b", "a * b", "a - b", "b - a")}) == 4


@pytest.mark.parametrize("text,expected", [
    ("CASE WHEN a > 1 THEN 'x' ELSE 'y' END", "(case (> a 1) 'x' 'y')"),
    ("CASE a WHEN 1 THEN b END", "(case_operand a 1 b)"),
    ("NULL", "null"),
    ("42", "42"),
    ("'text'", "'text'"),
    ("COALESCE(a, 0)", "(COALESCE a 0)"),
    ("UPPER(TRIM(a))", "(UPPER (TRIM a))"),
    ("SUM(a)", "(SUM a)"),
    ("a IN (1, 2)", "(IN a 1 2)"),
    ("a BETWEEN 1 AND 2", "(BETWEEN a 1 2)"),
])
def test_constructs(text, expected):
    assert tree(text) == expected


def test_aggregate_and_window_kinds():
    assert parse_expression("SUM(a)").tree.kind == "aggregate"
    w = parse_expression("SUM(a) OVER (PARTITION BY b ORDER BY c DESC)").tree
    assert sx(w) == "(window (SUM a) (PARTITION BY b) (ORDER BY (DESC c)))"


# -- unsupported syntax stays explicit; invalid text is a state --------------------------------------------------
def test_substitution_tag_is_an_unsupported_node_with_its_raw_text_and_flags_the_result():
    r = parse_expression("a + <%=odiRef.getObjectName(\"L\", \"T\", \"D\")%>")
    assert r.tree.children[1].kind == "unsupported" and r.tree.children[1].raw.startswith("<%=")
    assert Reason.UNSUPPORTED_SYNTAX in r.reasons


def test_odi_variables_and_placeholders_become_typed_nodes():
    r = parse_expression("@{R0} + #{R1} + #PROJ.VAR")
    kinds = [n.kind for n in _walk(r.tree)]
    assert kinds.count("column") == 1 and kinds.count("variable") == 2 and r.refs == ("R0", "R1")


def _walk(n):
    yield n
    for c in n.children:
        yield from _walk(c)


def test_invalid_syntax_is_a_parse_error_without_a_tree():
    r = parse_expression("a + * (")
    assert r.tree is None and r.reasons == (Reason.PARSE_ERROR,)


def test_oversized_and_deep_inputs_are_bounded():
    big = parse_expression("1" + "+1" * (LIMITS.max_expression_bytes // 2 + 10))
    assert big.tree is None and big.reasons == (Reason.EXPRESSION_TOO_LARGE,)
    deep = parse_expression("(" * 300 + "a" + ")" * 300 + " + " + "-" * 120 + "b")
    assert deep.tree is None or deep.reasons


def test_dialect_is_never_claimed_from_success_alone():
    r = parse_expression("a + b")
    assert r.dialect is None and set(r.dialect_evidence) >= {"oracle", "mysql"}
    assert parse_expression("a + b", "oracle").dialect == "oracle"


# -- build from snapshot rows: binding by reference rows, scope, states ---------------------------------------------
def snapshot(expressions, references=(), attributes=None, types=()):
    attributes = attributes or [{"id": i, "comp_id": 1, "mapping_id": 7} for i in (11, 12, 13)]
    return SimpleNamespace(detail={"expression_text": tuple(expressions), "attribute_types": tuple(types)},
                           references=tuple(references), attributes=tuple(attributes))


def row(eid, attr_id=None, state="present", text=None, parsed=None, cp_id=None, prop_id=None):
    return {"id": eid, "attr_id": attr_id, "prop_id": prop_id, "cp_id": cp_id, "raw_state": state,
            "text_length": len(text or ""), "text": text, "parsed_text": parsed}


def ref(rid, expr_id, key, attr_id=None, object_ref=None):
    return {"id": rid, "expr_id": expr_id, "ref_key": key, "attr_id": attr_id, "object_ref": object_ref,
            "comp_ref": None}


def one(snap):
    (e,) = build_expressions(snap)
    return e


def test_binding_follows_reference_rows_not_names():
    e = one(snapshot([row(1, 13, text="X.A + X.A", parsed="@{R0} + @{R1}")],
                     [ref(1, 1, "R0", 11), ref(2, 1, "R1", 12)]))
    assert sx(e.tree) == "(+ R0@11 R1@12)"                  # the same label, two different attributes
    assert e.quality.get(Dimension.BINDING) == State.KNOWN and e.scope == "odi:mapping:7"
    assert e.raw == "X.A + X.A" and e.parsed_source == "@{R0} + @{R1}" and e.owner == "odi:attribute:13"
    validate_document(envelope(e))


def test_missing_reference_row_dangling_attribute_and_unused_rows_are_visible():
    missing = one(snapshot([row(1, 13, text="t", parsed="@{R0} + @{R1}")], [ref(1, 1, "R0", 11)]))
    assert Reason.UNBOUND_REFERENCE in missing.quality.reasons
    assert missing.quality.get(Dimension.BINDING) == State.PARTIAL
    dangling = one(snapshot([row(1, 13, text="t", parsed="@{R0}")], [ref(1, 1, "R0", 999)]))
    assert Reason.DANGLING_ATTRIBUTE_REFERENCE in dangling.quality.reasons
    unused = one(snapshot([row(1, 13, text="t", parsed="@{R0}")], [ref(1, 1, "R0", 11), ref(2, 1, "R5", 12)]))
    assert Reason.AMBIGUOUS_REFERENCE in unused.quality.reasons          # text and reference rows disagree


def test_duplicate_key_is_ambiguous_and_stays_unbound():
    e = one(snapshot([row(1, 13, text="t", parsed="@{R0}")], [ref(1, 1, "R0", 11), ref(2, 1, "R0", 12)]))
    assert sx(e.tree) == "R0" and Reason.AMBIGUOUS_REFERENCE in e.quality.reasons


def test_object_reference_binds_to_an_object_not_a_column():
    e = one(snapshot([row(1, 13, text="t", parsed="@{R0} + 1")], [ref(1, 1, "R0", object_ref=55)]))
    assert e.tree.children[0].kind == "object" and e.tree.children[0].binding == "odi:object:55"


def test_empty_missing_and_present_texts_are_different_states():
    snap = snapshot([row(1, 11, state="missing"), row(2, 12, state="empty"), row(3, 13, text="1", parsed="1")])
    a, b, c = build_expressions(snap)
    assert (a.raw_state, b.raw_state, c.raw_state) == ("missing", "empty", "present")
    assert a.quality.get(Dimension.CAPTURE) == State.UNKNOWN and b.quality.get(Dimension.CAPTURE) == State.KNOWN
    assert a.tree is None and b.tree is None and c.tree is not None
    assert a.quality.get(Dimension.PARSING) == State.NOT_APPLICABLE


def test_raw_text_without_parsed_text_is_never_bound_by_name():
    e = one(snapshot([row(1, 13, text="A + B")]))
    assert sx(e.tree) == "(+ A B)" and Reason.UNBOUND_REFERENCE in e.quality.reasons
    assert e.quality.get(Dimension.BINDING) == State.UNKNOWN


def test_branch_comes_from_the_connection_point_and_properties_have_no_mapping_scope():
    e = one(snapshot([row(1, None, prop_id=40, text="a > 1", parsed="@{R0} > 1", cp_id=77)], [ref(1, 1, "R0", 11)]))
    assert e.branch == "cp:77" and e.owner == "odi:property:40" and e.scope == ""


def test_types_literal_and_cast_are_inferred_with_a_declared_type_kept_apart():
    snap = snapshot([row(1, 11, text="CAST(1 AS NUMBER(5))", parsed="CAST(1 AS NUMBER(5))"),
                     row(2, 12, text="a = 1", parsed="@{R0} = 1")], [ref(1, 2, "R0", 11)],
                    types=[{"id": 11, "internal_type": "NUMERIC"}])
    a, b = build_expressions(snap, dialect_hints={1: "oracle"})
    assert a.inferred_type == "DECIMAL(5)" and a.original_type == "NUMERIC" and b.inferred_type == "boolean"


def test_output_is_deterministic_and_independent_of_row_order():
    rows = [row(i, 11, text="1 + 2", parsed="1 + 2") for i in (3, 1, 2)]
    a = build_expressions(snapshot(rows))
    b = build_expressions(snapshot(list(reversed(rows))))
    assert [x.id for x in a] == ["odi:expression:1", "odi:expression:2", "odi:expression:3"]
    assert to_json(a) == to_json(b)


def test_summary_counts_use_vocabulary_keys_only():
    from odiapi.contracts import validate_outgoing

    snap = snapshot([row(1, 13, text="t", parsed="@{R0} + @{R1}"), row(2, 12, text="a + * (", parsed="a + * (")],
                    [ref(1, 1, "R0", 11)])
    counts = summarize(build_expressions(snap))
    assert counts["total"] == 2 and counts[Reason.PARSE_ERROR.value] == 1
    counts.pop("total")
    validate_outgoing(counts)

"""Operation semantics (ADR 0024): family handlers, loss matrix, and agreement with the single derivation."""
from types import SimpleNamespace

from odiapi.contracts import Dimension, Reason, State, validate_document, envelope
from odiapi.derive import derive, load_rules
from odiapi.expressions import build_expressions
from odiapi.semantics import FAMILIES, build_operations, family_matrix, role_of

PRODUCTION_FAMILIES = {"AGGREGATE", "DATASTORE", "DISTINCT", "EXPRESSION", "FILTER", "JOIN", "LOOKUP",
                       "OUTPUTSIGNATURE", "PIVOT", "SET", "SORTER", "SUBQUERYFILTER", "UNPIVOT"}


def comp(cid, ctype, mapping=1):
    return {"comp_id": cid, "mapping_id": mapping, "comp_name": f"C{cid}", "comp_type": ctype, "table_id": None}


def attr(aid, cid, name=None):
    return {"id": aid, "cp_id": aid, "comp_id": cid, "direction": "O", "mapping_id": 1,
            "ref_id": None, "ref_guid": None, "ref_name": name}


def etext(eid, attr_id=None, prop_id=None, parsed="1"):
    return {"id": eid, "attr_id": attr_id, "prop_id": prop_id, "cp_id": None, "raw_state": "present",
            "text_length": 1, "text": "t", "parsed_text": parsed}


def ref(rid, expr_id, key, attr_id):
    return {"id": rid, "expr_id": expr_id, "ref_key": key, "attr_id": attr_id, "comp_ref": None, "object_ref": None}


def cp(cpid, comp_id, name, direction, order):
    return {"id": cpid, "comp_id": comp_id, "name": name, "direction": direction, "cp_order": order, "cp_pos": 0}


def world():
    """SRC(X, Y) -> FILTER(Y > 1) -> EXPRESSION Z = X + Y -> TGT(T1 = Z); JOIN, AGGREGATE and an unknown type
    stand beside it to exercise the handlers."""
    comps = [comp(1, "DATASTORE"), comp(2, "EXPRESSION"), comp(3, "FILTER"), comp(4, "DATASTORE"),
             comp(5, "JOIN"), comp(6, "AGGREGATE"), comp(7, "TABLEFUNCTION")]
    attrs = [attr(11, 1, "X"), attr(12, 1, "Y"), attr(13, 2), attr(14, 4, "T1")]
    texts = [etext(21, 13, parsed="@{R0} + @{R1}"), etext(22, 14, parsed="@{R0}"),
             etext(24, None, 900, "@{R0} > 1"), etext(25, None, 901, "@{R0} = @{R1}"),
             etext(26, None, 903, "SUM(@{R0}) > 1"), etext(27, None, 904, "@{R0}"), etext(28, None, 905, "@{R0}")]
    refs = [ref(31, 21, "R0", 11), ref(32, 21, "R1", 12), ref(33, 22, "R0", 13), ref(34, 24, "R0", 12),
            ref(35, 25, "R0", 11), ref(36, 25, "R1", 12), ref(37, 26, "R0", 11), ref(38, 27, "R0", 12),
            ref(39, 28, "R0", 11)]
    props = [{"id": 900, "comp_id": 3, "name": "FILTER_CONDITION"}, {"id": 901, "comp_id": 5, "name": "JOIN_CONDITION"},
             {"id": 902, "comp_id": 5, "name": "DERIVED_FROM"}, {"id": 903, "comp_id": 6, "name": "HAVING"},
             {"id": 904, "comp_id": 6, "name": "MANUAL GROUP BY CLAUSE"}, {"id": 905, "comp_id": 6, "name": "MYSTERY"},
             {"id": 906, "comp_id": 5, "name": "JOIN_TYPE"}]
    values = [{"id": 906, "comp_id": 5, "definition_name": "JOIN_TYPE", "value_state": "present", "value": "LEFT"},
              {"id": 902, "comp_id": 5, "definition_name": "DERIVED_FROM", "value_state": "present", "value": "x"}]
    cps = [cp(101, 1, "OUT", "O", 0), cp(201, 2, "IN", "I", 0), cp(202, 2, "OUT", "O", 0), cp(301, 3, "IN", "I", 0),
           cp(302, 3, "OUT", "O", 0), cp(401, 4, "IN", "I", 0),
           cp(501, 5, "IN_B", "I", 1), cp(502, 5, "IN_A", "I", 0), cp(503, 5, "OUT", "O", 0)]
    ends = [{"id": 1, "mapping_id": 1, "start_cp_id": 101, "end_cp_id": 301},
            {"id": 2, "mapping_id": 1, "start_cp_id": 302, "end_cp_id": 201},
            {"id": 3, "mapping_id": 1, "start_cp_id": 202, "end_cp_id": 401},
            {"id": 4, "mapping_id": 1, "start_cp_id": 202, "end_cp_id": 501},      # joins B (second input)
            {"id": 5, "mapping_id": 1, "start_cp_id": 101, "end_cp_id": 502}]      # joins A (first input)
    snap = SimpleNamespace(
        components=tuple(comps), attributes=tuple(attrs), references=tuple(refs), properties=tuple(props),
        connections=(), physical_nodes=({"id": 1, "component_id": 4, "integration_km": 7},),
        detail={"expression_text": tuple(texts), "connection_points": tuple(cps), "connection_ends": tuple(ends),
                "property_values": tuple(values), "attribute_types": ()},
        expressions=tuple({"id": t["id"], "attr_id": t["attr_id"], "prop_id": t["prop_id"], "is_identity": 0,
                           "is_empty": 0} for t in texts))
    return snap


def operations():
    snap = world()
    ex = build_expressions(snap)
    return snap, ex, {o.id.rsplit(":", 1)[1]: o for o in build_operations(snap, ex)}


def test_every_production_observed_family_has_an_explicit_assessment():
    assert PRODUCTION_FAMILIES <= set(FAMILIES)
    matrix = {m["kind"].upper(): m for m in family_matrix()}
    for kind in PRODUCTION_FAMILIES:
        assert matrix[kind]["production_observed"] and matrix[kind]["status"] in {"interpreted", "partial", "generic"}
        assert matrix[kind]["status"] == "interpreted" or matrix[kind]["not_interpreted"]


def test_filter_and_expression_operations_carry_ordered_inputs_outputs_and_expressions():
    _, _, ops = operations()
    flt, expr = ops["3"], ops["2"]
    assert flt.kind == "filter" and flt.predicates == ("odi:expression:24",) and flt.inputs == ("odi:operation:1",)
    assert expr.field_expressions == ("odi:expression:21",) and expr.inputs == ("odi:operation:3",)
    assert expr.outputs == ("odi:operation:4", "odi:operation:5")
    assert [p.direction for p in expr.ports] == ["in", "out"]
    validate_document(envelope(flt))


def test_join_keeps_input_order_by_port_not_by_connection_row_and_retains_unknown_properties():
    _, _, ops = operations()
    join = ops["5"]
    assert join.inputs == ("odi:operation:1", "odi:operation:2")          # port IN_A (order 0) before IN_B
    assert join.predicates == ("odi:expression:25",)
    assert dict(join.parameters) == {"JOIN_TYPE": "LEFT"} and join.unsupported == ("DERIVED_FROM",)
    assert Reason.PROPERTY_ENCODING_UNKNOWN in join.quality.reasons
    assert join.quality.get(Dimension.SEMANTIC_COVERAGE) == State.PARTIAL


def test_aggregate_separates_having_from_grouping_and_keeps_an_unknown_property_visible():
    _, _, ops = operations()
    agg = ops["6"]
    assert agg.predicates == ("odi:expression:26",) and agg.grouping == ("odi:expression:27",)
    assert agg.unsupported == ("MYSTERY",)
    assert role_of("AGGREGATE", "HAVING") == "having_predicate" and role_of("AGGREGATE", "MYSTERY") == "unclassified"


def test_target_datastore_has_write_intent_and_source_has_read_intent():
    _, _, ops = operations()
    assert ops["4"].write_intent == "write" and ops["1"].write_intent == "read" and ops["3"].write_intent is None


def test_unknown_component_type_is_represented_and_unsupported():
    _, _, ops = operations()
    odd = ops["7"]
    assert odd.kind == "tablefunction" and odd.quality.get(Dimension.SEMANTIC_COVERAGE) == State.UNSUPPORTED
    assert Reason.OPAQUE_COMPONENT in odd.quality.reasons


def test_operations_agree_with_the_single_derivation():
    """Predicates of the operations are exactly the expressions behind the indirect edges, and the fields behind
    the direct edges are the operations' field expressions: there is no second lineage engine."""
    snap, ex, ops = operations()
    d = derive(components=snap.components, attributes=snap.attributes, expressions=snap.expressions,
               references=snap.references, properties=snap.properties,
               connections=[{"mapping_id": 1, "from_comp": 1, "to_comp": 3}, {"mapping_id": 1, "from_comp": 3,
                                                                                 "to_comp": 2},
                            {"mapping_id": 1, "from_comp": 2, "to_comp": 4}],
               physical_nodes=list(snap.physical_nodes), rules=load_rules())
    indirect = [e for e in d.column_edges if e.kind == "indirect"]
    assert {i for e in indirect for t, i in e.evidence if t == "SNP_MAP_EXPR"} == {24}       # FILTER only (the others have no marker path)
    assert all(e.role == "filter_predicate" for e in indirect)
    direct_exprs = {i for e in d.column_edges if e.kind == "direct" for t, i in e.evidence if t == "SNP_MAP_EXPR"}
    assert direct_exprs <= {int(i.rsplit(":", 1)[1]) for o in ops.values() for i in o.field_expressions}

"""Contracts (ADR 0021): valid and invalid examples, determinism, identity, quality monotonicity, limits."""
import copy
import json

import pytest
import synthetic as syn
from test_derive import RULES, mapping, derive

from odiapi.contracts import (
    LIMITS, ContractError, Dimension, ExprNode, Graph, GraphEdge, GraphNode, Quality, Reason, SnapshotInfo, SourceId,
    State, Validation, check_compatible, decode_cursor, encode_cursor, envelope, legacy_completeness, to_dict,
    to_json, validate_document, validate_outgoing,
)


# -- valid examples ------------------------------------------------------------------------------------------------
VALID = {
    "arithmetic": lambda: syn.arithmetic("+", "A", "B"),
    "derived": syn.derived_expression_with_evidence,
    "ambiguous": syn.ambiguous_expression,
    "profile": syn.many_to_many_origin,
    "graph": syn.sample_graph,
    "binding": lambda: syn.multi_context_bindings()[0],
    "snapshot": lambda: SnapshotInfo("snap-1", "schema-1", "1.0.0", "4", "2026-10-13T10:00:00Z",
                                     "2026-10-13T10:00:05Z", capabilities=("expressions",)),
    "source_id": lambda: SourceId("repo-a", "mapping", "11", guid="g"),
    "quality": lambda: syn.KNOWN,
}


@pytest.mark.parametrize("name", sorted(VALID))
def test_valid_examples_validate_and_serialise_deterministically(name):
    obj = VALID[name]()
    doc = envelope(obj)
    validate_document(doc)
    assert to_json(obj) == to_json(VALID[name]())                      # same object, same bytes
    assert json.loads(json.dumps(doc)) == doc                           # plain JSON round trip


# -- invalid examples ----------------------------------------------------------------------------------------------
def mutate(doc, fn):
    d = copy.deepcopy(doc)
    fn(d)
    return d


INVALID = {
    "unknown_kind": lambda d: d.update(contract="invented"),
    "other_major": lambda d: d.update(version="2.0.0"),
    "malformed_version": lambda d: d.update(version="one"),
    "missing_body_field": lambda d: d["body"].pop("owner"),
    "bad_raw_state": lambda d: d["body"].update(raw_state="maybe"),
    "text_with_empty_state": lambda d: d["body"].update(raw_state="empty"),
    "unknown_reason": lambda d: d["body"]["quality"].update(reasons=["because"]),
    "unknown_dimension": lambda d: d["body"]["quality"]["states"].update(speed="known"),
    "unknown_node_kind": lambda d: d["body"]["tree"].update(kind="magic"),
    "source_with_evidence": lambda d: d["body"].update(evidence={"rule_id": "r", "rule_version": 1, "inputs": [1]}),
}


@pytest.mark.parametrize("name", sorted(INVALID))
def test_invalid_examples_are_rejected(name):
    doc = envelope(syn.arithmetic("+", "A", "B"))
    with pytest.raises(ContractError):
        validate_document(mutate(doc, INVALID[name]))


def test_derived_item_without_evidence_is_rejected():
    doc = envelope(syn.derived_expression_with_evidence())
    with pytest.raises(ContractError):
        validate_document(mutate(doc, lambda d: d["body"].update(evidence=None)))
    with pytest.raises(ContractError):
        validate_document(mutate(doc, lambda d: d["body"]["evidence"].update(inputs=[])))


def test_unsupported_node_must_keep_raw_text_and_depth_is_bounded():
    bad = syn.arithmetic("+", "A", "B")
    doc = envelope(bad)
    doc["body"]["tree"]["children"][0] = {"kind": "unsupported", "children": []}
    with pytest.raises(ContractError):
        validate_document(doc)
    deep = {"kind": "null", "children": []}
    for _ in range(LIMITS.max_expression_depth + 2):
        deep = {"kind": "operator", "value": "+", "children": [deep]}
    doc2 = envelope(bad)
    doc2["body"]["tree"] = deep
    with pytest.raises(ContractError):
        validate_document(doc2)


def test_graph_rules_unique_ids_known_endpoints_hidden_requires_truncated():
    g = syn.sample_graph()
    doc = envelope(g)
    for fn in (lambda d: d["body"]["nodes"].append(dict(d["body"]["nodes"][0])),
               lambda d: d["body"]["edges"][0].update(target="missing"),
               lambda d: d["body"].update(hidden_nodes=3),
               lambda d: d["body"].update(root="missing")):
        with pytest.raises(ContractError):
            validate_document(mutate(doc, fn))
    big = Graph("s", None, tuple(GraphNode(f"n{i}", "dataset", "x") for i in range(LIMITS.max_graph_nodes + 1)))
    with pytest.raises(ContractError):
        validate_document(envelope(big))


# -- identity ------------------------------------------------------------------------------------------------------
def test_same_native_key_in_two_repositories_is_two_identities():
    a, b = syn.two_repositories()
    assert a.id != b.id and a.guid == b.guid


def test_duplicate_labels_do_not_merge_and_unresolved_references_stay_scoped():
    one, two = syn.duplicate_labels()
    assert one.label == two.label and one.id != two.id
    x, y = syn.unresolved_scoped()
    assert x.key == y.key and x.id != y.id
    with pytest.raises(ContractError):
        SourceId("repo-a", "datastore", "NOPE", resolved=False)         # unresolved without a scope


def test_multi_context_bindings_keep_context_and_placement_apart():
    cfg_dev, cfg_prd, observed = syn.multi_context_bindings()
    assert cfg_dev.schema != cfg_prd.schema and cfg_prd.placement == "configured" and observed.placement == "observed"
    for b in (cfg_dev, cfg_prd, observed):
        validate_document(envelope(b))


# -- expressions: operator and operand order are part of the data -----------------------------------------------
def test_operator_and_operand_order_are_visible_in_the_serialised_tree():
    docs = {k: to_json(syn.arithmetic(*k)) for k in (("+", "A", "B"), ("*", "A", "B"), ("-", "A", "B"), ("-", "B", "A"))}
    assert len(set(docs.values())) == 4
    tree = to_dict(syn.arithmetic("-", "A", "B"))["tree"]
    assert [c["value"] for c in tree["children"]] == ["A", "B"] and tree["value"] == "-"


# -- quality -------------------------------------------------------------------------------------------------------
def test_combining_quality_never_improves_and_missing_counts_as_unknown():
    a = Quality.of({Dimension.PARSING: State.KNOWN}, validation=Validation.VERIFIED)
    b = Quality.of({Dimension.BINDING: State.PARTIAL}, [Reason.AMBIGUOUS_REFERENCE], Validation.PENDING)
    c = a.combine(b)
    assert c.get(Dimension.PARSING) == State.UNKNOWN          # b says nothing about parsing
    assert c.get(Dimension.BINDING) == State.UNKNOWN          # a says nothing about binding
    assert c.validation == Validation.PENDING and Reason.AMBIGUOUS_REFERENCE in c.reasons
    assert a.get(Dimension.CAPTURE) == State.UNKNOWN          # absent is unknown, never "known"
    both = syn.KNOWN.combine(syn.KNOWN)
    assert both.get(Dimension.CAPTURE) == State.KNOWN


def test_reason_codes_are_enumerable_and_engine_reasons_are_in_the_vocabulary():
    vocabulary = {r.value for r in Reason}
    m = mapping()
    m["attributes"][0] = syn_attr(11, ref_id=424242, name="NOPE")
    d = derive(**m)
    emitted = {r for rs in d.reasons.values() for r in rs}
    assert emitted and emitted <= vocabulary
    assert legacy_completeness([]) == "complete" and legacy_completeness(["no_column_dependency"]) == "partial"
    assert legacy_completeness([Reason.OPAQUE_COMPONENT.value]) == "opaque"


def syn_attr(aid, ref_id=None, name=None):
    from test_derive import attr
    return attr(aid, 1, ref_id=ref_id, name=name)


# -- snapshot cursor, versions, limits ---------------------------------------------------------------------------
def test_cursor_is_bound_to_snapshot_and_context():
    c = encode_cursor("snap-1", 40, "DEV")
    assert decode_cursor(c, "snap-1", "DEV") == 40
    for args in (("snap-2", "DEV"), ("snap-1", "PRD")):
        with pytest.raises(ContractError):
            decode_cursor(c, *args)
    for bad in ("", "!!!", encode_cursor("snap-1", -1)):
        with pytest.raises(ContractError):
            decode_cursor(bad, "snap-1")


def test_version_policy_accepts_same_major_only():
    check_compatible("1.7.3")
    with pytest.raises(ContractError):
        check_compatible("2.0.0")


# -- outgoing DTO is separate and narrow ---------------------------------------------------------------------------
def test_outgoing_counters_allow_only_vocabulary_keys_and_integers():
    validate_outgoing({"dangling_attribute_reference": 3, "complete": 10, "partial": 2})
    for bad in ({"ORDERS": 1}, {"complete": "3"}, {"complete": True}, {"complete": -1}, {"Complete": 1},
                {"a b": 1}, [1]):
        with pytest.raises(ContractError):
            validate_outgoing(bad)

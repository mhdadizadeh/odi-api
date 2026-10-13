"""Derived layer: rule catalog format, binding of facts to rules, and derivation on synthetic mappings."""
import ast
import json
from pathlib import Path

import pytest

from odiapi.catalog import SAVED_CATALOG
from odiapi.derive import RuleCatalogError, derive, load_rules
from odiapi.derive.catalog import parse_rules
from odiapi.exact import ColumnIndex, TableIndex

RULES = load_rules()


def comp(cid, ctype, mapping=1, table_id=None):
    return {"comp_id": cid, "mapping_id": mapping, "comp_name": f"C{cid}", "comp_type": ctype, "table_id": table_id}


def attr(aid, cid, mapping=1, ref_id=None, name=None):
    return {"id": aid, "cp_id": aid, "comp_id": cid, "direction": "O", "mapping_id": mapping,
            "ref_id": ref_id, "ref_guid": None, "ref_name": name}


def expr(eid, attr_id=None, prop_id=None, identity=0, empty=0):
    return {"id": eid, "attr_id": attr_id, "prop_id": prop_id, "is_identity": identity, "is_empty": empty}


def ref(rid, expr_id, attr_id=None, comp_ref=None, object_ref=None):
    return {"id": rid, "expr_id": expr_id, "attr_id": attr_id, "comp_ref": comp_ref, "object_ref": object_ref}


def indexes():
    tables = TableIndex([{"id": 1, "code": "M"}],
                        [{"id": 100, "model_id": 1, "name": "SRC", "guid": "t100"},
                         {"id": 200, "model_id": 1, "name": "TGT", "guid": "t200"}])
    cols = [{"id": 1001, "table_id": 100, "name": "X", "guid": "c1"}, {"id": 1002, "table_id": 100, "name": "Y", "guid": "c2"},
            {"id": 2001, "table_id": 200, "name": "T1", "guid": "c3"}, {"id": 2002, "table_id": 200, "name": "T2", "guid": "c4"}]
    return ColumnIndex(cols, tables)


def mapping(marked=True):
    """SRC(X, Y) -> FILTER(on Y) -> EXPRESSION Z = f(X, Y) -> TGT(T1 = Z, T2 = constant)."""
    comps = [comp(1, "DATASTORE", table_id=100), comp(2, "EXPRESSION"), comp(3, "FILTER"),
             comp(4, "DATASTORE", table_id=200)]
    attrs = [attr(11, 1, ref_id=1001, name="X"), attr(12, 1, ref_id=1002, name="Y"), attr(13, 2),
             attr(14, 4, name="T1"), attr(15, 4, name="T2")]
    exprs = [expr(21, attr_id=13), expr(22, attr_id=14, identity=1), expr(23, attr_id=15), expr(24, prop_id=900)]
    refs = [ref(31, 21, 11), ref(32, 21, 12), ref(33, 22, 13), ref(34, 24, 12)]
    props = [{"id": 900, "comp_id": 3, "name": "FILTER_CONDITION"}]
    conns = [{"mapping_id": 1, "from_comp": 1, "to_comp": 3}, {"mapping_id": 1, "from_comp": 3, "to_comp": 2},
             {"mapping_id": 1, "from_comp": 2, "to_comp": 4}]
    nodes = [{"id": 1, "component_id": 4, "integration_km": 7}] if marked else [{"id": 1, "component_id": 4, "integration_km": None}]
    return dict(components=comps, attributes=attrs, expressions=exprs, references=refs, properties=props,
                connections=conns, physical_nodes=nodes, rules=RULES, columns=indexes())


def test_direct_edge_names_its_rule_and_evidence():
    d = derive(**mapping())
    direct = [e for e in d.column_edges if e.kind == "direct"]
    assert {(e.source.column_id, e.target.column_id) for e in direct} == {(1001, 2001), (1002, 2001)}
    for e in direct:
        assert e.rule == "edge.direct.attribute-expression" and e.rule_version == 1 and e.subtype == "transformation"
        assert ("SNP_MAP_EXPR", 22) in e.evidence and all(table.startswith("SNP_") for table, _ in e.evidence)


def test_identity_is_classified_from_the_parsed_text():
    m = mapping()
    d = derive(**m)
    hops = {(e.source_attr, e.target_attr): e.subtype for e in d.attribute_edges}
    assert hops[(13, 14)] == "identity" and hops[(11, 13)] == "transformation"
    # a pure chain of identities stays an identity at column level
    chain = dict(m)
    chain["expressions"] = [expr(21, attr_id=13, identity=1), expr(22, attr_id=14, identity=1), expr(23, attr_id=15),
                            expr(24, prop_id=900)]
    chain["references"] = [ref(31, 21, 11), ref(33, 22, 13), ref(34, 24, 12)]
    assert {(e.source.column_id, e.subtype) for e in derive(**chain).column_edges if e.kind == "direct"} == \
        {(1001, "identity")}


def test_expression_without_references_is_reported_and_unknown_upstream_is_partial():
    d = derive(**mapping())
    assert (1, 15) in d.completeness                # no column edge, but the output is accounted for (Q-03)
    assert d.completeness[(1, 14)] == "complete"
    broken = mapping()
    broken["references"] = [ref(31, 21, 11), ref(33, 22, 13), ref(32, 21, 999)]   # dangling attribute
    d2 = derive(**broken)
    assert d2.counters["dangling_attribute_references"] == 1


def test_condition_reaches_every_marked_target_downstream():
    d = derive(**mapping())
    (ind,) = [e for e in d.column_edges if e.kind == "indirect"]
    assert ind.rule == "edge.indirect.condition" and ind.target is None and ind.target_component == 4
    assert ind.source.column_id == 1002 and ind.subtype == "FILTER_CONDITION"
    assert ("SNP_MAP_PROP", 900) in ind.evidence


def test_mapping_without_marker_is_role_unknown_and_has_no_indirect_edges():
    d = derive(**mapping(marked=False))
    assert d.role_unknown_mappings == {1} and not [e for e in d.column_edges if e.kind == "indirect"]
    assert d.counters["conditions_without_target_role"] == 1
    assert [e for e in d.column_edges if e.kind == "direct"]      # direct edges do not need a role


def test_pass_through_components_emit_no_edges_and_are_covered():
    d = derive(**mapping())
    assert d.component_coverage[("FILTER", "edge.direct.pass-through")] == 1
    assert d.component_coverage[("FILTER", "edge.indirect.condition")] == 1
    bad = mapping()
    bad["attributes"].append(attr(16, 3))           # a FILTER that owns an attribute is reported, not hidden
    assert derive(**bad).counters["pass_through_with_attributes"] == 1


def test_component_type_without_a_rule_is_opaque_and_makes_downstream_columns_opaque():
    m = mapping()
    m["components"][1] = comp(2, "TABLEFUNCTION")
    d = derive(**m)
    assert d.component_coverage[("TABLEFUNCTION", "opaque")] == 1
    assert d.completeness[(1, 14)] == "opaque"
    assert not [e for e in d.column_edges if e.kind == "direct"]


def test_unresolved_source_column_is_scoped_to_its_attribute():
    m = mapping()
    m["attributes"][0] = attr(11, 1, ref_id=424242, name="NOPE")
    d = derive(**m)
    srcs = [e.source for e in d.column_edges if e.kind == "direct" and e.source.attribute_id == 11]
    assert srcs and not srcs[0].exact and srcs[0].mapping_id == 1
    assert d.report()["unresolved_source_columns"] >= 1


# -- Q-01: a missing input of an intermediate attribute reaches every dependent output (W01a) -------------------
def q01_mapping(z_sources, t2_source=None):
    """Z (attr 13) reads `z_sources`; T1 = Z; T2 = W = k(Z) (W is attr 16 of component 5) unless `t2_source` is given."""
    m = mapping()
    m["components"].append(comp(5, "EXPRESSION"))
    m["attributes"].append(attr(16, 5))
    m["expressions"] = [expr(21, attr_id=13), expr(22, attr_id=14, identity=1), expr(23, attr_id=15),
                        expr(24, prop_id=900), expr(25, attr_id=16)]
    refs = [ref(40 + i, 21, a) for i, a in enumerate(z_sources)]
    refs += [ref(50, 22, 13), ref(51, 24, 12), ref(52, 25, 13), ref(53, 23, 16 if t2_source is None else t2_source)]
    m["references"] = refs
    return m


def test_q01_control_without_a_missing_input_is_complete():
    d = derive(**q01_mapping([11, 12]))
    assert d.completeness[(1, 14)] == "complete" and d.completeness[(1, 15)] == "complete"
    assert not d.reasons.get((1, 14)) and not d.reasons.get((1, 15))


def test_q01_dangling_reference_of_an_intermediate_downgrades_every_dependent_output():
    d = derive(**q01_mapping([11, 12, 999]))                 # attribute 999 does not exist
    assert d.counters["dangling_attribute_references"] == 1
    assert d.completeness[(1, 14)] == "partial"              # one hop below the damaged attribute
    assert d.completeness[(1, 15)] == "partial"              # two hops below it (T2 = W = k(Z))
    assert "dangling_attribute_reference" in d.reasons[(1, 14)]
    assert "dangling_attribute_reference" in d.reasons[(1, 15)]
    # what could be traced stays visible; only the claim of completeness is withdrawn
    assert {(e.source.column_id, e.target.column_id) for e in d.column_edges if e.kind == "direct"} >= \
        {(1001, 2001), (1002, 2001), (1001, 2002), (1002, 2002)}


def test_q01_output_that_does_not_depend_on_the_damaged_attribute_stays_complete():
    d = derive(**q01_mapping([11, 12, 999], t2_source=12))   # T2 reads Y directly
    assert d.completeness[(1, 14)] == "partial"
    assert d.completeness[(1, 15)] == "complete" and not d.reasons.get((1, 15))


def test_q01_intermediate_whose_only_input_dangles_is_not_complete_for_its_dependents():
    d = derive(**q01_mapping([999]))
    assert d.completeness[(1, 14)] == "partial" and d.completeness[(1, 15)] == "partial"


def test_q01_result_does_not_depend_on_input_order():
    m = q01_mapping([11, 12, 999])
    shuffled = {k: (list(reversed(v)) if isinstance(v, list) else v) for k, v in m.items()}
    a, b = derive(**m), derive(**shuffled)
    assert a.completeness == b.completeness and a.reasons == b.reasons


# -- Q-02: resolution of columns is separate from dependency coverage (W01b) -----------------------------------
def test_q02_unresolved_source_column_withdraws_complete():
    m = mapping()
    m["attributes"][0] = attr(11, 1, ref_id=424242, name="NOPE")      # X is not in the catalog
    d = derive(**m)
    assert d.completeness[(1, 14)] == "partial"
    assert "unresolved_source_column" in d.reasons[(1, 14)]
    assert any(not e.source.exact for e in d.column_edges if e.kind == "direct")   # the edge itself stays visible


def test_q02_unresolved_target_column_withdraws_complete():
    m = mapping()
    m["attributes"][3] = attr(14, 4, name="NOPE")                    # T1 is not a column of the target table
    d = derive(**m)
    assert d.completeness[(1, 14)] == "partial"
    assert "unresolved_target_column" in d.reasons[(1, 14)]


def test_q02_resolved_source_and_target_stay_complete_without_reasons():
    d = derive(**mapping())
    assert d.completeness[(1, 14)] == "complete" and (1, 14) not in d.reasons


# -- Q-03: no column edge does not prove a constant (W01c) -------------------------------------------------------
def with_t2_reference(**kw):
    m = mapping()
    m["references"] = m["references"] + [ref(60, 23, **kw)]
    return m


def test_q03_expression_without_references_is_unclassified_not_complete():
    d = derive(**mapping())                       # T2 has a non-empty expression and no reference at all
    assert d.completeness[(1, 15)] != "complete"
    assert "no_column_dependency" in d.reasons[(1, 15)]


def test_q03_object_reference_only_is_not_a_literal():
    d = derive(**with_t2_reference(object_ref=7))
    assert d.completeness[(1, 15)] != "complete"
    assert "object_reference" in d.reasons[(1, 15)] and "no_column_dependency" not in d.reasons[(1, 15)]


def test_q03_component_reference_is_not_a_literal():
    d = derive(**with_t2_reference(comp_ref=3))
    assert d.completeness[(1, 15)] != "complete" and "component_reference" in d.reasons[(1, 15)]


def test_q03_unclassified_expression_taints_dependents():
    m = mapping()
    m["references"] = [r for r in m["references"] if r["id"] not in (31, 32)]     # Z now has no reference
    d = derive(**m)
    assert d.completeness[(1, 14)] != "complete" and "no_column_dependency" in d.reasons[(1, 14)]


def test_q03_object_reference_beside_column_references_keeps_traced_columns_complete():
    m = mapping()
    m["references"] = m["references"] + [ref(60, 22, object_ref=7)]    # T1 = Z plus a function/variable object
    assert derive(**m).completeness[(1, 14)] == "complete"


# -- Q-04: evidence names the path of each source (W01d) ----------------------------------------------------------
def diamond():
    """X -> A, X -> B, C = f(A, B), T1 = C: two paths from X to T1."""
    comps = [comp(1, "DATASTORE", table_id=100), comp(2, "EXPRESSION"), comp(4, "DATASTORE", table_id=200)]
    attrs = [attr(11, 1, ref_id=1001, name="X"), attr(12, 2), attr(13, 2), attr(14, 2), attr(15, 4, name="T1")]
    exprs = [expr(21, attr_id=12), expr(22, attr_id=13), expr(23, attr_id=14), expr(24, attr_id=15)]
    refs = [ref(31, 21, 11), ref(32, 22, 11), ref(33, 23, 12), ref(34, 23, 13), ref(35, 24, 14)]
    nodes = [{"id": 1, "component_id": 4, "integration_km": 7}]
    return dict(components=comps, attributes=attrs, expressions=exprs, references=refs, properties=[],
                connections=[], physical_nodes=nodes, rules=RULES, columns=indexes())


def ref_ids(evidence):
    return {i for t, i in evidence if t == "SNP_MAP_EXPR_REF"}


def test_q04_each_source_carries_the_evidence_of_its_own_path():
    d = derive(**mapping())
    by_source = {e.source.column_id: ref_ids(e.evidence) for e in d.column_edges if e.kind == "direct"}
    assert by_source[1001] == {31, 33} and by_source[1002] == {32, 33}   # Z reads X by 31, Y by 32; T1 reads Z by 33


def test_q04_diamond_sample_path_is_continuous_and_provenance_holds_the_whole_dag():
    d = derive(**diamond())
    (edge,) = [e for e in d.column_edges if e.kind == "direct"]
    assert ref_ids(edge.evidence) in ({35, 33, 31}, {35, 34, 32})        # one real path, never a mixture
    assert {r for r in (x.evidence[1][1] for x in d.provenance(15, 11))} == {31, 32, 33, 34, 35}


def test_q04_evidence_does_not_depend_on_input_order():
    m = diamond()
    shuffled = {k: (list(reversed(v)) if isinstance(v, list) else v) for k, v in m.items()}
    a = sorted((e.source.column_id, e.evidence) for e in derive(**m).column_edges)
    b = sorted((e.source.column_id, e.evidence) for e in derive(**shuffled).column_edges)
    assert a == b


# -- W01e: graph shapes and isolation ---------------------------------------------------------------------------
def test_w01e_cycle_and_self_reference_downgrade_instead_of_completing():
    m = mapping()
    m["attributes"].append(attr(16, 2))
    m["expressions"].append(expr(25, attr_id=16))
    m["references"] = m["references"] + [ref(61, 25, 13), ref(62, 21, 16)]   # Z <-> W
    d = derive(**m)
    assert d.completeness[(1, 14)] == "partial" and "attribute_cycle" in d.reasons[(1, 14)]
    s = mapping()
    s["references"] = s["references"] + [ref(63, 21, 13)]                    # Z reads itself
    d2 = derive(**s)
    assert d2.completeness[(1, 14)] == "partial" and "attribute_cycle" in d2.reasons[(1, 14)]


def test_w01e_several_marked_targets_all_receive_the_condition():
    m = mapping()
    m["components"].append(comp(6, "DATASTORE", table_id=200))
    m["attributes"].append(attr(17, 6, name="T2"))
    m["expressions"].append(expr(26, attr_id=17))
    m["references"].append(ref(70, 26, 13))
    m["connections"].append({"mapping_id": 1, "from_comp": 2, "to_comp": 6})
    m["physical_nodes"].append({"id": 2, "component_id": 6, "integration_km": 7})
    d = derive(**m)
    assert d.targets[1] == {4, 6}
    assert {e.target_component for e in d.column_edges if e.kind == "indirect"} == {4, 6}


def test_w01e_damage_in_one_mapping_does_not_reach_another():
    m = mapping()
    m["components"] += [comp(21, "DATASTORE", mapping=2, table_id=100), comp(24, "DATASTORE", mapping=2, table_id=200)]
    m["attributes"] += [attr(31, 21, mapping=2, ref_id=1001, name="X"), attr(34, 24, mapping=2, name="T1")]
    m["expressions"].append(expr(41, attr_id=34))
    m["references"] += [ref(71, 41, 31), ref(72, 41, 999)]
    d = derive(**m)
    assert d.completeness[(2, 34)] == "partial" and d.completeness[(1, 14)] == "complete"


# -- catalog format and binding ----------------------------------------------------------------------------------
def test_catalog_rules_have_evidence_fixtures_and_known_primitives():
    assert RULES and all(r.evidence and r.fixtures for r in RULES.values())
    with pytest.raises(RuleCatalogError):
        parse_rules({"rules": [{"id": "x", "version": 1, "status": "confirmed", "layer": "edge",
                                "applies_to": {}, "reads": {}, "primitive": "invented",
                                "evidence": [{}], "fixtures": ["t"]}]})


def test_every_fixture_named_by_a_rule_is_a_test_in_this_file():
    tree = ast.parse(Path(__file__).read_text())
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    missing = {f for r in RULES.values() for f in r.fixtures} - names
    assert not missing, sorted(missing)


def test_emitted_facts_only_name_rules_of_the_catalog():
    d = derive(**mapping())
    emitted = {e.rule for e in d.attribute_edges} | {e.rule for e in d.column_edges}
    assert emitted and emitted <= set(RULES)


@pytest.mark.skipif(not SAVED_CATALOG.exists(), reason="catalog not generated")
def test_rule_reads_exist_in_the_saved_structure():
    cat = json.loads(SAVED_CATALOG.read_text())["tables"]
    for rule in RULES.values():
        for table, columns in rule.reads.items():
            have = {c["name"] for c in cat[table]["columns"]}
            assert set(columns) <= have, (rule.id, table, sorted(set(columns) - have))


@pytest.mark.db
def test_golden_mapping_11_on_the_truncated_sample():
    """The only complete mapping of the sample: its sources were truncated away, so every target column is
    partial (never complete by silence), the one marked target is found and no edge lacks a catalog rule."""
    from odiapi.db.reader import RepositoryReader
    from odiapi.derive import derive_from_repository

    with RepositoryReader() as reader:
        d = derive_from_repository(reader)
    assert d.targets[11] and len(d.targets[11]) == 1
    status = [v for (m, _), v in d.completeness.items() if m == 11]
    # 33 traced columns plus 23 outputs without a column reference (21 unclassified, 2 object-only): none is
    # complete, and every target column of this truncated sample is unresolved
    assert len(status) == 56 and set(status) == {"partial"}
    assert {r for (m, _), rs in d.reasons.items() if m == 11 for r in rs} >= {"unresolved_target_column",
                                                                              "no_column_dependency"}
    assert len([e for e in d.attribute_edges]) == 44
    assert {e.rule for e in d.attribute_edges} | {e.rule for e in d.column_edges} <= set(RULES)

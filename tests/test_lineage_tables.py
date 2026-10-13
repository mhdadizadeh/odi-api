"""Table-level lineage on synthetic fixtures (no database)."""
import pytest

from odiapi.derive import derive, load_rules
from odiapi.lineage import project_tables

RULES = load_rules()


def build_table_lineage(components, connections, **rows):
    """Table level is a projection of the derived store; fixtures give components and connections."""
    return project_tables(derive(components, rows.get("attributes", []), rows.get("expressions", []),
                                 rows.get("references", []), [], connections, rows.get("nodes", []), RULES))


TABLE_IDS: dict[str, int] = {}


def comp(cid, mapping, name, ctype="DATASTORE", storage=True, datastore=None, mapping_name=None):
    """`datastore` is `MODEL.TABLE`; the row carries what `resolve_components` adds for a resolved reference."""
    row = {"comp_id": cid, "mapping_id": mapping, "mapping_name": mapping_name or f"M{mapping}",
           "comp_name": name, "comp_type": ctype, "is_storage": "1" if storage else "0", "datastore": datastore}
    if datastore:
        model_code, _, table = datastore.partition(".")
        row.update(table_id=TABLE_IDS.setdefault(datastore, len(TABLE_IDS) + 1), model_code=model_code,
                   table_name=table, resolved_by="id")
    return row


def conn(mapping, a, b, cid=None):
    return {"conn_id": cid or a * 1000 + b, "mapping_id": mapping, "from_comp": a, "to_comp": b}


def simple_mapping():
    """SRC1 and SRC2 -> JOIN -> FILTER -> TGT (mapping 1)."""
    comps = [comp(1, 1, "SRC1", datastore="ODS.SRC1"), comp(2, 1, "SRC2", datastore="ODS.SRC2"),
             comp(3, 1, "JOIN", "JOIN", False), comp(4, 1, "FILTER", "FILTER", False),
             comp(5, 1, "TGT", datastore="DW.TGT")]
    conns = [conn(1, 1, 3), conn(1, 2, 3), conn(1, 3, 4), conn(1, 4, 5)]
    return comps, conns


def test_sources_feed_targets_through_intermediate_components():
    comps, conns = simple_mapping()
    lin = build_table_lineage(comps, conns)
    pairs = {(e.source, e.target) for e in lin.edges}
    assert pairs == {("ODS.SRC1", "DW.TGT"), ("ODS.SRC2", "DW.TGT")}
    assert all(e.confidence == "opaque" for e in lin.edges)      # no attributes: a flow without a column trace
    assert {e.via for e in lin.edges} == {("JOIN", "FILTER")}


def test_chain_across_mappings_is_walked_in_both_directions():
    comps, conns = simple_mapping()
    comps += [comp(11, 2, "TGT", datastore="DW.TGT"), comp(12, 2, "MART", datastore="DM.MART")]
    conns += [conn(2, 11, 12)]
    lin = build_table_lineage(comps, conns)
    up = lin.upstream("DM.MART", depth=5)
    assert {n.key for n in up.nodes} == {"DM.MART", "DW.TGT", "ODS.SRC1", "ODS.SRC2"}
    down = lin.downstream("ODS.SRC1", depth=5)
    assert {n.key for n in down.nodes} == {"ODS.SRC1", "DW.TGT", "DM.MART"}


def test_depth_limits_the_walk():
    comps, conns = simple_mapping()
    comps += [comp(11, 2, "TGT", datastore="DW.TGT"), comp(12, 2, "MART", datastore="DM.MART")]
    conns += [conn(2, 11, 12)]
    lin = build_table_lineage(comps, conns)
    assert {n.key for n in lin.upstream("DM.MART", depth=1).nodes} == {"DM.MART", "DW.TGT"}


def test_unresolved_datastore_falls_back_to_component_name_with_lower_confidence():
    comps = [comp(1, 1, "raw_feed", datastore=None), comp(2, 1, "FACT", datastore="DW.FACT")]
    lin = build_table_lineage(comps, [conn(1, 1, 2)])
    (edge,) = lin.edges
    assert edge.source == "?1.1.raw_feed" and edge.confidence == "opaque"
    assert not lin.nodes["?1.1.raw_feed"].resolved and lin.nodes["DW.FACT"].resolved
    assert lin.stats()["unresolved_tables"] == 1 and lin.stats()["opaque_edges"] == 1


def test_cycles_and_self_references_do_not_loop():
    comps = [comp(1, 1, "A", datastore="S.A"), comp(2, 1, "B", datastore="S.B"),
             comp(3, 2, "B", datastore="S.B"), comp(4, 2, "A", datastore="S.A")]
    lin = build_table_lineage(comps, [conn(1, 1, 2), conn(2, 3, 4)])
    assert {n.key for n in lin.upstream("S.A", depth=10).nodes} == {"S.A", "S.B"}
    assert {n.key for n in lin.downstream("S.A", depth=10).nodes} == {"S.A", "S.B"}


def test_same_table_as_source_and_target_in_one_mapping_creates_no_self_edge():
    comps = [comp(1, 1, "T", datastore="S.T"), comp(2, 1, "T_OUT", datastore="S.T")]
    lin = build_table_lineage(comps, [conn(1, 1, 2)])
    assert lin.edges == []


def test_component_without_connections_is_ignored_and_stats_count_mappings():
    comps, conns = simple_mapping()
    comps.append(comp(99, 3, "LONELY", datastore="X.LONELY"))
    lin = build_table_lineage(comps, conns)
    assert "X.LONELY" not in lin.nodes and lin.stats()["mappings"] == 2


def test_search_prefers_exact_table_name_and_is_case_insensitive():
    comps, conns = simple_mapping()
    lin = build_table_lineage(comps, conns)
    assert [n.key for n in lin.search("tgt")] == ["DW.TGT"]
    assert lin.search("zzz") == []


def test_unknown_key_raises_keyerror():
    comps, conns = simple_mapping()
    with pytest.raises(KeyError):
        build_table_lineage(comps, conns).upstream("NO.SUCH")


def test_edge_cap_marks_result_truncated():
    comps = [comp(1, 1, "T", datastore="S.T")]
    conns = []
    for i in range(10):
        comps.append(comp(10 + i, 1, f"S{i}", datastore=f"S.SRC{i}"))
        conns.append(conn(1, 10 + i, 1))
    sub = build_table_lineage(comps, conns).upstream("S.T", depth=3, max_edges=4)
    assert sub.truncated and len(sub.edges) == 4


def test_unresolved_references_with_the_same_name_are_never_merged():
    comps = [comp(1, 1, "raw", datastore=None), comp(2, 1, "T1", datastore="DW.T1"),
             comp(3, 2, "raw", datastore=None), comp(4, 2, "T2", datastore="DW.T2")]
    lin = build_table_lineage(comps, [conn(1, 1, 2), conn(2, 3, 4)])
    assert {e.source for e in lin.edges} == {"?1.1.raw", "?2.3.raw"}
    assert lin.stats()["unresolved_tables"] == 2


def test_same_table_name_in_two_models_is_two_nodes_and_case_is_kept():
    comps = [comp(1, 1, "A", datastore="ODS.ORDERS"), comp(2, 1, "B", datastore="DW.ORDERS"),
             comp(3, 1, "C", datastore="DW.Orders")]
    lin = build_table_lineage(comps, [conn(1, 1, 2), conn(1, 1, 3)])
    assert {n.key for n in lin.nodes.values()} == {"ODS.ORDERS", "DW.ORDERS", "DW.Orders"}
    assert lin.nodes["DW.Orders"].model_code == "DW" and lin.nodes["DW.Orders"].table_id is not None
    with pytest.raises(KeyError):
        lin.resolve_key("dw.orders")           # ambiguous ignoring case: no silent merge
    assert lin.resolve_key("ods.orders") == "ODS.ORDERS"


def test_column_edges_make_the_table_edge_derived_and_name_their_rule():
    comps = [comp(1, 1, "SRC", datastore="ODS.SRC"), comp(2, 1, "TGT", datastore="DW.TGT")]
    rows = dict(
        attributes=[{"id": 11, "comp_id": 1, "mapping_id": 1, "ref_id": None, "ref_guid": None, "ref_name": "A"},
                    {"id": 12, "comp_id": 2, "mapping_id": 1, "ref_id": None, "ref_guid": None, "ref_name": "B"}],
        expressions=[{"id": 21, "attr_id": 12, "prop_id": None, "is_identity": 1, "is_empty": 0}],
        references=[{"id": 31, "expr_id": 21, "attr_id": 11, "comp_ref": None, "object_ref": None}],
        nodes=[{"id": 1, "component_id": 2, "integration_km": 5}])
    lin = build_table_lineage(comps, [conn(1, 1, 2)], **rows)
    (edge,) = lin.edges
    assert edge.confidence == "resolved" and edge.rules == ("edge.direct.attribute-expression",)


def test_only_the_projection_module_constructs_table_edges():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "odiapi"
    users = {p.relative_to(root).as_posix() for p in root.rglob("*.py") if "TableEdge(" in p.read_text()}
    assert users == {"lineage/projection.py"}, users


def test_table_edges_are_exactly_the_projection_of_column_and_dataset_edges():
    """Property (ADR 0014): on generated mappings every table edge is explained by a column or dataset edge
    and every column or dataset edge appears as a table edge."""
    import random

    for seed in range(40):
        rnd = random.Random(seed)
        comps, conns, attrs, exprs, refs, nodes = [], [], [], [], [], []
        cid = aid = eid = rid = 0
        for mapping in (1, 2):
            sources, middles, targets = [], [], []
            for _ in range(rnd.randint(1, 3)):
                cid += 1
                comps.append(comp(cid, mapping, f"S{cid}", datastore=f"M.S{cid}"))
                sources.append(cid)
            for _ in range(rnd.randint(0, 2)):
                cid += 1
                comps.append(comp(cid, mapping, f"E{cid}", ctype="EXPRESSION", storage=False))
                middles.append(cid)
            for _ in range(rnd.randint(1, 2)):
                cid += 1
                comps.append(comp(cid, mapping, f"T{cid}", datastore=f"M.T{cid}"))
                targets.append(cid)
                nodes.append({"id": cid, "component_id": cid, "integration_km": 1})
            layer = sources + middles
            for t in middles + targets:
                for src in rnd.sample(layer, rnd.randint(1, len(layer))):
                    if src != t and (t in targets or src in sources or src < t):
                        conns.append(conn(mapping, src, t))
            out_attr = {}
            for c in comps:
                if c["mapping_id"] == mapping and c["comp_id"] in sources + middles + targets:
                    aid += 1
                    attrs.append({"id": aid, "comp_id": c["comp_id"], "mapping_id": mapping, "ref_id": None,
                                  "ref_guid": None, "ref_name": f"C{aid}"})
                    out_attr[c["comp_id"]] = aid
            for a, t in [(x, y) for x, y in ((c["from_comp"], c["to_comp"]) for c in conns) if True]:
                if t in out_attr and a in out_attr and rnd.random() < 0.7:
                    eid += 1
                    rid += 1
                    exprs.append({"id": eid, "attr_id": out_attr[t], "prop_id": None, "is_identity": 0, "is_empty": 0})
                    refs.append({"id": rid, "expr_id": eid, "attr_id": out_attr[a], "comp_ref": None,
                                 "object_ref": None})
        derived = derive(comps, attrs, exprs, refs, [], conns, nodes, RULES)
        lin = project_tables(derived)
        names = {c["comp_id"]: f"M.{c['comp_name']}" for c in comps}
        explained = {(names[e.source.component_id], names[e.target_component], e.mapping_id)
                     for e in derived.column_edges} | \
                    {(names[d.source_component], names[d.target_component], d.mapping_id) for d in derived.dataset_edges}
        shown = {(e.source, e.target, e.mapping_id) for e in lin.edges}
        assert shown == {x for x in explained if x[0] != x[1]}, seed

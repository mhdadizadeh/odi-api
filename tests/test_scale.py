"""Scale and determinism on an invented repository (W11); the large benchmark is tools/dev/bench_model.py."""
import time

from synthetic_scale import make_snapshot

from odiapi.contracts import to_json
from odiapi.derive import derive, load_rules
from odiapi.expressions import build_expressions
from odiapi.semantics import build_operations
from odiapi.workflow import build_workflow


def run(snap):
    d = derive(components=snap.components, attributes=snap.attributes, expressions=snap.expressions,
               references=snap.references, properties=snap.properties, connections=snap.connections,
               physical_nodes=snap.physical_nodes, rules=load_rules(), columns=None)
    ex = build_expressions(snap)
    return d, ex, build_operations(snap, ex)


def test_identical_results_when_every_input_order_changes():
    a = run(make_snapshot(30, 12, seed=3))
    b = run(make_snapshot(30, 12, seed=3, shuffle=True))
    assert a[0].completeness == b[0].completeness and a[0].reasons == b[0].reasons
    assert sorted((e.source.attribute_id, e.target_component, e.kind, e.evidence) for e in a[0].column_edges) == \
        sorted((e.source.attribute_id, e.target_component, e.kind, e.evidence) for e in b[0].column_edges)
    assert to_json(a[1]) == to_json(b[1]) and to_json(a[2]) == to_json(b[2])


def test_wide_and_chained_inputs_stay_within_a_relative_time_budget():
    snap = make_snapshot(120, 24, seed=5)             # ~8.6k attributes, ~5.9k expressions
    t = time.perf_counter()
    d, ex, ops = run(snap)
    build_workflow(snap)
    elapsed = time.perf_counter() - t
    assert len(ops) == len(snap.components) and len(ex) == len(snap.detail["expression_text"])
    assert d.counters["dangling_attribute_references"] == 0 and not d.role_unknown_mappings
    assert elapsed < 60, f"pipeline took {elapsed:.1f}s for a small invented repository"


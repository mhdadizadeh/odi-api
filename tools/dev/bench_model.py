"""Benchmarks the model pipeline on an invented repository: python tools/dev/bench_model.py --mappings 1250.

Prints one JSON document: sizes, wall time per stage, peak memory. Relative numbers for this VM only; they are
measurements to tune against, not promises.
"""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]

from odiapi.derive import derive, load_rules  # noqa: E402
from odiapi.expressions import build_expressions  # noqa: E402
from odiapi.semantics import build_operations  # noqa: E402
from odiapi.workflow import build_workflow  # noqa: E402
from synthetic_scale import make_snapshot  # noqa: E402


def timed(label, fn, out):
    t = time.perf_counter()
    value = fn()
    out[label] = round(time.perf_counter() - t, 2)
    return value


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--mappings", type=int, default=1250)
    p.add_argument("--width", type=int, default=24)
    args = p.parse_args()
    out = {"mappings": args.mappings}
    snap = timed("generate_s", lambda: make_snapshot(args.mappings, args.width), out)
    out.update(components=len(snap.components), attributes=len(snap.attributes), expressions=len(snap.expressions),
               references=len(snap.references))
    derived = timed("derive_s", lambda: derive(
        components=snap.components, attributes=snap.attributes, expressions=snap.expressions,
        references=snap.references, properties=snap.properties, connections=snap.connections,
        physical_nodes=snap.physical_nodes, rules=load_rules(), columns=None), out)
    exprs = timed("expressions_cold_s", lambda: build_expressions(snap), out)
    timed("expressions_warm_s", lambda: build_expressions(snap), out)           # parse cache warm
    ops = timed("operations_s", lambda: build_operations(snap, exprs), out)
    timed("workflow_s", lambda: build_workflow(snap), out)
    out.update(column_edges=len(derived.column_edges), operations=len(ops),
               expressions_with_tree=sum(1 for e in exprs if e.tree is not None),
               peak_rss_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()

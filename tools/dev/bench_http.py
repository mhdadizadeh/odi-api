"""HTTP endpoint latency on an invented repository of production volume: python tools/dev/bench_http.py --mappings 1250.

Builds the application over a synthetic published snapshot (no repository, no network) and reports p50/p95 of the
read-service endpoints in milliseconds. Relative numbers for this VM only.
"""
import argparse
import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]

from fastapi.testclient import TestClient  # noqa: E402
from synthetic_scale import make_snapshot  # noqa: E402

from odiapi.api import create_app  # noqa: E402
from odiapi.auth import AuthStore  # noqa: E402
from odiapi.contracts import Consistency, SnapshotInfo  # noqa: E402
from odiapi.derive import derive, load_rules  # noqa: E402
from odiapi.exact import ColumnIndex, TableIndex  # noqa: E402
from odiapi.lineage import LineageService  # noqa: E402
from odiapi.lineage.columns import ColumnLineage  # noqa: E402
from odiapi.lineage.projection import project_tables  # noqa: E402
from odiapi.lineage.service import Published  # noqa: E402
from odiapi.snapshot import SnapshotStore  # noqa: E402


class SyntheticService(LineageService):
    def __init__(self, snap):
        self._snap = snap
        self._store = SnapshotStore(self._make, lambda p: p.source.snapshot_id)
        import threading
        from collections import OrderedDict
        self._models = OrderedDict()
        self._model_lock = threading.Lock()

    def _make(self):
        s = self._snap
        tables = TableIndex([], [])
        info = SnapshotInfo(s.snapshot_id, "s", "1", "r", "t0", "t1", Consistency.BEST_EFFORT, ("core",))
        source = SimpleNamespace(
            snapshot_id=s.snapshot_id, info=info, tables=tables, columns=ColumnIndex([], tables),
            components=s.components, attributes=s.attributes, expressions=s.expressions, references=s.references,
            properties=s.properties, connections=s.connections, physical_nodes=s.physical_nodes,
            detail=s.detail, missing={}, counts={}, notes=())
        d = derive(components=s.components, attributes=s.attributes, expressions=s.expressions,
                   references=s.references, properties=s.properties, connections=s.connections,
                   physical_nodes=s.physical_nodes, rules=load_rules(), columns=None)
        return Published(source, d, project_tables(d), ColumnLineage.build(d, source.columns, {}))


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mappings", type=int, default=1250)
    ap.add_argument("--repeat", type=int, default=30)
    args = ap.parse_args()
    snap = make_snapshot(args.mappings, 24, hierarchy=True)
    store = AuthStore(":memory:")
    store.create_user("bench", "a-long-enough-password")
    service = SyntheticService(snap)
    t = time.perf_counter()
    service.published()
    first_build = round(time.perf_counter() - t, 2)
    app = create_app(reader=SimpleNamespace(), store=store, lineage=service, database="X")
    c = TestClient(app)
    assert c.post("/api/login", json={"username": "bench", "password": "a-long-enough-password"}).status_code == 200
    t = time.perf_counter()
    sid = c.get("/api/model/snapshot").json()["info"]["snapshot_id"]
    c.get("/api/model/mappings", params={"snapshot": sid, "limit": 1})        # builds the semantic model once
    model_build = round(time.perf_counter() - t, 2)
    mid = 1 + args.mappings // 2
    cases = {
        "mappings page (50)": ("/api/model/mappings", {"snapshot": sid, "limit": 50}),
        "mappings search": ("/api/model/mappings", {"snapshot": sid, "q": "M12", "limit": 50}),
        "operation graph (4 ops)": ("/api/model/graph", {"snapshot": sid, "mapping": mid}),
        "native mapping view": ("/api/model/mapping-source", {"snapshot": sid, "mapping": mid}),
        "operation detail": ("/api/model/operations", {"snapshot": sid, "id": f"odi:operation:{mid * 4}"}),
        "overview": ("/api/model/overview", {"snapshot": sid}),
        "hierarchy root": ("/api/model/hierarchy", {"snapshot": sid}),
        "quality (page 50)": ("/api/model/quality", {"snapshot": sid, "limit": 50}),
        "quality by mapping (page 50)": ("/api/model/quality/mappings", {"snapshot": sid, "limit": 50}),
        "quality of one mapping": ("/api/model/quality", {"snapshot": sid, "mapping": mid}),
        "inventory": ("/api/model/inventory", {"snapshot": sid}),
        "lineage tables search": ("/api/model/lineage/tables", {"snapshot": sid, "limit": 50}),
        "atlas root": ("/api/model/atlas", {"snapshot": sid, "parent": ""}),
        "atlas folder (12 mappings)": ("/api/model/atlas", {"snapshot": sid, "parent": "odi:folder:101"}),
        "atlas mapping (4 ops)": ("/api/model/atlas", {"snapshot": sid, "parent": f"odi:mapping:{mid}"}),
        "atlas search": ("/api/model/atlas/search", {"snapshot": sid, "q": "M12"}),
    }
    out = {"mappings": args.mappings, "first_build_s": first_build, "model_build_s": model_build, "endpoints_ms": {}}
    for name, (path, params) in cases.items():
        times, status = [], None
        for _ in range(args.repeat):
            t = time.perf_counter()
            r = c.get(path, params=params)
            times.append((time.perf_counter() - t) * 1000)
            status = r.status_code
        out["endpoints_ms"][name] = {"status": status, "p50": round(statistics.median(times), 1),
                                     "p95": round(pct(times, 95), 1), "bytes": len(r.content)}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()

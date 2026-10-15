"""Regressions for the 2026-10-16 evaluation findings (docs/evaluation-2026-10-16.md). Invented data only."""
import importlib.util
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from synthetic_scale import make_snapshot

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "odiapi" / "ui" / "static"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_e06_scale_connections_carry_their_key_like_the_extractor():
    snap = make_snapshot(3, 4)
    assert snap.connections and all(isinstance(c.get("conn_id"), int) for c in snap.connections)
    assert len({c["conn_id"] for c in snap.connections}) == len(snap.connections)


def test_e06_native_mapping_view_answers_at_volume():
    sys.path.insert(0, str(ROOT / "tools" / "dev"))
    try:
        bench = _load(ROOT / "tools" / "dev" / "bench_http.py", "bench_http_under_test")
    finally:
        sys.path.remove(str(ROOT / "tools" / "dev"))
    store = bench.AuthStore(":memory:")
    store.create_user("bench", "a-long-enough-password")
    app = bench.create_app(reader=SimpleNamespace(), store=store, lineage=bench.SyntheticService(make_snapshot(5, 4)),
                           database="X")
    c = TestClient(app)
    assert c.post("/api/login", json={"username": "bench", "password": "a-long-enough-password"}).status_code == 200
    sid = c.get("/api/model/snapshot").json()["info"]["snapshot_id"]
    r = c.get("/api/model/mapping-source", params={"snapshot": sid, "mapping": 3})
    assert r.status_code == 200
    assert len(r.json()["graph"]["edges"]) == 3


@pytest.mark.parametrize("page", ["index.html", "workspace/index.html", "workspace/tour/index.html"])
def test_e07_every_page_declares_a_packaged_icon(page):
    html = (STATIC / page).read_text(encoding="utf-8")
    match = re.search(r'<link rel="icon" href="(/[^"]+)"', html)
    assert match, page + " has no packaged icon, so the browser requests /favicon.ico"
    assert (STATIC / match.group(1).lstrip("/")).is_file()


def test_e05_release_verifier_removes_only_its_own_base(tmp_path, monkeypatch):
    verifier = _load(ROOT / "tools" / "dev" / "verify_workspace_release.py", "verifier_under_test")
    own = Path(verifier.tempfile.mkdtemp(prefix="odiapi-070-cycle-", dir="/tmp"))
    (own / "shared").mkdir()
    (own / "shared" / ".env").write_text("INVENTED=1\n")
    verifier.remove_base(own)
    assert not own.exists()
    foreign = tmp_path / "odiapi-070-cycle-foreign"
    foreign.mkdir()
    with pytest.raises(ValueError):
        verifier.remove_base(foreign)
    with pytest.raises(ValueError):
        verifier.remove_base(Path("/tmp"))
    assert foreign.exists()

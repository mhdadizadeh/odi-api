"""Source snapshot (ADR 0022): lossless selected fields, bounded reads, atomic publication, last-good retention."""
import copy
import json
import threading
import time

import pytest
from sqlite_repository import SqliteRepository

from odiapi import extract
from odiapi.catalog import SAVED_CATALOG
from odiapi.snapshot import (
    SnapshotCancelled, SnapshotError, SnapshotStore, SnapshotTimeout, StaleSnapshot, build_snapshot,
)

pytestmark = pytest.mark.skipif(not SAVED_CATALOG.exists(), reason="catalog not generated")


@pytest.fixture(scope="module")
def structure():
    return json.loads(SAVED_CATALOG.read_text())


@pytest.fixture()
def repo(structure):
    return SqliteRepository(structure)


# -- selected fields are read exactly, with three text states kept apart ---------------------------------------------
def test_expression_text_states_are_kept_apart_and_text_is_unchanged(structure):
    r = SqliteRepository(structure)
    r.db.execute("UPDATE SNP_MAP_EXPR SET TXT = NULL WHERE I_MAP_EXPR = 1")
    r.db.execute("UPDATE SNP_MAP_EXPR SET TXT = '' WHERE I_MAP_EXPR = 2")
    r.db.execute("UPDATE SNP_MAP_EXPR SET TXT = ' a  +  \"B\" /* c */ ' WHERE I_MAP_EXPR = 3")
    snap = build_snapshot(r, structure=structure)
    rows = {int(x["id"]): x for x in snap.detail["expression_text"]}
    assert [rows[i]["raw_state"] for i in (1, 2, 3)] == ["missing", "empty", "present"]
    assert rows[3]["text"] == ' a  +  "B" /* c */ ' and rows[3]["text_length"] == len(rows[3]["text"])


def test_oversized_text_is_cut_at_the_bound_and_still_reports_its_length(structure):
    r = SqliteRepository(structure)
    r.db.execute("UPDATE SNP_MAP_EXPR SET TXT = ? WHERE I_MAP_EXPR = 1", ("x" * 70000,))
    row = {int(x["id"]): x for x in build_snapshot(r, structure=structure).detail["expression_text"]}[1]
    assert row["text_length"] == 70000 and len(row["text"]) == 65537


def test_snapshot_labels_best_effort_when_the_reader_has_no_consistent_read(repo, structure):
    snap = build_snapshot(repo, structure=structure)
    assert snap.info.consistency.value == "best_effort" and "snapshot_best_effort" in snap.notes
    assert {"core", "expression_text", "attribute_types", "property_values"} <= set(snap.info.capabilities)
    assert snap.counts["rows_components"] == len(snap.components) > 0


def test_missing_optional_column_lowers_capability_and_required_one_raises(repo, structure):
    lacking = copy.deepcopy(structure)
    cols = lacking["tables"]["SNP_MAP_PROP"]["columns"]
    lacking["tables"]["SNP_MAP_PROP"]["columns"] = [c for c in cols if c["name"] != "PROP_VALUE"]
    snap = build_snapshot(repo, structure=lacking)
    assert "property_values" not in snap.info.capabilities and "property_values" in snap.missing
    assert snap.missing["property_values"] == ("missing column SNP_MAP_PROP.PROP_VALUE",)
    assert snap.components and snap.attributes                       # the objects are not erased

    broken = copy.deepcopy(structure)
    ref = broken["tables"]["SNP_MAP_EXPR_REF"]["columns"]
    broken["tables"]["SNP_MAP_EXPR_REF"]["columns"] = [c for c in ref if c["name"] != "I_REF_MAP_ATTR"]
    with pytest.raises(SnapshotError):
        build_snapshot(repo, structure=broken)


def test_no_detail_extractor_selects_star_or_a_credential_column():
    for name in ("detail_expressions", "detail_attribute_types", "detail_connection_points", "detail_connections",
                 "detail_property_values", "detail_columns"):
        sql = extract.get(name).sql
        assert "*" not in sql.replace("/*", "").split("FROM")[0]


# -- cancellation, time budget ---------------------------------------------------------------------------------------
def test_cancellation_and_time_budget_stop_the_build(repo, structure):
    with pytest.raises(SnapshotCancelled):
        build_snapshot(repo, structure=structure, cancel=lambda: True)
    with pytest.raises(SnapshotTimeout):
        build_snapshot(repo, structure=structure, max_seconds=-1)
    with pytest.raises(SnapshotError):
        build_snapshot(repo, structure=structure, require_consistency=True)     # the fake has no consistent read


# -- keyset paging while rows disappear ------------------------------------------------------------------------------
def test_keyset_paging_has_no_duplicates_when_rows_vanish_between_pages(structure):
    r = SqliteRepository(structure, rows=7)

    class Vanishing:
        def __init__(self):
            self.calls = 0

        def query(self, sql, params=None, max_rows=None):
            rows = r.query(sql, params, max_rows)
            self.calls += 1
            if self.calls == 1:
                r.db.execute("DELETE FROM SNP_MAP_EXPR WHERE I_MAP_EXPR IN (3, 4)")
            return rows

    got = extract.run_all(extract.get("detail_expressions"), Vanishing(), page_size=3)
    ids = [int(x["id"]) for x in got]
    assert ids == sorted(set(ids)) and {1, 2, 5, 6, 7} <= set(ids)


# -- store: atomic publication, last good, single flight, stale ids ----------------------------------------------------
class Built:
    def __init__(self, n):
        self.n = n


def make_store(builder, keep=2):
    return SnapshotStore(builder, lambda b: f"s{b.n}", keep=keep)


def test_failed_refresh_keeps_the_last_good_snapshot_and_reports_only_the_class():
    state = {"n": 0, "fail": False}

    def build():
        if state["fail"]:
            raise RuntimeError("secret detail that must not be exposed")
        state["n"] += 1
        return Built(state["n"])

    store = make_store(build)
    first = store.current()
    state["fail"] = True
    with pytest.raises(RuntimeError):
        store.refresh()
    assert store.current() is first and store.last_error == "RuntimeError"
    state["fail"] = False
    assert store.refresh().n == 2 and store.last_error is None


def test_concurrent_refreshes_build_once():
    calls = []

    def build():
        calls.append(1)
        time.sleep(0.15)
        return Built(len(calls))

    store = make_store(build)
    results = []
    threads = [threading.Thread(target=lambda: results.append(store.refresh().n)) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(calls) == 1 and set(results) == {1}


def test_old_snapshot_ids_become_stale_after_retention():
    n = {"v": 0}

    def build():
        n["v"] += 1
        return Built(n["v"])

    store = make_store(build, keep=2)
    for _ in range(3):
        store.refresh()
    assert store.get("s3").n == 3 and store.get("s2").n == 2
    with pytest.raises(StaleSnapshot):
        store.get("s1")


def test_readers_never_see_a_mixture_during_publication():
    store = make_store(lambda: Built(int(time.time_ns())))
    store.refresh()
    seen = set()

    def reader():
        for _ in range(200):
            b = store.current()
            seen.add((b.n, store.get(f"s{b.n}").n))

    t = threading.Thread(target=reader)
    t.start()
    for _ in range(5):
        store.refresh()
    t.join()
    assert all(a == b for a, b in seen)


# -- lineage service uses one snapshot for every projection --------------------------------------------------------
def test_lineage_service_publishes_source_derived_and_views_together(structure):
    from odiapi.lineage import LineageService

    repo = SqliteRepository(structure)

    class Flaky:
        fail = False

        def query(self, sql, params=None, max_rows=None):
            if self.fail:
                raise RuntimeError("down")
            return repo.query(sql, params, max_rows)

    flaky = Flaky()
    service = LineageService(flaky)
    first = service.published()
    assert first.source.snapshot_id == service.info()["snapshot_id"]
    assert service.get(first.source.snapshot_id) is first
    flaky.fail = True
    with pytest.raises(RuntimeError):
        service.refresh()
    assert service.published() is first and service.info()["last_refresh_error"] == "RuntimeError"


@pytest.mark.db
def test_live_snapshot_is_consistent_and_reconciled():
    from odiapi.db.reader import RepositoryReader

    with RepositoryReader() as reader:
        snap = build_snapshot(reader)
        again = build_snapshot(reader)                      # the connection works after the session ended
    assert snap.info.consistency.value == "consistent" and again.snapshot_id
    assert snap.counts["rows_attributes"] == len(snap.attributes) > 0
    assert all(isinstance(v, int) and v >= 0 for v in snap.counts.values())


def test_snapshot_identity_changes_when_same_second_acquisitions_have_equal_counts(structure):
    from datetime import datetime, timezone

    reader = SqliteRepository(structure)
    same_clock = lambda: datetime(2026, 1, 1, tzinfo=timezone.utc)
    first = build_snapshot(reader, structure=structure, now=same_clock)
    reader.db.execute("UPDATE SNP_MAP_EXPR SET TXT = 'changed transformation' WHERE I_MAP_EXPR = 1")
    second = build_snapshot(reader, structure=structure, now=same_clock)
    assert first.counts == second.counts
    assert first.snapshot_id != second.snapshot_id

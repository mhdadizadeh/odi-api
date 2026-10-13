"""Exact layer: reference resolution (ADR 0013), keyset paging (ADR 0017) and the equality with the probes."""
import json

import pytest
from sqlite_repository import SqliteRepository

from odiapi import extract
from odiapi.catalog import SAVED_CATALOG
from odiapi.exact import (ColumnIndex, TableIndex, merged_by_name, resolution_report, resolve_components, tally)
from odiapi.extract.base import Extractor, ExtractorError
from odiapi.feedback.probes import REGISTRY as PROBES


def index():
    models = [{"id": 1, "code": "ODS"}, {"id": 2, "code": "DW"}, {"id": 3, "code": "A"}, {"id": 4, "code": "A.B"}]
    stores = [{"id": 10, "model_id": 1, "name": "ORDERS", "guid": "g10"},
              {"id": 11, "model_id": 2, "name": "ORDERS", "guid": "g11"},      # same table name, other model
              {"id": 12, "model_id": 3, "name": "B.C", "guid": "g12"},          # `A` + `B.C`
              {"id": 13, "model_id": 4, "name": "C", "guid": "g13"}]           # `A.B` + `C`
    return TableIndex(models, stores)


def test_chain_prefers_id_then_guid_then_name():
    ix = index()
    assert ix.resolve(10, "g11", "DW.ORDERS").resolved_by == "id"
    assert ix.resolve(99, "g11", "ODS.ORDERS").table.table_id == 11 and ix.resolve(99, "g11", "x").resolved_by == "guid"
    r = ix.resolve(None, None, "ODS.ORDERS")
    assert r.resolved_by == "name" and r.table.table_id == 10 and r.table.origin == ("SNP_TABLE", 10)


def test_same_table_name_in_two_models_is_resolved_by_model_code():
    ix = index()
    assert ix.resolve(None, None, "ODS.ORDERS").table.table_id == 10
    assert ix.resolve(None, None, "DW.ORDERS").table.table_id == 11


def test_dangling_id_with_valid_guid_resolves_and_id_guid_disagreement_is_flagged():
    ix = index()
    assert ix.resolve(99, "g10", None).resolved_by == "guid"
    r = ix.resolve(10, "g11", None)
    assert r.table.table_id == 10 and r.conflict is True


def test_ambiguous_name_is_not_guessed():
    r = index().resolve(None, None, "A.B.C")
    assert r.table is None and r.reason == "ambiguous_name"


@pytest.mark.parametrize("args,reason", [
    ((None, None, "NOSUCH.ORDERS"), "unknown_model"),
    ((99, "nope", "ODS.NOSUCH"), "unknown_table"),     # a qualified name that matches nothing
    ((None, None, None), "no_reference_key"),
])
def test_unresolved_reasons(args, reason):
    r = index().resolve(*args)
    assert r.table is None and r.resolved_by is None and r.reason == reason


def test_components_get_exact_table_or_a_scoped_reason_and_non_datastores_are_untouched():
    rows = [{"comp_id": 1, "mapping_id": 5, "ref_kind": "IDataStore", "ref_id": 11, "ref_guid": None, "datastore": "DW.X"},
            {"comp_id": 2, "mapping_id": 5, "ref_kind": "IDataStore", "ref_id": None, "ref_guid": None, "datastore": "Q.Z"},
            {"comp_id": 3, "mapping_id": 5, "ref_kind": None, "ref_id": None, "ref_guid": None, "datastore": None}]
    out = resolve_components(rows, index())
    assert out[0]["table_id"] == 11 and out[0]["model_code"] == "DW" and out[0]["resolved_by"] == "id"
    assert out[1]["unresolved_reason"] == "unknown_model" and "table_id" not in out[1]
    assert "table_id" not in out[2] and "unresolved_reason" not in out[2]
    assert merged_by_name(out) == 0


def test_column_resolution_by_name_uses_the_resolved_table():
    cols = [{"id": 1, "table_id": 10, "name": "ID", "guid": "c1"}, {"id": 2, "table_id": 11, "name": "ID", "guid": "c2"}]
    ci = ColumnIndex(cols, index())
    assert ci.resolve(None, None, "DW.ORDERS.ID").table.table_id == 11
    assert ci.resolve(None, None, "DW.ORDERS.NOPE").reason == "unknown_column"


# -- keyset paging -----------------------------------------------------------------------------------------------
class KeysetReader:
    def __init__(self, n):
        self.rows, self.calls = [{"id": i} for i in range(1, n + 1)], []

    def query(self, sql, params=None, max_rows=None):
        self.calls.append((sql, dict(params)))
        after = params["_after"] or 0
        return [r for r in self.rows if r["id"] > after][: params["_limit"]]


def test_keyset_load_reads_by_last_key_without_offset():
    reader = KeysetReader(2500)
    rows = extract.run_all(extract.get("exact_models"), reader)
    assert [r["id"] for r in rows] == list(range(1, 2501))
    assert len(reader.calls) == 3
    assert all("OFFSET" not in sql for sql, _ in reader.calls)
    assert [p["_after"] for _, p in reader.calls] == [None, 1000, 2000]


def test_keyset_extractor_needs_its_filter_and_column():
    with pytest.raises(ValueError):
        Extractor(name="bad", title="", description="", sql="SELECT I_MOD AS id FROM SNP_MODEL ORDER BY I_MOD",
                  requires={"SNP_MODEL": ["I_MOD"]}, keyset="id")


def test_paged_api_use_of_a_keyset_extractor_still_works():
    reader = KeysetReader(5)
    page = extract.run(extract.get("exact_models"), reader, limit=2)
    assert [r["id"] for r in page.items] == [1, 2] and page.has_more
    assert reader.calls[0][1]["_after"] is None


def test_exact_extractors_exist_and_are_available_on_the_saved_catalog():
    cat = json.loads(SAVED_CATALOG.read_text())
    names = [n for n in extract.REGISTRY if n.startswith("exact_")]
    assert len(names) >= 10
    assert all(not extract.availability(cat)[n] for n in names)


# -- the report equals the feedback probes ---------------------------------------------------------------------
def _repository(kind, ref_rows):
    cat = json.loads(SAVED_CATALOG.read_text())
    over = {
        ("SNP_MODEL", "COD_MOD"): ["M1", "M2", "M3", "M4"],
        ("SNP_TABLE", "TABLE_NAME"): ["T1", "T1", "T3", "T4"],
        ("SNP_TABLE", "GLOBAL_ID"): ["tg1", "tg2", "tg3", "tg4"],
        ("SNP_COL", "I_TABLE"): [1, 1, 3, 4],
        ("SNP_COL", "COL_NAME"): ["C1", "C2", "C1", "C1"],
        ("SNP_COL", "GLOBAL_ID"): ["cg1", "cg2", "cg3", "cg4"],
        ("SNP_MAP_REF", "ADAPTER_INTF_TYPE"): [kind] * 4,
        ("SNP_MAP_REF", "I_REF_ID"): [r[0] for r in ref_rows],
        ("SNP_MAP_REF", "REF_GUID"): [r[1] for r in ref_rows],
        ("SNP_MAP_REF", "QUALIFIED_NAME"): [r[2] for r in ref_rows],
    }
    return SqliteRepository(cat, over, rows=4)


def probe_row(repo, name):
    return repo.query(PROBES[name].sql)[0]


def test_datastore_report_equals_the_resolution_probes():
    repo = _repository("IDataStore", [(1, "tg1", "M1.T1"), (99, "tg2", "M2.T1"), (99, "nope", "M3.T3"),
                                      (99, "nope", "M4.ZZZ")])
    report = resolution_report(repo, include_columns=False)["datastore_references"]
    ref, qn = probe_row(repo, "p_ref_resolution"), probe_row(repo, "p_qualified_name_lookup")
    assert report["references"] == ref["datastore_refs"] == 4
    assert (report["by_id"], report["by_guid"], report["by_id_or_guid"]) == \
        (ref["datastore_by_id"], ref["datastore_by_guid"], ref["datastore_by_id_or_guid"]) == (1, 2, 2)
    assert report["by_name"] == qn["resolves_by_model_code_and_table"] == 3
    assert report["resolved"] == 3 and report["unresolved"] == 1 and report["unresolved_unknown_table"] == 1
    assert report["resolved_by_id"] == 1 and report["resolved_by_guid"] == 1 and report["resolved_by_name"] == 1


def test_column_report_equals_the_resolution_probe():
    repo = _repository("IColumn", [(1, "cg1", "M1.T1.C1"), (99, "cg2", "M1.T1.C2"), (99, "nope", "M3.T3.C1"),
                                   (99, "nope", "M4.T4.NOPE")])
    report = resolution_report(repo)["column_references"]
    ref = probe_row(repo, "p_ref_resolution")
    assert report["references"] == ref["column_refs"] == 4
    assert (report["by_id"], report["by_guid"], report["by_id_or_guid"]) == \
        (ref["column_by_id"], ref["column_by_guid"], ref["column_by_id_or_guid"]) == (1, 2, 2)
    assert report["by_name"] == 3 and report["unresolved_unknown_column"] == 1


def test_tally_of_nothing_is_empty():
    assert tally([]) == {}

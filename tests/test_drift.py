import copy
import json

import pytest

from odiapi.catalog import SAVED_CATALOG
from odiapi.catalog.check import check_requirements, compare_catalogs

CATALOG = SAVED_CATALOG
pytestmark = pytest.mark.skipif(not CATALOG.exists(), reason="catalog not generated")


@pytest.fixture()
def cat():
    return json.loads(CATALOG.read_text())


def test_identical_catalogs_have_no_drift(cat):
    d = compare_catalogs(cat, copy.deepcopy(cat))
    assert d.same_fingerprint and not d.breaking
    assert not (d.columns_added or d.columns_removed or d.tables_only_in_live)


def test_added_column_is_informational(cat):
    live = copy.deepcopy(cat)
    live["fingerprint"] = "x"
    live["tables"]["SNP_MAPPING"]["columns"].append({"name": "NEW_COL", "type": "int(11)"})
    d = compare_catalogs(cat, live)
    assert d.columns_added == ["SNP_MAPPING.NEW_COL"] and not d.breaking


def test_removed_and_retyped_columns_are_breaking(cat):
    live = copy.deepcopy(cat)
    live["fingerprint"] = "x"
    cols = live["tables"]["SNP_MAPPING"]["columns"]
    cols[:] = [c for c in cols if c["name"] != "NAME"]
    next(c for c in cols if c["name"] == "I_FOLDER")["type"] = "varchar(5)"
    d = compare_catalogs(cat, live)
    assert "SNP_MAPPING.NAME" in d.columns_removed
    assert any(s.startswith("SNP_MAPPING.I_FOLDER") for s in d.columns_type_changed)
    assert d.breaking


def test_missing_table_is_breaking(cat):
    live = copy.deepcopy(cat)
    del live["tables"]["SNP_STEP"]
    d = compare_catalogs(cat, live)
    assert d.tables_only_in_expected == ["SNP_STEP"] and d.breaking


def test_requirement_report_lists_exact_reasons(cat):
    report = check_requirements(cat, {"SNP_MAPPING": ["NAME", "NOPE"], "NO_TABLE": ["A"]})
    assert report.missing_tables == ["NO_TABLE"]
    assert report.missing_columns == ["SNP_MAPPING.NOPE"]
    assert not report.ok

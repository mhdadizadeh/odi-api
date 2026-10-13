import json

import pytest

from odiapi import extract
from odiapi.catalog import SAVED_CATALOG
from odiapi.extract.base import Extractor, ExtractorError, Param, referenced_structure

CATALOG = SAVED_CATALOG


class FakeReader:
    """Returns canned rows and records what it was asked."""

    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def query(self, sql, params=None, max_rows=None):
        self.calls.append((sql, params, max_rows))
        return self.rows[: max_rows]


def test_builtins_registered():
    assert {"projects", "mappings", "mapping_components"} <= set(extract.REGISTRY)


def test_every_extractor_has_stable_order_and_no_limit():
    for e in extract.REGISTRY.values():  # constructor validates; re-assert intent
        assert " order by " in e.sql.lower()
        assert " limit " not in e.sql.lower()


def test_requires_cover_what_sql_touches():
    for e in extract.REGISTRY.values():
        for table, columns in referenced_structure(e.sql).items():
            assert table in e.requires, f"{e.name}: SQL uses {table} but requires does not list it"
            missing = columns - set(e.requires[table])
            assert not missing, f"{e.name}: {table} columns not declared in requires: {sorted(missing)}"


@pytest.mark.skipif(not CATALOG.exists(), reason="catalog not generated")
def test_all_builtins_available_on_saved_catalog():
    cat = json.loads(CATALOG.read_text())
    assert all(not reasons for reasons in extract.availability(cat).values())


def test_drift_disables_only_the_affected_extractor():
    cat = json.loads(CATALOG.read_text())
    del cat["tables"]["SNP_MAP_COMP_TYPE"]
    status = extract.availability(cat)
    assert status["mapping_components"] and not status["projects"] and not status["mappings"]


def test_paging_fetches_one_extra_and_reports_has_more():
    reader = FakeReader([{"id": i} for i in range(6)])
    page = extract.run(extract.get("projects"), reader, limit=5, offset=10)
    assert len(page.items) == 5 and page.has_more is True
    sql, params, cap = reader.calls[0]
    assert sql.rstrip().endswith("LIMIT %(_limit)s OFFSET %(_offset)s")
    assert params["_limit"] == 6 and params["_offset"] == 10 and cap == 6


def test_last_page_has_no_more():
    reader = FakeReader([{"id": 1}, {"id": 2}])
    page = extract.run(extract.get("projects"), reader, limit=5)
    assert page.has_more is False and len(page.items) == 2


def test_parameter_validation():
    e = extract.get("mapping_components")
    reader = FakeReader([])
    with pytest.raises(ExtractorError):
        extract.run(e, reader, {})                              # required missing
    with pytest.raises(ExtractorError):
        extract.run(e, reader, {"mapping_id": "abc"})           # wrong type
    with pytest.raises(ExtractorError):
        extract.run(e, reader, {"mapping_id": 1, "evil": "x"})  # unknown parameter
    extract.run(e, reader, {"mapping_id": "11"})                # coerced
    assert reader.calls[-1][1]["mapping_id"] == 11


@pytest.mark.parametrize("limit,offset", [(0, 0), (1001, 0), (10, -1)])
def test_limit_and_offset_bounds(limit, offset):
    with pytest.raises(ExtractorError):
        extract.run(extract.get("projects"), FakeReader([]), limit=limit, offset=offset)


def test_extractor_without_order_by_is_rejected():
    with pytest.raises(ValueError):
        Extractor("bad", "Bad", "", "SELECT 1 FROM SNP_PROJECT", requires={})


def test_extractor_with_limit_is_rejected():
    with pytest.raises(ValueError):
        Extractor("bad", "Bad", "", "SELECT 1 FROM SNP_PROJECT ORDER BY 1 LIMIT 5", requires={})


def test_extractor_with_write_is_rejected():
    from odiapi.db.guard import ReadOnlyViolation
    with pytest.raises(ReadOnlyViolation):
        Extractor("bad", "Bad", "", "DELETE FROM SNP_PROJECT", requires={})


def test_duplicate_name_rejected():
    with pytest.raises(ValueError):
        extract.base.register(Extractor("projects", "x", "", "SELECT 1 FROM T ORDER BY 1", requires={}))


@pytest.mark.db
def test_projects_against_repository():
    from odiapi.db.reader import RepositoryReader
    with RepositoryReader() as r:
        page = extract.run(extract.get("projects"), r)
        assert page.items and {"id", "name", "code"} <= set(page.items[0])
        first = extract.run(extract.get("mappings"), r, limit=1).items[0]
        prefix = first["name"][:3]
        filtered = extract.run(extract.get("mappings"), r, {"name_like": prefix + "%"}, limit=5)
        assert filtered.items and all(m["name"].startswith(prefix) for m in filtered.items)
        by_project = extract.run(extract.get("mappings"), r, {"project_id": first["project_id"]}, limit=5)
        assert by_project.items and all(m["project_id"] == first["project_id"] for m in by_project.items)
        comps = extract.run(extract.get("mapping_components"), r, {"mapping_id": first["id"]}, limit=5)
        assert isinstance(comps.items, list)

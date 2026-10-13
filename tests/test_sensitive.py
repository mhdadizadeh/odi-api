"""Credential columns of the repository are never read (ADR 0015, docs/odi-model.md section 0)."""
import pytest

from odiapi import extract
from odiapi.catalog import load_saved_catalog
from odiapi.catalog.sensitive import (
    CREDENTIAL_COLUMNS, CREDENTIAL_NAME, NOT_CREDENTIAL, assert_no_credential_columns,
)
from odiapi.db.guard import ReadOnlyViolation
from odiapi.extract.base import Extractor
from odiapi.feedback.bundle import SENSITIVE_NAME_COLUMNS
from odiapi.feedback.probes import REGISTRY as PROBES


def test_the_list_covers_every_column_that_looks_like_a_credential():
    tables = load_saved_catalog()["tables"]
    looks_like = {(t, c["name"]) for t, spec in tables.items() for c in spec["columns"]
                  if CREDENTIAL_NAME.search(c["name"])}
    assert looks_like - CREDENTIAL_COLUMNS - NOT_CREDENTIAL == set()
    existing = {(t, c["name"]) for t, spec in tables.items() for c in spec["columns"]}
    assert CREDENTIAL_COLUMNS <= existing and NOT_CREDENTIAL <= existing


def test_no_extractor_and_no_probe_names_a_credential_column():
    for sql in [e.sql for e in extract.REGISTRY.values()] + [p.sql for p in PROBES.values()]:
        assert_no_credential_columns(sql)
    assert not set(SENSITIVE_NAME_COLUMNS) & CREDENTIAL_COLUMNS


@pytest.mark.parametrize("sql", [
    "SELECT c.PASS AS p FROM SNP_CONNECT c ORDER BY c.I_CONNECT",
    "SELECT c.I_CONNECT AS id FROM SNP_CONNECT c WHERE c.JNDI_PWD IS NOT NULL ORDER BY c.I_CONNECT",
    "SELECT * FROM SNP_CONNECT ORDER BY 1",
    "SELECT c.* FROM SNP_CONNECT c ORDER BY 1",
])
def test_extractor_reading_credentials_is_rejected(sql):
    with pytest.raises(ReadOnlyViolation):
        Extractor("bad", "Bad", "", sql, requires={})


def test_counting_rows_is_still_allowed():
    assert_no_credential_columns("SELECT COUNT(*) AS n FROM SNP_CONNECT c")

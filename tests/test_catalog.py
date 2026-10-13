"""Structure contract: relations the knowledge model (docs/odi-model.md) depends on.

Runs on the saved catalog, so it needs no database. If a production repository differs,
the same checks run through the schema-fingerprint / self-check path instead.
"""
import json

import pytest

from odiapi.catalog import SAVED_CATALOG

CATALOG = SAVED_CATALOG

pytestmark = pytest.mark.skipif(not CATALOG.exists(), reason="catalog not generated")


@pytest.fixture(scope="module")
def tables():
    return json.loads(CATALOG.read_text())["tables"]


def fk(tables, table, column, ref_table):
    return any(f["columns"] == [column] and f["ref_table"] == ref_table
               for f in tables[table]["foreign_keys"])


REQUIRED_FKS = [
    ("SNP_MAP_COMP", "I_OWNER_MAPPING", "SNP_MAPPING"),
    ("SNP_MAP_COMP", "I_MAP_COMP_TYPE", "SNP_MAP_COMP_TYPE"),
    ("SNP_MAP_COMP", "I_MAP_REF", "SNP_MAP_REF"),
    ("SNP_MAP_CP", "I_OWNER_MAP_COMP", "SNP_MAP_COMP"),
    ("SNP_MAP_CONN", "I_START_MAP_CP", "SNP_MAP_CP"),
    ("SNP_MAP_CONN", "I_END_MAP_CP", "SNP_MAP_CP"),
    ("SNP_MAP_ATTR", "I_OWNER_MAP_CP", "SNP_MAP_CP"),
    ("SNP_MAP_EXPR", "I_OWNER_MAP_ATTR", "SNP_MAP_ATTR"),
    ("SNP_MAP_EXPR", "I_OWNER_MAP_PROP", "SNP_MAP_PROP"),
    ("SNP_MAP_EXPR_REF", "I_OWNER_MAP_EXPR", "SNP_MAP_EXPR"),
    ("SNP_MAP_EXPR_REF", "I_REF_MAP_ATTR", "SNP_MAP_ATTR"),
    ("SNP_MAP_EXPR_REF", "I_REF_MAP_REF", "SNP_MAP_REF"),
    ("SNP_MAP_PROP", "I_MAP_COMP", "SNP_MAP_COMP"),
    ("SNP_COL", "I_TABLE", "SNP_TABLE"),
    ("SNP_STEP", "I_MAPPING", "SNP_MAPPING"),
    ("SNP_STEP", "I_PACKAGE", "SNP_PACKAGE"),
    ("SNP_PSCHEMA_CONT", "I_LSCHEMA", "SNP_LSCHEMA"),
    ("SNP_PSCHEMA_CONT", "I_PSCHEMA", "SNP_PSCHEMA"),
    ("SNP_PSCHEMA", "I_CONNECT", "SNP_CONNECT"),
]


@pytest.mark.parametrize("table,column,ref", REQUIRED_FKS)
def test_required_relation(tables, table, column, ref):
    assert fk(tables, table, column, ref), f"{table}.{column} -> {ref} missing"


def test_table_belongs_to_sub_model_via_composite_fk(tables):
    fks = tables["SNP_TABLE"]["foreign_keys"]
    assert any(f["ref_table"] == "SNP_SUB_MODEL" and f["columns"] == ["I_MOD", "I_SUB_MODEL"]
               and f["ref_columns"] == ["I_MOD", "I_SMOD"] for f in fks)


def test_expression_text_columns(tables):
    cols = {c["name"]: c["type"] for c in tables["SNP_MAP_EXPR"]["columns"]}
    assert "longtext" in cols["TXT"] and "longtext" in cols["PARSED_TXT"]


def test_fingerprint_is_present_and_hex():
    fp = json.loads(CATALOG.read_text())["fingerprint"]
    assert len(fp) == 64 and int(fp, 16) >= 0

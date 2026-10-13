"""Columns of the ODI repository that hold credentials or key material.

No extractor and no feedback probe may select them (ADR 0015); `assert_no_credential_columns` is called when
one is defined, and `tests/test_sensitive.py` checks that the list covers the catalog.
"""
from __future__ import annotations

import re

from sqlglot import exp

from odiapi.db.guard import ReadOnlyViolation, parse_select

CREDENTIAL_COLUMNS: frozenset[tuple[str, str]] = frozenset({
    ("SNP_CONNECT", "PASS"), ("SNP_CONNECT", "JNDI_PWD"),
    ("SNP_CONTEXT", "CONF_PASSW"),
    ("SNP_DATASOURCE", "PASSWORD"),
    ("SNP_ESS", "SECU_CREDENTIALS"), ("SNP_ESS", "SECU_RUNTIME_CREDENTIALS"),
    ("SNP_LOC_REP", "REP_PASSW"), ("SNP_LOC_REP", "JPS_PASSWORD"), ("SNP_LOC_REP", "ENC_IV"),
    ("SNP_LOC_REP", "ENC_KEY"), ("SNP_LOC_REP", "ENC_VCS_KEY"),
    ("SNP_LOC_REPW", "REP_PASSW"), ("SNP_LOC_REPW", "ENC_IV"), ("SNP_LOC_REPW", "ENC_KEY"),
    ("SNP_MTXT", "ENC_KEY"), ("SNP_MTXT", "ENC_KEY_VECT"),
    ("SNP_PSCHEMA", "WS_PASS"),
    ("SNP_PWD_POLICY", "USER_PWD"),
    ("SNP_SB_TASK", "COL_ENC_KEY"), ("SNP_SB_TASK", "DEF_ENC_KEY"),
    ("SNP_SB_TASK", "COL_ENC_KEY_VECT"), ("SNP_SB_TASK", "DEF_ENC_KEY_VECT"),
    ("SNP_SCEN_TASK", "COL_ENC_KEY"), ("SNP_SCEN_TASK", "DEF_ENC_KEY"),
    ("SNP_SCEN_TASK", "COL_ENC_KEY_VECT"), ("SNP_SCEN_TASK", "DEF_ENC_KEY_VECT"),
    ("SNP_SESS_TASK", "COL_ENC_KEY"), ("SNP_SESS_TASK", "DEF_ENC_KEY"),
    ("SNP_SESS_TASK", "COL_ENC_KEY_VECT"), ("SNP_SESS_TASK", "DEF_ENC_KEY_VECT"),
    ("SNP_SESS_TASK_LOG", "COL_ENC_KEY"), ("SNP_SESS_TASK_LOG", "DEF_ENC_KEY"),
    ("SNP_SESS_TASK_LOG", "COL_ENC_KEY_VECT"), ("SNP_SESS_TASK_LOG", "DEF_ENC_KEY_VECT"),
    ("SNP_TXT_HEADER", "ENC_KEY"), ("SNP_TXT_HEADER", "ENC_KEY_VECT"),
    ("SNP_USER", "PASS"),
})

# Refused by name wherever they appear: no legitimate read needs a column with one of these names.
CREDENTIAL_COLUMN_NAMES: frozenset[str] = frozenset(column for _, column in CREDENTIAL_COLUMNS)

# How a credential column is recognised by name; used by the test to notice columns added by an ODI upgrade.
CREDENTIAL_NAME = re.compile(r"(^|_)(PASS|PASSW|PASSWORD|PWD)($|_)|CREDENTIAL|ENC_KEY|ENC_IV|ENC_VCS")

# Match the pattern but hold no secret (lengths, policy definitions).
NOT_CREDENTIAL: frozenset[tuple[str, str]] = frozenset({
    ("SNP_LOC_REP", "ENC_KEY_LEN"), ("SNP_LOC_REPW", "ENC_KEY_LEN"),
    ("SNP_PWD_POLICY", "I_PWD_POLICY"), ("SNP_PWD_POLICY", "PWD_POLICY_NAME"),
    ("SNP_PWD_RULE", "I_PWD_POLICY"), ("SNP_PWD_RULE", "I_PWD_RULE"), ("SNP_PWD_RULE", "PWD_FIELD"),
})


def assert_no_credential_columns(sql: str) -> None:
    """Reject a statement that names a credential column or selects every column of a table."""
    root = parse_select(sql)
    for star in root.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            raise ReadOnlyViolation("SELECT * is not allowed: name the columns (credential columns exist)")
    for column in root.find_all(exp.Column):
        if column.name.upper() in CREDENTIAL_COLUMN_NAMES:
            raise ReadOnlyViolation(f"credential column may not be read: {column.name}")

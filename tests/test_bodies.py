"""Body availability (ADR 0034): states only, no text selected, no key columns, honest about what is unknown."""
import pytest

from odiapi import extract
from odiapi.catalog.sensitive import CREDENTIAL_COLUMN_NAMES
from odiapi.workflow import body_status


def row(i, state="present", length=10, enc="missing"):
    return {"id": i, "state": state, "length": length, "enc_state": enc}


def detail(**extra):
    base = {"body_header": [row(1), row(2, "empty", 0), row(3, "missing", None), row(5, enc="set")],
            "body_mtxt": [row(9)], "body_exp": [{"id": 5, "state": "present", "length": 4}],
            "body_ref_procedures": [{"id": 100, "body_txt_id": 1, "delegate_txt_id": 2},
                                    {"id": 101, "body_txt_id": 404, "delegate_txt_id": None},
                                    {"id": 102, "body_txt_id": None, "delegate_txt_id": None},
                                    {"id": 103, "body_txt_id": 5, "delegate_txt_id": 3},
                                    {"id": 104, "body_txt_id": 9, "delegate_txt_id": 3}],
            "body_ref_functions": [{"id": 7, "body_txt_id": 3}],
            "body_ref_function_impls": [], "body_ref_variables": []}
    base.update(extra)
    return base


def test_each_state_is_distinct_and_the_worst_one_names_the_object():
    s = body_status(detail())["objects"]
    assert s[("procedure", 100)]["state"] == "empty"             # body present, delegate empty: the worse one wins
    assert s[("procedure", 101)]["state"] == "absent" and s[("procedure", 101)]["reasons"] == ["body_unavailable"]
    assert s[("procedure", 102)]["state"] == "no_reference"
    assert s[("function", 7)]["state"] == "missing"              # NULL is not an empty text
    assert s[("procedure", 104)]["state"] == "missing" and s[("procedure", 104)]["references"][0]["tables"] == ["mtxt"]


def test_encryption_flag_is_reported_not_interpreted_and_duplicate_location_is_ambiguous():
    s = body_status(detail())["objects"]
    one = s[("procedure", 103)]
    assert one["references"][0]["txt_id"] == 5 and one["references"][0]["tables"] == ["exp", "header"]
    assert one["references"][0]["state"] == "ambiguous_location" and "chunk_duplicate" in one["reasons"]
    enc = body_status(detail(body_exp=[]))["objects"][("procedure", 103)]
    assert enc["references"][0]["state"] == "encryption_indicated"
    assert "body_encryption_unknown" in enc["reasons"]


def test_counts_per_kind_and_not_collected_when_a_text_table_is_missing():
    counts = body_status(detail())["counts"]
    assert counts["procedure"]["no_reference"] == 1 and counts["function"] == {"missing": 1}
    assert body_status({k: v for k, v in detail().items() if k != "body_mtxt"}) is None
    assert body_status(detail(), {"body_exp": ("missing column",)}) is None


@pytest.mark.parametrize("name", ["body_text_header", "body_mtxt", "body_exp_text", "body_ref_procedures",
                                  "body_ref_function_impls", "body_ref_functions", "body_ref_variables"])
def test_extractors_select_no_text_and_no_key_columns(name):
    sql = extract.get(name).sql.upper()
    for column in CREDENTIAL_COLUMN_NAMES:
        assert column not in sql
    assert "SELECT *" not in sql and ".ENC_KEY" not in sql


def test_a_text_column_is_only_ever_measured_or_classified():
    for name in ("body_text_header", "body_mtxt", "body_exp_text"):
        sql = extract.get(name).sql
        assert "CHAR_LENGTH(" in sql and "AS state" in sql
        assert "FULL_TEXT AS" not in sql and "FULL_TXT AS" not in sql

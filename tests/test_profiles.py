"""OpenLineage prototype (ADR 0029): one adapter over the derived store, losses visible, no invented runs."""
from test_derive import derive, mapping

from odiapi.contracts import PhysicalBinding, Quality
from odiapi.profiles import column_lineage_events


def binding(table_id, namespace, schema, table):
    return PhysicalBinding(f"odi:datastore:{table_id}", "configured", namespace, schema, table, context="PRD",
                           quality=Quality())


def events(bindings):
    d = derive(**mapping())
    for c in d.components.values():
        c["mapping_name"] = "LOAD"
    return column_lineage_events(d, bindings, "2026-10-14T00:00:00Z")


FULL = {100: binding(100, "odi:dataserver:1", "APP", "SRC"), 200: binding(200, "odi:dataserver:2", "DWH", "TGT")}


def test_direct_and_indirect_lineage_use_the_standard_vocabulary_and_one_job_event_per_mapping():
    out = events(FULL)
    (event,) = out["events"]
    assert event["job"] == {"namespace": "odiapi", "name": "LOAD"} and event["inputs"] == [] and "run" not in event
    (target,) = event["outputs"]
    assert (target["namespace"], target["name"]) == ("odi:dataserver:2", "DWH.TGT")
    facet = target["facets"]["columnLineage"]
    sources = facet["fields"]["T1"]["inputFields"]
    assert {(s["namespace"], s["name"], s["field"]) for s in sources} == {
        ("odi:dataserver:1", "APP.SRC", "X"), ("odi:dataserver:1", "APP.SRC", "Y")}
    assert all(s["transformations"] == [{"type": "DIRECT", "subtype": "TRANSFORMATION", "masking": False}]
               for s in sources)
    (cond,) = facet["dataset"]
    assert cond["field"] == "Y" and cond["transformations"][0] == {"type": "INDIRECT", "subtype": "FILTER",
                                                                    "masking": False}


def test_losses_are_declared_and_the_pinned_version_is_stated():
    profile = events(FULL)["profile"]
    assert profile["version"].startswith("2-0-2") and profile["standard"] == "openlineage"
    assert any("producer is a URN" in loss for loss in profile["losses"]) and profile["extensions"] == []
    assert profile["reverse_links"] and all(len(pair) == 2 for pair in profile["reverse_links"])
    assert any(origin.startswith("SNP_MAP_EXPR:") for _, origin in profile["reverse_links"])


def test_unresolved_datasets_are_skipped_and_counted_not_invented():
    out = events({100: FULL[100]})                              # the target has no physical binding
    assert out["events"] == [] and out["skipped"]["unresolved_dataset"] >= 1
    unbound = PhysicalBinding("odi:datastore:100", "configured", "", None, "SRC", quality=Quality())
    out2 = events({100: unbound, 200: FULL[200]})
    assert out2["skipped"]["unresolved_dataset"] >= 1


# -- validation against the pinned official artifacts (docs/standards) ------------------------------------------------
import json  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from jsonschema_mini import STANDARDS, Registry, validate  # noqa: E402

from odiapi.contracts import ExprNode  # noqa: E402
from odiapi.profiles import expressions_to_plan, substrait_kind  # noqa: E402
from odiapi.profiles.openlineage import FACET_SCHEMA_URL, SCHEMA_URL  # noqa: E402

OL = STANDARDS / "openlineage-1.53.0"
pinned = pytest.mark.skipif(not OL.exists(), reason="docs/standards not present")


@pinned
def test_openlineage_events_validate_against_the_pinned_schema_and_facet():
    reg = Registry(OL / "OpenLineage.json", OL / "facets" / "ColumnLineageDatasetFacet.json")
    core = reg.docs["https://openlineage.io/spec/2-0-2/OpenLineage.json"]
    facet = reg.docs["https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"]
    out = events(FULL)
    assert out["events"]
    for event in out["events"]:
        assert validate(event, core["$defs"]["JobEvent"], reg, core["$id"]) == []
        for dataset in event["outputs"]:
            f = dataset["facets"]["columnLineage"]
            assert validate(f, facet["$defs"]["ColumnLineageDatasetFacet"], reg, facet["$id"]) == []


@pinned
def test_schema_urls_in_the_adapter_match_the_pinned_documents():
    core = json.loads((OL / "OpenLineage.json").read_text())
    facet = json.loads((OL / "facets" / "ColumnLineageDatasetFacet.json").read_text())
    assert SCHEMA_URL == core["$id"] + "#/$defs/JobEvent"
    assert FACET_SCHEMA_URL == facet["$id"] + "#/$defs/ColumnLineageDatasetFacet"


@pinned
def test_validator_rejects_a_broken_event():
    reg = Registry(OL / "OpenLineage.json")
    core = reg.docs["https://openlineage.io/spec/2-0-2/OpenLineage.json"]
    event = events(FULL)["events"][0]
    bad = dict(event)
    del bad["producer"]
    assert validate(bad, core["$defs"]["JobEvent"], reg, core["$id"])
    bad2 = dict(event, run={"runId": "x"})
    assert validate(bad2, core["$defs"]["JobEvent"], reg, core["$id"])           # a job event must not carry a run


SB = STANDARDS / "substrait-v0.104.0"
substrait = pytest.mark.skipif(not SB.exists(), reason="docs/standards not present")


def tree(op, a, b):
    return ExprNode("operator", op, (a, b))


def col(n):
    return ExprNode("column", n, binding=f"odi:attribute:{n}")


def lit(v):
    return ExprNode("literal", v)


@substrait
def test_substrait_plan_is_structurally_valid_and_uses_known_functions():
    from substrait_check import Proto, known_signatures, validate_plan

    types = {"odi:attribute:1": "INTEGER", "odi:attribute:2": "BIGINT", "odi:attribute:3": "NUMBER(10,2)"}
    items = [
        {"id": "e1", "output": "S", "tree": tree("+", col(1), tree("*", col(2), lit("2"))), "column_types": types,
         "table": "T"},
        {"id": "e2", "output": "P", "tree": tree("/", col(3), lit("2.5")), "column_types": types, "table": "T"},
    ]
    out = expressions_to_plan(items)
    assert out["unsupported"] == [] and len(out["plans"]) == 2
    proto, sigs = Proto(), known_signatures()
    for p in out["plans"]:
        assert validate_plan(p["plan"], proto) == []
        for ext in p["plan"]["extensions"]:
            name = ext["extensionFunction"]["name"]
            assert f"extension:io.substrait:functions_arithmetic|{name}" in sigs, name
    # operand order is kept: a-b and b-a are different plans
    a = expressions_to_plan([{"id": "x", "output": "O", "tree": tree("-", col(1), col(2)), "column_types": types}])
    b = expressions_to_plan([{"id": "x", "output": "O", "tree": tree("-", col(2), col(1)), "column_types": types}])
    assert a["plans"][0]["plan"] != b["plans"][0]["plan"]


@substrait
def test_substrait_validator_rejects_wrong_field_names_and_types():
    from substrait_check import validate_plan

    plan = expressions_to_plan([{"id": "e", "output": "O", "tree": lit("1"), "column_types": {}}])["plans"][0]["plan"]
    assert validate_plan(plan) == []
    broken = json.loads(json.dumps(plan))
    broken["relations"][0]["root"]["input"]["project"]["expressions"][0]["literal"]["i65"] = "1"
    assert any("unknown field" in e for e in validate_plan(broken))
    broken2 = json.loads(json.dumps(plan))
    broken2["version"]["majorNumber"] = "zero"
    assert validate_plan(broken2)


def test_substrait_unsupported_cases_are_reported_with_reasons_not_approximated():
    types = {"odi:attribute:1": "INTEGER", "odi:attribute:2": "VARCHAR(10)", "odi:attribute:4": "DATE"}
    cases = {
        "mixed types need a cast": tree("+", col(1), lit("1.5")),
        "string arithmetic": tree("+", col(2), col(2)),
        "unknown type": col(4),
        "function": ExprNode("function", "UPPER", (col(2),)),
        "comparison": tree(">", col(1), lit("1")),
    }
    out = expressions_to_plan([{"id": k, "output": "O", "tree": v, "column_types": types} for k, v in cases.items()])
    assert out["plans"] == [] and {u["id"] for u in out["unsupported"]} == set(cases)
    assert out["profile"]["omissions"] and out["profile"]["losses"]
    assert substrait_kind("number(10,2)") == "fp64" and substrait_kind("DATE") is None


def test_declared_profile_versions_are_pinned_not_unpinned():
    assert events(FULL)["profile"]["version"].startswith("2-0-2")

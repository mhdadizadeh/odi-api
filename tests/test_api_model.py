"""Typed read service (ADR 0025): authentication, snapshot binding, bounds, renderer-neutral graph, escaping."""
import pytest
from fastapi.testclient import TestClient
from test_api import PASSWORD, FakeReader

from odiapi.api import create_app
from odiapi.auth import AuthStore
from odiapi.contracts import LIMITS, validate_document, envelope
from odiapi.lineage import LineageService


class DetailReader(FakeReader):
    MODELS = [{"id": 1, "code": "ODS", "guid": "m1", "technology": "ORACLE", "logical_schema": "ODS_LS"},
              {"id": 2, "code": "DW", "guid": "m2", "technology": "ORACLE", "logical_schema": "DW_LS"}]
    TOPOLOGY = {
        "FROM SNP_CONTEXT": [{"id": 1, "code": "DEV", "name": "Dev", "is_default": "0", "guid": "c1"},
                             {"id": 2, "code": "PRD", "name": "Prod", "is_default": "1", "guid": "c2"}],
        "FROM SNP_LSCHEMA": [{"id": 10, "name": "ODS_LS", "technology_id": 1, "technology": "ORACLE", "guid": "l1"},
                             {"id": 11, "name": "DW_LS", "technology_id": 1, "technology": "ORACLE", "guid": "l2"}],
        "FROM SNP_PSCHEMA_CONT": [{"context_id": 1, "logical_schema_id": 10, "physical_schema_id": 100},
                                  {"context_id": 2, "logical_schema_id": 10, "physical_schema_id": 101},
                                  {"context_id": 2, "logical_schema_id": 11, "physical_schema_id": 101}],
        "FROM SNP_PSCHEMA p": [{"id": 100, "data_server_id": 1, "catalog_name": None, "schema_name": "DEV_APP",
                                "guid": "p1"},
                               {"id": 101, "data_server_id": 2, "catalog_name": None, "schema_name": "PRD_APP",
                                "guid": "p2"}],
        "FROM SNP_PACKAGE k": [{"id": 1, "name": "PK_LOAD", "folder_id": None, "guid": "k1"}],
        "FROM SNP_STEP s": [
            {"id": 1, "package_id": 1, "name": "A", "position": 1, "raw_type": "F", "mapping_id": 1,
             "procedure_id": None, "variable_id": None, "interface_id": None, "model_id": None, "ok_next_step": 2,
             "ko_next_step": None, "ok_exit": None, "ko_exit": None, "retry_count": None, "retry_interval": None,
             "variable_operation": None, "context_code": None, "guid": "s1"},
            {"id": 2, "package_id": 1, "name": "B", "position": 2, "raw_type": "F", "mapping_id": None,
             "procedure_id": None, "variable_id": None, "interface_id": None, "model_id": None, "ok_next_step": None,
             "ko_next_step": 1, "ok_exit": None, "ko_exit": None, "retry_count": "2", "retry_interval": None,
             "variable_operation": None, "context_code": None, "guid": "s2"}],
        "FROM SNP_CONNECT": [{"id": 1, "name": "srv-dev", "technology_id": 1, "technology": "ORACLE", "guid": "s1"},
                             {"id": 2, "name": "srv-prd", "technology_id": 1, "technology": "ORACLE", "guid": "s2"}],
    }
    COMPS = FakeReader.COMPS + [
        {"comp_id": 7, "mapping_id": 2, "mapping_name": "OTHER_MAPPING", "comp_name": "A", "comp_type": "DATASTORE",
         "is_storage": "1", "ref_kind": None, "ref_id": None, "ref_guid": None, "datastore": None},
        {"comp_id": 8, "mapping_id": 2, "mapping_name": "OTHER_MAPPING", "comp_name": "<script>x</script>",
         "comp_type": "FILTER", "is_storage": "0", "ref_kind": None, "ref_id": None, "ref_guid": None,
         "datastore": None},
    ]

    def query(self, sql, params=None, max_rows=None):
        if "AS raw_state" in sql:                                       # detail_expressions
            rows = [{"id": 22, "attr_id": 3, "prop_id": None, "cp_id": None, "raw_state": "present",
                     "text_length": 6, "text": "SRC.ID", "parsed_length": 5, "parsed_text": "@{R0}",
                     "text_only": "0", "has_unparsed_ident": "0", "is_active": "1", "is_parsed": "1"}]
            after = (params or {}).get("_after")
            return [r for r in rows if after is None or r["id"] > after]
        for marker, rows in self.TOPOLOGY.items():
            if marker in sql:
                after = (params or {}).get("_after")
                return [r for r in rows if after is None or r.get("id", 0) > after]
        return super().query(sql, params, max_rows)


@pytest.fixture()
def client():
    reader = DetailReader()
    store = AuthStore(":memory:")
    store.create_user("analyst", PASSWORD)
    app = create_app(reader=reader, store=store, lineage=LineageService(reader), database="X")
    c = TestClient(app)
    assert c.post("/api/login", json={"username": "analyst", "password": PASSWORD}).status_code == 200
    return c


def snap(client):
    return client.get("/api/model/snapshot").json()["info"]["snapshot_id"]


@pytest.mark.parametrize("path", ["/api/model/capabilities", "/api/model/snapshot", "/api/model/mappings?snapshot=x",
                                  "/api/model/graph?snapshot=x&mapping=1", "/api/model/operations?snapshot=x&id=y",
                                  "/api/model/expressions?snapshot=x&id=y", "/api/model/evidence?snapshot=x&id=y"])
def test_every_model_route_requires_a_session(client, path):
    anonymous = TestClient(client.app)
    assert anonymous.get(path).status_code == 401


def test_capabilities_publish_version_limits_and_closed_vocabulary(client):
    body = client.get("/api/model/capabilities").json()
    assert body["contract_version"].startswith("1.") and body["limits"]["max_page_size"] == LIMITS.max_page_size
    assert "dangling_attribute_reference" in body["vocabulary"]["reasons"]
    assert "core" in body["snapshot_capabilities"]


def test_snapshot_describes_counts_and_consistency_without_content(client):
    body = client.get("/api/model/snapshot").json()
    assert body["info"]["consistency"] in {"best_effort", "consistent"} and body["counts"]["rows_components"] == 5
    assert "SRC" not in str(body)                                      # no object names


def test_mappings_are_paged_with_a_cursor_bound_to_snapshot_and_filter(client):
    s = snap(client)
    first = client.get("/api/model/mappings", params={"snapshot": s, "limit": 1}).json()
    assert first["total"] == 2 and len(first["items"]) == 1 and first["next_cursor"]
    second = client.get("/api/model/mappings", params={"snapshot": s, "limit": 1, "cursor": first["next_cursor"]}).json()
    assert second["items"][0]["id"] != first["items"][0]["id"] and second["next_cursor"] is None
    other_filter = client.get("/api/model/mappings", params={"snapshot": s, "limit": 1, "q": "load",
                                                              "cursor": first["next_cursor"]})
    assert other_filter.status_code == 409                              # cursor belongs to another context
    assert client.get("/api/model/mappings", params={"snapshot": s, "limit": LIMITS.max_page_size + 1}).status_code == 422
    assert client.get("/api/model/mappings", params={"snapshot": s, "q": "load"}).json()["total"] == 1


def test_graph_is_renderer_neutral_valid_and_ordered(client):
    s = snap(client)
    g = client.get("/api/model/graph", params={"snapshot": s, "mapping": 1}).json()
    validate_document({"contract": "graph", "version": "1.1.0", "body": g})
    assert [n["id"] for n in g["nodes"]] == ["odi:operation:1", "odi:operation:2", "odi:operation:3"]
    assert {(e["source"], e["target"]) for e in g["edges"]} == {("odi:operation:1", "odi:operation:2"),
                                                                ("odi:operation:2", "odi:operation:3")}
    assert not g["truncated"] and not any(k in g for k in ("elements", "cy", "position"))   # no library fields


def test_operation_expression_and_evidence_details(client):
    s = snap(client)
    op = client.get("/api/model/operations", params={"snapshot": s, "id": "odi:operation:3"}).json()
    assert op["operation"]["kind"] == "datastore" and op["operation"]["write_intent"] == "write"
    assert op["operation"]["field_expressions"] == ["odi:expression:22"]
    ex = client.get("/api/model/expressions", params={"snapshot": s, "id": "odi:expression:22"}).json()["expression"]
    assert ex["raw"] == "SRC.ID" and ex["tree"]["binding"] == "odi:attribute:1" and ex["scope"] == "odi:mapping:1"
    ev = client.get("/api/model/evidence", params={"snapshot": s, "id": "odi:operation:3"}).json()
    assert ev["origin"] == "derived" and ev["evidence"]["rule_id"] == "op.datastore"


def test_stale_and_unknown_snapshots_unknown_ids_are_clear_client_errors(client):
    assert client.get("/api/model/mappings", params={"snapshot": "snap-gone"}).status_code == 409
    s = snap(client)
    assert client.get("/api/model/operations", params={"snapshot": s, "id": "odi:operation:999"}).status_code == 404
    assert client.get("/api/model/graph", params={"snapshot": s, "mapping": 99}).status_code == 404
    assert client.get("/api/model/expressions", params={"snapshot": s}).status_code == 422


def test_display_labels_are_data_not_markup_and_errors_do_not_echo_input(client):
    s = snap(client)
    g = client.get("/api/model/graph", params={"snapshot": s, "mapping": 2}).json()
    assert any("<script>" in n["label"] for n in g["nodes"])           # delivered as text; the UI must not use innerHTML
    r = client.get("/api/model/operations", params={"snapshot": s, "id": "<img src=x onerror=alert(1)>"})
    assert r.status_code == 404 and "img" not in r.text


def test_a_snapshot_discovered_before_a_refresh_stays_readable_while_retained(client):
    old = snap(client)
    assert client.post("/api/lineage/refresh").status_code == 200
    assert client.get("/api/model/mappings", params={"snapshot": old}).status_code == 200


def test_contexts_and_physical_binding_need_an_explicit_or_declared_context(client):
    s = snap(client)
    ctx = client.get("/api/model/contexts", params={"snapshot": s}).json()
    assert ctx["default"] == "PRD" and [c["code"] for c in ctx["items"]] == ["DEV", "PRD"]
    dev = client.get("/api/model/physical", params={"snapshot": s, "context": "DEV", "table_id": 10}).json()
    assert dev["context_source"] == "parameter" and dev["binding"]["schema"] == "DEV_APP"
    assert dev["binding"]["namespace"] == "odi:dataserver:1"
    default = client.get("/api/model/physical", params={"snapshot": s, "table_id": 10}).json()
    assert default["context"] == "PRD" and default["context_source"] == "repository_default"
    assert default["binding"]["schema"] == "PRD_APP"
    assert client.get("/api/model/physical", params={"snapshot": s, "context": "NOPE", "table_id": 10}).status_code == 404
    assert client.get("/api/model/physical", params={"snapshot": s, "context": "DEV", "table_id": 999}).status_code == 404


def test_merges_in_a_context_are_listed_with_counts(client):
    s = snap(client)
    body = client.get("/api/model/physical/merges", params={"snapshot": s, "context": "PRD"}).json()
    assert body["context"] == "PRD" and body["counts"]["resolved"] >= 1 and body["truncated"] is False


def test_workflow_graph_is_control_flow_and_inventory_separates_counters(client):
    s = snap(client)
    body = client.get("/api/model/workflow", params={"snapshot": s, "package": 1}).json()
    assert [n["kind"] for n in body["graph"]["nodes"]] == ["workflow_step", "workflow_step"]
    kinds = {(e["kind"], e["label"]) for e in body["graph"]["edges"]}
    assert kinds == {("control", "success"), ("control", "failure")}          # step 2 loops back to step 1
    inv = client.get("/api/model/inventory", params={"snapshot": s}).json()["kinds"]
    assert inv["step"]["represented"] == 2 and inv["package"]["represented"] == 1
    assert client.get("/api/model/workflow", params={"snapshot": s, "package": 99}).status_code == 404


def test_packages_list_operation_datastore_and_expression_owner(client):
    s = snap(client)
    pk = client.get("/api/model/packages", params={"snapshot": s}).json()
    assert pk["items"] == [{"id": 1, "name": "PK_LOAD", "steps": 2}] and pk["truncated"] is False
    op = client.get("/api/model/operations", params={"snapshot": s, "id": "odi:operation:3"}).json()
    assert op["datastore_id"] == 11
    ex = client.get("/api/model/expressions", params={"snapshot": s, "id": "odi:expression:22"}).json()
    assert ex["operation_id"] == "odi:operation:3"


def test_profile_exports_are_authenticated_local_outputs_with_declared_losses(client):
    s = snap(client)
    ol = client.get("/api/model/export/openlineage", params={"snapshot": s, "context": "PRD"}).json()
    assert ol["context"] == "PRD" and ol["events"] and ol["profile"]["version"].startswith("2-0-2")
    assert ol["events"][0]["job"]["name"] == "LOAD_FACT" and "run" not in ol["events"][0]
    sb = client.get("/api/model/export/substrait", params={"snapshot": s, "mapping": 1}).json()
    assert sb["profile"]["standard"] == "substrait" and sb["profile"]["losses"]
    assert {u["reason"] for u in sb["unsupported"]} == {"type_unknown"}       # no declared type in the fake repository
    anonymous = TestClient(client.app)
    for path in ("/api/model/export/openlineage?snapshot=x", "/api/model/export/substrait?snapshot=x&mapping=1"):
        assert anonymous.get(path).status_code == 401
    assert client.get("/api/model/export/openlineage", params={"snapshot": s, "context": "NOPE"}).status_code == 404


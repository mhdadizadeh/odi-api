"""API tests with a fake repository reader; no database or network."""
import pytest
from fastapi.testclient import TestClient

from odiapi import extract
from odiapi.api import create_app
from odiapi.auth import AuthStore
from odiapi.lineage import LineageService

PASSWORD = "a-long-enough-password"


class FakeReader:
    MODELS = [{"id": 1, "code": "ODS", "guid": "m1"}, {"id": 2, "code": "DW", "guid": "m2"}]
    STORES = [{"id": 10, "model_id": 1, "name": "SRC", "resource_name": "SRC", "guid": "t10"},
              {"id": 11, "model_id": 2, "name": "FACT", "resource_name": "FACT", "guid": "t11"}]
    COMPS = [
        {"comp_id": 1, "mapping_id": 1, "mapping_name": "LOAD_FACT", "comp_name": "SRC", "comp_type": "DATASTORE",
         "is_storage": "1", "ref_kind": "IDataStore", "ref_id": 10, "ref_guid": "t10", "datastore": "ODS.SRC"},
        {"comp_id": 2, "mapping_id": 1, "mapping_name": "LOAD_FACT", "comp_name": "FLT", "comp_type": "FILTER",
         "is_storage": "0", "ref_kind": None, "ref_id": None, "ref_guid": None, "datastore": None},
        {"comp_id": 3, "mapping_id": 1, "mapping_name": "LOAD_FACT", "comp_name": "FACT", "comp_type": "DATASTORE",
         "is_storage": "1", "ref_kind": "IDataStore", "ref_id": 11, "ref_guid": "t11", "datastore": "DW.FACT"},
    ]
    COLS = [{"id": 99, "table_id": 10, "name": "ID", "position": 1, "guid": "c99"},
            {"id": 100, "table_id": 11, "name": "AMOUNT", "position": 1, "guid": "c100"},
            {"id": 101, "table_id": 11, "name": "NOTE", "position": 2, "guid": "c101"}]
    ATTRS = [{"id": 1, "cp_id": 1, "comp_id": 1, "direction": "O", "mapping_id": 1, "ref_id": 99, "ref_guid": "c99",
              "ref_name": "ID"},
             {"id": 3, "cp_id": 3, "comp_id": 3, "direction": "O", "mapping_id": 1, "ref_id": 100, "ref_guid": "c100",
              "ref_name": "AMOUNT"}]
    EXPRS = [{"id": 22, "attr_id": 3, "prop_id": None, "is_identity": 1, "is_empty": 0}]
    REFS = [{"id": 31, "expr_id": 22, "attr_id": 1, "comp_ref": None, "object_ref": None, "scoping_cp": None,
             "ref_key": "R0"}]
    NODES = [{"id": 1, "component_id": 3, "integration_km": 7}]
    CONNS = [{"conn_id": 1, "mapping_id": 1, "from_comp": 1, "to_comp": 2},
             {"conn_id": 2, "mapping_id": 1, "from_comp": 2, "to_comp": 3}]

    def __init__(self):
        self.sql_seen = []

    def query(self, sql, params=None, max_rows=None):
        self.sql_seen.append(sql)
        key = "id"
        if "FROM SNP_MAP_COMP c" in sql:
            rows, key = self.COMPS, "comp_id"
        elif "FROM SNP_MAP_CONN" in sql:
            rows, key = self.CONNS, "conn_id"
        elif "FROM SNP_MODEL" in sql:
            rows = self.MODELS
        elif "FROM SNP_TABLE" in sql:
            rows = self.STORES
        elif "FROM SNP_COL" in sql:
            rows = self.COLS
        elif "FROM SNP_MAP_ATTR" in sql:
            rows = self.ATTRS
        elif "FROM SNP_MAP_EXPR_REF" in sql:
            rows = self.REFS
        elif "FROM SNP_MAP_EXPR" in sql:
            rows = self.EXPRS
        elif "FROM SNP_PHY_NODE" in sql:
            rows = self.NODES
        else:
            rows = []
        params = params or {}
        if params.get("_after") is not None:                    # keyset paging
            rows = [r for r in rows if r[key] > params["_after"]]
        offset = params.get("_offset", 0)
        return rows[offset: offset + (params.get("_limit") or max_rows or len(rows))]

    def close(self):
        pass


@pytest.fixture()
def client():
    reader = FakeReader()
    store = AuthStore(":memory:")
    store.create_user("analyst", PASSWORD)
    app = create_app(reader=reader, store=store, lineage=LineageService(reader), database="X")
    app.state.availability = {name: [] for name in extract.REGISTRY}
    with TestClient(app) as c:
        c.reader = reader
        yield c


def login(client):
    r = client.post("/api/login", json={"username": "analyst", "password": PASSWORD})
    assert r.status_code == 200
    return r.json()["token"]


def test_health_is_public_and_leaks_nothing(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/api/session", "/api/extractors", "/api/lineage/status",
                                  "/api/lineage/tables", "/api/lineage/graph?key=A.B"])
def test_data_endpoints_require_authentication(client, path):
    assert client.get(path).status_code == 401


def test_login_sets_httponly_strict_cookie_and_session_works(client):
    r = client.post("/api/login", json={"username": "analyst", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/session").json() == {"user": "analyst"}


def test_bad_login_is_401(client):
    r = client.post("/api/login", json={"username": "analyst", "password": "wrong-wrong-wrong"})
    assert r.status_code == 401 and "invalid" in r.json()["detail"]


def test_bearer_token_works_without_cookie(client):
    token = login(client)
    client.cookies.clear()
    assert client.get("/api/session").status_code == 401
    r = client.get("/api/session", headers={"Authorization": f"Bearer {token}"})
    assert r.json() == {"user": "analyst"}


def test_logout_invalidates_the_session(client):
    token = login(client)
    assert client.post("/api/logout").status_code == 200
    r = client.get("/api/session", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_lineage_search_and_graph(client):
    login(client)
    items = client.get("/api/lineage/tables", params={"q": "fact"}).json()["items"]
    assert [i["key"] for i in items] == ["DW.FACT"]
    g = client.get("/api/lineage/graph", params={"key": "dw.fact", "direction": "upstream", "depth": 2}).json()
    assert {n["key"] for n in g["nodes"]} == {"DW.FACT", "ODS.SRC"}
    assert g["edges"][0]["via"] == ["FLT"] and g["edges"][0]["mapping_name"] == "LOAD_FACT"
    assert client.get("/api/lineage/graph", params={"key": "NO.SUCH"}).status_code == 404
    assert client.get("/api/lineage/graph", params={"key": "DW.FACT", "direction": "sideways"}).status_code == 422
    assert client.get("/api/lineage/graph", params={"key": "DW.FACT", "depth": 99}).status_code == 422


def test_lineage_status_and_refresh(client):
    login(client)
    s = client.get("/api/lineage/status").json()
    assert s["tables"] == 2 and s["edges"] == 1 and s["mappings"] == 1
    assert client.post("/api/lineage/refresh").json()["edges"] == 1


def test_extractor_catalog_and_run(client):
    login(client)
    names = {e["name"] for e in client.get("/api/extractors").json()}
    assert {"projects", "mappings", "mapping_components", "flow_components"} <= names
    r = client.get("/api/extractors/flow_components", params={"limit": 2})
    body = r.json()
    assert r.status_code == 200 and len(body["items"]) == 2 and body["has_more"] is True


def test_extractor_errors_are_client_errors(client):
    login(client)
    assert client.get("/api/extractors/nope").status_code == 404
    assert client.get("/api/extractors/mapping_components").status_code == 400          # required param missing
    assert client.get("/api/extractors/mappings", params={"evil": "1"}).status_code == 400
    assert client.get("/api/extractors/projects", params={"limit": 5000}).status_code == 422


def test_unavailable_extractor_reports_unmet_structure(client):
    login(client)
    client.app.state.availability["projects"] = ["missing table SNP_PROJECT"]
    r = client.get("/api/extractors/projects")
    assert r.status_code == 503 and "SNP_PROJECT" in str(r.json())


@pytest.mark.parametrize("method,path", [("post", "/api/extractors/projects"), ("put", "/api/lineage/tables"),
                                         ("delete", "/api/lineage/graph"), ("patch", "/api/extractors")])
def test_repository_data_endpoints_accept_only_get(client, method, path):
    login(client)
    assert getattr(client, method)(path).status_code in (404, 405)


def test_every_response_carries_security_headers(client):
    r = client.get("/health")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/session").headers["cache-control"] == "no-store"


def test_ui_is_served_and_has_no_external_resources(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    html = r.text
    assert "http://" not in html.replace("http://www.w3.org", "") and "https://" not in html
    assert client.get("/vendor/graph.js").status_code == 200
    assert client.get("/vendor/elk-worker.min.js").status_code == 200
    assert client.get("/app.js").status_code == 200


def test_no_write_sql_is_ever_sent(client):
    login(client)
    client.get("/api/lineage/status")
    client.get("/api/extractors/flow_components")
    assert client.reader.sql_seen and all(s.lstrip().upper().startswith("SELECT") for s in client.reader.sql_seen)


def test_interactive_docs_page_is_disabled_but_openapi_is_served(client):
    login(client)
    assert client.get("/api/docs").status_code in (404, 405) or "swagger" not in client.get("/api/docs").text.lower()
    spec = client.get("/api/openapi.json").json()
    assert "/api/lineage/graph" in spec["paths"] and "/api/extractors/{name}" in spec["paths"]


def test_column_level_is_served_from_the_same_store(client):
    login(client)
    cols = client.get("/api/lineage/columns", params={"table": "dw.fact"}).json()
    assert cols["table"] == "DW.FACT"
    by_name = {c["name"]: c for c in cols["items"]}
    assert set(by_name) == {"AMOUNT", "NOTE"} and by_name["AMOUNT"]["sources"] == 1 and by_name["NOTE"]["sources"] == 0
    g = client.get("/api/lineage/column-graph", params={"key": "DW.FACT.AMOUNT", "direction": "upstream"}).json()
    assert {n["key"] for n in g["nodes"]} == {"DW.FACT.AMOUNT", "ODS.SRC.ID"}
    (edge,) = g["edges"]
    assert edge["subtype"] == "identity" and edge["rules"] == ["edge.direct.attribute-expression"]
    # a column without any flow is a valid, empty answer; unknown tables are 404
    empty = client.get("/api/lineage/column-graph", params={"key": "DW.FACT.NOTE"}).json()
    assert empty["edges"] == [] and [n["key"] for n in empty["nodes"]] == ["DW.FACT.NOTE"]
    assert client.get("/api/lineage/columns", params={"table": "NO.SUCH"}).status_code == 404
    # table level agrees with column level: one derived edge, same mapping
    t = client.get("/api/lineage/graph", params={"key": "DW.FACT", "direction": "upstream"}).json()
    assert [(e["source"], e["target"], e["confidence"]) for e in t["edges"]] == [("ODS.SRC", "DW.FACT", "resolved")]
    assert client.get("/api/lineage/status").json()["column_flows"] == 1

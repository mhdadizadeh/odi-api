"""Physical view per context (ADR 0013, 0026): explicit context, no merge by name, unresolved links explained."""
import pytest

from odiapi.contracts import Reason, validate_document, envelope
from odiapi.exact import Topology, bind_table, physical_view
from odiapi.exact.resolve import ExactTable, TableIndex


def table(tid, model_id, code, name, resource=None):
    return ExactTable(tid, model_id, code, name, resource, None)


CONTEXTS = [{"id": 1, "code": "DEV", "name": "Development", "is_default": "0"},
            {"id": 2, "code": "PRD", "name": "Production", "is_default": "1"}]
LSCHEMAS = [{"id": 10, "name": "ODS_LS"}, {"id": 11, "name": "DW_LS"}]
PSCHEMAS = [{"id": 100, "data_server_id": 1, "catalog_name": None, "schema_name": "APP"},
            {"id": 101, "data_server_id": 2, "catalog_name": None, "schema_name": "APP"},     # same name, other server
            {"id": 102, "data_server_id": 2, "catalog_name": "CAT", "schema_name": "DWH"}]
SERVERS = [{"id": 1, "name": "srv-a"}, {"id": 2, "name": "srv-b"}]
LINKS = [{"context_id": 1, "logical_schema_id": 10, "physical_schema_id": 100},
         {"context_id": 2, "logical_schema_id": 10, "physical_schema_id": 101},
         {"context_id": 2, "logical_schema_id": 11, "physical_schema_id": 102}]


@pytest.fixture()
def topo():
    return Topology(CONTEXTS, LSCHEMAS, PSCHEMAS, SERVERS, LINKS)


def test_same_logical_table_gets_a_different_physical_name_per_context(topo):
    t = table(1, 1, "ODS", "ORDERS", "ORDERS_TBL")
    dev = bind_table(t, "ODS_LS", topo, topo.by_code["DEV"])
    prd = bind_table(t, "ODS_LS", topo, topo.by_code["PRD"])
    assert (dev.namespace, dev.schema, dev.table, dev.context) == ("odi:dataserver:1", "APP", "ORDERS_TBL", "DEV")
    assert (prd.namespace, prd.schema, prd.table, prd.context) == ("odi:dataserver:2", "APP", "ORDERS_TBL", "PRD")
    assert dev.placement == "configured" and dev.logical == prd.logical == "odi:datastore:1"
    validate_document(envelope(dev))


def test_same_schema_name_on_two_servers_stays_two_namespaces(topo):
    t = table(1, 1, "ODS", "ORDERS")
    assert bind_table(t, "ODS_LS", topo, topo.by_code["DEV"]).namespace != \
        bind_table(t, "ODS_LS", topo, topo.by_code["PRD"]).namespace


def test_catalog_is_kept_and_may_be_empty(topo):
    t = table(2, 2, "DW", "FACT")
    b = bind_table(t, "DW_LS", topo, topo.by_code["PRD"])
    assert b.catalog == "CAT" and b.schema == "DWH"
    assert bind_table(table(1, 1, "ODS", "O"), "ODS_LS", topo, topo.by_code["PRD"]).catalog is None


def test_missing_link_is_unresolved_with_a_reason_and_no_fallback_context(topo):
    t = table(2, 2, "DW", "FACT")
    b = bind_table(t, "DW_LS", topo, topo.by_code["DEV"])           # DW_LS has no schema in DEV
    assert b.namespace == "" and b.schema is None and Reason.CONTEXT_UNRESOLVED in b.quality.reasons
    none = bind_table(t, "DW_LS", topo, None)                          # no context selected: nothing is guessed
    assert none.namespace == "" and Reason.CONTEXT_UNRESOLVED in none.quality.reasons
    unknown_ls = bind_table(t, "NOPE_LS", topo, topo.by_code["PRD"])
    assert Reason.CONTEXT_UNRESOLVED in unknown_ls.quality.reasons


def test_ambiguous_links_are_reported_not_chosen():
    topo = Topology(CONTEXTS, LSCHEMAS, PSCHEMAS, SERVERS, LINKS + [
        {"context_id": 2, "logical_schema_id": 10, "physical_schema_id": 100}])
    b = bind_table(table(1, 1, "ODS", "O"), "ODS_LS", topo, topo.by_code["PRD"])
    assert b.namespace == "" and Reason.AMBIGUOUS_REFERENCE in b.quality.reasons


def test_context_selection_parameter_then_configured_default_then_repository_default(topo):
    assert topo.context("DEV")[0].code == "DEV" and topo.context("DEV")[1] == "parameter"
    assert topo.context(2)[0].code == "PRD"
    assert topo.context(None, "DEV") == (topo.by_code["DEV"], "configured")
    assert topo.context(None) == (topo.by_code["PRD"], "repository_default")
    assert topo.context("NOPE")[0] is None


def test_physical_merges_are_listed_with_provenance_and_names_never_merge(topo):
    tables = {1: table(1, 1, "ODS", "ORDERS", "ORDERS_TBL"), 2: table(2, 1, "ODS_COPY", "ORDERS", "ORDERS_TBL"),
              3: table(3, 1, "ODS", "ORDERS", "OTHER")}
    models = {1: "ODS_LS"}
    view = physical_view(tables, models, topo, topo.by_code["PRD"])
    assert view["merges"] == [{"key": {"namespace": "odi:dataserver:2", "catalog": None, "schema": "APP",
                                       "table": "ORDERS_TBL"}, "datastores": [1, 2]}]
    assert view["bindings"][3].table == "OTHER"                         # same display name, different physical table
    assert {t.name for t in tables.values()} == {"ORDERS"}              # three datastores share one display name


def test_table_index_keeps_the_logical_schema_of_each_model():
    idx = TableIndex([{"id": 1, "code": "ODS", "logical_schema": "ODS_LS"}], [])
    assert idx.model_lschema == {1: "ODS_LS"}

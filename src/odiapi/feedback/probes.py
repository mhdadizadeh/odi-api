"""Feedback probes: aggregate, read-only questions to the repository (ADR 0015).

A probe is one SELECT whose output columns are counts or values of a shipped vocabulary. It names the hypothesis
of `docs/odi-model.md` section 6 (or the owner question) it answers. The structure it needs is derived from its
SQL, so the contract of ADR 0004 cannot drift from the statement.

Rules for the SQL, checked when a probe is defined: every column is qualified with a table alias, an alias stands
for one table only, and no credential column is named. The statements stay in the subset that sqlglot can
translate to SQLite, which lets the leak test run them without a database server.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

from odiapi.catalog.check import Requires
from odiapi.catalog.sensitive import assert_no_credential_columns
from odiapi.db.guard import assert_read_only, parse_select
from odiapi.extract.base import referenced_structure
from odiapi.feedback.values import Count, Tokenizer
from odiapi.feedback.vocabulary import Vocabularies

COUNT = "count"
MAX_ROWS = 2000


@dataclass(frozen=True)
class Probe:
    name: str
    answers: tuple[str, ...]
    sql: str
    columns: Mapping[str, str]          # output column -> COUNT or the name of a vocabulary
    requires: Requires = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        assert_read_only(self.sql)
        assert_no_credential_columns(self.sql)
        root = parse_select(self.sql)
        if not isinstance(root, exp.Select):
            raise ValueError(f"probe {self.name}: one SELECT expected")
        aliases: dict[str, str] = {}
        for table in root.find_all(exp.Table):
            if aliases.setdefault(table.alias_or_name, table.name) != table.name:
                raise ValueError(f"probe {self.name}: alias {table.alias_or_name} stands for two tables")
        derived = {s.alias for s in root.find_all(exp.Subquery) if s.alias}
        for column in root.find_all(exp.Column):
            if column.table not in aliases and column.table not in derived:
                raise ValueError(f"probe {self.name}: column {column.name} is not qualified with a table alias")
        produced = [e.alias_or_name for e in root.expressions]
        if produced != list(self.columns):
            raise ValueError(f"probe {self.name}: declared columns {list(self.columns)} differ from {produced}")
        requires = {t: sorted(cols) for t, cols in referenced_structure(self.sql).items()}
        object.__setattr__(self, "requires", requires)


REGISTRY: dict[str, Probe] = {}


def register(probe: Probe) -> Probe:
    if probe.name in REGISTRY:
        raise ValueError(f"duplicate probe name: {probe.name}")
    REGISTRY[probe.name] = probe
    return probe


def run_probe(probe: Probe, reader: Any, vocabularies: Vocabularies, tokenizer: Tokenizer) -> list[dict[str, Any]]:
    """Run a probe and return typed rows; a text value outside its vocabulary becomes a token."""
    typed: list[dict[str, Any]] = []
    for row in reader.query(probe.sql, None, max_rows=MAX_ROWS):
        cells: dict[str, Any] = {}
        for column, kind in probe.columns.items():
            raw = row[column]
            if kind == COUNT:
                cells[column] = Count(int(raw or 0))
            elif raw is None:
                cells[column] = None
            else:
                cells[column] = vocabularies.word(kind, str(raw)) or tokenizer.token(kind, str(raw))
        typed.append(cells)
    typed.sort(key=lambda cells: [str(getattr(v, "value", "")) for v in cells.values()])
    return typed


def _counts(*names: str) -> dict[str, str]:
    return {n: COUNT for n in names}


# -- sizes (H-15, H-06, H-10) ---------------------------------------------------------------------------------------
register(Probe(
    name="p_sizes_design", answers=("H-15", "H-06", "H-10"),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_PROJECT) AS projects, (SELECT COUNT(*) FROM SNP_FOLDER) AS folders,
               (SELECT COUNT(*) FROM SNP_MODEL) AS models, (SELECT COUNT(*) FROM SNP_TABLE) AS datastores,
               (SELECT COUNT(*) FROM SNP_COL) AS datastore_columns, (SELECT COUNT(*) FROM SNP_PACKAGE) AS packages,
               (SELECT COUNT(*) FROM SNP_STEP) AS package_steps, (SELECT COUNT(*) FROM SNP_SCEN) AS scenarios,
               (SELECT COUNT(*) FROM SNP_LOAD_PLAN) AS load_plans, (SELECT COUNT(*) FROM SNP_TRT) AS procedures_and_kms,
               (SELECT COUNT(*) FROM SNP_VAR) AS variables, (SELECT COUNT(*) FROM SNP_UFUNC) AS user_functions,
               (SELECT COUNT(*) FROM SNP_POP) AS interfaces_11g""",
    columns=_counts("projects", "folders", "models", "datastores", "datastore_columns", "packages", "package_steps",
                    "scenarios", "load_plans", "procedures_and_kms", "variables", "user_functions", "interfaces_11g"),
))

register(Probe(
    name="p_sizes_mapping", answers=("H-15",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_MAPPING) AS mappings, (SELECT COUNT(*) FROM SNP_MAP_COMP) AS components,
               (SELECT COUNT(*) FROM SNP_MAP_CP) AS connector_points, (SELECT COUNT(*) FROM SNP_MAP_CONN) AS connections,
               (SELECT COUNT(*) FROM SNP_MAP_ATTR) AS attributes, (SELECT COUNT(*) FROM SNP_MAP_EXPR) AS expressions,
               (SELECT COUNT(*) FROM SNP_MAP_EXPR_REF) AS expression_refs,
               (SELECT COUNT(*) FROM SNP_MAP_REF) AS object_refs, (SELECT COUNT(*) FROM SNP_MAP_PROP) AS properties,
               (SELECT COUNT(*) FROM SNP_PHY_NODE) AS physical_nodes""",
    columns=_counts("mappings", "components", "connector_points", "connections", "attributes", "expressions",
                    "expression_refs", "object_refs", "properties", "physical_nodes"),
))

# -- mappings and components (H-05, H-09, H-12) -----------------------------------------------------------------------
register(Probe(
    name="p_mapping_links", answers=("H-05", "H-09", "H-12"),
    sql="""
        SELECT COUNT(*) AS mappings, SUM(m.I_PROJECT IS NOT NULL) AS with_project,
               SUM(m.I_FOLDER IS NOT NULL) AS with_folder, SUM(m.I_CONTEXT_MAP_REF IS NOT NULL) AS with_context_ref,
               SUM(m.IS_REUSABLE <> 'N') AS reusable, SUM(m.I_SC_MAPPING IS NOT NULL) AS shortcuts
        FROM SNP_MAPPING m""",
    columns=_counts("mappings", "with_project", "with_folder", "with_context_ref", "reusable", "shortcuts"),
))

register(Probe(
    name="p_component_type_histogram", answers=("H-12",),
    sql="""
        SELECT t.NAME AS component_type, COUNT(c.I_MAP_COMP) AS components,
               COUNT(DISTINCT c.I_OWNER_MAPPING) AS mappings, SUM(c.I_MAP_REF IS NOT NULL) AS with_object_ref,
               SUM(c.I_OWNER_MAP_COMP IS NOT NULL) AS nested
        FROM SNP_MAP_COMP_TYPE t LEFT JOIN SNP_MAP_COMP c ON c.I_MAP_COMP_TYPE = t.I_MAP_COMP_TYPE
        GROUP BY t.NAME""",
    columns={"component_type": "component_types", **_counts("components", "mappings", "with_object_ref", "nested")},
))

register(Probe(
    name="p_nesting", answers=("H-12",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_MAP_COMP c WHERE c.I_OWNER_MAP_COMP IS NOT NULL) AS nested_components,
               (SELECT COUNT(*) FROM SNP_MAP_CP p WHERE p.I_PAR_MAP_CP IS NOT NULL) AS nested_connector_points,
               (SELECT COUNT(*) FROM SNP_MAP_ATTR a WHERE a.I_PAR_MAP_ATTR IS NOT NULL) AS attributes_with_parent,
               (SELECT COUNT(*) FROM SNP_MAP_EXPR_REF x WHERE x.I_REF_MAP_COMP IS NOT NULL) AS refs_to_component""",
    columns=_counts("nested_components", "nested_connector_points", "attributes_with_parent", "refs_to_component"),
))

register(Probe(
    name="p_mapping_shape", answers=("H-03", "H-15", "pattern"),
    sql="""
        SELECT COUNT(*) AS mappings_with_components, COALESCE(MAX(x.components), 0) AS max_components,
               SUM(x.components > 20) AS mappings_over_20_components,
               COALESCE(MAX(x.storage), 0) AS max_storage_components,
               SUM(x.targets = 0) AS mappings_without_target_marker,
               SUM(x.targets > 1) AS mappings_with_several_targets, COALESCE(MAX(x.targets), 0) AS max_targets
        FROM (SELECT c.I_OWNER_MAPPING AS mapping_id, COUNT(*) AS components,
                     SUM(t.IS_STORAGE_COMP = '1') AS storage,
                     SUM(EXISTS(SELECT 1 FROM SNP_PHY_NODE n
                                WHERE n.I_MAP_COMP = c.I_MAP_COMP AND n.I_TGT_COMP_KM IS NOT NULL)) AS targets
              FROM SNP_MAP_COMP c JOIN SNP_MAP_COMP_TYPE t ON t.I_MAP_COMP_TYPE = c.I_MAP_COMP_TYPE
              GROUP BY c.I_OWNER_MAPPING) x""",
    columns=_counts("mappings_with_components", "max_components", "mappings_over_20_components",
                    "max_storage_components", "mappings_without_target_marker", "mappings_with_several_targets",
                    "max_targets"),
))

register(Probe(
    name="p_connection_type_matrix", answers=("pattern",),
    sql="""
        SELECT ts.NAME AS from_type, te.NAME AS to_type, COUNT(*) AS connections
        FROM SNP_MAP_CONN cn
        JOIN SNP_MAP_CP ps ON ps.I_MAP_CP = cn.I_START_MAP_CP
        JOIN SNP_MAP_COMP cs ON cs.I_MAP_COMP = ps.I_OWNER_MAP_COMP
        JOIN SNP_MAP_COMP_TYPE ts ON ts.I_MAP_COMP_TYPE = cs.I_MAP_COMP_TYPE
        JOIN SNP_MAP_CP pe ON pe.I_MAP_CP = cn.I_END_MAP_CP
        JOIN SNP_MAP_COMP ce ON ce.I_MAP_COMP = pe.I_OWNER_MAP_COMP
        JOIN SNP_MAP_COMP_TYPE te ON te.I_MAP_COMP_TYPE = ce.I_MAP_COMP_TYPE
        GROUP BY ts.NAME, te.NAME""",
    columns={"from_type": "component_types", "to_type": "component_types", "connections": COUNT},
))

# -- references and identity (H-01, H-02, H-13, H-14) -----------------------------------------------------------------
register(Probe(
    name="p_ref_kinds", answers=("H-01",),
    sql="""
        SELECT r.ADAPTER_INTF_TYPE AS adapter_type, COUNT(*) AS refs, SUM(r.I_REF_ID IS NOT NULL) AS with_id,
               SUM(r.REF_GUID IS NOT NULL) AS with_guid, SUM(r.QUALIFIED_NAME IS NOT NULL) AS with_qualified_name
        FROM SNP_MAP_REF r GROUP BY r.ADAPTER_INTF_TYPE""",
    columns={"adapter_type": "adapter_types", **_counts("refs", "with_id", "with_guid", "with_qualified_name")},
))

register(Probe(
    name="p_ref_resolution", answers=("H-01",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_MAP_REF r1 WHERE r1.ADAPTER_INTF_TYPE = 'IDataStore') AS datastore_refs,
               (SELECT COUNT(*) FROM SNP_MAP_REF r2 WHERE r2.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND EXISTS(SELECT 1 FROM SNP_TABLE t2 WHERE t2.I_TABLE = r2.I_REF_ID)) AS datastore_by_id,
               (SELECT COUNT(*) FROM SNP_MAP_REF r3 WHERE r3.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND EXISTS(SELECT 1 FROM SNP_TABLE t3 WHERE t3.GLOBAL_ID = r3.REF_GUID)) AS datastore_by_guid,
               (SELECT COUNT(*) FROM SNP_MAP_REF r4 WHERE r4.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND (EXISTS(SELECT 1 FROM SNP_TABLE t4 WHERE t4.I_TABLE = r4.I_REF_ID)
                       OR EXISTS(SELECT 1 FROM SNP_TABLE t5 WHERE t5.GLOBAL_ID = r4.REF_GUID))) AS datastore_by_id_or_guid,
               (SELECT COUNT(*) FROM SNP_MAP_REF r6 WHERE r6.ADAPTER_INTF_TYPE = 'IColumn') AS column_refs,
               (SELECT COUNT(*) FROM SNP_MAP_REF r7 WHERE r7.ADAPTER_INTF_TYPE = 'IColumn'
                  AND EXISTS(SELECT 1 FROM SNP_COL c7 WHERE c7.I_COL = r7.I_REF_ID)) AS column_by_id,
               (SELECT COUNT(*) FROM SNP_MAP_REF r8 WHERE r8.ADAPTER_INTF_TYPE = 'IColumn'
                  AND EXISTS(SELECT 1 FROM SNP_COL c8 WHERE c8.GLOBAL_ID = r8.REF_GUID)) AS column_by_guid,
               (SELECT COUNT(*) FROM SNP_MAP_REF r9 WHERE r9.ADAPTER_INTF_TYPE = 'IColumn'
                  AND (EXISTS(SELECT 1 FROM SNP_COL c9 WHERE c9.I_COL = r9.I_REF_ID)
                       OR EXISTS(SELECT 1 FROM SNP_COL c10 WHERE c10.GLOBAL_ID = r9.REF_GUID))) AS column_by_id_or_guid""",
    columns=_counts("datastore_refs", "datastore_by_id", "datastore_by_guid", "datastore_by_id_or_guid",
                    "column_refs", "column_by_id", "column_by_guid", "column_by_id_or_guid"),
))

register(Probe(
    name="p_qualified_name_lookup", answers=("H-02",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_MAP_REF r1 WHERE r1.ADAPTER_INTF_TYPE = 'IDataStore') AS datastore_refs,
               (SELECT COUNT(*) FROM SNP_MAP_REF r2 WHERE r2.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND EXISTS(SELECT 1 FROM SNP_MODEL m2
                             WHERE SUBSTR(r2.QUALIFIED_NAME, 1, CHAR_LENGTH(m2.COD_MOD) + 1) = CONCAT(m2.COD_MOD, '.'))
               ) AS prefix_is_model_code,
               (SELECT COUNT(*) FROM SNP_MAP_REF r3 WHERE r3.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND EXISTS(SELECT 1 FROM SNP_MODEL m3
                             WHERE SUBSTR(r3.QUALIFIED_NAME, 1, CHAR_LENGTH(m3.COD_MOD) + 1) = CONCAT(m3.COD_MOD, '.')
                               AND EXISTS(SELECT 1 FROM SNP_TABLE t3 WHERE t3.I_MOD = m3.I_MOD
                                          AND t3.TABLE_NAME = SUBSTR(r3.QUALIFIED_NAME, CHAR_LENGTH(m3.COD_MOD) + 2)))
               ) AS resolves_by_model_code_and_table,
               (SELECT COUNT(*) FROM SNP_MAP_REF r4 WHERE r4.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND EXISTS(SELECT 1 FROM SNP_LSCHEMA l4
                             WHERE SUBSTR(r4.QUALIFIED_NAME, 1, CHAR_LENGTH(l4.LSCHEMA_NAME) + 1)
                                   = CONCAT(l4.LSCHEMA_NAME, '.'))) AS prefix_is_logical_schema,
               (SELECT COUNT(*) FROM SNP_MAP_REF r5 WHERE r5.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND EXISTS(SELECT 1 FROM SNP_PSCHEMA p5
                             WHERE SUBSTR(r5.QUALIFIED_NAME, 1, CHAR_LENGTH(p5.SCHEMA_NAME) + 1)
                                   = CONCAT(p5.SCHEMA_NAME, '.'))) AS prefix_is_physical_schema""",
    columns=_counts("datastore_refs", "prefix_is_model_code", "resolves_by_model_code_and_table",
                    "prefix_is_logical_schema", "prefix_is_physical_schema"),
))

register(Probe(
    name="p_ref_chain", answers=("H-01", "H-17"),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_MAP_REF r1 WHERE r1.ADAPTER_INTF_TYPE = 'IDataStore') AS datastore_refs,
               (SELECT COUNT(*) FROM SNP_MAP_REF r2 WHERE r2.ADAPTER_INTF_TYPE = 'IDataStore'
                  AND (EXISTS(SELECT 1 FROM SNP_TABLE t2 WHERE t2.I_TABLE = r2.I_REF_ID)
                       OR EXISTS(SELECT 1 FROM SNP_TABLE t3 WHERE t3.GLOBAL_ID = r2.REF_GUID)
                       OR EXISTS(SELECT 1 FROM SNP_MODEL m4
                                 WHERE SUBSTR(r2.QUALIFIED_NAME, 1, CHAR_LENGTH(m4.COD_MOD) + 1)
                                       = CONCAT(m4.COD_MOD, '.')
                                   AND EXISTS(SELECT 1 FROM SNP_TABLE t4 WHERE t4.I_MOD = m4.I_MOD
                                              AND t4.TABLE_NAME = SUBSTR(r2.QUALIFIED_NAME,
                                                                         CHAR_LENGTH(m4.COD_MOD) + 2))))
               ) AS datastore_resolved_by_chain,
               (SELECT COUNT(*) FROM SNP_MAP_REF r5 WHERE r5.ADAPTER_INTF_TYPE = 'IColumn') AS column_refs,
               (SELECT COUNT(*) FROM SNP_MAP_REF r6 WHERE r6.ADAPTER_INTF_TYPE = 'IColumn'
                  AND EXISTS(SELECT 1 FROM SNP_MODEL m6
                             WHERE SUBSTR(r6.QUALIFIED_NAME, 1, CHAR_LENGTH(m6.COD_MOD) + 1)
                                   = CONCAT(m6.COD_MOD, '.'))) AS column_prefix_is_model_code,
               (SELECT COUNT(*) FROM SNP_MAP_REF r7 WHERE r7.ADAPTER_INTF_TYPE = 'IColumn'
                  AND NOT EXISTS(SELECT 1 FROM SNP_COL c7 WHERE c7.I_COL = r7.I_REF_ID)
                  AND NOT EXISTS(SELECT 1 FROM SNP_COL c8 WHERE c8.GLOBAL_ID = r7.REF_GUID)
                  AND EXISTS(SELECT 1 FROM SNP_MODEL m7
                             WHERE SUBSTR(r7.QUALIFIED_NAME, 1, CHAR_LENGTH(m7.COD_MOD) + 1)
                                   = CONCAT(m7.COD_MOD, '.'))) AS column_unresolved_with_model_prefix""",
    columns=_counts("datastore_refs", "datastore_resolved_by_chain", "column_refs", "column_prefix_is_model_code",
                    "column_unresolved_with_model_prefix"),
))

register(Probe(
    name="p_model_keys", answers=("H-02",),
    sql="""
        SELECT COUNT(*) AS models, COUNT(DISTINCT m.COD_MOD) AS distinct_codes,
               COUNT(DISTINCT m.MOD_NAME) AS distinct_names, COUNT(DISTINCT m.LSCHEMA_NAME) AS distinct_logical_schemas,
               SUM(EXISTS(SELECT 1 FROM SNP_LSCHEMA l WHERE l.LSCHEMA_NAME = m.LSCHEMA_NAME)) AS logical_schema_found
        FROM SNP_MODEL m""",
    columns=_counts("models", "distinct_codes", "distinct_names", "distinct_logical_schemas", "logical_schema_found"),
))

register(Probe(
    name="p_datastore_keys", answers=("H-14",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_TABLE t1) AS datastores,
               (SELECT COUNT(DISTINCT t2.TABLE_NAME) FROM SNP_TABLE t2) AS distinct_names,
               (SELECT COUNT(*) FROM SNP_TABLE t3 WHERE t3.TABLE_NAME <> t3.RES_NAME) AS name_differs_from_resource_name,
               (SELECT COUNT(*) FROM SNP_TABLE t4 WHERE t4.RES_NAME IS NULL) AS without_resource_name,
               (SELECT COUNT(*) FROM SNP_TABLE t5 WHERE t5.I_SC_TABLE IS NOT NULL) AS shortcuts,
               (SELECT COUNT(*) FROM SNP_TABLE t6 WHERE NOT EXISTS(SELECT 1 FROM SNP_MODEL m6 WHERE m6.I_MOD = t6.I_MOD)
               ) AS without_model""",
    columns=_counts("datastores", "distinct_names", "name_differs_from_resource_name", "without_resource_name",
                    "shortcuts", "without_model"),
))

register(Probe(
    name="p_physical_key_multiplicity", answers=("H-13",),
    sql="""
        SELECT COUNT(*) AS physical_keys_with_several_datastores, COALESCE(MAX(x.datastores), 0) AS max_datastores_per_key
        FROM (SELECT pc.I_CONTEXT AS context_id, COUNT(DISTINCT t.I_TABLE) AS datastores
              FROM SNP_TABLE t
              JOIN SNP_MODEL m ON m.I_MOD = t.I_MOD
              JOIN SNP_LSCHEMA l ON l.LSCHEMA_NAME = m.LSCHEMA_NAME
              JOIN SNP_PSCHEMA_CONT pc ON pc.I_LSCHEMA = l.I_LSCHEMA
              GROUP BY pc.I_CONTEXT, pc.I_PSCHEMA, t.RES_NAME
              HAVING COUNT(DISTINCT t.I_TABLE) > 1) x""",
    columns=_counts("physical_keys_with_several_datastores", "max_datastores_per_key"),
))

# -- topology and context (H-09) --------------------------------------------------------------------------------------
register(Probe(
    name="p_topology", answers=("H-09", "H-13"),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_CONTEXT) AS contexts, (SELECT COUNT(*) FROM SNP_LSCHEMA) AS logical_schemas,
               (SELECT COUNT(*) FROM SNP_PSCHEMA) AS physical_schemas, (SELECT COUNT(*) FROM SNP_CONNECT) AS data_servers,
               (SELECT COUNT(DISTINCT pc1.I_LSCHEMA) FROM SNP_PSCHEMA_CONT pc1) AS logical_schemas_mapped,
               (SELECT COUNT(*) FROM (SELECT pc2.I_LSCHEMA AS k FROM SNP_PSCHEMA_CONT pc2 GROUP BY pc2.I_LSCHEMA
                                      HAVING COUNT(DISTINCT pc2.I_PSCHEMA) > 1) x2
               ) AS logical_schemas_with_several_physical,
               (SELECT COUNT(*) FROM (SELECT ps3.SCHEMA_NAME AS k FROM SNP_PSCHEMA ps3
                                      WHERE ps3.SCHEMA_NAME IS NOT NULL GROUP BY ps3.SCHEMA_NAME
                                      HAVING COUNT(DISTINCT ps3.I_CONNECT) > 1) x3
               ) AS schema_names_on_several_servers,
               (SELECT COUNT(*) FROM (SELECT ps4.I_CONNECT AS k FROM SNP_PSCHEMA ps4
                                      GROUP BY ps4.I_CONNECT, ps4.CATALOG_NAME, ps4.SCHEMA_NAME
                                      HAVING COUNT(*) > 1) x4) AS duplicate_server_catalog_schema,
               (SELECT COUNT(*) FROM SNP_PSCHEMA ps5 WHERE ps5.CATALOG_NAME IS NOT NULL) AS physical_schemas_with_catalog,
               (SELECT COUNT(*) FROM SNP_PSCHEMA ps6 WHERE ps6.SCHEMA_NAME IS NULL) AS physical_schemas_without_schema""",
    columns=_counts("contexts", "logical_schemas", "physical_schemas", "data_servers", "logical_schemas_mapped",
                    "logical_schemas_with_several_physical", "schema_names_on_several_servers",
                    "duplicate_server_catalog_schema", "physical_schemas_with_catalog",
                    "physical_schemas_without_schema"),
))

register(Probe(
    name="p_technologies", answers=("H-08",),
    sql="""
        SELECT t.TECH_INT_NAME AS technology, COUNT(*) AS logical_schemas
        FROM SNP_LSCHEMA l JOIN SNP_TECHNO t ON t.I_TECHNO = l.I_TECHNO GROUP BY t.TECH_INT_NAME""",
    columns={"technology": "technologies", "logical_schemas": COUNT},
))

register(Probe(
    name="p_model_technologies", answers=("H-08",),
    sql="""
        SELECT m.TECH_INT_NAME AS technology, COUNT(DISTINCT m.I_MOD) AS models, COUNT(t.I_TABLE) AS datastores
        FROM SNP_MODEL m LEFT JOIN SNP_TABLE t ON t.I_MOD = m.I_MOD GROUP BY m.TECH_INT_NAME""",
    columns={"technology": "technologies", "models": COUNT, "datastores": COUNT},
))

register(Probe(
    name="p_context_usage", answers=("H-09",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_CONTEXT c1) AS contexts,
               (SELECT COUNT(DISTINCT s2.CONTEXT_CODE) FROM SNP_STEP s2) AS contexts_on_package_steps,
               (SELECT COUNT(DISTINCT s3.CONTEXT_CODE) FROM SNP_SCEN_STEP s3) AS contexts_on_scenario_steps,
               (SELECT COUNT(*) FROM SNP_DEPLOY_SPEC d4 WHERE d4.I_MAP_REF IS NOT NULL) AS deployment_specs_with_ref""",
    columns=_counts("contexts", "contexts_on_package_steps", "contexts_on_scenario_steps", "deployment_specs_with_ref"),
))

register(Probe(
    name="p_context_on_sessions", answers=("H-09",),
    sql="SELECT COUNT(DISTINCT s.CONTEXT_CODE) AS contexts_on_sessions FROM SNP_SESSION s",
    columns=_counts("contexts_on_sessions"),
))

# -- roles and physical design (H-03, H-04) ---------------------------------------------------------------------------
register(Probe(
    name="p_target_marker_agreement", answers=("H-03",),
    sql="""
        SELECT COUNT(*) AS nodes_with_component, SUM(t.IS_STORAGE_COMP = '1') AS storage_nodes,
               SUM(n.I_TGT_COMP_KM IS NOT NULL) AS nodes_with_integration_km,
               SUM(n.I_TGT_COMP_KM IS NOT NULL AND t.IS_STORAGE_COMP = '1') AS storage_nodes_with_integration_km,
               SUM(n.I_TGT_COMP_KM IS NOT NULL AND NOT EXISTS(
                     SELECT 1 FROM SNP_MAP_CP cp1 JOIN SNP_MAP_CONN cn1 ON cn1.I_START_MAP_CP = cp1.I_MAP_CP
                     WHERE cp1.I_OWNER_MAP_COMP = c.I_MAP_COMP)) AS integration_km_and_no_outgoing,
               SUM(n.I_TGT_COMP_KM IS NOT NULL AND NOT EXISTS(
                     SELECT 1 FROM SNP_MAP_CP cp2 JOIN SNP_MAP_CONN cn2 ON cn2.I_END_MAP_CP = cp2.I_MAP_CP
                     WHERE cp2.I_OWNER_MAP_COMP = c.I_MAP_COMP)) AS integration_km_and_no_incoming,
               SUM(n.I_TGT_COMP_KM IS NULL AND t.IS_STORAGE_COMP = '1' AND NOT EXISTS(
                     SELECT 1 FROM SNP_MAP_CP cp3 JOIN SNP_MAP_CONN cn3 ON cn3.I_START_MAP_CP = cp3.I_MAP_CP
                     WHERE cp3.I_OWNER_MAP_COMP = c.I_MAP_COMP)) AS storage_no_outgoing_without_integration_km
        FROM SNP_PHY_NODE n
        JOIN SNP_MAP_COMP c ON c.I_MAP_COMP = n.I_MAP_COMP
        JOIN SNP_MAP_COMP_TYPE t ON t.I_MAP_COMP_TYPE = c.I_MAP_COMP_TYPE""",
    columns=_counts("nodes_with_component", "storage_nodes", "nodes_with_integration_km",
                    "storage_nodes_with_integration_km", "integration_km_and_no_outgoing",
                    "integration_km_and_no_incoming", "storage_no_outgoing_without_integration_km"),
))

register(Probe(
    name="p_physical_design", answers=("H-04",),
    sql="""
        SELECT (SELECT COUNT(*) FROM SNP_DEPLOY_SPEC d1) AS deployment_specs,
               (SELECT COUNT(DISTINCT d2.I_OWNER_MAPPING) FROM SNP_DEPLOY_SPEC d2) AS mappings_with_spec,
               (SELECT COALESCE(MAX(x3.specs), 0) FROM (SELECT COUNT(*) AS specs FROM SNP_DEPLOY_SPEC d3
                                                       GROUP BY d3.I_OWNER_MAPPING) x3) AS max_specs_per_mapping,
               (SELECT COUNT(*) FROM SNP_PHY_NODE n4 WHERE n4.I_MAP_COMP IS NULL) AS nodes_without_component_ref,
               (SELECT COUNT(*) FROM SNP_PHY_NODE n5 WHERE n5.I_MAP_COMP IS NOT NULL
                  AND NOT EXISTS(SELECT 1 FROM SNP_MAP_COMP c5 WHERE c5.I_MAP_COMP = n5.I_MAP_COMP)
               ) AS nodes_with_dangling_component,
               (SELECT COALESCE(MAX(x6.nodes), 0) FROM (SELECT COUNT(*) AS nodes FROM SNP_PHY_NODE n6
                                                       WHERE n6.I_MAP_COMP IS NOT NULL GROUP BY n6.I_MAP_COMP) x6
               ) AS max_nodes_per_component""",
    columns=_counts("deployment_specs", "mappings_with_spec", "max_specs_per_mapping", "nodes_without_component_ref",
                    "nodes_with_dangling_component", "max_nodes_per_component"),
))

register(Probe(
    name="p_physical_node_kinds", answers=("H-03",),
    sql="""
        SELECT n.NODE_TYPE AS node_type, COUNT(*) AS nodes, SUM(n.I_SRC_COMP_KM IS NOT NULL) AS with_loading_km,
               SUM(n.I_TGT_COMP_KM IS NOT NULL) AS with_integration_km, SUM(n.I_CHECK_KM IS NOT NULL) AS with_check_km,
               SUM(n.STAGE_TABLE_NAME IS NOT NULL) AS with_stage_table
        FROM SNP_PHY_NODE n GROUP BY n.NODE_TYPE""",
    columns={"node_type": "node_types", **_counts("nodes", "with_loading_km", "with_integration_km", "with_check_km",
                                                  "with_stage_table")},
))

# -- expressions (H-07, H-08) -----------------------------------------------------------------------------------------
register(Probe(
    name="p_expressions", answers=("H-08",),
    sql="""
        SELECT COUNT(*) AS expressions, SUM(e.I_OWNER_MAP_ATTR IS NOT NULL) AS owned_by_attribute,
               SUM(e.I_OWNER_MAP_PROP IS NOT NULL) AS owned_by_property,
               SUM(e.I_OWNER_MAP_ATTR IS NULL AND e.I_OWNER_MAP_PROP IS NULL) AS without_owner,
               SUM(e.TXT IS NULL OR e.TXT = '') AS empty_text,
               SUM(e.PARSED_TXT IS NULL OR e.PARSED_TXT = '') AS empty_parsed_text,
               SUM(e.I_DIS_TECH_REF IS NOT NULL) AS with_technology_ref,
               SUM(e.I_EX_ON_LS_REF IS NOT NULL) AS with_execute_on_schema_ref,
               SUM(e.EXEC_ON_HINT IS NOT NULL) AS with_execute_on_hint,
               SUM(INSTR(e.TXT, '<%') > 0) AS with_substitution_tag,
               SUM(INSTR(e.TXT, 'odiRef') > 0) AS with_odiref_call,
               SUM(INSTR(e.TXT, '#') > 0) AS with_hash_variable
        FROM SNP_MAP_EXPR e""",
    columns=_counts("expressions", "owned_by_attribute", "owned_by_property", "without_owner", "empty_text",
                    "empty_parsed_text", "with_technology_ref", "with_execute_on_schema_ref", "with_execute_on_hint",
                    "with_substitution_tag", "with_odiref_call", "with_hash_variable"),
))

register(Probe(
    name="p_expression_refs", answers=("H-01",),
    sql="""
        SELECT COUNT(*) AS refs, SUM(x.I_REF_MAP_ATTR IS NOT NULL) AS to_attribute,
               SUM(x.I_REF_MAP_REF IS NOT NULL) AS to_object, SUM(x.I_REF_MAP_COMP IS NOT NULL) AS to_component,
               SUM(x.I_SCOPING_MAP_CP IS NOT NULL) AS with_scoping_point,
               SUM(x.I_REF_MAP_ATTR IS NOT NULL AND NOT EXISTS(
                     SELECT 1 FROM SNP_MAP_ATTR a WHERE a.I_MAP_ATTR = x.I_REF_MAP_ATTR)) AS to_missing_attribute,
               SUM(x.I_REF_MAP_ATTR IS NULL AND x.I_REF_MAP_REF IS NULL AND x.I_REF_MAP_COMP IS NULL) AS to_nothing
        FROM SNP_MAP_EXPR_REF x""",
    columns=_counts("refs", "to_attribute", "to_object", "to_component", "with_scoping_point", "to_missing_attribute",
                    "to_nothing"),
))

register(Probe(
    name="p_expressions_without_refs", answers=("H-07",),
    sql="""
        SELECT COUNT(*) AS attribute_expressions,
               SUM(NOT EXISTS(SELECT 1 FROM SNP_MAP_EXPR_REF x1 WHERE x1.I_OWNER_MAP_EXPR = e.I_MAP_EXPR)) AS without_any_ref,
               SUM(NOT EXISTS(SELECT 1 FROM SNP_MAP_EXPR_REF x2 WHERE x2.I_OWNER_MAP_EXPR = e.I_MAP_EXPR
                              AND x2.I_REF_MAP_ATTR IS NOT NULL)) AS without_attribute_ref
        FROM SNP_MAP_EXPR e WHERE e.I_OWNER_MAP_ATTR IS NOT NULL""",
    columns=_counts("attribute_expressions", "without_any_ref", "without_attribute_ref"),
))

register(Probe(
    name="p_property_expressions", answers=("H-07", "pattern"),
    sql="""
        SELECT t.NAME AS component_type, d.PROP_NAME AS property_name, COUNT(*) AS expressions
        FROM SNP_MAP_EXPR e
        JOIN SNP_MAP_PROP p ON p.I_MAP_PROP = e.I_OWNER_MAP_PROP
        LEFT JOIN SNP_MAP_PROP_DEF d ON d.I_MAP_PROP_DEF = p.I_PROP_DEF
        LEFT JOIN SNP_MAP_COMP c ON c.I_MAP_COMP = p.I_MAP_COMP
        LEFT JOIN SNP_MAP_COMP_TYPE t ON t.I_MAP_COMP_TYPE = c.I_MAP_COMP_TYPE
        GROUP BY t.NAME, d.PROP_NAME""",
    columns={"component_type": "component_types", "property_name": "property_names", "expressions": COUNT},
))

register(Probe(
    name="p_attribute_expressions_by_type", answers=("H-07",),
    sql="""
        SELECT t.NAME AS component_type, cp.DIRECTION AS direction, COUNT(*) AS attributes,
               SUM(EXISTS(SELECT 1 FROM SNP_MAP_EXPR e WHERE e.I_OWNER_MAP_ATTR = a.I_MAP_ATTR)) AS with_expression,
               SUM(a.I_MAP_REF IS NOT NULL) AS with_column_ref
        FROM SNP_MAP_ATTR a
        JOIN SNP_MAP_CP cp ON cp.I_MAP_CP = a.I_OWNER_MAP_CP
        JOIN SNP_MAP_COMP c ON c.I_MAP_COMP = cp.I_OWNER_MAP_COMP
        JOIN SNP_MAP_COMP_TYPE t ON t.I_MAP_COMP_TYPE = c.I_MAP_COMP_TYPE
        GROUP BY t.NAME, cp.DIRECTION""",
    columns={"component_type": "component_types", "direction": "directions",
             **_counts("attributes", "with_expression", "with_column_ref")},
))

# -- logic outside mappings, scenarios, Hive (owner questions) --------------------------------------------------------
register(Probe(
    name="p_procedures_and_kms", answers=("logic-outside-mappings",),
    sql="""
        SELECT r.TRT_TYPE AS procedure_type, COUNT(*) AS objects, SUM(r.IS_SEEDED = '1') AS seeded,
               SUM(EXISTS(SELECT 1 FROM SNP_LINE_TRT l WHERE l.I_TRT = r.I_TRT)) AS with_lines
        FROM SNP_TRT r GROUP BY r.TRT_TYPE""",
    columns={"procedure_type": "procedure_types", **_counts("objects", "seeded", "with_lines")},
))

register(Probe(
    name="p_package_steps", answers=("logic-outside-mappings",),
    sql="""
        SELECT s.STEP_TYPE AS step_type, COUNT(*) AS steps, SUM(s.I_MAPPING IS NOT NULL) AS with_mapping,
               SUM(s.I_TRT IS NOT NULL) AS with_procedure, SUM(s.I_VAR IS NOT NULL) AS with_variable
        FROM SNP_STEP s GROUP BY s.STEP_TYPE""",
    columns={"step_type": "step_types", **_counts("steps", "with_mapping", "with_procedure", "with_variable")},
))

register(Probe(
    name="p_scenarios", answers=("design-versus-scenario",),
    sql="""
        SELECT COUNT(*) AS scenarios, SUM(s.I_MAPPING IS NOT NULL) AS for_mapping,
               SUM(s.I_PACKAGE IS NOT NULL) AS for_package, SUM(s.I_TRT IS NOT NULL) AS for_procedure,
               SUM(s.I_VAR IS NOT NULL) AS for_variable, COUNT(DISTINCT s.I_MAPPING) AS distinct_mappings,
               COUNT(DISTINCT s.I_PACKAGE) AS distinct_packages
        FROM SNP_SCEN s""",
    columns=_counts("scenarios", "for_mapping", "for_package", "for_procedure", "for_variable", "distinct_mappings",
                    "distinct_packages"),
))

register(Probe(
    name="p_hive_columns", answers=("hive-column-identity",),
    sql="""
        SELECT COUNT(*) AS datastore_columns,
               SUM(c.IND_HIVE_PARTITION IS NOT NULL AND c.IND_HIVE_PARTITION <> '0') AS hive_partition_columns,
               SUM(LOWER(c.SOURCE_DT) LIKE 'struct%') AS struct_columns,
               SUM(LOWER(c.SOURCE_DT) LIKE 'array%') AS array_columns,
               SUM(LOWER(c.SOURCE_DT) LIKE 'map%') AS map_columns
        FROM SNP_COL c""",
    columns=_counts("datastore_columns", "hive_partition_columns", "struct_columns", "array_columns", "map_columns"),
))

"""Exact-layer extractors: ODI rows as they are (ADR 0012, 0013, 0017).

Every extractor names its key columns, selects no credential column and is keyset-paged, so a bulk load is
`key > last key` and does not rescan with OFFSET. Registered values are rows of one ODI table (or one join of
its direct reference), unmodified; interpretation lives in `odiapi.exact` and the rule catalog.
"""
from __future__ import annotations

from odiapi.extract.base import Extractor, Param, register

MODELS = register(Extractor(
    name="exact_models",
    title="ODI models",
    description="Models with their code, technology and logical schema (SNP_MODEL).",
    sql="""
        SELECT m.I_MOD AS id, m.COD_MOD AS code, m.GLOBAL_ID AS guid, m.TECH_INT_NAME AS technology,
               m.LSCHEMA_NAME AS logical_schema
        FROM SNP_MODEL m
        WHERE (%(_after)s IS NULL OR m.I_MOD > %(_after)s)
        ORDER BY m.I_MOD""",
    requires={"SNP_MODEL": ["I_MOD", "COD_MOD", "GLOBAL_ID", "TECH_INT_NAME", "LSCHEMA_NAME"]},
    keyset="id",
))

DATASTORES = register(Extractor(
    name="exact_datastores",
    title="ODI datastores",
    description="Datastores with model, name and resource name (SNP_TABLE).",
    sql="""
        SELECT t.I_TABLE AS id, t.I_MOD AS model_id, t.TABLE_NAME AS name, t.RES_NAME AS resource_name,
               t.GLOBAL_ID AS guid
        FROM SNP_TABLE t
        WHERE (%(_after)s IS NULL OR t.I_TABLE > %(_after)s)
        ORDER BY t.I_TABLE""",
    requires={"SNP_TABLE": ["I_TABLE", "I_MOD", "TABLE_NAME", "RES_NAME", "GLOBAL_ID"]},
    keyset="id",
))

COLUMNS = register(Extractor(
    name="exact_columns",
    title="ODI datastore columns",
    description="Columns with their datastore, name and position (SNP_COL).",
    sql="""
        SELECT c.I_COL AS id, c.I_TABLE AS table_id, c.COL_NAME AS name, c.POS AS position, c.GLOBAL_ID AS guid
        FROM SNP_COL c
        WHERE (%(_after)s IS NULL OR c.I_COL > %(_after)s)
        ORDER BY c.I_COL""",
    requires={"SNP_COL": ["I_COL", "I_TABLE", "COL_NAME", "POS", "GLOBAL_ID"]},
    keyset="id",
))

REFERENCES = register(Extractor(
    name="exact_references",
    title="Mapping object references",
    description="Reference rows of mappings (SNP_MAP_REF): numeric id, GUID and qualified name as stored.",
    sql="""
        SELECT r.I_MAP_REF AS id, r.I_OWNER_MAPPING AS mapping_id, r.ADAPTER_INTF_TYPE AS kind,
               r.I_REF_ID AS ref_id, r.REF_GUID AS ref_guid, r.QUALIFIED_NAME AS qualified_name
        FROM SNP_MAP_REF r
        WHERE (%(_after)s IS NULL OR r.I_MAP_REF > %(_after)s)
          AND (%(kind)s IS NULL OR r.ADAPTER_INTF_TYPE = %(kind)s)
        ORDER BY r.I_MAP_REF""",
    params=(Param("kind", str, description="Only references of this adapter interface type, e.g. IDataStore"),),
    requires={"SNP_MAP_REF": ["I_MAP_REF", "I_OWNER_MAPPING", "ADAPTER_INTF_TYPE", "I_REF_ID", "REF_GUID",
                              "QUALIFIED_NAME"]},
    keyset="id",
))

PHYSICAL_NODES = register(Extractor(
    name="exact_physical_nodes",
    title="Physical design nodes",
    description="Physical nodes with the component they implement and their knowledge-module links.",
    sql="""
        SELECT p.I_PHY_NODE AS id, p.I_MAP_COMP AS component_id, p.I_OWNER_DS AS spec_id,
               p.I_PAR_PHY_NODE AS parent_id, p.NODE_TYPE AS node_type, p.I_SRC_COMP_KM AS loading_km,
               p.I_TGT_COMP_KM AS integration_km, p.I_CHECK_KM AS check_km
        FROM SNP_PHY_NODE p
        WHERE (%(_after)s IS NULL OR p.I_PHY_NODE > %(_after)s)
        ORDER BY p.I_PHY_NODE""",
    requires={"SNP_PHY_NODE": ["I_PHY_NODE", "I_MAP_COMP", "I_OWNER_DS", "I_PAR_PHY_NODE", "NODE_TYPE",
                               "I_SRC_COMP_KM", "I_TGT_COMP_KM", "I_CHECK_KM"]},
    keyset="id",
))

CONTEXTS = register(Extractor(
    name="exact_contexts",
    title="Topology contexts",
    description="Contexts (SNP_CONTEXT); the configuration password column is never selected.",
    sql="""
        SELECT c.I_CONTEXT AS id, c.CONTEXT_CODE AS code, c.CONTEXT_NAME AS name, c.DEF_CONT AS is_default,
               c.GLOBAL_ID AS guid
        FROM SNP_CONTEXT c
        WHERE (%(_after)s IS NULL OR c.I_CONTEXT > %(_after)s)
        ORDER BY c.I_CONTEXT""",
    requires={"SNP_CONTEXT": ["I_CONTEXT", "CONTEXT_CODE", "CONTEXT_NAME", "DEF_CONT", "GLOBAL_ID"]},
    keyset="id",
))

LOGICAL_SCHEMAS = register(Extractor(
    name="exact_logical_schemas",
    title="Topology logical schemas",
    description="Logical schemas with their technology (SNP_LSCHEMA, SNP_TECHNO).",
    sql="""
        SELECT l.I_LSCHEMA AS id, l.LSCHEMA_NAME AS name, l.I_TECHNO AS technology_id,
               t.TECH_INT_NAME AS technology, l.GLOBAL_ID AS guid
        FROM SNP_LSCHEMA l
        LEFT JOIN SNP_TECHNO t ON t.I_TECHNO = l.I_TECHNO
        WHERE (%(_after)s IS NULL OR l.I_LSCHEMA > %(_after)s)
        ORDER BY l.I_LSCHEMA""",
    requires={"SNP_LSCHEMA": ["I_LSCHEMA", "LSCHEMA_NAME", "I_TECHNO", "GLOBAL_ID"],
              "SNP_TECHNO": ["I_TECHNO", "TECH_INT_NAME"]},
    keyset="id",
))

PHYSICAL_SCHEMAS = register(Extractor(
    name="exact_physical_schemas",
    title="Topology physical schemas",
    description="Physical schemas with data server, catalog and schema (SNP_PSCHEMA; web-service user and "
                "password columns are never selected).",
    sql="""
        SELECT p.I_PSCHEMA AS id, p.I_CONNECT AS data_server_id, p.CATALOG_NAME AS catalog_name,
               p.SCHEMA_NAME AS schema_name, p.GLOBAL_ID AS guid
        FROM SNP_PSCHEMA p
        WHERE (%(_after)s IS NULL OR p.I_PSCHEMA > %(_after)s)
        ORDER BY p.I_PSCHEMA""",
    requires={"SNP_PSCHEMA": ["I_PSCHEMA", "I_CONNECT", "CATALOG_NAME", "SCHEMA_NAME", "GLOBAL_ID"]},
    keyset="id",
))

DATA_SERVERS = register(Extractor(
    name="exact_data_servers",
    title="Topology data servers",
    description="Data servers by name and technology (SNP_CONNECT); user name, URL and password columns are "
                "never selected.",
    sql="""
        SELECT c.I_CONNECT AS id, c.CON_NAME AS name, c.I_TECHNO AS technology_id,
               t.TECH_INT_NAME AS technology, c.GLOBAL_ID AS guid
        FROM SNP_CONNECT c
        LEFT JOIN SNP_TECHNO t ON t.I_TECHNO = c.I_TECHNO
        WHERE (%(_after)s IS NULL OR c.I_CONNECT > %(_after)s)
        ORDER BY c.I_CONNECT""",
    requires={"SNP_CONNECT": ["I_CONNECT", "CON_NAME", "I_TECHNO", "GLOBAL_ID"],
              "SNP_TECHNO": ["I_TECHNO", "TECH_INT_NAME"]},
    keyset="id",
))

SCHEMA_CONTEXTS = register(Extractor(
    name="exact_schema_contexts",
    title="Logical to physical schema per context",
    description="The physical schema each context selects for each logical schema (SNP_PSCHEMA_CONT).",
    sql="""
        SELECT sc.I_CONTEXT AS context_id, sc.I_LSCHEMA AS logical_schema_id, sc.I_PSCHEMA AS physical_schema_id
        FROM SNP_PSCHEMA_CONT sc
        ORDER BY sc.I_CONTEXT, sc.I_LSCHEMA""",
    requires={"SNP_PSCHEMA_CONT": ["I_CONTEXT", "I_LSCHEMA", "I_PSCHEMA"]},
))

ATTRIBUTES = register(Extractor(
    name="exact_attributes",
    title="Mapping attributes",
    description="Attributes with their component, connector point direction and the column reference they carry.",
    sql="""
        SELECT a.I_MAP_ATTR AS id, a.I_OWNER_MAP_CP AS cp_id, cp.I_OWNER_MAP_COMP AS comp_id,
               cp.DIRECTION AS direction, c.I_OWNER_MAPPING AS mapping_id,
               r.I_REF_ID AS ref_id, r.REF_GUID AS ref_guid, r.QUALIFIED_NAME AS ref_name
        FROM SNP_MAP_ATTR a
        JOIN SNP_MAP_CP cp ON cp.I_MAP_CP = a.I_OWNER_MAP_CP
        JOIN SNP_MAP_COMP c ON c.I_MAP_COMP = cp.I_OWNER_MAP_COMP
        LEFT JOIN SNP_MAP_REF r ON r.I_MAP_REF = a.I_MAP_REF
        WHERE (%(_after)s IS NULL OR a.I_MAP_ATTR > %(_after)s)
        ORDER BY a.I_MAP_ATTR""",
    requires={"SNP_MAP_ATTR": ["I_MAP_ATTR", "I_OWNER_MAP_CP", "I_MAP_REF"],
              "SNP_MAP_CP": ["I_MAP_CP", "I_OWNER_MAP_COMP", "DIRECTION"],
              "SNP_MAP_COMP": ["I_MAP_COMP", "I_OWNER_MAPPING"],
              "SNP_MAP_REF": ["I_MAP_REF", "I_REF_ID", "REF_GUID", "QUALIFIED_NAME"]},
    keyset="id",
))

EXPRESSIONS = register(Extractor(
    name="exact_expressions",
    title="Mapping expressions",
    description="Expressions with their owner (attribute or property); the text itself is not read, only whether "
                "it is empty and whether it is a single reference.",
    sql="""
        SELECT e.I_MAP_EXPR AS id, e.I_OWNER_MAP_ATTR AS attr_id, e.I_OWNER_MAP_PROP AS prop_id,
               CASE WHEN e.PARSED_TXT = '@{R0}' THEN 1 ELSE 0 END AS is_identity,
               CASE WHEN e.TXT IS NULL OR e.TXT = '' THEN 1 ELSE 0 END AS is_empty
        FROM SNP_MAP_EXPR e
        WHERE (%(_after)s IS NULL OR e.I_MAP_EXPR > %(_after)s)
        ORDER BY e.I_MAP_EXPR""",
    requires={"SNP_MAP_EXPR": ["I_MAP_EXPR", "I_OWNER_MAP_ATTR", "I_OWNER_MAP_PROP", "PARSED_TXT", "TXT"]},
    keyset="id",
))

EXPRESSION_REFERENCES = register(Extractor(
    name="exact_expression_references",
    title="Expression references",
    description="What each expression refers to: an attribute, a component or an object (function, variable).",
    sql="""
        SELECT x.I_MAP_EXPR_REF AS id, x.I_OWNER_MAP_EXPR AS expr_id, x.I_REF_MAP_ATTR AS attr_id,
               x.I_REF_MAP_COMP AS comp_ref, x.I_REF_MAP_REF AS object_ref, x.I_SCOPING_MAP_CP AS scoping_cp,
               x.REF_KEY AS ref_key
        FROM SNP_MAP_EXPR_REF x
        WHERE (%(_after)s IS NULL OR x.I_MAP_EXPR_REF > %(_after)s)
        ORDER BY x.I_MAP_EXPR_REF""",
    requires={"SNP_MAP_EXPR_REF": ["I_MAP_EXPR_REF", "I_OWNER_MAP_EXPR", "I_REF_MAP_ATTR", "I_REF_MAP_COMP",
                                   "I_REF_MAP_REF", "I_SCOPING_MAP_CP", "REF_KEY"]},
    keyset="id",
))

PROPERTIES = register(Extractor(
    name="exact_properties",
    title="Component properties",
    description="Properties of components with the name of their definition.",
    sql="""
        SELECT p.I_MAP_PROP AS id, p.I_MAP_COMP AS comp_id, d.PROP_NAME AS name
        FROM SNP_MAP_PROP p
        LEFT JOIN SNP_MAP_PROP_DEF d ON d.I_MAP_PROP_DEF = p.I_PROP_DEF
        WHERE (%(_after)s IS NULL OR p.I_MAP_PROP > %(_after)s)
        ORDER BY p.I_MAP_PROP""",
    requires={"SNP_MAP_PROP": ["I_MAP_PROP", "I_MAP_COMP", "I_PROP_DEF"],
              "SNP_MAP_PROP_DEF": ["I_MAP_PROP_DEF", "PROP_NAME"]},
    keyset="id",
))

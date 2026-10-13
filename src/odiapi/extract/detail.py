"""Extractors that read selected detail for the semantic model (W03). Allowlisted columns only, never SELECT *.

Text columns keep three states apart: `missing` (NULL), `empty` ('') and `present`. Long texts are cut at a bound
and carry their real length, so an oversized text is detected, not silently shortened.
"""
from __future__ import annotations

from odiapi.extract.base import Extractor, register

TEXT_BOUND = 65537     # one more than contracts.LIMITS.max_expression_bytes: an over-limit text is visible

EXPRESSION_TEXT = register(Extractor(
    name="detail_expressions",
    title="Expression texts",
    description="Raw and ODI-parsed expression text with owner and flags; NULL, empty and present are distinct.",
    sql=f"""
        SELECT e.I_MAP_EXPR AS id, e.I_OWNER_MAP_ATTR AS attr_id, e.I_OWNER_MAP_PROP AS prop_id,
               e.I_MAP_CP AS cp_id,
               CASE WHEN e.TXT IS NULL THEN 'missing' WHEN e.TXT = '' THEN 'empty' ELSE 'present' END AS raw_state,
               CHAR_LENGTH(e.TXT) AS text_length, SUBSTRING(e.TXT, 1, {TEXT_BOUND}) AS text,
               CHAR_LENGTH(e.PARSED_TXT) AS parsed_length, SUBSTRING(e.PARSED_TXT, 1, {TEXT_BOUND}) AS parsed_text,
               e.TEXT_ONLY AS text_only, e.HAS_UNPARSED_IDENT AS has_unparsed_ident, e.IS_ACTIVE AS is_active,
               e.IS_PARSED AS is_parsed
        FROM SNP_MAP_EXPR e
        WHERE (%(_after)s IS NULL OR e.I_MAP_EXPR > %(_after)s)
        ORDER BY e.I_MAP_EXPR""",
    requires={"SNP_MAP_EXPR": ["I_MAP_EXPR", "I_OWNER_MAP_ATTR", "I_OWNER_MAP_PROP", "I_MAP_CP", "TXT", "PARSED_TXT",
                               "TEXT_ONLY", "HAS_UNPARSED_IDENT", "IS_ACTIVE", "IS_PARSED"]},
    keyset="id",
))

ATTRIBUTE_TYPES = register(Extractor(
    name="detail_attribute_types",
    title="Attribute types",
    description="Declared data type, precision, scale, length, requiredness and position of mapping attributes.",
    sql="""
        SELECT a.I_MAP_ATTR AS id, a.I_OWNER_MAP_CP AS cp_id, a.NAME AS name, a.INT_DT_QUAL_NAME AS internal_type,
               a.EXT_DT_QUAL_NAME AS external_type, a.SOURCE_DT AS source_type, a.PREC AS precision_text,
               a.SCALE AS scale_text, a.LENGTH AS length_text, a.IS_REQUIRED AS is_required,
               a.ATTR_POS AS position, a.GRP_FUNC AS grouping_function
        FROM SNP_MAP_ATTR a
        WHERE (%(_after)s IS NULL OR a.I_MAP_ATTR > %(_after)s)
        ORDER BY a.I_MAP_ATTR""",
    requires={"SNP_MAP_ATTR": ["I_MAP_ATTR", "I_OWNER_MAP_CP", "NAME", "INT_DT_QUAL_NAME", "EXT_DT_QUAL_NAME",
                               "SOURCE_DT", "PREC", "SCALE", "LENGTH", "IS_REQUIRED", "ATTR_POS", "GRP_FUNC"]},
    keyset="id",
))

CONNECTION_POINTS = register(Extractor(
    name="detail_connection_points",
    title="Connection points",
    description="Ordered connection points (ports) of components with direction and cardinality.",
    sql="""
        SELECT cp.I_MAP_CP AS id, cp.I_OWNER_MAP_COMP AS comp_id, cp.I_PAR_MAP_CP AS parent_cp_id,
               cp.NAME AS name, cp.DIRECTION AS direction, cp.CARDINALITY AS cardinality,
               cp.COMP_SUB_TYPE AS sub_type, cp.CP_ORDER AS cp_order, cp.CP_POS AS cp_pos
        FROM SNP_MAP_CP cp
        WHERE (%(_after)s IS NULL OR cp.I_MAP_CP > %(_after)s)
        ORDER BY cp.I_MAP_CP""",
    requires={"SNP_MAP_CP": ["I_MAP_CP", "I_OWNER_MAP_COMP", "I_PAR_MAP_CP", "NAME", "DIRECTION", "CARDINALITY",
                             "COMP_SUB_TYPE", "CP_ORDER", "CP_POS"]},
    keyset="id",
))

CONNECTION_ENDS = register(Extractor(
    name="detail_connections",
    title="Connections between connection points",
    description="Mapping connections with their start and end connection point.",
    sql="""
        SELECT n.I_MAP_CONN AS id, n.I_OWNER_MAPPING AS mapping_id, n.I_START_MAP_CP AS start_cp_id,
               n.I_END_MAP_CP AS end_cp_id
        FROM SNP_MAP_CONN n
        WHERE (%(_after)s IS NULL OR n.I_MAP_CONN > %(_after)s)
        ORDER BY n.I_MAP_CONN""",
    requires={"SNP_MAP_CONN": ["I_MAP_CONN", "I_OWNER_MAPPING", "I_START_MAP_CP", "I_END_MAP_CP"]},
    keyset="id",
))

PROPERTY_VALUES = register(Extractor(
    name="detail_property_values",
    title="Property values",
    description="Component and attribute property values with the name of their definition; value state kept.",
    sql="""
        SELECT p.I_MAP_PROP AS id, p.I_MAP_COMP AS comp_id, p.I_MAP_CP AS cp_id, p.I_MAP_ATTR AS attr_id,
               p.I_OWNER_MAPPING AS mapping_id, d.PROP_NAME AS definition_name, p.NAME AS name,
               CASE WHEN p.PROP_VALUE IS NULL THEN 'missing' WHEN p.PROP_VALUE = '' THEN 'empty'
                    ELSE 'present' END AS value_state,
               p.PROP_VALUE AS value, p.PROP_TYPE AS prop_type, p.PROP_ORDER AS prop_order, p.IS_HIDDEN AS is_hidden
        FROM SNP_MAP_PROP p
        LEFT JOIN SNP_MAP_PROP_DEF d ON d.I_MAP_PROP_DEF = p.I_PROP_DEF
        WHERE (%(_after)s IS NULL OR p.I_MAP_PROP > %(_after)s)
        ORDER BY p.I_MAP_PROP""",
    requires={"SNP_MAP_PROP": ["I_MAP_PROP", "I_MAP_COMP", "I_MAP_CP", "I_MAP_ATTR", "I_OWNER_MAPPING", "I_PROP_DEF",
                               "NAME", "PROP_VALUE", "PROP_TYPE", "PROP_ORDER", "IS_HIDDEN"],
              "SNP_MAP_PROP_DEF": ["I_MAP_PROP_DEF", "PROP_NAME"]},
    keyset="id",
))

COLUMN_DETAILS = register(Extractor(
    name="detail_columns",
    title="Datastore column details",
    description="Declared type, length, scale, mandatory flag and default of datastore columns.",
    sql="""
        SELECT c.I_COL AS id, c.I_TABLE AS table_id, c.COL_NAME AS name, c.POS AS position,
               c.SOURCE_DT AS source_type, c.LONGC AS length, c.SCALEC AS scale, c.COL_MANDATORY AS mandatory,
               CASE WHEN c.DEF_VALUE IS NULL THEN 'missing' WHEN c.DEF_VALUE = '' THEN 'empty'
                    ELSE 'present' END AS default_state,
               c.DEF_VALUE AS default_value
        FROM SNP_COL c
        WHERE (%(_after)s IS NULL OR c.I_COL > %(_after)s)
        ORDER BY c.I_COL""",
    requires={"SNP_COL": ["I_COL", "I_TABLE", "COL_NAME", "POS", "SOURCE_DT", "LONGC", "SCALEC", "COL_MANDATORY",
                          "DEF_VALUE"]},
    keyset="id",
))

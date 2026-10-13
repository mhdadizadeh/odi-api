"""Extractors that feed lineage: every component and every connection of every mapping, set-based."""
from __future__ import annotations

from odiapi.extract.base import Extractor, register

FLOW_COMPONENTS = register(Extractor(
    name="flow_components",
    title="All mapping components",
    description="Every component of every mapping with its type and the datastore it stands for (lineage input).",
    sql="""
        SELECT c.I_MAP_COMP AS comp_id, c.I_OWNER_MAPPING AS mapping_id, m.NAME AS mapping_name,
               c.NAME AS comp_name, t.NAME AS comp_type, t.IS_STORAGE_COMP AS is_storage,
               r.ADAPTER_INTF_TYPE AS ref_kind, r.I_REF_ID AS ref_id, r.REF_GUID AS ref_guid,
               r.QUALIFIED_NAME AS datastore
        FROM SNP_MAP_COMP c
        JOIN SNP_MAPPING m ON m.I_MAPPING = c.I_OWNER_MAPPING
        JOIN SNP_MAP_COMP_TYPE t ON t.I_MAP_COMP_TYPE = c.I_MAP_COMP_TYPE
        LEFT JOIN SNP_MAP_REF r ON r.I_MAP_REF = c.I_MAP_REF
        WHERE (%(_after)s IS NULL OR c.I_MAP_COMP > %(_after)s)
        ORDER BY c.I_MAP_COMP""",
    requires={
        "SNP_MAP_COMP": ["I_MAP_COMP", "I_OWNER_MAPPING", "NAME", "I_MAP_COMP_TYPE", "I_MAP_REF"],
        "SNP_MAPPING": ["I_MAPPING", "NAME"],
        "SNP_MAP_COMP_TYPE": ["I_MAP_COMP_TYPE", "NAME", "IS_STORAGE_COMP"],
        "SNP_MAP_REF": ["I_MAP_REF", "QUALIFIED_NAME", "ADAPTER_INTF_TYPE", "I_REF_ID", "REF_GUID"],
    },
    keyset="comp_id",
))

FLOW_CONNECTIONS = register(Extractor(
    name="flow_connections",
    title="All mapping connections",
    description="Every connection of every mapping as a pair of components (lineage input).",
    sql="""
        SELECT cn.I_MAP_CONN AS conn_id, cn.I_OWNER_MAPPING AS mapping_id,
               s.I_OWNER_MAP_COMP AS from_comp, e.I_OWNER_MAP_COMP AS to_comp
        FROM SNP_MAP_CONN cn
        JOIN SNP_MAP_CP s ON s.I_MAP_CP = cn.I_START_MAP_CP
        JOIN SNP_MAP_CP e ON e.I_MAP_CP = cn.I_END_MAP_CP
        WHERE (%(_after)s IS NULL OR cn.I_MAP_CONN > %(_after)s)
        ORDER BY cn.I_MAP_CONN""",
    requires={
        "SNP_MAP_CONN": ["I_MAP_CONN", "I_OWNER_MAPPING", "I_START_MAP_CP", "I_END_MAP_CP"],
        "SNP_MAP_CP": ["I_MAP_CP", "I_OWNER_MAP_COMP"],
    },
    keyset="conn_id",
))

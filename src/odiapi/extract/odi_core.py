"""Built-in extractors over the core ODI repository entities (see docs/odi-model.md)."""
from __future__ import annotations

from odiapi.extract.base import Extractor, Param, register

PROJECTS = register(Extractor(
    name="projects",
    title="Projects",
    description="ODI projects.",
    sql="""
        SELECT p.I_PROJECT AS id, p.PROJECT_NAME AS name, p.PROJECT_CODE AS code,
               p.LAST_DATE AS last_changed, p.LAST_USER AS last_user
        FROM SNP_PROJECT p
        ORDER BY p.PROJECT_NAME, p.I_PROJECT""",
    requires={"SNP_PROJECT": ["I_PROJECT", "PROJECT_NAME", "PROJECT_CODE", "LAST_DATE", "LAST_USER"]},
))

MAPPINGS = register(Extractor(
    name="mappings",
    title="Mappings",
    description="Mappings with their project and folder, optionally filtered.",
    sql="""
        SELECT m.I_MAPPING AS id, m.NAME AS name, m.IS_REUSABLE AS is_reusable,
               f.I_PROJECT AS project_id, p.PROJECT_NAME AS project,
               m.I_FOLDER AS folder_id, f.FOLDER_NAME AS folder,
               m.LAST_DATE AS last_changed, m.LAST_USER AS last_user
        FROM SNP_MAPPING m
        LEFT JOIN SNP_FOLDER f ON f.I_FOLDER = m.I_FOLDER
        LEFT JOIN SNP_PROJECT p ON p.I_PROJECT = f.I_PROJECT
        WHERE (%(project_id)s IS NULL OR f.I_PROJECT = %(project_id)s)
          AND (%(folder_id)s IS NULL OR m.I_FOLDER = %(folder_id)s)
          AND (%(name_like)s IS NULL OR m.NAME LIKE %(name_like)s)
        ORDER BY m.NAME, m.I_MAPPING""",
    params=(
        Param("project_id", int, description="Only mappings of this project"),
        Param("folder_id", int, description="Only mappings of this folder"),
        Param("name_like", str, description="SQL LIKE pattern on the mapping name, e.g. LOAD_%"),
    ),
    requires={
        "SNP_MAPPING": ["I_MAPPING", "NAME", "IS_REUSABLE", "I_FOLDER", "LAST_DATE", "LAST_USER"],
        "SNP_PROJECT": ["I_PROJECT", "PROJECT_NAME"],
        "SNP_FOLDER": ["I_FOLDER", "FOLDER_NAME", "I_PROJECT"],
    },
))

MAPPING_COMPONENTS = register(Extractor(
    name="mapping_components",
    title="Components of a mapping",
    description="Components of one mapping with type, the datastore they stand for, and connector point counts.",
    sql="""
        SELECT c.I_MAP_COMP AS id, c.NAME AS name, t.NAME AS type, t.IS_STORAGE_COMP AS is_storage,
               r.QUALIFIED_NAME AS datastore, c.I_MAP_REF AS ref_id,
               (SELECT COUNT(*) FROM SNP_MAP_CP cp
                 WHERE cp.I_OWNER_MAP_COMP = c.I_MAP_COMP AND cp.DIRECTION = 'I') AS input_points,
               (SELECT COUNT(*) FROM SNP_MAP_CP cp
                 WHERE cp.I_OWNER_MAP_COMP = c.I_MAP_COMP AND cp.DIRECTION = 'O') AS output_points
        FROM SNP_MAP_COMP c
        JOIN SNP_MAP_COMP_TYPE t ON t.I_MAP_COMP_TYPE = c.I_MAP_COMP_TYPE
        LEFT JOIN SNP_MAP_REF r ON r.I_MAP_REF = c.I_MAP_REF
        WHERE c.I_OWNER_MAPPING = %(mapping_id)s
        ORDER BY c.I_MAP_COMP""",
    params=(Param("mapping_id", int, required=True, description="Mapping id"),),
    requires={
        "SNP_MAP_COMP": ["I_MAP_COMP", "NAME", "I_MAP_COMP_TYPE", "I_MAP_REF", "I_OWNER_MAPPING"],
        "SNP_MAP_COMP_TYPE": ["I_MAP_COMP_TYPE", "NAME", "IS_STORAGE_COMP"],
        "SNP_MAP_REF": ["I_MAP_REF", "QUALIFIED_NAME"],
        "SNP_MAP_CP": ["I_OWNER_MAP_COMP", "DIRECTION"],
    },
))

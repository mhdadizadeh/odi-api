"""Extractors for registered workflows and code artifacts (W09). Allowlisted columns, structure only.

Text bodies, default values and credential-capable columns are never selected here; body availability is a
separate, later step. Foreign keys are read as they are stored: whether a target exists is decided by the model.
"""
from __future__ import annotations

from odiapi.extract.base import Extractor, register

PROJECTS = register(Extractor(
    name="workflow_projects",
    title="ODI projects",
    description="Projects (SNP_PROJECT).",
    sql="""
        SELECT p.I_PROJECT AS id, p.PROJECT_NAME AS name, p.PROJECT_CODE AS code, p.GLOBAL_ID AS guid
        FROM SNP_PROJECT p
        WHERE (%(_after)s IS NULL OR p.I_PROJECT > %(_after)s)
        ORDER BY p.I_PROJECT""",
    requires={"SNP_PROJECT": ["I_PROJECT", "PROJECT_NAME", "PROJECT_CODE", "GLOBAL_ID"]},
    keyset="id",
))

FOLDERS = register(Extractor(
    name="workflow_folders",
    title="ODI folders",
    description="Folders with their parent and project (SNP_FOLDER).",
    sql="""
        SELECT f.I_FOLDER AS id, f.FOLDER_NAME AS name, f.PAR_I_FOLDER AS parent_id, f.I_PROJECT AS project_id,
               f.GLOBAL_ID AS guid
        FROM SNP_FOLDER f
        WHERE (%(_after)s IS NULL OR f.I_FOLDER > %(_after)s)
        ORDER BY f.I_FOLDER""",
    requires={"SNP_FOLDER": ["I_FOLDER", "FOLDER_NAME", "PAR_I_FOLDER", "I_PROJECT", "GLOBAL_ID"]},
    keyset="id",
))

PACKAGES = register(Extractor(
    name="workflow_packages",
    title="ODI packages",
    description="Packages with their folder (SNP_PACKAGE).",
    sql="""
        SELECT k.I_PACKAGE AS id, k.PACK_NAME AS name, k.I_FOLDER AS folder_id, k.GLOBAL_ID AS guid
        FROM SNP_PACKAGE k
        WHERE (%(_after)s IS NULL OR k.I_PACKAGE > %(_after)s)
        ORDER BY k.I_PACKAGE""",
    requires={"SNP_PACKAGE": ["I_PACKAGE", "PACK_NAME", "I_FOLDER", "GLOBAL_ID"]},
    keyset="id",
))

STEPS = register(Extractor(
    name="workflow_steps",
    title="Package steps",
    description="Steps with raw type, ordering, success/failure successors, retry settings and the foreign keys they invoke; the variable value text is not read.",
    sql="""
        SELECT s.I_STEP AS id, s.I_PACKAGE AS package_id, s.STEP_NAME AS name, s.NNO AS position,
               s.STEP_TYPE AS raw_type, s.I_MAPPING AS mapping_id, s.I_TRT AS procedure_id, s.I_VAR AS variable_id,
               s.I_POP AS interface_id, s.I_MOD AS model_id, s.OK_NEXT_STEP AS ok_next_step,
               s.KO_NEXT_STEP AS ko_next_step, s.OK_EXIT AS ok_exit, s.KO_EXIT AS ko_exit,
               s.KO_RETRY AS retry_count, s.KO_RETRY_INTERV AS retry_interval, s.VAR_OP AS variable_operation,
               s.CONTEXT_CODE AS context_code, s.GLOBAL_ID AS guid
        FROM SNP_STEP s
        WHERE (%(_after)s IS NULL OR s.I_STEP > %(_after)s)
        ORDER BY s.I_STEP""",
    requires={"SNP_STEP": ["I_STEP", "I_PACKAGE", "STEP_NAME", "NNO", "STEP_TYPE", "I_MAPPING", "I_TRT", "I_VAR", "I_POP", "I_MOD", "OK_NEXT_STEP", "KO_NEXT_STEP", "OK_EXIT", "KO_EXIT", "KO_RETRY", "KO_RETRY_INTERV", "VAR_OP", "CONTEXT_CODE", "GLOBAL_ID"]},
    keyset="id",
))

VARIABLES = register(Extractor(
    name="workflow_variables",
    title="ODI variables",
    description="Variables with type and storage flag; whether a refresh query exists is a state, its text is not read.",
    sql="""
        SELECT v.I_VAR AS id, v.VAR_NAME AS name, v.I_PROJECT AS project_id, v.VAR_TYPE AS var_type,
               v.VAR_DATATYPE AS datatype, v.IND_STORE AS store_flag,
               CASE WHEN v.VAR_TXT IS NULL THEN 'missing' WHEN v.VAR_TXT = '' THEN 'empty'
                    ELSE 'present' END AS refresh_state, v.GLOBAL_ID AS guid
        FROM SNP_VAR v
        WHERE (%(_after)s IS NULL OR v.I_VAR > %(_after)s)
        ORDER BY v.I_VAR""",
    requires={"SNP_VAR": ["I_VAR", "VAR_NAME", "I_PROJECT", "VAR_TYPE", "VAR_DATATYPE", "IND_STORE", "VAR_TXT", "GLOBAL_ID"]},
    keyset="id",
))

FUNCTIONS = register(Extractor(
    name="workflow_functions",
    title="User functions",
    description="User functions (SNP_UFUNC); bodies are not read.",
    sql="""
        SELECT u.I_UFUNC AS id, u.UFUNC_NAME AS name, u.I_PROJECT AS project_id, u.GROUP_NAME AS group_name,
               u.GLOBAL_ID AS guid
        FROM SNP_UFUNC u
        WHERE (%(_after)s IS NULL OR u.I_UFUNC > %(_after)s)
        ORDER BY u.I_UFUNC""",
    requires={"SNP_UFUNC": ["I_UFUNC", "UFUNC_NAME", "I_PROJECT", "GROUP_NAME", "GLOBAL_ID"]},
    keyset="id",
))

FUNCTION_IMPLS = register(Extractor(
    name="workflow_function_impls",
    title="User function implementations",
    description="Implementation rows of user functions (links only).",
    sql="""
        SELECT i.I_UFUNC_IMPL AS id, i.I_UFUNC AS function_id, i.GLOBAL_ID AS guid
        FROM SNP_UFUNC_IMPL i
        WHERE (%(_after)s IS NULL OR i.I_UFUNC_IMPL > %(_after)s)
        ORDER BY i.I_UFUNC_IMPL""",
    requires={"SNP_UFUNC_IMPL": ["I_UFUNC_IMPL", "I_UFUNC", "GLOBAL_ID"]},
    keyset="id",
))

PROCEDURES = register(Extractor(
    name="workflow_procedures",
    title="Procedures and knowledge modules",
    description="Procedures and knowledge modules by raw type (SNP_TRT).",
    sql="""
        SELECT t.I_TRT AS id, t.TRT_NAME AS name, t.TRT_TYPE AS raw_type, t.I_FOLDER AS folder_id,
               t.I_PROJECT AS project_id, t.GLOBAL_ID AS guid
        FROM SNP_TRT t
        WHERE (%(_after)s IS NULL OR t.I_TRT > %(_after)s)
        ORDER BY t.I_TRT""",
    requires={"SNP_TRT": ["I_TRT", "TRT_NAME", "TRT_TYPE", "I_FOLDER", "I_PROJECT", "GLOBAL_ID"]},
    keyset="id",
))

SCENARIOS = register(Extractor(
    name="workflow_scenarios",
    title="Scenarios",
    description="Generated scenarios with their source object keys (SNP_SCEN).",
    sql="""
        SELECT s.SCEN_NO AS id, s.SCEN_NAME AS name, s.SCEN_VERSION AS version, s.I_PACKAGE AS package_id,
               s.I_MAPPING AS mapping_id, s.I_TRT AS procedure_id, s.I_VAR AS variable_id, s.GLOBAL_ID AS guid
        FROM SNP_SCEN s
        WHERE (%(_after)s IS NULL OR s.SCEN_NO > %(_after)s)
        ORDER BY s.SCEN_NO""",
    requires={"SNP_SCEN": ["SCEN_NO", "SCEN_NAME", "SCEN_VERSION", "I_PACKAGE", "I_MAPPING", "I_TRT", "I_VAR", "GLOBAL_ID"]},
    keyset="id",
))

LOAD_PLANS = register(Extractor(
    name="workflow_load_plans",
    title="Load plans",
    description="Load plans (SNP_LOAD_PLAN).",
    sql="""
        SELECT l.I_LOAD_PLAN AS id, l.LOAD_PLAN_NAME AS name, l.GLOBAL_ID AS guid
        FROM SNP_LOAD_PLAN l
        WHERE (%(_after)s IS NULL OR l.I_LOAD_PLAN > %(_after)s)
        ORDER BY l.I_LOAD_PLAN""",
    requires={"SNP_LOAD_PLAN": ["I_LOAD_PLAN", "LOAD_PLAN_NAME", "GLOBAL_ID"]},
    keyset="id",
))

LOAD_PLAN_STEPS = register(Extractor(
    name="workflow_load_plan_steps",
    title="Load plan steps",
    description="Load plan steps with parent, raw type, order and the scenario they name; variable values are not read.",
    sql="""
        SELECT p.I_LP_STEP AS id, p.I_LOAD_PLAN AS load_plan_id, p.PAR_I_LP_STEP AS parent_id,
               p.LP_STEP_NAME AS name, p.LP_STEP_TYPE AS raw_type, p.STEP_ORDER AS position,
               p.IND_ENABLED AS enabled, p.RESTART_TYPE AS restart_type, p.SCEN_NAME AS scenario_name,
               p.SCEN_VERSION AS scenario_version, p.GLOBAL_ID AS guid
        FROM SNP_LP_STEP p
        WHERE (%(_after)s IS NULL OR p.I_LP_STEP > %(_after)s)
        ORDER BY p.I_LP_STEP""",
    requires={"SNP_LP_STEP": ["I_LP_STEP", "I_LOAD_PLAN", "PAR_I_LP_STEP", "LP_STEP_NAME", "LP_STEP_TYPE", "STEP_ORDER", "IND_ENABLED", "RESTART_TYPE", "SCEN_NAME", "SCEN_VERSION", "GLOBAL_ID"]},
    keyset="id",
))


MAPPINGS = register(Extractor(
    name="workflow_mappings",
    title="Mappings",
    description="Mappings with their folder and project keys and the reusable flag state (SNP_MAPPING).",
    sql="""
        SELECT m.I_MAPPING AS id, m.NAME AS name, m.I_FOLDER AS folder_id, m.I_PROJECT AS project_id,
               m.IS_REUSABLE AS reusable, m.GLOBAL_ID AS guid
        FROM SNP_MAPPING m
        WHERE (%(_after)s IS NULL OR m.I_MAPPING > %(_after)s)
        ORDER BY m.I_MAPPING""",
    requires={"SNP_MAPPING": ["I_MAPPING", "NAME", "I_FOLDER", "I_PROJECT", "IS_REUSABLE", "GLOBAL_ID"]},
    keyset="id",
))

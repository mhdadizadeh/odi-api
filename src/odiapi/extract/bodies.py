"""Body availability extractors (W09e, ADR 0034): states and lengths only.

Never selected: any text, any column that holds key material (ENC_KEY, ENC_KEY_VECT) and any default or value
column. Text length is computed on the server so no body crosses the connection. Which object references which
text table is not declared by ODI, so references are read as stored (id columns) and looked up in every text table.
"""
from __future__ import annotations

from odiapi.extract.base import Extractor, register


def _state(column: str) -> str:
    return (f"CASE WHEN {column} IS NULL THEN 'missing' WHEN {column} = '' THEN 'empty' ELSE 'present' END")


BODY_HEADER = register(Extractor(
    name="body_text_header", title="Text header states",
    description="State and length of each text in SNP_TXT_HEADER; the encryption flag is a state only, never a key.",
    sql=f"""
        SELECT h.I_TXT AS id, {_state('h.FULL_TEXT')} AS state, CHAR_LENGTH(h.FULL_TEXT) AS length,
               {_state('h.ENC')} AS enc_state
        FROM SNP_TXT_HEADER h
        WHERE (%(_after)s IS NULL OR h.I_TXT > %(_after)s)
        ORDER BY h.I_TXT""",
    requires={"SNP_TXT_HEADER": ["I_TXT", "FULL_TEXT", "ENC"]}, keyset="id"))

BODY_MTXT = register(Extractor(
    name="body_mtxt", title="Text states (SNP_MTXT)",
    description="State and length of each text in SNP_MTXT; the encryption flag is a state only, never a key.",
    sql=f"""
        SELECT m.I_TXT AS id, {_state('m.FULL_TXT')} AS state, CHAR_LENGTH(m.FULL_TXT) AS length,
               {_state('m.ENC')} AS enc_state
        FROM SNP_MTXT m
        WHERE (%(_after)s IS NULL OR m.I_TXT > %(_after)s)
        ORDER BY m.I_TXT""",
    requires={"SNP_MTXT": ["I_TXT", "FULL_TXT", "ENC"]}, keyset="id"))

BODY_EXP = register(Extractor(
    name="body_exp_text", title="Text states (SNP_EXP_TXT_HEADER)",
    description="State and length of each text in SNP_EXP_TXT_HEADER.",
    sql=f"""
        SELECT e.I_TXT AS id, {_state('e.FULL_TXT')} AS state, CHAR_LENGTH(e.FULL_TXT) AS length
        FROM SNP_EXP_TXT_HEADER e
        WHERE (%(_after)s IS NULL OR e.I_TXT > %(_after)s)
        ORDER BY e.I_TXT""",
    requires={"SNP_EXP_TXT_HEADER": ["I_TXT", "FULL_TXT"]}, keyset="id"))

REF_PROCEDURES = register(Extractor(
    name="body_ref_procedures", title="Text references of procedures and knowledge modules",
    description="Text ids stored on SNP_TRT (ids only).",
    sql="""
        SELECT t.I_TRT AS id, t.I_TXT_TRT_TXT AS body_txt_id, t.I_TXT_DEL_TXT AS delegate_txt_id
        FROM SNP_TRT t
        WHERE (%(_after)s IS NULL OR t.I_TRT > %(_after)s)
        ORDER BY t.I_TRT""",
    requires={"SNP_TRT": ["I_TRT", "I_TXT_TRT_TXT", "I_TXT_DEL_TXT"]}, keyset="id"))

REF_IMPLS = register(Extractor(
    name="body_ref_function_impls", title="Text references of function implementations",
    description="Text ids stored on SNP_UFUNC_IMPL (ids only).",
    sql="""
        SELECT i.I_UFUNC_IMPL AS id, i.I_TXT_IMPL AS body_txt_id
        FROM SNP_UFUNC_IMPL i
        WHERE (%(_after)s IS NULL OR i.I_UFUNC_IMPL > %(_after)s)
        ORDER BY i.I_UFUNC_IMPL""",
    requires={"SNP_UFUNC_IMPL": ["I_UFUNC_IMPL", "I_TXT_IMPL"]}, keyset="id"))

REF_FUNCTIONS = register(Extractor(
    name="body_ref_functions", title="Text references of user functions",
    description="Definition text id stored on SNP_UFUNC (ids only).",
    sql="""
        SELECT u.I_UFUNC AS id, u.I_TXT_DEF AS body_txt_id
        FROM SNP_UFUNC u
        WHERE (%(_after)s IS NULL OR u.I_UFUNC > %(_after)s)
        ORDER BY u.I_UFUNC""",
    requires={"SNP_UFUNC": ["I_UFUNC", "I_TXT_DEF"]}, keyset="id"))

REF_VARIABLES = register(Extractor(
    name="body_ref_variables", title="Text references of variables",
    description="Text ids stored on SNP_VAR (ids only); the meaning of each column is not interpreted.",
    sql="""
        SELECT v.I_VAR AS id, v.I_TXT_VAR_IN AS in_txt_id, v.I_TXT_VAR AS var_txt_id,
               v.I_TXT_VAR_VAL_TXT AS value_txt_id
        FROM SNP_VAR v
        WHERE (%(_after)s IS NULL OR v.I_VAR > %(_after)s)
        ORDER BY v.I_VAR""",
    requires={"SNP_VAR": ["I_VAR", "I_TXT_VAR_IN", "I_TXT_VAR", "I_TXT_VAR_VAL_TXT"]}, keyset="id"))

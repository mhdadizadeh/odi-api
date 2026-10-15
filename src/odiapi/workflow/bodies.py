"""Availability of code bodies (ADR 0034): states only, no text, no ordering, no decryption.

The saved structure has one row per text id in every text table (primary key I_TXT), so there are no chunks to
order or to find missing; a text id found in more than one text table is reported as ambiguous, never merged.
An encryption flag that is set is reported as `encryption_indicated`: whether the text is encrypted is not decided.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from odiapi.contracts import Reason

TEXT_TABLES = (("body_header", "header"), ("body_mtxt", "mtxt"), ("body_exp", "exp"))
REFERENCES = {   # kind -> (dataset, ((role, column), ...))
    "procedure": ("body_ref_procedures", (("body", "body_txt_id"), ("delegate", "delegate_txt_id"))),
    "function_impl": ("body_ref_function_impls", (("body", "body_txt_id"),)),
    "function": ("body_ref_functions", (("definition", "body_txt_id"),)),
    "variable": ("body_ref_variables", (("in", "in_txt_id"), ("var", "var_txt_id"), ("value", "value_txt_id"))),
}
_ORDER = ["absent", "encryption_indicated", "ambiguous_location", "missing", "empty", "present"]   # worst first


def _worst(states: list[str]) -> str:
    return min(states, key=_ORDER.index) if states else "no_reference"


def body_status(detail: dict[str, Any], missing: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """{"objects": {(kind, id): {...}}, "counts": {kind: {state: n}}} or None when the datasets were not collected."""
    missing = missing or {}
    needed = [d for d, _ in TEXT_TABLES]
    if any(d not in detail or d in missing for d in needed):
        return None
    texts: dict[int, dict[str, dict[str, Any]]] = {}
    for dataset, label in TEXT_TABLES:
        for row in detail[dataset]:
            texts.setdefault(int(row["id"]), {})[label] = row
    objects: dict[tuple[str, int], dict[str, Any]] = {}
    counts: dict[str, Counter] = {}
    for kind, (dataset, roles) in REFERENCES.items():
        if dataset not in detail or dataset in missing:
            continue
        counts[kind] = Counter()
        for row in detail[dataset]:
            parts, states, reasons = [], [], set()
            for role, column in roles:
                ref = row.get(column)
                if ref is None or str(ref).strip() == "":
                    continue
                found = texts.get(int(ref), {})
                if not found:
                    state = "absent"
                    reasons.add(Reason.BODY_UNAVAILABLE.value)
                elif len(found) > 1:
                    state = "ambiguous_location"
                    reasons.add(Reason.CHUNK_DUPLICATE.value)
                else:
                    (label, text), = found.items()
                    state = str(text["state"])
                    if str(text.get("enc_state")) == "set":
                        state = "encryption_indicated"
                        reasons.add(Reason.BODY_ENCRYPTION_UNKNOWN.value)
                parts.append({"role": role, "txt_id": int(ref), "state": state, "tables": sorted(found)})
                states.append(state)
            summary = _worst(states)
            objects[(kind, int(row["id"]))] = {"state": summary, "references": parts, "reasons": sorted(reasons)}
            counts[kind][summary] += 1
    return {"objects": objects, "counts": {k: dict(sorted(v.items())) for k, v in counts.items()}}

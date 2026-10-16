"""Validation answers: the results of the on-host checks, as counts and fixed words only (ADR 0041).

The owner fills a text file with `key = value` lines. Only keys of this table are accepted and a value is either a
whole number or one word of a fixed list, so no name, expression or sentence can travel back. A line that does not
fit is reported by its number only, never by its content.
"""
from __future__ import annotations

import re
from typing import Any

MAX_BYTES = 20_000
MAX_NUMBER = 10_000_000
VERDICT = ("pass", "fail", "unknown")
MATCH = ("matched", "not_matched", "unknown")
# Why a check failed or differs: a fixed list, never a sentence (ADR 0041).
REASONS = ("order_differs", "name_incomplete", "value_differs", "missing_in_odiapi", "missing_in_studio",
           "unreadable", "too_slow", "not_applicable", "other")

# key -> (kind, check id, what to record)
ITEMS: dict[str, tuple[str, str, str]] = {
    "p01_flagged": ("count", "P-01", "objects in state 'encryption indicated' (Artifacts page)"),
    "p01_readable_in_studio": ("count", "P-01", "of three opened in ODI Studio, how many bodies are readable"),
    "p02_sorter": ("match", "P-02", "SORTER property names matched to an ODI documentation entry"),
    "p02_set": ("match", "P-02", "SET property names matched to an ODI documentation entry"),
    "p02_pivot": ("match", "P-02", "PIVOT property names matched to an ODI documentation entry"),
    "p02_unpivot": ("match", "P-02", "UNPIVOT property names matched to an ODI documentation entry"),
    "p02_subqueryfilter": ("match", "P-02", "SUBQUERYFILTER property names matched to an ODI documentation entry"),
    "p03_long_body_complete": ("verdict", "P-03", "one long procedure body compared with Studio is complete"),
    "p04_first_snapshot_seconds": ("count", "P-04", "seconds from stage start to the first snapshot"),
    "p04_peak_memory_mb": ("count", "P-04", "peak memory in MB (return bundle, lineage_build)"),
    "p04_open_large_mapping_seconds": ("count", "P-04", "seconds to open one large mapping by hand"),
    "p04_quality_page_seconds": ("count", "P-04", "seconds to open the Quality page by hand"),
    "b_operators_pass": ("count", "P-05", "operators: expressions that match Studio"),
    "b_operators_fail": ("count", "P-05", "operators: expressions that differ"),
    "b_binding_pass": ("count", "P-05", "binding: expressions whose placeholders match"),
    "b_binding_fail": ("count", "P-05", "binding: expressions that differ"),
    "b_components_pass": ("count", "P-05", "components compared with the same input and predicate order"),
    "b_components_fail": ("count", "P-05", "components that differ"),
    "b_context_pass": ("count", "P-05", "datastores whose physical schema in two contexts equals Topology"),
    "b_context_fail": ("count", "P-05", "datastores that differ"),
    "b_workflow_pass": ("count", "P-05", "packages whose step order and successors match"),
    "b_workflow_fail": ("count", "P-05", "packages that differ"),
    "a_collapsed_view_usable": ("verdict", "P-06", "Atlas, Structure lens: the whole repository opens collapsed and is readable"),
    "a_structure_matches_studio": ("verdict", "P-06", "one project's folder tree equals ODI Studio"),
    "a_workflow_matches_studio": ("verdict", "P-06", "one package and one load plan equal ODI Studio"),
    "a_dataflow_links_checked": ("count", "P-06", "Dataflow lens: links compared with Studio"),
    "a_dataflow_links_correct": ("count", "P-06", "of those, links that are real dependencies"),
    "a_open_largest_folder_seconds": ("count", "P-06", "seconds to open the folder with most children"),
}
_BASE = ITEMS
ITEMS = {}
for _key, _item in _BASE.items():
    ITEMS[_key] = _item
    if _item[0] in ("verdict", "match") or _key.endswith("_fail"):      # a reason can accompany every failure
        ITEMS[_key + "_reason"] = ("reason", _item[1], "why it failed or differs (" + ", ".join(REASONS) + ")")
LINE = re.compile(r"^\s*([a-z0-9_]+)\s*=\s*([A-Za-z0-9_]*)\s*(?:#.*)?$")


def parse(text: str) -> dict[str, Any]:
    """Accepted answers by key, the keys left unanswered and the numbers of the lines that were refused."""
    answers: dict[str, Any] = {}
    rejected: list[int] = []
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        match = LINE.match(raw)
        if not match or match.group(1) not in ITEMS or match.group(1) in answers:
            rejected.append(number)
            continue
        key, value = match.groups()
        kind = ITEMS[key][0]
        if value == "":
            continue                                   # an empty value means "not answered yet"
        if kind == "count" and value.isdigit() and int(value) <= MAX_NUMBER:
            answers[key] = int(value)
        elif (kind == "verdict" and value in VERDICT or kind == "match" and value in MATCH
              or kind == "reason" and value in REASONS):
            answers[key] = value
        else:
            rejected.append(number)
    return {"format": 1, "answers": answers, "unanswered": sorted(set(ITEMS) - set(answers)),
            "rejected_lines": rejected}


def template() -> str:
    lines = ["# odiapi validation answers. Fill in numbers or the listed words only; leave a value empty if not answered.",
             "# Nothing else is accepted: no names, no text. Results stay on the host until the cycle builds the return file.",
             "# count = whole number; verdict = pass | fail | unknown; match = matched | not_matched | unknown",
             "# reason = " + " | ".join(REASONS), ""]
    check = ""
    for key, (kind, ident, what) in ITEMS.items():
        if ident != check:
            lines += [f"# --- {ident} ---"]
            check = ident
        lines.append(f"# {what} ({kind})")
        lines.append(f"{key} =")
    return "\n".join(lines) + "\n"


def convert(source: str) -> dict[str, Any]:
    if len(source.encode("utf-8", "replace")) > MAX_BYTES:
        return {"format": 1, "answers": {}, "unanswered": sorted(ITEMS), "rejected_lines": [0]}
    return parse(source)

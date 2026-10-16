"""Measurements that need code and not only one aggregate SELECT (ADR 0015).

They read content on production (expression text, mapping rows, the account's grants) and return only counts,
flags, vocabulary words and version texts: ODI version, how many expressions each SQL dialect can parse, time
and memory of a full lineage build, and what the database account is allowed to do.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Mapping
from typing import Any

import sqlglot

from odiapi import extract, journal
from odiapi.catalog.check import check_requirements
from odiapi.catalog.sensitive import CREDENTIAL_COLUMNS
from odiapi.contracts import Dimension, Reason, State
from odiapi.feedback.values import Count, Flag, SystemText, Tokenizer, Word
from odiapi.feedback.vocabulary import Vocabularies
from odiapi.derive import derive_with_indexes
from odiapi.lineage.projection import project_tables

FIELDS = frozenset({
    "measurements", "repository_version", "work_repository", "master_repository", "unexpected_format",
    "expression_parsing", "expressions_total", "expressions_sampled", "sampling_stride", "distinct_texts",
    "stopped_by_time_limit", "dialect", "parsed", "parsed_by_every_dialect", "parsed_by_no_dialect", "dialects",
    "lineage_build", "component_rows", "connection_rows", "mappings", "tables", "unresolved_tables", "edges",
    "name_only_edges", "opaque_edges", "peak_memory_before_kb", "peak_memory_after_kb",
    "derivation", "attribute_edges", "column_edges", "direct_edges", "indirect_edges", "unresolved_source_columns",
    "target_columns_complete", "target_columns_partial", "target_columns_opaque", "components", "components_opaque",
    "mappings_role_unknown", "mappings_with_several_targets", "dangling_attribute_references", "unresolved_leaves",
    "empty_expressions", "component_references", "object_references", "property_expressions_without_component",
    "pass_through_with_attributes", "attribute_cycles", "conditions_without_target_role",
    "account", "global_privileges", "schema_privileges", "table_grants", "column_grants", "only_select",
    "credential_columns_readable", "status", "milliseconds",
    "semantic_model", "snapshot_rows", "optional_datasets_missing", "consistent_read", "expressions_total",
    "expressions_present", "expressions_empty", "expressions_missing", "expressions_with_tree",
    "expressions_without_tree", "expressions_binding_known", "expressions_binding_partial",
    "expressions_binding_unknown", "expression_reasons", "operations_total", "operations_semantic_known",
    "operations_semantic_partial", "operations_semantic_unknown", "operations_semantic_unsupported",
    "operation_reasons", "workflow_steps", "workflow_steps_interpreted", "workflow_steps_opaque", "scenarios",
    "load_plans", "procedures", "functions", "contexts", "physical_bound", "physical_unbound",
    "physical_merges", "default_context_known", "bodies_referenced", "bodies_present", "bodies_empty",
    "bodies_missing", "bodies_absent", "bodies_encryption_indicated", "bodies_ambiguous", "bodies_unreferenced",
    "linked_mapping_pairs", "shared_datasets",
    "atlas_structure", "projects", "folders", "root_folders", "nested_folders",
    "folders_without_project", "folders_with_missing_parent", "items_without_container",
    "max_children_in_container", "atlas_workflow", "packages_with_steps", "packages_without_steps",
    "max_steps_per_package", "success_links", "failure_links", "load_plan_steps",
    "load_plans_with_steps", "load_plans_without_steps", "max_steps_per_load_plan", "load_plan_root_steps",
    "load_plan_missing_parents", "load_plan_scenarios_resolved", "load_plan_scenarios_unresolved",
}) | frozenset(r.value for r in Reason)

DIALECTS = ("hive", "oracle", "mysql", "trino")
SAMPLE_TARGET = 50_000
PAGE = 2_000
TIME_LIMIT_S = 180
_VERSION = re.compile(r"^[0-9][0-9A-Za-z._-]{0,30}$")
_ODI_PLACEHOLDER = re.compile(r"[@#]\{R\d+\}")
_ODI_TAG = re.compile(r"<[%?@$].*?[%?@$]>", re.S)
_ODI_VARIABLE = re.compile(r"(?<![\w:])[#:][A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?")
_HARMLESS = {"SELECT", "USAGE"}
_PRIVILEGE_COLUMNS = {   # table of information_schema -> (table name column, column name column)
    "USER_PRIVILEGES": ("NULL", "NULL"), "SCHEMA_PRIVILEGES": ("NULL", "NULL"),
    "TABLE_PRIVILEGES": ("p.TABLE_NAME", "NULL"), "COLUMN_PRIVILEGES": ("p.TABLE_NAME", "p.COLUMN_NAME"),
}


def _timed(section: dict[str, Any], started: float) -> dict[str, Any]:
    section["milliseconds"] = Count(int((time.monotonic() - started) * 1000))
    return section


def _guarded(function, *args: Any) -> dict[str, Any]:
    """A measurement that fails reports only that it failed; the others still run."""
    started = time.monotonic()
    try:
        section = function(*args)
        section.setdefault("status", Word("status", "ok"))
    except Exception as err:  # noqa: BLE001 - the message may quote content: it goes to the local journal only
        journal.record(f"measure {function.__name__}", err)
        section = {"status": Word("status", "error")}
    return _timed(section, started)


# -- ODI version ------------------------------------------------------------------------------------------------------
def _version(reader: Any, live: Mapping[str, Any], table: str) -> Any:
    if not check_requirements(live, {table: ["REP_VERSION"]}).ok:
        return None
    rows = reader.query(f"SELECT r.REP_VERSION AS v FROM {table} r", None, max_rows=10)
    if not rows or rows[0]["v"] is None:
        return None
    text = str(rows[0]["v"])
    return SystemText(text) if _VERSION.match(text) else Word("status", "unexpected_format")


def repository_version(reader: Any, live: Mapping[str, Any]) -> dict[str, Any]:
    return {"work_repository": _version(reader, live, "SNP_LOC_REPW"),
            "master_repository": _version(reader, live, "SNP_LOC_REP")}


# -- expression parsing -----------------------------------------------------------------------------------------------
def normalise_expression(text: str) -> str:
    """Replace what ODI substitutes before execution, so that plain SQL is left for the parser."""
    text = _ODI_TAG.sub(" odi_tag ", text)
    text = _ODI_PLACEHOLDER.sub(" odi_ref ", text)
    return _ODI_VARIABLE.sub(" odi_var ", text)


def _parses(text: str, dialect: str) -> bool:
    try:
        sqlglot.parse_one("SELECT " + text, read=dialect)
    except Exception:  # noqa: BLE001 - any failure of the parser counts as "does not parse"
        return False
    return True


def expression_parsing(reader: Any, live: Mapping[str, Any]) -> dict[str, Any]:
    requires = {"SNP_MAP_EXPR": ["I_MAP_EXPR", "TXT", "PARSED_TXT"]}
    if not check_requirements(live, requires).ok:
        return {"status": Word("status", "unavailable")}
    total = int(reader.query("SELECT COUNT(*) AS n FROM SNP_MAP_EXPR e")[0]["n"])
    stride = max(1, total // SAMPLE_TARGET)
    sql = ("SELECT e.I_MAP_EXPR AS id, e.TXT AS txt, e.PARSED_TXT AS parsed_txt FROM SNP_MAP_EXPR e "
           "WHERE e.I_MAP_EXPR > %(after)s AND MOD(e.I_MAP_EXPR, %(stride)s) = 0 "
           f"ORDER BY e.I_MAP_EXPR LIMIT {PAGE}")
    verdicts: dict[str, tuple[bool, ...]] = {}            # normalised text -> result per dialect (texts repeat)
    parsed = dict.fromkeys(DIALECTS, 0)
    sampled = every = none = 0
    after, deadline, stopped = -1, time.monotonic() + TIME_LIMIT_S, False
    while True:
        rows = reader.query(sql, {"after": after, "stride": stride}, max_rows=PAGE)
        for row in rows:
            text = normalise_expression(str(row["parsed_txt"] or row["txt"] or "")).strip()
            if not text:
                continue
            if text not in verdicts:
                verdicts[text] = tuple(_parses(text, d) for d in DIALECTS)
            verdict = verdicts[text]
            sampled += 1
            every += all(verdict)
            none += not any(verdict)
            for dialect, ok in zip(DIALECTS, verdict):
                parsed[dialect] += ok
        if len(rows) < PAGE:
            break
        after = rows[-1]["id"]
        if time.monotonic() > deadline:
            stopped = True
            break
    return {"expressions_total": Count(total), "sampling_stride": Count(stride), "expressions_sampled": Count(sampled),
            "distinct_texts": Count(len(verdicts)), "stopped_by_time_limit": Flag(stopped),
            "parsed_by_every_dialect": Count(every), "parsed_by_no_dialect": Count(none),
            "dialects": [{"dialect": Word("dialects", d), "parsed": Count(parsed[d])} for d in DIALECTS]}


# -- lineage build ----------------------------------------------------------------------------------------------------
_DERIVATION_EXTRACTORS = ("flow_components", "flow_connections", "exact_models", "exact_datastores", "exact_columns",
                          "exact_attributes", "exact_expressions", "exact_expression_references",
                          "exact_properties", "exact_physical_nodes")


def lineage_build(reader: Any, live: Mapping[str, Any], peak_memory_kb) -> dict[str, Any]:
    """Time and memory of the lineage build that the service performs today (table level, ADR 0006)."""
    if not all(check_requirements(live, extract.get(n).requires).ok for n in _DERIVATION_EXTRACTORS):
        return {"status": Word("status", "unavailable")}
    before = peak_memory_kb()
    derived, _, _ = derive_with_indexes(reader)
    tables = project_tables(derived)
    stats = tables.stats()
    writers: dict[str, set[int]] = {}
    readers: dict[str, set[int]] = {}
    for edge in tables.edges:
        if edge.confidence != "resolved":
            continue
        writers.setdefault(edge.target, set()).add(int(edge.mapping_id))
        readers.setdefault(edge.source, set()).add(int(edge.mapping_id))
    links = {(writer, reader)
             for dataset, mapped_writers in writers.items()
             for writer in mapped_writers for reader in readers.get(dataset, ()) if writer != reader}
    shared = {dataset for dataset in writers if readers.get(dataset)
              and any(writer != reader for writer in writers[dataset] for reader in readers[dataset])}
    return {"component_rows": Count(len(derived.components)),
            "connection_rows": Count(sum(len(v) for v in derived.forward.values())),
            "mappings": Count(stats["mappings"]), "tables": Count(stats["tables"]),
            "unresolved_tables": Count(stats["unresolved_tables"]), "edges": Count(stats["edges"]),
            "name_only_edges": Count(stats["name_only_edges"]), "opaque_edges": Count(stats["opaque_edges"]),
            "linked_mapping_pairs": Count(len(links)), "shared_datasets": Count(len(shared)),
            "peak_memory_before_kb": Count(before), "peak_memory_after_kb": Count(peak_memory_kb())}


# -- database account -------------------------------------------------------------------------------------------------
def account(reader: Any, schema: str, vocabularies: Vocabularies, tokenizer: Tokenizer) -> dict[str, Any]:
    """What the account odiapi uses may do, from the server's own privilege tables (MySQL)."""
    user = str(reader.query("SELECT CURRENT_USER() AS u")[0]["u"])
    name, _, host = user.rpartition("@")
    grantee = f"'{name}'@'{host}'"

    def privileges(table: str, in_schema: bool) -> list[dict[str, Any]]:
        table_column, column_column = _PRIVILEGE_COLUMNS[table]
        where = " AND p.TABLE_SCHEMA = %s" if in_schema else ""
        return reader.query(f"SELECT p.PRIVILEGE_TYPE AS privilege, {table_column} AS t, {column_column} AS c "
                            f"FROM information_schema.{table} p WHERE p.GRANTEE = %s{where}",
                            (grantee, schema) if in_schema else (grantee,), max_rows=50_000)

    globally = privileges("USER_PRIVILEGES", False)
    on_schema = privileges("SCHEMA_PRIVILEGES", True)
    on_tables = privileges("TABLE_PRIVILEGES", True)
    on_columns = privileges("COLUMN_PRIVILEGES", True)

    def words(rows: list[dict[str, Any]]) -> list[Any]:
        kinds = sorted({str(r["privilege"]) for r in rows})
        return [vocabularies.word("privileges", k) or tokenizer.token("privileges", k) for k in kinds]

    everything = {str(r["privilege"]) for r in globally + on_schema + on_tables + on_columns}
    credential_tables = {t for t, _ in CREDENTIAL_COLUMNS}
    readable = (any(r["privilege"] == "SELECT" for r in globally + on_schema)
                or any(r["privilege"] == "SELECT" and r["t"] in credential_tables for r in on_tables)
                or any(r["privilege"] == "SELECT" and (r["t"], r["c"]) in CREDENTIAL_COLUMNS for r in on_columns))
    return {"global_privileges": words(globally), "schema_privileges": words(on_schema),
            "table_grants": Count(len(on_tables)), "column_grants": Count(len(on_columns)),
            "only_select": Flag(everything <= _HARMLESS), "credential_columns_readable": Flag(readable)}


def derivation(reader: Any, live: Mapping[str, Any]) -> dict[str, Any]:
    """Counts of the rule engine on this repository (ADR 0018): edges, completeness, what no rule covers."""
    if not all(check_requirements(live, extract.get(n).requires).ok for n in _DERIVATION_EXTRACTORS):
        return {"status": Word("status", "unavailable")}
    from odiapi.derive import derive_from_repository

    d = derive_from_repository(reader)
    r = d.report()
    status = r["completeness"]
    kinds = r["column_edges_by_kind"]
    coverage = d.component_coverage
    c = d.counters
    return {
        "attribute_edges": Count(r["attribute_edges"]), "column_edges": Count(r["column_edges"]),
        "direct_edges": Count(kinds.get("direct", 0)), "indirect_edges": Count(kinds.get("indirect", 0)),
        "unresolved_source_columns": Count(r["unresolved_source_columns"]),
        "target_columns_complete": Count(status.get("complete", 0)),
        "target_columns_partial": Count(status.get("partial", 0)),
        "target_columns_opaque": Count(status.get("opaque", 0)),
        "components": Count(sum(coverage.values())),
        "components_opaque": Count(sum(n for (_, rule), n in coverage.items() if rule == "opaque")),
        "mappings_role_unknown": Count(r["mappings_role_unknown"]),
        "mappings_with_several_targets": Count(r["mappings_with_several_targets"]),
        "dangling_attribute_references": Count(c["dangling_attribute_references"]),
        "unresolved_leaves": Count(c["unresolved_leaves"]), "empty_expressions": Count(c["empty_expressions"]),
        "component_references": Count(c["component_references"]), "object_references": Count(c["object_references"]),
        "property_expressions_without_component": Count(c["property_expressions_without_component"]),
        "pass_through_with_attributes": Count(c["pass_through_with_attributes"]),
        "attribute_cycles": Count(c["attribute_cycles"]),
        "conditions_without_target_role": Count(c["conditions_without_target_role"]),
    }



def _atlas_structure(snap: Any) -> dict[str, Any]:
    """Count-only coverage of the stored containment keys used by Atlas (ADR 0036)."""
    d = snap.detail
    projects = {int(row["id"]) for row in d.get("wf_projects", ())}
    folders = {int(row["id"]) for row in d.get("wf_folders", ())}
    children: Counter[int | None] = Counter()
    missing_project = missing_parent = roots = nested = 0
    for row in d.get("wf_folders", ()):
        parent = row.get("parent_id")
        project = row.get("project_id")
        roots += parent is None
        nested += parent is not None
        missing_parent += parent is not None and int(parent) not in folders
        missing_project += project is not None and int(project) not in projects
        children[int(parent) if parent is not None else None] += 1
    without_container = 0
    for dataset in ("wf_packages", "wf_variables", "wf_functions", "wf_procedures", "wf_mappings"):
        for row in d.get(dataset, ()):
            folder = row.get("folder_id")
            project = row.get("project_id")
            valid = ((folder is not None and int(folder) in folders)
                     or (folder is None and project is not None and int(project) in projects))
            without_container += not valid
            parent = int(folder) if folder is not None and int(folder) in folders else None
            children[parent] += 1
    return {"projects": Count(len(projects)), "folders": Count(len(folders)),
            "root_folders": Count(roots), "nested_folders": Count(nested),
            "folders_without_project": Count(missing_project),
            "folders_with_missing_parent": Count(missing_parent),
            "items_without_container": Count(without_container),
            "max_children_in_container": Count(max(children.values(), default=0))}


def _atlas_workflow(model: Any, snap: Any) -> dict[str, Any]:
    """Count-only package control-flow and load-plan shapes used by the Workflow lens (ADR 0037)."""
    workflow = model.workflow
    packages = len(snap.detail.get("wf_packages", ()))
    package_sizes = [len(workflow.package_steps.get(int(row["id"]), ()))
                     for row in snap.detail.get("wf_packages", ())]
    success = sum(step.on_success is not None for step in workflow.steps.values())
    failure = sum(step.on_failure is not None for step in workflow.steps.values())
    plans = len(snap.detail.get("wf_load_plans", ()))
    plan_sizes = [len(workflow.load_plan_steps.get(int(row["id"]), ()))
                  for row in snap.detail.get("wf_load_plans", ())]
    roots = missing = resolved = unresolved = 0
    for rows in workflow.load_plan_steps.values():
        ids = {int(row["id"]) for row in rows}
        for row in rows:
            parent = row.get("parent_id")
            roots += parent is None
            missing += parent is not None and int(parent) not in ids
            if row.get("scenario_name"):
                resolved += bool(row.get("scenario_resolved"))
                unresolved += not bool(row.get("scenario_resolved"))
    return {"packages_with_steps": Count(sum(size > 0 for size in package_sizes)),
            "packages_without_steps": Count(packages - sum(size > 0 for size in package_sizes)),
            "max_steps_per_package": Count(max(package_sizes, default=0)),
            "success_links": Count(success), "failure_links": Count(failure),
            "load_plan_steps": Count(sum(plan_sizes)),
            "load_plans_with_steps": Count(sum(size > 0 for size in plan_sizes)),
            "load_plans_without_steps": Count(plans - sum(size > 0 for size in plan_sizes)),
            "max_steps_per_load_plan": Count(max(plan_sizes, default=0)),
            "load_plan_root_steps": Count(roots), "load_plan_missing_parents": Count(missing),
            "load_plan_scenarios_resolved": Count(resolved),
            "load_plan_scenarios_unresolved": Count(unresolved)}

def semantic_model(reader: Any, live: Mapping[str, Any]) -> dict[str, Any]:
    """Counts from the semantic pipeline (ADR 0022-0027): fixed vocabulary keys and integers only. No identity,
    text, tree, hash or graph shape of any object is emitted (W12)."""
    from odiapi.semantics import SemanticModel
    from odiapi.snapshot import SnapshotError, build_snapshot

    try:
        snap = build_snapshot(reader, structure=live)
    except SnapshotError:
        return {"status": Word("status", "unavailable")}
    model = SemanticModel.build(snap)
    states = {d: {s.value: 0 for s in State} for d in Dimension}
    ex_reasons: dict[str, int] = {}
    op_reasons: dict[str, int] = {}
    present = {"present": 0, "empty": 0, "missing": 0}
    binding = {"known": 0, "partial": 0, "unknown": 0}
    for e in model.expressions.values():
        present[e.raw_state] = present.get(e.raw_state, 0) + 1
        b = e.quality.get(Dimension.BINDING).value
        if b in binding:
            binding[b] += 1
        elif e.raw_state == "present":
            binding["unknown"] += 1
        for r in e.quality.reasons:
            ex_reasons[r.value] = ex_reasons.get(r.value, 0) + 1
    sem = {s.value: 0 for s in State}
    for o in model.operations.values():
        sem[o.quality.get(Dimension.SEMANTIC_COVERAGE).value] += 1
        for r in o.quality.reasons:
            op_reasons[r.value] = op_reasons.get(r.value, 0) + 1
    wf = model.workflow.inventory
    ctx = model.topology.default_context()
    view = model.physical(ctx.code if ctx else None)
    bound = sum(1 for b in view["bindings"].values() if b.namespace)
    with_tree = sum(1 for e in model.expressions.values() if e.tree is not None)
    return {
        "snapshot_rows": Count(sum(v for k, v in snap.counts.items() if k.startswith("rows_"))),
        "optional_datasets_missing": Count(len(snap.missing)),
        "consistent_read": Flag(snap.info.consistency.value == "consistent"),
        "expressions_total": Count(len(model.expressions)), "expressions_present": Count(present["present"]),
        "expressions_empty": Count(present["empty"]), "expressions_missing": Count(present["missing"]),
        "expressions_with_tree": Count(with_tree),
        "expressions_without_tree": Count(present["present"] - with_tree),
        "expressions_binding_known": Count(binding["known"]), "expressions_binding_partial": Count(binding["partial"]),
        "expressions_binding_unknown": Count(binding["unknown"]),
        "expression_reasons": {k: Count(v) for k, v in sorted(ex_reasons.items())},
        "operations_total": Count(len(model.operations)),
        "operations_semantic_known": Count(sem["known"]), "operations_semantic_partial": Count(sem["partial"]),
        "operations_semantic_unknown": Count(sem["unknown"]),
        "operations_semantic_unsupported": Count(sem["unsupported"]),
        "operation_reasons": {k: Count(v) for k, v in sorted(op_reasons.items())},
        "workflow_steps": Count(wf.get("step", {}).get("represented", 0)),
        "workflow_steps_interpreted": Count(wf.get("step", {}).get("interpreted", 0)),
        "workflow_steps_opaque": Count(wf.get("step", {}).get("opaque", 0)),
        "scenarios": Count(wf.get("scenario", {}).get("represented", 0)),
        "load_plans": Count(wf.get("load_plan", {}).get("represented", 0)),
        "procedures": Count(wf.get("procedure", {}).get("represented", 0)),
        "functions": Count(wf.get("function", {}).get("represented", 0)),
        "contexts": Count(len(model.topology.contexts)), "default_context_known": Flag(ctx is not None),
        "physical_bound": Count(bound), "physical_unbound": Count(len(view["bindings"]) - bound),
        "physical_merges": Count(len(view["merges"])),
        "atlas_structure": _atlas_structure(snap),
        "atlas_workflow": _atlas_workflow(model, snap),
        **_body_counters(snap),
    }


def _body_counters(snap: Any) -> dict[str, Any]:
    from odiapi.workflow import body_status

    status = body_status(snap.detail, snap.missing)
    if status is None:
        return {}
    total: dict[str, int] = {}
    for counts in status["counts"].values():
        for state, n in counts.items():
            total[state] = total.get(state, 0) + n
    referenced = sum(n for s, n in total.items() if s != "no_reference")
    return {"bodies_referenced": Count(referenced), "bodies_present": Count(total.get("present", 0)),
            "bodies_empty": Count(total.get("empty", 0)), "bodies_missing": Count(total.get("missing", 0)),
            "bodies_absent": Count(total.get("absent", 0)),
            "bodies_encryption_indicated": Count(total.get("encryption_indicated", 0)),
            "bodies_ambiguous": Count(total.get("ambiguous_location", 0)),
            "bodies_unreferenced": Count(total.get("no_reference", 0))}


def collect(reader: Any, schema: str, live: Mapping[str, Any], vocabularies: Vocabularies, tokenizer: Tokenizer,
            peak_memory_kb) -> dict[str, Any]:
    return {
        "repository_version": _guarded(repository_version, reader, live),
        "expression_parsing": _guarded(expression_parsing, reader, live),
        "lineage_build": _guarded(lineage_build, reader, live, peak_memory_kb),
        "derivation": _guarded(derivation, reader, live),
        "semantic_model": _guarded(semantic_model, reader, live),
        "account": _guarded(account, reader, schema, vocabularies, tokenizer),
    }

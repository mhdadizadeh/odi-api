"""Feedback bundle (ADR 0015): typed writer, probes, leak test with canaries, check of the finished file."""
import base64
import copy
import json

import pytest
from sqlite_repository import MARK, SqliteRepository

from odiapi.catalog import load_saved_catalog
from odiapi.catalog.check import check_requirements
from odiapi.db.guard import ReadOnlyViolation
from odiapi.feedback import LOCAL_DIR, BundleRejected, audit_text, bundle, run_feedback
from odiapi.feedback.bundle import SENSITIVE_NAME_COLUMNS, STATIC_FIELDS, dump
from odiapi.feedback.probes import COUNT, REGISTRY, Probe
from odiapi.feedback.values import BundleTypeError, Count, Flag, SystemText, Token, Tokenizer, Word, to_plain
from odiapi.feedback.vocabulary import Vocabularies

# Rows that make joins and vocabulary lookups succeed, so the bundle holds known words as well as tokens.
OVERRIDES = {
    ("SNP_MAP_COMP_TYPE", "NAME"): ["DATASTORE", "FILTER", None],
    ("SNP_MAP_COMP_TYPE", "IS_STORAGE_COMP"): ["1", "0", "0"],
    ("SNP_MAP_REF", "ADAPTER_INTF_TYPE"): ["IDataStore", "IColumn", None],
    ("SNP_TECHNO", "TECH_INT_NAME"): ["ORACLE", "HIVE", None],
    ("SNP_MAP_CP", "DIRECTION"): ["O", "I", None],
    ("SNP_MAPPING", "IS_REUSABLE"): ["N", "N", "Y"],
    ("SNP_MODEL", "LSCHEMA_NAME"): [f"{MARK}LS1", f"{MARK}LS2", f"{MARK}LS3"],
    ("SNP_LSCHEMA", "LSCHEMA_NAME"): [f"{MARK}LS1", f"{MARK}LS2", f"{MARK}LS3"],
    ("SNP_MODEL", "COD_MOD"): [f"{MARK}MOD1", f"{MARK}MOD2", f"{MARK}MOD3"],
    ("SNP_TABLE", "TABLE_NAME"): [f"{MARK}TAB1", f"{MARK}TAB2", f"{MARK}TAB3"],
    ("SNP_MAP_REF", "QUALIFIED_NAME"): [f"{MARK}MOD1.{MARK}TAB1", f"{MARK}MOD2.other", "plain"],
}


@pytest.fixture(scope="module")
def catalog():
    return load_saved_catalog()


@pytest.fixture(scope="module")
def vocabularies(catalog):
    return Vocabularies(catalog, REGISTRY)


@pytest.fixture()
def repository(catalog):
    return SqliteRepository(catalog, OVERRIDES)


def drifted(catalog):
    """A live structure that differs from the saved one, with canary names in everything that is new."""
    live = copy.deepcopy(catalog)
    live["fingerprint"] = "0" * 64
    del live["tables"]["SNP_UFUNC"]
    live["tables"][f"{MARK}_EXTRA_TABLE"] = {"columns": [{"name": f"{MARK}_C", "type": "int(11)"}], "approx_rows": 5}
    live["tables"]["SNP_MAPPING"]["columns"].append({"name": f"{MARK}_NEW_COLUMN", "type": "int(11)"})
    next(c for c in live["tables"]["SNP_MAPPING"]["columns"] if c["name"] == "NAME")["type"] = f"varchar({MARK})"
    return live


def encodings(mark: str) -> list[bytes]:
    raw = mark.encode()
    forms = [raw.lower(), raw.hex().encode()]
    for pad in range(3):                                  # base64 looks different at each byte alignment
        forms.append(base64.b64encode(b"\0" * pad + raw)[4:-4].lower())
    return forms


def probe_entry(data, name):
    return next(e for e in data["probes"] if e["probe"] == name)


# -- the leak test ----------------------------------------------------------------------------------------------------
def test_bundle_contains_no_canary_in_any_encoding(tmp_path, repository, catalog):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=drifted(catalog))
    data = result.bundle_path.read_bytes().lower()
    for form in encodings(MARK):
        assert form not in data
    # the test has teeth: canaries were read (they are in the local report) and were replaced by tokens
    local = result.local_report_path.read_text()
    assert MARK in local and result.tokens > 0
    assert result.audit.passed and result.audit.texts_checked > 100


def test_every_text_in_the_bundle_is_declared(tmp_path, repository, catalog, vocabularies):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=drifted(catalog))
    local = json.loads(result.local_report_path.read_text())
    texts, keys = [], set()

    def walk(node):
        if isinstance(node, dict):
            keys.update(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            texts.append(node)

    data = json.loads(result.bundle_path.read_text())
    walk(data)
    words = vocabularies.all_words()
    system_block = json.dumps(data["system"]) + data["generated_at"] + data["odiapi_version"] + json.dumps(
        [data["structure"]["expected_fingerprint"], data["structure"]["live_fingerprint"]])
    for text in texts:
        assert text in words or text in local["tokens"] or text in system_block, text
    assert all(k in STATIC_FIELDS or k.islower() for k in keys)


def test_known_values_are_words_and_unknown_values_are_tokens(tmp_path, repository, catalog):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=catalog)
    data = json.loads(result.bundle_path.read_text())
    local = json.loads(result.local_report_path.read_text())
    types = [r["component_type"] for r in probe_entry(data, "p_component_type_histogram")["rows"]]
    assert "DATASTORE" in types and "FILTER" in types
    token = next(t for t in types if t.startswith("t_"))
    assert local["tokens"][token] == {"kind": "component_types", "value": f"{MARK}3_SNP_MAP_COMP_TYPE_NAME"}
    lookup = probe_entry(data, "p_qualified_name_lookup")["rows"][0]
    assert lookup["datastore_refs"] == 1 and lookup["resolves_by_model_code_and_table"] == 1


def test_structure_drift_is_reported_without_new_names(tmp_path, repository, catalog):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=drifted(catalog))
    data = json.loads(result.bundle_path.read_text())
    local = json.loads(result.local_report_path.read_text())
    structure = data["structure"]
    assert structure["fingerprint_equal"] is False
    assert structure["tables_missing"] == ["SNP_UFUNC"]
    assert len(structure["tables_extra"]) == 1 and structure["tables_extra"][0].startswith("t_")
    assert structure["columns_extra"] == [{"table": "SNP_MAPPING", "extra_columns": 1}]
    assert structure["columns_type_changed"] == ["SNP_MAPPING.NAME"]
    assert local["structure"]["columns_extra"] == {"SNP_MAPPING": [f"{MARK}_NEW_COLUMN"]}
    assert list(local["structure"]["tables_extra"].values()) == [f"{MARK}_EXTRA_TABLE"]
    unavailable = probe_entry(data, "p_sizes_design")
    assert unavailable["status"] == "unavailable" and unavailable["missing"] == ["SNP_UFUNC"]


def test_every_probe_runs_on_the_saved_structure(tmp_path, repository, catalog):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=catalog)
    data = json.loads(result.bundle_path.read_text())
    assert {e["probe"]: e["status"] for e in data["probes"]} == {name: "ok" for name in REGISTRY}
    assert result.probes_failed == 0 and data["system"]["database"] == {"available": False}


def test_local_report_is_kept_apart_from_the_bundle(tmp_path, repository, catalog):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=catalog)
    assert result.local_report_path.parent == tmp_path / LOCAL_DIR
    assert result.bundle_path.parent == tmp_path and result.bundle_path != result.local_report_path
    assert [p.name for p in tmp_path.iterdir() if p.is_file()] == [result.bundle_path.name]
    assert (tmp_path / LOCAL_DIR / "feedback.key").stat().st_size == 32


def test_a_bundle_that_fails_its_check_is_not_written(tmp_path, repository, catalog, monkeypatch):
    original = bundle.dump
    monkeypatch.setattr(bundle, "dump", lambda plain: original(plain).replace('"bundle_format"', '"smuggled"'))
    with pytest.raises(BundleRejected):
        run_feedback(repository, "ANY", tmp_path, expected=catalog, live=catalog)
    assert not list(tmp_path.glob("*.json"))
    report = json.loads(next((tmp_path / LOCAL_DIR).glob("*.json")).read_text())
    assert report["audit"]["violations"]


def test_measurements_report_counts_only(tmp_path, repository, catalog):
    result = run_feedback(repository, "ANY", tmp_path, expected=catalog, live=catalog)
    measured = json.loads(result.bundle_path.read_text())["measurements"]
    parsing = measured["expression_parsing"]
    assert parsing["status"] == "ok" and parsing["expressions_total"] == parsing["expressions_sampled"] == 3
    assert [d["dialect"] for d in parsing["dialects"]] == ["hive", "oracle", "mysql", "trino"]
    assert measured["lineage_build"]["status"] == "ok" and measured["lineage_build"]["component_rows"] == 3
    # a version that does not look like a version is not copied, and privilege tables do not exist here
    assert measured["repository_version"]["work_repository"] == "unexpected_format"
    assert measured["account"]["status"] == "error"
    semantic = measured["semantic_model"]
    assert semantic["status"] == "ok" and semantic["expressions_total"] == 3
    assert semantic["atlas_structure"]["projects"] >= 0
    assert semantic["atlas_structure"]["max_children_in_container"] >= 0
    assert semantic["atlas_workflow"]["packages_with_steps"] >= 0
    assert semantic["atlas_workflow"]["load_plan_steps"] >= 0
    assert measured["lineage_build"]["linked_mapping_pairs"] >= 0
    assert measured["lineage_build"]["shared_datasets"] >= 0


def test_expressions_are_normalised_before_parsing():
    from odiapi.feedback.measure import _parses, normalise_expression

    text = normalise_expression("NVL(@{R0}, #{R1}) || #GLOBAL.V_DATE || <%=odiRef.getSchemaName()%> || :P1")
    assert "@{" not in text and "#" not in text and "<%" not in text and ":P1" not in text
    assert all(_parses(text, d) for d in ("hive", "oracle", "mysql", "trino"))
    assert not _parses("NVL((", "oracle")


# -- check of the finished file ---------------------------------------------------------------------------------------
def test_audit_accepts_only_declared_texts_and_fields():
    args = dict(vocabulary_words={"DATASTORE"}, field_names={"a", "b"}, tokens={"t_0123456789abcdef"},
                system_texts={"Linux 4.18"})
    good = '{"a": ["DATASTORE", "t_0123456789abcdef", "Linux 4.18", 3, true, null], "b": {"a": 1}}'
    assert audit_text(good, **args).passed
    assert not audit_text('{"a": "SALES_FACT"}', **args).passed            # a free text
    assert not audit_text('{"SALES_FACT": 1}', **args).passed              # a free field name
    assert not audit_text('{"a": 1.5}', **args).passed                     # a type the writer never produces
    assert not audit_text('{"a": "t_ffffffffffffffff"}', **args).passed    # a token that was not issued


def test_audit_lists_repository_names_that_equal_texts_of_the_bundle():
    result = audit_text('{"a": ["DATASTORE", "MySQL Community Server"]}', vocabulary_words={"DATASTORE"},
                        field_names={"a"}, tokens=set(), system_texts={"MySQL Community Server"},
                        names=["MYSQL", "datastore", "SALES_FACT", "AB", "1234"])
    assert result.passed
    assert result.equal_to_system_text == ["MYSQL"] and result.equal_to_vocabulary_word == ["datastore"]
    assert result.names_checked == 3


# -- typed writer -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["free text", 5, 1.5, b"x", object(), {"undeclared": Count(1)}, [Count(1), "x"],
                                   Word("component_types", "NOT_A_TYPE")])
def test_writer_refuses_everything_but_bundle_types(value, vocabularies):
    with pytest.raises(BundleTypeError):
        to_plain({"rows": value}, vocabularies, {"rows"})


def test_writer_accepts_bundle_types(vocabularies):
    tree = {"rows": [Count(3), Flag(True), Word("component_types", "JOIN"), Token("t_0123456789abcdef"),
                     SystemText("x86_64"), None]}
    assert to_plain(tree, vocabularies, {"rows"}) == {"rows": [3, True, "JOIN", "t_0123456789abcdef", "x86_64", None]}


def test_value_types_validate_their_content():
    for bad in (lambda: Count(True), lambda: Count("3"), lambda: Flag(1), lambda: Token("SALES"),
                lambda: SystemText("a\nb"), lambda: SystemText("x" * 81), lambda: SystemText('{"a"}')):
        with pytest.raises(BundleTypeError):
            bad()
    assert SystemText.clean('MySQL "5.7" <x>\n').value == "MySQL 5.7 x"


def test_tokens_need_the_key_and_do_not_contain_the_value():
    first, second = Tokenizer(b"k" * 32), Tokenizer(b"z" * 32)
    token = first.token("table", "SALES_FACT")
    assert token == first.token("table", "SALES_FACT") != second.token("table", "SALES_FACT")
    assert token != first.token("column", "SALES_FACT") and "SALES" not in token.value.upper()
    assert first.issued[token.value] == {"kind": "table", "value": "SALES_FACT"}
    with pytest.raises(ValueError):
        Tokenizer(b"short")


def test_dump_is_json_with_one_line_per_record():
    plain = {"probes": [{"probe": "p", "rows": [{"a": 1, "b": "x"}, {"a": 2, "b": None}]}], "run": {"total_ms": 5}}
    text = dump(plain)
    assert json.loads(text) == plain
    assert '{"a": 1, "b": "x"}' in text and '"run": {"total_ms": 5}' in text


# -- probe definitions ------------------------------------------------------------------------------------------------
def test_probes_are_available_on_the_saved_catalog_and_declare_known_kinds(catalog, vocabularies):
    for probe in REGISTRY.values():
        assert probe.requires and check_requirements(catalog, probe.requires).ok, probe.name
        assert all(vocabularies.contains("answers", a) for a in probe.answers), probe.name
        assert all(kind == COUNT or kind in vocabularies.names() for kind in probe.columns.values()), probe.name
        assert vocabularies.contains("probes", probe.name)


def test_probe_sql_rules():
    with pytest.raises(ValueError):                       # unqualified column
        Probe("x", (), "SELECT COUNT(*) AS n FROM SNP_MAPPING m WHERE NAME IS NULL", {"n": COUNT})
    with pytest.raises(ValueError):                       # one alias for two tables
        Probe("x", (), "SELECT (SELECT COUNT(*) FROM SNP_MAPPING a) AS n, (SELECT COUNT(*) FROM SNP_TABLE a) AS m",
              {"n": COUNT, "m": COUNT})
    with pytest.raises(ValueError):                       # declared columns differ from the statement
        Probe("x", (), "SELECT COUNT(*) AS n FROM SNP_MAPPING m", {"other": COUNT})
    with pytest.raises(ReadOnlyViolation):                # credential column
        Probe("x", (), "SELECT COUNT(c.PASS) AS n FROM SNP_CONNECT c", {"n": COUNT})
    with pytest.raises(ReadOnlyViolation):                # not a read
        Probe("x", (), "DELETE FROM SNP_MAPPING", {})


def test_name_columns_for_the_check_exist(catalog):
    for table, column in SENSITIVE_NAME_COLUMNS:
        assert column in {c["name"] for c in catalog["tables"][table]["columns"]}, f"{table}.{column}"


# -- against the development repository ---------------------------------------------------------------------------------
@pytest.mark.db
def test_bundle_from_the_development_repository(tmp_path):
    from odiapi.config import RepositorySettings
    from odiapi.db.reader import RepositoryReader

    settings = RepositorySettings.load()
    with RepositoryReader(settings) as reader:
        result = run_feedback(reader, settings.database, tmp_path)
    data = json.loads(result.bundle_path.read_text())
    assert {e["probe"]: e["status"] for e in data["probes"]} == {name: "ok" for name in REGISTRY}
    assert data["structure"]["fingerprint_equal"] is True and data["audit"]["result"] == "pass"
    assert data["system"]["database"]["session_read_only"] is True
    # the measurements recorded in docs/odi-model.md
    lookup = probe_entry(data, "p_qualified_name_lookup")["rows"][0]
    assert (lookup["datastore_refs"], lookup["prefix_is_model_code"]) == (17, 16)
    histogram = {r["component_type"]: r["components"] for r in probe_entry(data, "p_component_type_histogram")["rows"]}
    assert histogram["DATASTORE"] == 45 and histogram["FILTER"] == 18 and histogram["REUSABLEMAPPING"] == 0
    topology = probe_entry(data, "p_topology")["rows"][0]
    assert (topology["contexts"], topology["logical_schemas"], topology["physical_schemas"]) == (4, 25, 37)
    measured = data["measurements"]
    assert measured["repository_version"]["work_repository"].count(".") == 3
    assert measured["account"]["only_select"] is True and measured["account"]["schema_privileges"] == ["SELECT"]
    build = measured["lineage_build"]
    # 17 nodes, none resolvable in the truncated sample; each unresolved reference is its own node (it was
    # 11 nodes when unresolved references were merged by component name)
    assert (build["mappings"], build["tables"], build["edges"]) == (12, 17, 13)
    assert build["unresolved_tables"] == build["tables"]
    assert measured["expression_parsing"]["expressions_sampled"] == 91
    derived = measured["derivation"]
    # 56 = 33 traced columns + 23 outputs whose expression has no column reference (W01c: reported, not hidden)
    assert derived["target_columns_partial"] == 56 and derived["target_columns_complete"] == 0
    assert derived["mappings_role_unknown"] == 2 and derived["components_opaque"] == 0
    model = measured["semantic_model"]
    assert model["expressions_total"] == 100 and model["expressions_present"] == 91
    assert model["expressions_with_tree"] == 82 and model["operations_total"] == 100 and model["contexts"] == 4
    assert model["expression_reasons"]["parse_error"] == 3 and model["consistent_read"] is True
    assert model["atlas_structure"]["projects"] >= 1 and model["atlas_structure"]["folders"] >= 1
    assert model["atlas_workflow"]["max_steps_per_package"] >= 1
    assert "linked_mapping_pairs" in build and "shared_datasets" in build
    marker = probe_entry(data, "p_target_marker_agreement")["rows"][0]
    assert marker["nodes_with_integration_km"] == marker["integration_km_and_no_outgoing"] == 10

"""Build the feedback bundle and the local report (ADR 0015).

Two files are written. The bundle may leave production: counts, flags, words of shipped vocabularies, tokens and
system information. The local report holds the real names behind tokens and failures and never leaves.

Before the bundle is written it is checked as a file, independently of how it was built: every field name and
every text in it must be a declared field, a vocabulary word, a token issued in this run or system information.
A violation means nothing is written. Repository names that happen to equal a text in the bundle are counted and
listed in the local report so the owner can judge them.
"""
from __future__ import annotations

import datetime as dt
import importlib.metadata
import json
import os
import secrets
import time
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from odiapi import journal
from odiapi.catalog import load_saved_catalog
from odiapi.catalog.check import check_requirements
from odiapi.catalog.introspect import build_catalog
from odiapi.feedback import measure, system
from odiapi.feedback.probes import REGISTRY, run_probe
from odiapi.feedback.values import Count, Flag, SystemText, Token, Tokenizer, Word, to_plain
from odiapi.feedback.vocabulary import Vocabularies

BUNDLE_FORMAT = 3
LOCAL_DIR = "local-do-not-transfer"
KEY_FILE = "feedback.key"
PAGE = 20_000
MAX_PAGES = 100

STATIC_FIELDS = frozenset({
    "bundle_format", "generated_at", "odiapi_version", "system", "structure", "probes", "run", "audit",
    "total_ms", "peak_memory_kb",
    "fingerprint_equal", "expected_fingerprint", "live_fingerprint", "tables_expected", "tables_live",
    "tables_missing", "tables_extra", "columns_missing", "columns_type_changed", "columns_extra", "table",
    "extra_columns", "master_tables_present", "approximate_rows", "approximate_row_count",
    "probe", "answers", "status", "missing", "milliseconds", "error_class", "error_code", "rows",
    "result", "texts_checked", "names_checked", "name_sources_failed", "names_truncated",
    "names_equal_to_system_text", "names_equal_to_vocabulary_word", "tokens_issued",
})

# Columns that hold the names the owner does not allow to leave. They are read only to check the finished bundle.
SENSITIVE_NAME_COLUMNS = (
    ("SNP_TABLE", "TABLE_NAME"), ("SNP_TABLE", "RES_NAME"), ("SNP_TABLE", "TABLE_ALIAS"), ("SNP_COL", "COL_NAME"),
    ("SNP_MODEL", "MOD_NAME"), ("SNP_MODEL", "COD_MOD"), ("SNP_MODEL", "LSCHEMA_NAME"),
    ("SNP_LSCHEMA", "LSCHEMA_NAME"), ("SNP_PSCHEMA", "SCHEMA_NAME"), ("SNP_PSCHEMA", "CATALOG_NAME"),
    ("SNP_CONNECT", "CON_NAME"), ("SNP_CONNECT", "DSERV_NAME"), ("SNP_CONNECT", "USER_NAME"),
    ("SNP_CONTEXT", "CONTEXT_NAME"), ("SNP_CONTEXT", "CONTEXT_CODE"),
    ("SNP_PROJECT", "PROJECT_NAME"), ("SNP_PROJECT", "PROJECT_CODE"), ("SNP_FOLDER", "FOLDER_NAME"),
    ("SNP_MAPPING", "NAME"), ("SNP_MAP_COMP", "NAME"), ("SNP_MAP_ATTR", "NAME"), ("SNP_MAP_REF", "QUALIFIED_NAME"),
    ("SNP_PACKAGE", "PACK_NAME"), ("SNP_STEP", "STEP_NAME"), ("SNP_TRT", "TRT_NAME"), ("SNP_VAR", "VAR_NAME"),
    ("SNP_SCEN", "SCEN_NAME"),
)


class BundleRejected(Exception):
    """The finished bundle contained something that is not allowed; nothing was written."""


@dataclass
class AuditResult:
    violations: list[str] = field(default_factory=list)          # paths only, never values
    equal_to_system_text: list[str] = field(default_factory=list)
    equal_to_vocabulary_word: list[str] = field(default_factory=list)
    texts_checked: int = 0
    names_checked: int = 0

    @property
    def passed(self) -> bool:
        return not self.violations


@dataclass
class FeedbackResult:
    bundle_path: Path
    local_report_path: Path
    audit: AuditResult
    probes_ok: int
    probes_failed: int
    tokens: int


def audit_text(text: str, vocabulary_words: Collection[str], field_names: Collection[str], tokens: Collection[str],
               system_texts: Collection[str], names: Iterable[str] = ()) -> AuditResult:
    """Check a finished bundle file (closed world) and look for repository names in it."""
    result = AuditResult()
    free_texts: set[str] = set()

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key not in field_names:
                    result.violations.append(f"{path}: undeclared field name")
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")
        elif isinstance(node, str):
            result.texts_checked += 1
            if node in vocabulary_words:
                return
            if node in tokens or node in system_texts:
                free_texts.add(node.lower())
            else:
                result.violations.append(f"{path}: text is not a vocabulary word, a token or system information")
        elif node is not None and not isinstance(node, (bool, int)):
            result.violations.append(f"{path}: value of type {type(node).__name__}")

    walk(json.loads(text), "$")
    vocabulary_lower = {w.lower() for w in vocabulary_words}
    blob = "\n".join(sorted(free_texts))
    for name in names:
        low = name.lower()
        if len(low) < 4 or not any(ch.isalpha() for ch in low):
            continue
        result.names_checked += 1
        if low in blob:
            result.equal_to_system_text.append(name)
        elif low in vocabulary_lower:
            result.equal_to_vocabulary_word.append(name)
    return result


def dump(plain: Any) -> str:
    """JSON with one line per record, so a person can read the file from top to bottom."""
    def flat(node: Any) -> bool:
        values = node.values() if isinstance(node, dict) else node
        return all(not isinstance(v, (dict, list)) for v in values)

    def render(node: Any, depth: int) -> str:
        if not isinstance(node, (dict, list)) or not node or flat(node):
            return json.dumps(node, ensure_ascii=True)
        pad, inner = " " * depth, " " * (depth + 1)
        if isinstance(node, dict):
            body = [f"{inner}{json.dumps(k)}: {render(v, depth + 1)}" for k, v in node.items()]
            return "{\n" + ",\n".join(body) + f"\n{pad}}}"
        return "[\n" + ",\n".join(inner + render(v, depth + 1) for v in node) + f"\n{pad}]"

    return render(plain, 0) + "\n"


def _load_key(path: Path) -> bytes:
    if path.is_file():
        return path.read_bytes()
    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return key


def _columns(spec: Mapping[str, Any]) -> dict[str, str]:
    return {c["name"]: c["type"] for c in spec["columns"]}


def _structure(expected: Mapping[str, Any], live: Mapping[str, Any], vocabularies: Vocabularies,
               tokenizer: Tokenizer, local: dict[str, Any]) -> dict[str, Any]:
    et, lt = expected["tables"], live["tables"]
    extra_tables = sorted(set(lt) - set(et))
    columns_missing: list[str] = []
    type_changed: dict[str, list[str]] = {}
    extra_columns: dict[str, list[str]] = {}
    for table in sorted(set(et) & set(lt)):
        ec, lc = _columns(et[table]), _columns(lt[table])
        columns_missing += [f"{table}.{c}" for c in sorted(set(ec) - set(lc))]
        type_changed.update({f"{table}.{c}": [ec[c], lc[c]] for c in sorted(set(ec) & set(lc)) if ec[c] != lc[c]})
        if set(lc) - set(ec):
            extra_columns[table] = sorted(set(lc) - set(ec))
    extra_tokens = {name: tokenizer.token("table", name) for name in extra_tables}
    local["structure"] = {"tables_extra": {t.value: name for name, t in extra_tokens.items()},
                          "columns_extra": extra_columns, "columns_type_changed": type_changed}
    return {
        "fingerprint_equal": Flag(expected.get("fingerprint") == live.get("fingerprint")),
        "expected_fingerprint": SystemText.clean(expected.get("fingerprint")),
        "live_fingerprint": SystemText.clean(live.get("fingerprint")),
        "tables_expected": Count(len(et)),
        "tables_live": Count(len(lt)),
        "master_tables_present": Flag("SNP_CONNECT" in lt),
        "tables_missing": [Word("odi_tables", t) for t in sorted(set(et) - set(lt))],
        "tables_extra": list(extra_tokens.values()),
        "columns_missing": [Word("odi_columns", c) for c in columns_missing],
        "columns_type_changed": [Word("odi_columns", c) for c in type_changed],
        "columns_extra": [{"table": Word("odi_tables", t), "extra_columns": Count(len(cols))}
                          for t, cols in extra_columns.items()],
        "approximate_rows": [{"table": Word("odi_tables", t), "approximate_row_count": Count(int(lt[t]["approx_rows"]))}
                             for t in sorted(set(et) & set(lt))],
    }


def _probes(reader: Any, live: Mapping[str, Any], vocabularies: Vocabularies, tokenizer: Tokenizer,
            local: dict[str, Any]) -> list[dict[str, Any]]:
    entries = []
    for name, probe in REGISTRY.items():
        entry: dict[str, Any] = {"probe": Word("probes", name), "answers": [Word("answers", a) for a in probe.answers]}
        report = check_requirements(live, probe.requires)
        if not report.ok:
            entry["status"] = Word("status", "unavailable")
            entry["missing"] = ([Word("odi_tables", t) for t in report.missing_tables]
                                + [Word("odi_columns", c) for c in report.missing_columns])
            entries.append(entry)
            continue
        started = time.monotonic()
        try:
            rows = run_probe(probe, reader, vocabularies, tokenizer)
        except Exception as err:  # noqa: BLE001 - one failing probe must not stop the others
            code = err.args[0] if err.args and isinstance(err.args[0], int) and not isinstance(err.args[0], bool) else 0
            entry["status"] = Word("status", "error")
            entry["error_class"] = vocabularies.word("error_classes", type(err).__name__) or Word("error_classes", "other")
            entry["error_code"] = Count(code)
            local["probe_errors"][name] = repr(err)       # the message may quote content: local only
            journal.record(f"probe {name}", err)
        else:
            entry["status"] = Word("status", "ok")
            entry["rows"] = rows
        entry["milliseconds"] = Count(int((time.monotonic() - started) * 1000))
        entries.append(entry)
    return entries


def _sensitive_names(reader: Any, live: Mapping[str, Any]) -> tuple[set[str], int, bool]:
    """Distinct names from the repository, read page by page; used only to check the finished bundle."""
    names: set[str] = set()
    failed, truncated = 0, False
    for table, column in SENSITIVE_NAME_COLUMNS:
        spec = live["tables"].get(table)
        if not spec or column not in _columns(spec):
            continue
        sql = (f"SELECT DISTINCT s.{column} AS v FROM {table} s WHERE s.{column} > %(after)s "
               f"ORDER BY s.{column} LIMIT {PAGE}")
        after = ""
        try:
            for _ in range(MAX_PAGES):
                rows = reader.query(sql, {"after": after}, max_rows=PAGE)
                names.update(str(r["v"]) for r in rows)
                if len(rows) < PAGE:
                    break
                after = rows[-1]["v"]
            else:
                truncated = True
        except Exception:  # noqa: BLE001 - counted and reported; the closed-world check does not depend on it
            failed += 1
    return names, failed, truncated


def _system_texts(node: Any) -> set[str]:
    if isinstance(node, SystemText):
        return {node.value}
    if isinstance(node, dict):
        return set().union(*(_system_texts(v) for v in node.values())) if node else set()
    if isinstance(node, (list, tuple)):
        return set().union(*(_system_texts(v) for v in node)) if node else set()
    return set()


def _peak_memory_kb() -> int:
    try:
        import resource
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except (ImportError, OSError):
        return 0


def _version() -> str:
    try:
        return importlib.metadata.version("odiapi")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def run_feedback(reader: Any, schema: str, out_dir: Path, *, expected: Mapping[str, Any] | None = None,
                 live: Mapping[str, Any] | None = None, now: dt.datetime | None = None) -> FeedbackResult:
    """Measure the repository and write the bundle and the local report under `out_dir`."""
    out_dir = Path(out_dir)
    local_dir = out_dir / LOCAL_DIR
    local_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(local_dir, 0o700)                    # real names live here: owner only
    now = now or dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    started = time.monotonic()

    expected = expected if expected is not None else load_saved_catalog()
    vocabularies = Vocabularies(expected, REGISTRY)
    tokenizer = Tokenizer(_load_key(local_dir / KEY_FILE))
    field_names = STATIC_FIELDS | system.FIELDS | measure.FIELDS | {c for p in REGISTRY.values() for c in p.columns}
    live = live if live is not None else build_catalog(reader, schema)
    local: dict[str, Any] = {"warning": "LOCAL ONLY. This file holds real names. Do not transfer it.",
                             "generated_at": stamp, "probe_errors": {}}

    tree: dict[str, Any] = {
        "bundle_format": Count(BUNDLE_FORMAT),
        "generated_at": SystemText(now.strftime("%Y-%m-%dT%H:%M:%SZ")),
        "odiapi_version": SystemText.clean(_version()),
        "system": {**system.collect_host(out_dir, vocabularies), "database": system.collect_database(reader)},
        "structure": _structure(expected, live, vocabularies, tokenizer, local),
        "probes": _probes(reader, live, vocabularies, tokenizer, local),
    }
    tree["measurements"] = measure.collect(reader, schema, live, vocabularies, tokenizer, _peak_memory_kb)
    names, sources_failed, truncated = _sensitive_names(reader, live)
    tree["run"] = {"total_ms": Count(int((time.monotonic() - started) * 1000)),
                   "peak_memory_kb": Count(_peak_memory_kb())}

    words, tokens, texts = vocabularies.all_words(), set(tokenizer.issued), _system_texts(tree)
    first = audit_text(dump(to_plain(tree, vocabularies, field_names)), words, field_names, tokens, texts, names)
    tree["audit"] = {
        "result": Word("status", "pass" if first.passed else "aborted"),
        "texts_checked": Count(first.texts_checked),
        "names_checked": Count(first.names_checked),
        "name_sources_failed": Count(sources_failed),
        "names_truncated": Flag(truncated),
        "names_equal_to_system_text": Count(len(first.equal_to_system_text)),
        "names_equal_to_vocabulary_word": Count(len(first.equal_to_vocabulary_word)),
        "tokens_issued": Count(len(tokens)),
    }
    text = dump(to_plain(tree, vocabularies, field_names))
    final = audit_text(text, words, field_names, tokens, texts)        # the file as it will be written

    bundle_path = out_dir / f"odiapi-feedback-{stamp}.json"
    local_path = local_dir / f"odiapi-local-report-{stamp}.json"
    local["bundle_file"] = bundle_path.name
    local["tokens"] = tokenizer.issued
    local["audit"] = {"violations": first.violations + final.violations,
                      "names_equal_to_system_text": sorted(first.equal_to_system_text),
                      "names_equal_to_vocabulary_word": sorted(first.equal_to_vocabulary_word)}
    local_path.write_text(json.dumps(local, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(local_path, 0o600)
    if not (first.passed and final.passed):
        raise BundleRejected(f"{len(local['audit']['violations'])} violation(s); see {local_path}")
    bundle_path.write_text(text, encoding="ascii")

    statuses = [e["status"].value for e in tree["probes"]]
    return FeedbackResult(bundle_path=bundle_path, local_report_path=local_path, audit=first,
                          probes_ok=statuses.count("ok"), probes_failed=len(statuses) - statuses.count("ok"),
                          tokens=len(tokens))

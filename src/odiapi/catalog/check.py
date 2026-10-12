"""Structure checks: extractor requirements and drift between two catalogs.

See docs/adr/0004-structure-catalog-and-contract.md.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

Requires = Mapping[str, Sequence[str]]


@dataclass
class RequirementReport:
    missing_tables: list[str] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)  # "TABLE.COLUMN"

    @property
    def ok(self) -> bool:
        return not self.missing_tables and not self.missing_columns

    def reasons(self) -> list[str]:
        return ([f"missing table {t}" for t in self.missing_tables]
                + [f"missing column {c}" for c in self.missing_columns])


def check_requirements(catalog: Mapping[str, Any], requires: Requires) -> RequirementReport:
    """Compare what an extractor needs with a catalog (live or saved)."""
    report = RequirementReport()
    tables = catalog["tables"]
    for table, columns in requires.items():
        if table not in tables:
            report.missing_tables.append(table)
            continue
        present = {c["name"] for c in tables[table]["columns"]}
        report.missing_columns += [f"{table}.{c}" for c in columns if c not in present]
    return report


@dataclass
class DriftReport:
    same_fingerprint: bool
    tables_only_in_expected: list[str] = field(default_factory=list)
    tables_only_in_live: list[str] = field(default_factory=list)
    columns_removed: list[str] = field(default_factory=list)
    columns_added: list[str] = field(default_factory=list)
    columns_type_changed: list[str] = field(default_factory=list)

    @property
    def breaking(self) -> bool:
        """Removed or retyped structure can break extractors; additions are informational."""
        return bool(self.tables_only_in_expected or self.columns_removed or self.columns_type_changed)


def compare_catalogs(expected: Mapping[str, Any], live: Mapping[str, Any]) -> DriftReport:
    """Structure-only comparison; never needs row content."""
    et, lt = expected["tables"], live["tables"]
    report = DriftReport(same_fingerprint=expected.get("fingerprint") == live.get("fingerprint"))
    report.tables_only_in_expected = sorted(set(et) - set(lt))
    report.tables_only_in_live = sorted(set(lt) - set(et))
    for name in sorted(set(et) & set(lt)):
        ec = {c["name"]: c["type"] for c in et[name]["columns"]}
        lc = {c["name"]: c["type"] for c in lt[name]["columns"]}
        report.columns_removed += [f"{name}.{c}" for c in sorted(set(ec) - set(lc))]
        report.columns_added += [f"{name}.{c}" for c in sorted(set(lc) - set(ec))]
        report.columns_type_changed += [f"{name}.{c} ({ec[c]} -> {lc[c]})"
                                        for c in sorted(set(ec) & set(lc)) if ec[c] != lc[c]]
    return report

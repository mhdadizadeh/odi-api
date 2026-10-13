"""Rule catalog loader (ADR 0012): YAML shipped in the package, validated when it is loaded."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CATALOG_FILE = Path(__file__).with_name("rules.yaml")
PRIMITIVES = frozenset({"attr_expr_refs", "condition_refs", "pass_through", "positional", "marker",
                        "lookup_chain", "opaque"})
STATUSES = frozenset({"confirmed", "hypothesis", "rejected"})
LAYERS = frozenset({"identity", "role", "edge", "naming"})
REQUIRED = ("id", "version", "status", "layer", "applies_to", "reads", "primitive", "evidence", "fixtures")


class RuleCatalogError(ValueError):
    """The catalog file breaks the rule format."""


@dataclass(frozen=True)
class Rule:
    id: str
    version: int
    status: str
    layer: str
    component_types: frozenset[str]
    reads: dict[str, list[str]]
    primitive: str
    params: dict[str, Any]
    emits: dict[str, Any]
    evidence: tuple[dict[str, Any], ...]
    fixtures: tuple[str, ...]
    probes: tuple[str, ...]


def parse_rules(document: dict[str, Any]) -> dict[str, Rule]:
    rules: dict[str, Rule] = {}
    for raw in document.get("rules") or []:
        missing = [k for k in REQUIRED if k not in raw]
        if missing:
            raise RuleCatalogError(f"rule {raw.get('id', '?')}: missing {', '.join(missing)}")
        if raw["primitive"] not in PRIMITIVES:
            raise RuleCatalogError(f"rule {raw['id']}: unknown primitive {raw['primitive']}")
        if raw["status"] not in STATUSES or raw["layer"] not in LAYERS:
            raise RuleCatalogError(f"rule {raw['id']}: unknown status or layer")
        if not raw["evidence"] or not raw["fixtures"]:
            raise RuleCatalogError(f"rule {raw['id']}: needs evidence and at least one fixture")
        if raw["id"] in rules:
            raise RuleCatalogError(f"duplicate rule id {raw['id']}")
        rules[raw["id"]] = Rule(
            id=raw["id"], version=int(raw["version"]), status=raw["status"], layer=raw["layer"],
            component_types=frozenset(raw["applies_to"].get("component_types", [])),
            reads={t: list(c) for t, c in raw["reads"].items()}, primitive=raw["primitive"],
            params=dict(raw.get("params") or {}), emits=dict(raw.get("emits") or {}),
            evidence=tuple(raw["evidence"]), fixtures=tuple(raw["fixtures"]), probes=tuple(raw.get("probes") or ()))
    return rules


def load_rules(path: Path = CATALOG_FILE) -> dict[str, Rule]:
    return parse_rules(yaml.safe_load(path.read_text()))

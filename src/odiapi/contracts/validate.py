"""Validation of contract documents and of the outgoing (feedback) counters (ADR 0021, 0015).

`validate_document` accepts the plain dictionaries `to_dict` produces, wrapped by `envelope`. It checks structure,
closed vocabularies and the source/derived rule; it never trusts a document just because it came from this code.
"""
from __future__ import annotations

import re
from typing import Any

from odiapi.contracts import core, model
from odiapi.contracts.core import ContractError, Origin, Reason

KIND_OF = {"Expression": "expression", "Operation": "operation", "WorkflowStep": "workflow_step",
           "PhysicalBinding": "physical_binding", "ProfileResult": "profile_result", "Graph": "graph",
           "SnapshotInfo": "snapshot", "SourceId": "source_id", "Evidence": "evidence", "Quality": "quality"}


def envelope(obj: Any) -> dict[str, Any]:
    kind = KIND_OF.get(type(obj).__name__)
    if kind is None:
        raise ContractError(f"no contract kind for {type(obj).__name__}")
    return {"contract": kind, "version": core.version_string(), "body": core.to_dict(obj)}


def _need(body: dict, *keys: str) -> None:
    missing = [k for k in keys if k not in body]
    if missing:
        raise ContractError(f"missing field(s): {', '.join(missing)}")


def _enum(value: Any, allowed: frozenset | set | type, what: str) -> None:
    values = {m.value for m in allowed} if isinstance(allowed, type) else set(allowed)
    if value not in values:
        raise ContractError(f"{what}: {value!r} is not in the vocabulary")


def _quality(q: Any, what: str = "quality") -> None:
    if q is None:
        return
    if not isinstance(q, dict):
        raise ContractError(f"{what}: not an object")
    _need(q, "states", "reasons", "validation")
    for dim, state in q["states"].items():
        _enum(dim, core.Dimension, f"{what} dimension")
        _enum(state, core.State, f"{what} state")
    for reason in q["reasons"]:
        _enum(reason, core.Reason, f"{what} reason")
    _enum(q["validation"], core.Validation, f"{what} validation")


def _derived_has_evidence(body: dict) -> None:
    origin = body.get("origin")
    _enum(origin, core.Origin, "origin")
    evidence = body.get("evidence")
    if origin == Origin.DERIVED.value:
        if not evidence or not evidence.get("rule_id") or not evidence.get("inputs"):
            raise ContractError("a derived item must cite a rule and at least one input")
    elif evidence is not None:
        raise ContractError("a source item must not carry derivation evidence")


def _node(n: dict, depth: int = 0) -> None:
    if depth > core.LIMITS.max_expression_depth:
        raise ContractError("expression tree is deeper than the limit")
    _need(n, "kind", "children")
    _enum(n["kind"], model.NODE_KINDS, "expression node kind")
    if n["kind"] == "unsupported" and not n.get("raw"):
        raise ContractError("an unsupported node must keep its raw text")
    for c in n["children"]:
        _node(c, depth + 1)


def _v_expression(b: dict) -> None:
    _need(b, "id", "origin", "raw_state", "owner", "scope", "quality")
    _derived_has_evidence(b)
    _enum(b["raw_state"], model.RAW_STATES, "raw_state")
    if b["raw_state"] != "present" and b.get("raw"):
        raise ContractError("raw text present although raw_state says otherwise")
    if b.get("tree") is not None:
        _node(b["tree"])
    _quality(b["quality"])


def _v_operation(b: dict) -> None:
    _need(b, "id", "origin", "kind", "ports", "inputs", "outputs", "quality")
    _derived_has_evidence(b)
    for p in b["ports"]:
        _enum(p["direction"], model.PORT_DIRECTIONS, "port direction")
    _quality(b["quality"])


def _v_step(b: dict) -> None:
    _need(b, "id", "origin", "raw_type", "position", "quality")
    _derived_has_evidence(b)
    _quality(b["quality"])


def _v_binding(b: dict) -> None:
    _need(b, "logical", "placement", "namespace", "quality")
    _enum(b["placement"], model.PLACEMENTS, "placement")
    _quality(b["quality"])


def _v_profile(b: dict) -> None:
    _need(b, "standard", "version", "profile", "supported", "omissions", "losses", "extensions", "reverse_links")
    for pair in b["reverse_links"]:
        if len(pair) != 2:
            raise ContractError("reverse link must be a pair")


def _v_graph(b: dict) -> None:
    _need(b, "snapshot_id", "nodes", "edges", "truncated", "hidden_nodes", "hidden_edges")
    ids = [n["id"] for n in b["nodes"]]
    if len(ids) != len(set(ids)):
        raise ContractError("duplicate node id")
    for n in b["nodes"]:
        _enum(n["kind"], model.GRAPH_KINDS, "node kind")
        _quality(n.get("quality"))
    known = set(ids)
    edge_ids = [e["id"] for e in b["edges"]]
    if len(edge_ids) != len(set(edge_ids)):
        raise ContractError("duplicate edge id")
    for e in b["edges"]:
        _enum(e["kind"], model.EDGE_KINDS, "edge kind")
        if e["source"] not in known or e["target"] not in known:
            raise ContractError("edge refers to a node that is not in the graph")
        _quality(e.get("quality"))
    if len(b["nodes"]) > core.LIMITS.max_graph_nodes or len(b["edges"]) > core.LIMITS.max_graph_edges:
        raise ContractError("graph exceeds the limits")
    if (b["hidden_nodes"] or b["hidden_edges"]) and not b["truncated"]:
        raise ContractError("hidden items require truncated=true")
    if b["root"] is not None and b["root"] not in known:
        raise ContractError("root is not a node of the graph")


def _v_snapshot(b: dict) -> None:
    _need(b, "snapshot_id", "schema_version", "model_version", "rule_catalog_version", "acquired_from",
          "acquired_to", "consistency", "capabilities")
    _enum(b["consistency"], core.Consistency, "consistency")


def _v_source_id(b: dict) -> None:
    _need(b, "namespace", "kind", "key", "resolved")
    if not b["resolved"] and not b.get("scope"):
        raise ContractError("an unresolved identity must be scoped")


def _v_evidence(b: dict) -> None:
    _need(b, "rule_id", "rule_version", "inputs")
    if not b["inputs"]:
        raise ContractError("evidence needs inputs")


VALIDATORS = {"expression": _v_expression, "operation": _v_operation, "workflow_step": _v_step,
              "physical_binding": _v_binding, "profile_result": _v_profile, "graph": _v_graph,
              "snapshot": _v_snapshot, "source_id": _v_source_id, "evidence": _v_evidence,
              "quality": lambda b: _quality(b)}


def validate_document(doc: Any) -> None:
    if not isinstance(doc, dict):
        raise ContractError("a document is an object")
    _need(doc, "contract", "version", "body")
    core.check_compatible(doc["version"])
    validator = VALIDATORS.get(doc["contract"])
    if validator is None:
        raise ContractError(f"unknown contract kind: {doc['contract']!r}")
    if not isinstance(doc["body"], dict):
        raise ContractError("body is an object")
    validator(doc["body"])


# -- outgoing (feedback) DTO: a different, much narrower contract than the local one -------------------------------
OUTGOING_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
OUTGOING_KEYS = frozenset({r.value for r in Reason}) | frozenset({
    "complete", "partial", "opaque", "known", "unknown", "unsupported", "not_applicable", "pending", "verified",
    "total", "resolved", "unresolved", "truncated", "budget_hits", "build_seconds_x100", "peak_memory_mb"})


def validate_outgoing(counters: Any) -> None:
    """A mapping of allowlisted vocabulary keys to non-negative integers; nothing else may leave production."""
    if not isinstance(counters, dict):
        raise ContractError("outgoing counters are an object")
    for key, value in counters.items():
        if not isinstance(key, str) or not OUTGOING_KEY.match(key) or key not in OUTGOING_KEYS:
            raise ContractError("outgoing key is not in the allowlist")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ContractError("outgoing value must be a non-negative integer")

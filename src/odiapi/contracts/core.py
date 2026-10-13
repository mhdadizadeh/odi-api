"""Versioned contracts of the dual representation (ADR 0021): vocabulary, identity, evidence, quality, snapshot.

Pure data, standard library only: no HTTP, UI, database or parser types. Every object serialises with `to_dict`
into a plain document that `odiapi.contracts.validate.validate_document` accepts, and `to_json` is deterministic.
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from typing import Any

CONTRACT_VERSION = (1, 2, 0)


def version_string(version: tuple[int, int, int] = CONTRACT_VERSION) -> str:
    return ".".join(str(p) for p in version)


class ContractError(ValueError):
    """A document or object breaks the contract."""


class Dimension(str, Enum):
    CAPTURE = "capture"
    PARSING = "parsing"
    BINDING = "binding"
    TYPE_DIALECT = "type_dialect"
    SEMANTIC_COVERAGE = "semantic_coverage"
    LINEAGE_COVERAGE = "lineage_coverage"


class State(str, Enum):
    KNOWN = "known"
    PARTIAL = "partial"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not_applicable"


class Validation(str, Enum):
    """Independent validation and production assurance; kept apart from every implementation state."""
    NOT_REQUIRED = "not_required"
    VERIFIED = "verified"
    PENDING = "pending"
    BLOCKED_EVIDENCE = "blocked_evidence"


class Origin(str, Enum):
    SOURCE = "source"          # a fact stored by ODI
    DERIVED = "derived"        # produced by a rule of this project: must carry evidence


class Consistency(str, Enum):
    CONSISTENT = "consistent"
    BEST_EFFORT = "best_effort"
    UNKNOWN = "unknown"


class Reason(str, Enum):
    """Closed vocabulary of reasons a quality value is below `known`. Counters in the feedback bundle use only these."""
    DANGLING_ATTRIBUTE_REFERENCE = "dangling_attribute_reference"
    UNRESOLVED_SOURCE_COLUMN = "unresolved_source_column"
    UNRESOLVED_TARGET_COLUMN = "unresolved_target_column"
    UNRESOLVED_LEAF = "unresolved_leaf"
    OPAQUE_COMPONENT = "opaque_component"
    NO_COLUMN_DEPENDENCY = "no_column_dependency"
    OBJECT_REFERENCE = "object_reference"
    COMPONENT_REFERENCE = "component_reference"
    ATTRIBUTE_CYCLE = "attribute_cycle"
    NO_TRACEABLE_SOURCE = "no_traceable_source"
    AMBIGUOUS_REFERENCE = "ambiguous_reference"
    ID_GUID_CONFLICT = "id_guid_conflict"
    CONTEXT_UNRESOLVED = "context_unresolved"
    PARSE_ERROR = "parse_error"
    PARSE_TIMEOUT = "parse_timeout"
    UNSUPPORTED_SYNTAX = "unsupported_syntax"
    EXPRESSION_TOO_LARGE = "expression_too_large"
    UNKNOWN_DIALECT = "unknown_dialect"
    UNKNOWN_FUNCTION = "unknown_function"
    UNBOUND_REFERENCE = "unbound_reference"
    TYPE_UNKNOWN = "type_unknown"
    PROPERTY_ENCODING_UNKNOWN = "property_encoding_unknown"
    BODY_UNAVAILABLE = "body_unavailable"
    BODY_ENCRYPTION_UNKNOWN = "body_encryption_unknown"
    CHUNK_MISSING = "chunk_missing"
    CHUNK_DUPLICATE = "chunk_duplicate"
    TRUNCATED_BY_BUDGET = "truncated_by_budget"
    STALE_SNAPSHOT = "stale_snapshot"
    SNAPSHOT_BEST_EFFORT = "snapshot_best_effort"


OPAQUE_REASONS = frozenset({Reason.OPAQUE_COMPONENT})

_STATE_RANK = {State.NOT_APPLICABLE: 0, State.KNOWN: 1, State.PARTIAL: 2, State.UNKNOWN: 3, State.UNSUPPORTED: 4}
_VALIDATION_RANK = {Validation.VERIFIED: 0, Validation.NOT_REQUIRED: 1, Validation.PENDING: 2,
                    Validation.BLOCKED_EVIDENCE: 3}


def worse(a: State, b: State) -> State:
    return a if _STATE_RANK[a] >= _STATE_RANK[b] else b


@dataclass(frozen=True)
class Quality:
    """Quality per applicable dimension plus reasons. A dimension that is absent counts as `unknown`: combining
    never lets missing data improve a value."""
    states: tuple[tuple[Dimension, State], ...] = ()
    reasons: tuple[Reason, ...] = ()
    validation: Validation = Validation.PENDING

    @classmethod
    def of(cls, states: dict[Dimension, State] | None = None, reasons: tuple[Reason, ...] | list[Reason] = (),
           validation: Validation = Validation.PENDING) -> "Quality":
        pairs = tuple(sorted((states or {}).items(), key=lambda kv: kv[0].value))
        return cls(pairs, tuple(sorted(set(reasons), key=lambda r: r.value)), validation)

    def get(self, dimension: Dimension) -> State:
        return dict(self.states).get(dimension, State.UNKNOWN)

    def combine(self, other: "Quality") -> "Quality":
        dims = {d for d, _ in self.states} | {d for d, _ in other.states}
        states = {d: worse(self.get(d), other.get(d)) for d in dims}
        validation = max(self.validation, other.validation, key=lambda v: _VALIDATION_RANK[v])
        return Quality.of(states, set(self.reasons) | set(other.reasons), validation)


@dataclass(frozen=True)
class SourceId:
    """Identity of an object: repository namespace, kind and native key. Labels never take part. An unresolved
    identity is scoped to the object that holds the reference, so two unresolved references are never merged."""
    namespace: str
    kind: str
    key: str
    guid: str | None = None
    scope: str | None = None
    resolved: bool = True

    def __post_init__(self) -> None:
        if not self.namespace or not self.kind or self.key == "":
            raise ContractError("identity needs namespace, kind and key")
        if not self.resolved and not self.scope:
            raise ContractError("an unresolved identity must be scoped to its owner")

    @property
    def id(self) -> str:
        if self.resolved:
            return f"{self.namespace}:{self.kind}:{self.key}"
        return f"{self.namespace}:{self.kind}:?{self.scope}/{self.key}"


@dataclass(frozen=True)
class EvidenceRef:
    table: str
    key: str
    field: str | None = None


@dataclass(frozen=True)
class Evidence:
    """Why a derived fact exists. Detailed locators are local-only (`local_only`) and never leave production."""
    rule_id: str
    rule_version: int
    inputs: tuple[EvidenceRef, ...]
    local_only: bool = True


@dataclass(frozen=True)
class SnapshotInfo:
    snapshot_id: str
    schema_version: str
    model_version: str
    rule_catalog_version: str
    acquired_from: str
    acquired_to: str
    consistency: Consistency = Consistency.BEST_EFFORT
    capabilities: tuple[str, ...] = ()


@dataclass(frozen=True)
class Limits:
    """Explicit bounds of the read service; a request over a bound is rejected or truncated visibly."""
    max_page_size: int = 500
    max_depth: int = 10
    max_graph_edges: int = 2000
    max_graph_nodes: int = 1000
    max_expression_bytes: int = 65536
    max_expression_depth: int = 64
    max_provenance_edges: int = 500


LIMITS = Limits()


# -- compatibility policy ---------------------------------------------------------------------------------------
def check_compatible(document_version: str, supported: tuple[int, int, int] = CONTRACT_VERSION) -> None:
    """Same major: accepted (a consumer ignores unknown fields; a newer minor only adds). Another major: rejected."""
    try:
        major, minor, patch = (int(p) for p in document_version.split("."))
    except (ValueError, AttributeError):
        raise ContractError(f"malformed contract version: {document_version!r}") from None
    if major != supported[0]:
        raise ContractError(f"contract major version {major} is not supported (supported: {supported[0]})")


# -- snapshot cursor ----------------------------------------------------------------------------------------------
def encode_cursor(snapshot_id: str, position: int, context: str = "") -> str:
    raw = json.dumps({"s": snapshot_id, "p": position, "c": context}, sort_keys=True, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str, expected_snapshot_id: str, expected_context: str = "") -> int:
    """Position of a cursor. A cursor of another snapshot or context is rejected, never silently reinterpreted."""
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode())
        snapshot_id, position, context = str(data["s"]), int(data["p"]), str(data["c"])
    except (binascii.Error, ValueError, KeyError, TypeError):
        raise ContractError("malformed cursor") from None
    if snapshot_id != expected_snapshot_id:
        raise ContractError("cursor belongs to another snapshot")
    if context != expected_context:
        raise ContractError("cursor belongs to another context")
    if position < 0:
        raise ContractError("malformed cursor")
    return position


# -- deterministic serialisation ------------------------------------------------------------------------------------
def to_dict(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if is_dataclass(obj) and not isinstance(obj, type):
        out = {f.name: to_dict(getattr(obj, f.name)) for f in fields(obj)}
        if isinstance(obj, Quality):
            out["states"] = {d.value: s.value for d, s in obj.states}
        return out
    if isinstance(obj, (tuple, list)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    return obj


def to_json(obj: Any) -> str:
    return json.dumps(to_dict(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


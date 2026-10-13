"""Versioned contracts of the dual representation (ADR 0021). Pure data and validation; no HTTP or UI imports."""
from odiapi.contracts.core import (  # noqa: F401
    CONTRACT_VERSION, LIMITS, OPAQUE_REASONS, ContractError, Consistency, Dimension, Evidence, EvidenceRef, Limits,
    Origin, Quality, Reason, SnapshotInfo, SourceId, State, Validation, check_compatible, decode_cursor,
    encode_cursor, to_dict, to_json, version_string, worse,
)
from odiapi.contracts.model import (  # noqa: F401
    ExprNode, Expression, Graph, GraphEdge, GraphNode, GraphPort, Operation, PhysicalBinding, Port, ProfileResult,
    WorkflowStep,
)
from odiapi.contracts.validate import envelope, validate_document, validate_outgoing  # noqa: F401


def legacy_completeness(reasons) -> str:
    """Adapter for the legacy three-value status (complete | partial | opaque) used by the API since Phase 4C."""
    reasons = set(reasons)
    if reasons & {r.value for r in OPAQUE_REASONS}:
        return "opaque"
    return "partial" if reasons else "complete"

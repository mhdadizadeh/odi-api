"""Invented fixtures for the contracts (W02): colliding identities, duplicate labels, contexts, ambiguity,
many-to-many origins and operator-sensitive expressions. No content is copied from any real repository."""
from odiapi.contracts import (
    Evidence, EvidenceRef, ExprNode, Expression, Graph, GraphEdge, GraphNode, GraphPort, Origin, PhysicalBinding,
    ProfileResult, Quality, Reason, SourceId, State, Dimension, Validation,
)

KNOWN = Quality.of({Dimension.CAPTURE: State.KNOWN, Dimension.PARSING: State.KNOWN}, validation=Validation.PENDING)


def two_repositories():
    """The same native key in two repositories: two different identities."""
    return SourceId("repo-a", "mapping", "11", guid="g-11"), SourceId("repo-b", "mapping", "11", guid="g-11")


def duplicate_labels():
    """Two datastores that display the same label: the label never decides identity."""
    return [GraphNode(SourceId("repo-a", "datastore", k).id, "dataset", "ORDERS", source_id=SourceId("repo-a", "datastore", k).id)
            for k in ("100", "200")]


def unresolved_scoped():
    """The same unresolved text in two mappings: two scoped nodes, never one merged node."""
    return (SourceId("repo-a", "datastore", "NOPE", scope="mapping:11", resolved=False),
            SourceId("repo-a", "datastore", "NOPE", scope="mapping:12", resolved=False))


def multi_context_bindings():
    logical = SourceId("repo-a", "datastore", "100").id
    return [PhysicalBinding(logical, "configured", "srv-1", "DEV_SCHEMA", "ORDERS", context="DEV", catalog=None),
            PhysicalBinding(logical, "configured", "srv-1", "PRD_SCHEMA", "ORDERS", context="PRD", catalog=None),
            PhysicalBinding(logical, "observed", "srv-1", "PRD_SCHEMA", "ORDERS", context="PRD", catalog=None)]


def ambiguous_expression():
    return Expression(id="repo-a:expression:900", origin=Origin.SOURCE, raw_state="present", owner="repo-a:attribute:5",
                      scope="mapping:11", raw="A + B", tree=ExprNode("operator", "+", (
                          ExprNode("column", "A"), ExprNode("column", "B"))),
                      quality=Quality.of({Dimension.BINDING: State.PARTIAL}, [Reason.AMBIGUOUS_REFERENCE]))


def many_to_many_origin():
    return ProfileResult("openlineage", "1.x", "column-lineage", supported=("direct",), omissions=("expression text",),
                         losses=("operator order",), extensions=("odiapi:rule",),
                         reverse_links=(("out-1", "repo-a:attribute:1"), ("out-1", "repo-a:attribute:2"),
                                        ("out-2", "repo-a:attribute:1")))


def arithmetic(op: str, left: str, right: str) -> Expression:
    tree = ExprNode("operator", op, (ExprNode("column", left), ExprNode("column", right)))
    return Expression(id=f"repo-a:expression:{op}{left}{right}", origin=Origin.SOURCE, raw_state="present",
                      owner="repo-a:attribute:1", scope="mapping:11", raw=f"{left} {op} {right}", tree=tree,
                      quality=KNOWN)


def derived_expression_with_evidence():
    ev = Evidence("edge.direct.attribute-expression", 1,
                  (EvidenceRef("SNP_MAP_EXPR", "21"), EvidenceRef("SNP_MAP_EXPR_REF", "31", "I_REF_MAP_ATTR")))
    return Expression(id="repo-a:expression:d1", origin=Origin.DERIVED, raw_state="missing", owner="repo-a:attribute:1",
                      scope="mapping:11", quality=KNOWN, evidence=ev)


def sample_graph() -> Graph:
    nodes = (GraphNode("n1", "dataset", "SRC", ports=(GraphPort("n1.x", "X", "out"),)),
             GraphNode("n2", "operation", "EXPRESSION", ports=(GraphPort("n2.a", "A", "in"), GraphPort("n2.z", "Z", "out"))),
             GraphNode("n3", "dataset", "TGT", ports=(GraphPort("n3.t", "T1", "in"),)))
    edges = (GraphEdge("e1", "n1", "n2", "direct", "n1.x", "n2.a"), GraphEdge("e2", "n2", "n3", "direct", "n2.z", "n3.t"))
    return Graph("snap-1", "n1", nodes, edges)

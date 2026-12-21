"""Navigate one containment level at a time without altering the graph."""

from collections import Counter
from uuid import UUID

from project_org.model.edge import RelationType
from project_org.model.graph import ProjectGraph
from project_org.model.node import NodeType
from project_org.query.context import node_summary, page, text_summary


def ordered_nodes(nodes):
    return sorted(
        nodes,
        key=lambda node: (node.name.casefold(), str(node.id)),
    )


def list_node_page(
    graph: ProjectGraph,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    nodes = ordered_nodes(graph.list_nodes())
    result = page(nodes, limit, offset)
    result["items"] = [
        node_summary(node)
        for node in result["items"]
    ]
    return result


def browse_node(
    graph: ProjectGraph,
    node_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    if node_id is None:
        roots = [
            node for node in graph.list_nodes()
            if node.node_type == NodeType.PROJECT
            and graph.get_parent(node.id) is None
        ]
        if len(roots) != 1:
            raise ValueError(
                "Specify a node ID when there is not exactly one project root."
            )
        node_id = roots[0].id

    node = graph.get_node(node_id)
    parents = {}
    child_counts = Counter()
    relation_counts = Counter()

    for edge in graph.list_edges():
        relation_counts[edge.source_node_id] += 1
        if edge.target_node_id != edge.source_node_id:
            relation_counts[edge.target_node_id] += 1

        if edge.relation_type == RelationType.CONTAINS:
            parents[edge.target_node_id] = edge.source_node_id
            child_counts[edge.source_node_id] += 1

    ancestors = []
    parent_id = parents.get(node_id)
    cursor = parent_id

    while cursor is not None:
        ancestor = graph.get_node(cursor)
        ancestors.append({
            "id": str(cursor),
            "name": text_summary(ancestor.name),
        })
        cursor = parents.get(cursor)

    ancestors.reverse()

    children = page(
        ordered_nodes(graph.list_children(node_id)),
        limit,
        offset,
    )
    children["items"] = [
        {
            **node_summary(child),
            "child_count": child_counts[child.id],
        }
        for child in children["items"]
    ]

    return {
        "node": node_summary(node),
        "parent_id": str(parent_id) if parent_id is not None else None,
        "ancestors": ancestors[-8:],
        "omitted_ancestor_count": max(0, len(ancestors) - 8),
        "child_count": child_counts[node_id],
        "edge_count": relation_counts[node_id],
        "children": children,
    }


def edge_page(
    graph: ProjectGraph,
    node_id: UUID,
    limit=20,
    offset=0,
) -> dict:
    edges = sorted(
        graph.get_edges(node_id),
        key=lambda edge: (
            edge.relation_type.value,
            str(edge.source_node_id),
            str(edge.target_node_id),
            str(edge.id),
        ),
    )
    result = page(edges, limit, offset)
    result["items"] = [
        {
            "id": str(edge.id),
            "source_node_id": str(edge.source_node_id),
            "target_node_id": str(edge.target_node_id),
            "relation_type": edge.relation_type.value,
            "status": edge.status.value,
            "meaning": (
                text_summary(edge.meaning)
                if edge.meaning is not None else None
            ),
        }
        for edge in result["items"]
    ]
    return result
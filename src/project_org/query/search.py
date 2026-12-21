"""Find stored nodes inside a containment subtree using literal text."""

from collections import defaultdict
from uuid import UUID

from project_org.model.edge import RelationType
from project_org.model.graph import ProjectGraph
from project_org.model.node import NodeType
from project_org.query.context import node_summary, page, text_summary
from project_org.query.navigation import ordered_nodes


def search_nodes(
    graph: ProjectGraph,
    query: str,
    *,
    within: UUID | None = None,
    node_type: NodeType | str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """Search the selected node and its containment descendants.

    Match case-insensitive literal substrings in name, purpose, source path,
    and qualified name. Do not read source files or infer semantic similarity.
    Relationship edges other than contains never expand the search scope.
    Pagination assumes the stored graph remains unchanged between requests.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search text must not be blank.")

    query = query.strip()
    if len(query) > 256:
        raise ValueError("Search text must not exceed 256 characters.")

    page([], limit, offset)
    selected_type = NodeType(node_type) if node_type is not None else None

    parents = {}
    children = defaultdict(list)

    for edge in graph.list_edges():
        if edge.relation_type == RelationType.CONTAINS:
            parents[edge.target_node_id] = edge.source_node_id
            children[edge.source_node_id].append(edge.target_node_id)

    if within is None:
        roots = [
            node for node in graph.list_nodes()
            if node.node_type == NodeType.PROJECT
            and node.id not in parents
        ]
        if len(roots) != 1:
            raise ValueError(
                "Specify --within when there is not exactly one project root."
            )
        within = roots[0].id

    scope = graph.get_node(within)
    scope_ids = set()
    pending = [scope.id]

    while pending:
        node_id = pending.pop()
        if node_id in scope_ids:
            continue

        scope_ids.add(node_id)
        pending.extend(children[node_id])

    needle = query.casefold()
    matches = []
    matched_fields = {}

    for node_id in scope_ids:
        node = graph.get_node(node_id)

        if selected_type is not None and node.node_type != selected_type:
            continue

        fields = {
            "name": node.name,
            "purpose": node.responsibility.purpose,
        }
        if node.source is not None:
            fields["source_path"] = node.source.relative_path
            fields["qualified_name"] = node.source.qualified_name or ""

        found = [
            name for name, value in fields.items()
            if needle in value.casefold()
        ]
        if found:
            matches.append(node)
            matched_fields[node.id] = found

    result = page(ordered_nodes(matches), limit, offset)
    items = []

    for node in result["items"]:
        ancestors = []
        cursor = parents.get(node.id)

        while cursor is not None:
            ancestor = graph.get_node(cursor)
            ancestors.append({
                "id": str(cursor),
                "name": text_summary(ancestor.name),
            })
            cursor = parents.get(cursor)

        ancestors.reverse()
        parent_id = parents.get(node.id)

        items.append({
            **node_summary(node),
            "matched_fields": matched_fields[node.id],
            "parent_id": str(parent_id) if parent_id is not None else None,
            "ancestors": ancestors[-8:],
            "omitted_ancestor_count": max(0, len(ancestors) - 8),
            "child_count": len(children[node.id]),
        })

    result["items"] = items
    result.update({
        "query": text_summary(query),
        "match_mode": "case_insensitive_literal_substring",
        "scope": node_summary(scope),
        "scope_includes_self": True,
        "scope_node_count": len(scope_ids),
        "node_type_filter": (
            selected_type.value
            if selected_type is not None else None
        ),
    })

    return result
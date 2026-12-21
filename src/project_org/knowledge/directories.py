"""Prepare directory containment while preserving existing node identities."""

from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID

from project_org.model.edge import Edge, RelationType
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import (
    Node,
    NodeType,
    Responsibility,
    ReviewStatus,
    SourceReference,
)


@dataclass(frozen=True)
class DirectoryResult:
    graph: ProjectGraph
    file_parents: dict[str, UUID]
    created: int
    moved_files: int


def prepare_directories(
    graph: ProjectGraph,
    project_id: UUID,
    paths: list[str],
) -> DirectoryResult:
    """Create source directories and migrate eligible flat file containment.

    Only proposed, unexplained root-to-file edges qualify for legacy migration.
    Confirmed edges and custom parents are never silently replaced.
    Directory references describe structural paths, not observed file contents.
    """
    root = graph.get_node(project_id)
    if (
        root.node_type != NodeType.PROJECT
        or graph.get_parent(project_id) is not None
    ):
        raise GraphError("Directory preparation requires a project root.")

    file_paths = {
        SourceReference(relative_path=path).relative_path
        for path in paths
    }
    directories = {}
    files = {}

    for node in graph.list_nodes():
        if (
            node.source is None
            or node.node_type not in (NodeType.FILE, NodeType.DIRECTORY)
        ):
            continue

        source = node.source
        if source.qualified_name is not None or source.start_line is not None:
            raise GraphError(
                "File and directory references must not locate declarations."
            )

        collection = (
            directories if node.node_type == NodeType.DIRECTORY else files
        )
        if source.relative_path in collection:
            raise GraphError(f"Duplicate source path: {source.relative_path}")
        collection[source.relative_path] = node

    file_paths.update(files)
    directory_paths = set(directories)

    for path in file_paths | set(directories):
        directory_paths.update(
            str(parent)
            for parent in PurePosixPath(path).parents
            if str(parent) != "."
        )

    if directory_paths & file_paths:
        raise GraphError(
            "A source path cannot be both a directory and a file."
        )

    additions = []
    for path in sorted(
        directory_paths,
        key=lambda value: (value.count("/"), value),
    ):
        if path not in directories:
            node = Node(
                name=PurePosixPath(path).name,
                node_type=NodeType.DIRECTORY,
                responsibility=Responsibility(
                    purpose="Purpose has not been documented.",
                ),
                source=SourceReference(relative_path=path),
            )
            directories[path] = node
            additions.append(node)

    def parent_for(path: str) -> UUID:
        parent = str(PurePosixPath(path).parent)
        return project_id if parent == "." else directories[parent].id

    expected = {
        node.id: parent_for(path)
        for path, node in directories.items()
    }
    expected.update({
        node.id: parent_for(path)
        for path, node in files.items()
    })

    file_ids = {node.id for node in files.values()}
    replacements = {}
    new_edges = []
    moved = 0
    containment = {
        edge.target_node_id: edge
        for edge in graph.list_edges()
        if edge.relation_type == RelationType.CONTAINS
    }

    for node_id, parent_id in expected.items():
        edge = containment.get(node_id)

        if edge is None:
            new_edges.append(Edge(
                source_node_id=parent_id,
                target_node_id=node_id,
                relation_type=RelationType.CONTAINS,
            ))
        elif edge.source_node_id != parent_id:
            if (
                node_id not in file_ids
                or edge.source_node_id != project_id
                or edge.status != ReviewStatus.PROPOSED
                or edge.meaning is not None
            ):
                raise GraphError(
                    f"Containment needs manual review for node: {node_id}"
                )

            data = edge.model_dump()
            data["source_node_id"] = parent_id
            replacements[edge.id] = Edge.model_validate(data)
            moved += 1

    result = ProjectGraph()

    for node in (*graph.list_nodes(), *additions):
        result.add_node(node)

    for edge in graph.list_edges():
        result.add_edge(replacements.get(edge.id, edge))

    for edge in new_edges:
        result.add_edge(edge)

    return DirectoryResult(
        graph=result,
        file_parents={
            path: parent_for(path)
            for path in file_paths
        },
        created=len(additions),
        moved_files=moved,
    )
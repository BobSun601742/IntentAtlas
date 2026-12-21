"""Manage an in-memory knowledge graph with a containment forest."""

from enum import Enum
from uuid import UUID

from project_org.model.edge import Edge, RelationType
from project_org.model.node import Node, SourceReference


class GraphError(ValueError):
    """Report a violation of graph membership or structural rules."""


class Direction(str, Enum):
    OUTGOING = "outgoing"
    INCOMING = "incoming"
    BOTH = "both"


class ProjectGraph:
    """Own validated nodes and edges in memory.

    Containment is a forest: multiple roots and isolated nodes are allowed.
    Other relationship types may contain cycles.
    Duplicate IDs and duplicate directed relationship triples are rejected.
    Public reads return immutable models inside tuple snapshots.
    This initial implementation is single-threaded and has no persistence.
    """

    def __init__(self) -> None:
        self._nodes: dict[UUID, Node] = {}
        self._edges: dict[UUID, Edge] = {}
        self._parents: dict[UUID, UUID] = {}
        self._triples: set[tuple[UUID, RelationType, UUID]] = set()

    def add_node(self, node: Node) -> None:
        """Validate a node before inserting it; never overwrite an existing ID."""
        if not isinstance(node, Node):
            raise TypeError("Expected a Node instance.")

        candidate = Node.model_validate(node.model_dump())

        if candidate.id in self._nodes:
            raise GraphError(f"Node ID already exists: {candidate.id}")

        self._nodes[candidate.id] = candidate

    def update_node_source(
        self,
        node_id: UUID,
        source: SourceReference,
    ) -> Node:
        """Replace source observations while preserving identity and semantic fields.

        Validation completes before the graph changes. This operation does not
        determine whether a declaration has been matched to the correct node.
        """
        current = self.get_node(node_id)

        if not isinstance(source, SourceReference):
            raise TypeError(
                "Expected a SourceReference instance."
            )

        data = current.model_dump()
        data["source"] = source.model_dump()

        updated = Node.model_validate(data)

        self._nodes[node_id] = updated
        return updated

    def get_node(self, node_id: UUID) -> Node:
        """Return an existing node or raise GraphError."""
        try:
            return self._nodes[node_id]
        except KeyError:
            raise GraphError(f"Node does not exist: {node_id}") from None

    def list_nodes(self) -> tuple[Node, ...]:
        return tuple(self._nodes.values())

    def get_edge(self, edge_id: UUID) -> Edge:
        try:
            return self._edges[edge_id]
        except KeyError:
            raise GraphError(f"Edge does not exist: {edge_id}") from None

    def list_edges(self) -> tuple[Edge, ...]:
        return tuple(self._edges.values())

    def get_parent(self, node_id: UUID) -> Node | None:
        """Return the containment parent, if present."""
        self.get_node(node_id)

        parent = self._parents.get(node_id)
        return self.get_node(parent) if parent is not None else None

    def list_children(self, node_id: UUID) -> tuple[Node, ...]:
        """Return direct containment children, not all descendants."""
        self.get_node(node_id)

        return tuple(
            self.get_node(edge.target_node_id)
            for edge in self._edges.values()
            if edge.relation_type == RelationType.CONTAINS
            and edge.source_node_id == node_id
        )

    def add_edge(self, edge: Edge) -> None:
        """Check every constraint before committing a relationship.

        Proposed edges participate in structural checks just like confirmed ones.
        Failed validation leaves the graph unchanged.
        """
        if not isinstance(edge, Edge):
            raise TypeError("Expected an Edge instance.")

        candidate = Edge.model_validate(edge.model_dump())

        if candidate.id in self._edges:
            raise GraphError(f"Edge ID already exists: {candidate.id}")

        self.get_node(candidate.source_node_id)
        self.get_node(candidate.target_node_id)

        triple = (candidate.source_node_id, candidate.relation_type, candidate.target_node_id)
        if triple in self._triples:
            raise GraphError("This directed relationship already exists.")

        if candidate.relation_type == RelationType.CONTAINS:
            if self.get_parent(candidate.target_node_id) is not None:
                raise GraphError(
                    "A node can have at most one containment parent."
                )

            ancestor: Node | None = self.get_node(candidate.source_node_id)

            while ancestor is not None:
                if ancestor.id == candidate.target_node_id:
                    raise GraphError(
                        "Containment relationships cannot form a cycle."
                    )

                ancestor = self.get_parent(ancestor.id)

            self._parents[candidate.target_node_id] = candidate.source_node_id

        self._triples.add(triple)
        self._edges[candidate.id] = candidate

    def get_edges(
        self,
        node_id: UUID,
        relation_type: RelationType | None = None,
        direction: Direction = Direction.BOTH,
    ) -> tuple[Edge, ...]:
        """Filter incident edges by relation type and direction."""
        self.get_node(node_id)
        direction = Direction(direction)

        if relation_type is not None:
            relation_type = RelationType(relation_type)

        result = []

        for edge in self._edges.values():
            if relation_type is not None and edge.relation_type != relation_type:
                continue

            outgoing = edge.source_node_id == node_id
            incoming = edge.target_node_id == node_id

            if (
                (direction == Direction.OUTGOING and outgoing)
                or (direction == Direction.INCOMING and incoming)
                or (direction == Direction.BOTH and (outgoing or incoming))
            ):
                result.append(edge)

        return tuple(result)

    def get_neighbors(
        self,
        node_id: UUID,
        relation_type: RelationType | None = None,
        direction: Direction = Direction.BOTH,
    ) -> tuple[Node, ...]:
        """Return unique adjacent nodes; a self-loop includes the node itself."""
        neighbors: dict[UUID, Node] = {}

        for edge in self.get_edges(node_id, relation_type, direction):
            other_id = (
                edge.target_node_id
                if edge.source_node_id == node_id
                else edge.source_node_id
            )
            neighbors[other_id] = self.get_node(other_id)

        return tuple(neighbors.values())
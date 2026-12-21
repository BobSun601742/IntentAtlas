"""Define directed relationships between nodes without resolving endpoints."""

from enum import Enum
from typing import Self
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from project_org.model.node import NonEmptyText, ReviewStatus, SchemaModel


class RelationType(str, Enum):
    """Define the initial supported relationship vocabulary.

    CONTAINS: parent -> child.
    CALLS: caller -> callee.
    DEPENDS_ON: dependent -> dependency.
    IMPLEMENTS: implementation -> capability or interface.
    TESTED_BY: subject under test -> test node.
    """

    CONTAINS = "contains"
    CALLS = "calls"
    DEPENDS_ON = "depends_on"
    IMPLEMENTS = "implements"
    TESTED_BY = "tested_by"


class Edge(SchemaModel):
    """Represent one directed relationship with a persistent identity.

    Confirmed means the relationship declaration was accepted, not proven.
    None for meaning indicates that no extra explanation was supplied.
    Graph validates endpoint existence, containment cycles, and ownership.
    """

    source_node_id: UUID
    target_node_id: UUID
    relation_type: RelationType
    id: UUID = Field(default_factory=uuid4)
    status: ReviewStatus = ReviewStatus.PROPOSED
    meaning: NonEmptyText | None = None

    @model_validator(mode="after")
    def validate_local_constraints(self) -> Self:
        if (
            self.relation_type == RelationType.CONTAINS
            and self.source_node_id == self.target_node_id
        ):
            raise ValueError("A node cannot contain itself.")
        return self
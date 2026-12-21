"""Define validated black-box nodes without storage or agent dependencies."""

from pathlib import PureWindowsPath
from enum import Enum
from typing import Annotated, Self
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


NonEmptyText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]


class SchemaModel(BaseModel):
    """Reject unknown fields and prevent in-place field replacement."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class KnowledgeStatus(str, Enum):
    UNKNOWN = "unknown"
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"


class ReviewStatus(str, Enum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"


class NodeType(str, Enum):
    PROJECT = "project"
    SUBSYSTEM = "subsystem"
    CAPABILITY = "capability"
    MODULE = "module"
    PACKAGE = "package"
    DIRECTORY = "directory"
    FILE = "file"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    INTERFACE = "interface"
    DATA_TYPE = "data_type"
    TEST = "test"
    EXTERNAL_SERVICE = "external_service"


class FactSet(SchemaModel):
    """Distinguish missing knowledge from an explicitly empty declaration.

    Confirmed means the declaration was accepted, not proven by tests.
    """

    status: KnowledgeStatus = KnowledgeStatus.UNKNOWN
    items: tuple[NonEmptyText, ...] = ()

    @model_validator(mode="after")
    def validate_unknown_state(self) -> Self:
        if self.status == KnowledgeStatus.UNKNOWN and self.items:
            raise ValueError("Unknown facts must not contain assertions.")
        return self


class Responsibility(SchemaModel):
    """Describe the intended purpose and its review state."""

    purpose: NonEmptyText
    status: ReviewStatus = ReviewStatus.PROPOSED
    non_responsibilities: FactSet = Field(default_factory=FactSet)


class Contract(SchemaModel):
    """Store behavior declarations; this model does not execute them."""

    preconditions: FactSet = Field(default_factory=FactSet)
    postconditions: FactSet = Field(default_factory=FactSet)
    invariants: FactSet = Field(default_factory=FactSet)
    side_effects: FactSet = Field(default_factory=FactSet)
    failure_modes: FactSet = Field(default_factory=FactSet)


class ValueSpec(SchemaModel):
    """Describe a value's program type separately from its meaning.

    A missing declared_type means the program type has not been specified.
    """

    name: NonEmptyText
    meaning: NonEmptyText
    declared_type: NonEmptyText | None = None
    status: ReviewStatus = ReviewStatus.PROPOSED
    constraints: FactSet = Field(default_factory=FactSet)


class Operation(SchemaModel):
    """Own the inputs, outputs, and contract of one public operation.

    Node-level declarations also apply; this contract does not override them.
    """

    name: NonEmptyText
    inputs: tuple[ValueSpec, ...] = ()
    outputs: tuple[ValueSpec, ...] = ()
    contract: Contract = Field(default_factory=Contract)

    @model_validator(mode="after")
    def validate_value_names(self) -> Self:
        for label, values in (("input", self.inputs), ("output", self.outputs)):
            names = [value.name for value in values]
            if len(names) != len(set(names)):
                raise ValueError(f"Duplicate {label} names in operation {self.name!r}.")
        return self


class SourceReference(SchemaModel):
    """Locate a source file or declaration without assigning persistent identity.

    Paths use project-relative POSIX notation, even on Windows.
    Lines are one-based and inclusive. Hashes describe the entire source file.
    qualified_name and line numbers are observations, not stable matching keys.
    """

    relative_path: NonEmptyText
    qualified_name: NonEmptyText | None = None
    start_line: int | None = Field(
        default=None,
        strict=True,
        ge=1,
    )
    end_line: int | None = Field(
        default=None,
        strict=True,
        ge=1,
    )
    content_hash: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        path = value.replace("\\", "/")

        if (
            path.startswith("/")
            or PureWindowsPath(path).drive
            or any(
                part in ("", ".", "..")
                for part in path.split("/")
            )
            or any(
                ord(character) < 32
                for character in path
            )
        ):
            raise ValueError(
                "Source path must be project-relative without traversal."
            )

        return path

    @model_validator(mode="after")
    def validate_line_range(self) -> Self:
        if (self.start_line is None) != (self.end_line is None):
            raise ValueError(
                "Source line range needs both start_line and end_line."
            )

        if (
            self.start_line is not None
            and self.end_line < self.start_line
        ):
            raise ValueError(
                "end_line must not precede start_line."
            )

        if (
            self.qualified_name is not None
            and self.start_line is None
        ):
            raise ValueError(
                "A declaration reference requires a line range."
            )

        return self


class Node(SchemaModel):
    """Represent a logical or implementation node with a persistent identity.

    Preserve id when loading, renaming, or updating an existing node.
    An empty operations tuple does not prove the interface is complete.
    Logical nodes may have no source reference. Relationships are stored as edges.
    """

    name: NonEmptyText
    node_type: NodeType
    responsibility: Responsibility
    id: UUID = Field(default_factory=uuid4)
    operations: tuple[Operation, ...] = ()
    interface_status: KnowledgeStatus = KnowledgeStatus.UNKNOWN
    contract: Contract = Field(default_factory=Contract)
    source: SourceReference | None = None

    @model_validator(mode="after")
    def validate_operations(self) -> Self:
        if (
            self.interface_status == KnowledgeStatus.UNKNOWN
            and self.operations
        ):
            raise ValueError(
                "A populated interface must be proposed or confirmed."
            )

        names = [
            operation.name
            for operation in self.operations
        ]

        if len(names) != len(set(names)):
            raise ValueError(
                "Operation names must be unique within a node."
            )

        return self
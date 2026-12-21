"""Define the persistence boundary for project knowledge graphs."""

from abc import ABC, abstractmethod

from project_org.model.graph import ProjectGraph


class StorageError(RuntimeError):
    """Report a failed persistence operation or invalid stored document."""


class SnapshotRepository(ABC):
    """Save and load graphs without exposing a specific storage format."""

    @abstractmethod
    def save(self, graph: ProjectGraph) -> None:
        """Save a complete graph snapshot or raise StorageError."""
        raise NotImplementedError

    @abstractmethod
    def load(self) -> ProjectGraph:
        """Return a validated graph or raise StorageError."""
        raise NotImplementedError

# Compatibility for clients of the original JSON snapshot API.
KnowledgeRepository = SnapshotRepository

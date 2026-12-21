"""Persist versioned graph snapshots as local UTF-8 JSON files."""

import json
import os
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Literal

from pydantic import model_validator

from project_org.model.edge import Edge
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, SchemaModel
from project_org.storage.repository import SnapshotRepository, StorageError


class GraphDocument(SchemaModel):
    """Represent format 2, accepting format 1 through an in-memory migration."""

    schema_version: Literal[2]
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]

    @model_validator(mode="before")
    @classmethod
    def validate_document_header(cls, data: object) -> object:
        if not isinstance(data, dict):
            raise ValueError(
                "A graph document must be an object."
            )

        version = data.get("schema_version")

        if type(version) is not int or version not in (1, 2):
            raise ValueError(
                "Only integer schema_version 1 and 2 are supported."
            )

        for collection in ("nodes", "edges"):
            records = data.get(collection)

            if not isinstance(records, (list, tuple)):
                raise ValueError(
                    f"{collection} must be an array."
                )

            for record in records:
                if not isinstance(record, dict) or "id" not in record:
                    raise ValueError(
                        f"Every stored {collection} record needs an id."
                    )

                if (
                    version == 1
                    and collection == "nodes"
                    and "source" in record
                ):
                    raise ValueError(
                        "Source references require schema_version 2."
                    )

        # Migration changes only this input copy; reading never rewrites the file.
        return {
            **data,
            "schema_version": 2,
        }

    def to_graph(self) -> ProjectGraph:
        """Recheck membership, uniqueness, and containment constraints."""
        graph = ProjectGraph()

        for node in self.nodes:
            graph.add_node(node)

        for edge in self.edges:
            graph.add_edge(edge)

        return graph


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate keys instead of silently accepting the last value."""
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")

        result[key] = value

    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"Nonstandard JSON constant: {value}")


class LocalRepository(SnapshotRepository):
    """Store one full graph snapshot at the configured file path.

    Writes replace the target only after a sibling temporary file is closed.
    Concurrent writers are not coordinated; this is a single-writer backend.
    Missing or invalid files raise StorageError rather than returning empty data.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()

    def save(self, graph: ProjectGraph) -> None:
        """Validate and serialize before replacing any existing snapshot."""
        if not isinstance(graph, ProjectGraph):
            raise TypeError("Expected a ProjectGraph instance.")

        temporary_path: Path | None = None

        try:
            document = GraphDocument.model_validate({
                "schema_version": 2,
                "nodes": [
                    node.model_dump(mode="json")
                    for node in graph.list_nodes()
                ],
                "edges": [
                    edge.model_dump(mode="json")
                    for edge in graph.list_edges()
                ],
            })

            document.to_graph()
            payload = document.model_dump_json(indent=2) + "\n"

            self.path.parent.mkdir(parents=True, exist_ok=True)

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary_path = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())

            os.replace(temporary_path, self.path)

        except (OSError, ValueError, TypeError) as exc:
            raise StorageError(
                f"Cannot save graph to {self.path}: {exc}"
            ) from exc

        finally:
            if temporary_path is not None:
                # Cleanup is best-effort and must not hide the original error.
                with suppress(OSError):
                    temporary_path.unlink(missing_ok=True)

    def load(self) -> ProjectGraph:
        """Load all nodes before edges, then validate the complete snapshot."""
        try:
            raw = json.loads(
                self.path.read_text(encoding="utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )

            return GraphDocument.model_validate(raw).to_graph()

        except (OSError, ValueError, TypeError) as exc:
            raise StorageError(
                f"Cannot load graph from {self.path}: {exc}"
            ) from exc
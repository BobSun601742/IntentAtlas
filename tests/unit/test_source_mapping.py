"""Verify source observations, semantic preservation, and format migration."""

import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from project_org.model.edge import Edge
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import (
    Contract,
    FactSet,
    Node,
    Responsibility,
    SourceReference,
)
from project_org.storage.local import LocalRepository
from project_org.storage.repository import StorageError


class SourceMappingTests(unittest.TestCase):
    def setUp(self):
        self.graph = ProjectGraph()

        self.node = Node(
            name="plan",
            node_type="function",
            responsibility=Responsibility(
                purpose="Plan a route.",
                status="confirmed",
            ),
            contract=Contract(
                side_effects=FactSet(status="confirmed"),
            ),
        )

        self.graph.add_node(self.node)

    def reference(self, **changes):
        data = dict(
            relative_path="src/planner.py",
            qualified_name="plan",
            start_line=10,
            end_line=20,
            content_hash="a" * 64,
        )
        data.update(changes)
        return SourceReference.model_validate(data)

    def test_file_reference_needs_no_symbol_or_lines(self):
        reference = SourceReference(
            relative_path="src/planner.py",
        )

        self.assertIsNone(reference.qualified_name)
        self.assertIsNone(reference.start_line)

    def test_windows_separators_are_normalized(self):
        reference = SourceReference(
            relative_path=r"src\planner.py",
        )

        self.assertEqual(
            reference.relative_path,
            "src/planner.py",
        )

    def test_absolute_and_traversal_paths_are_rejected(self):
        for path in (
            "/tmp/a.py",
            r"C:\a.py",
            "C:a.py",
            "../a.py",
            "src/../a.py",
            "src//a.py",
            "./a.py",
            "src/\x00.py",
        ):
            with self.subTest(path=path):
                with self.assertRaises(ValidationError):
                    SourceReference(relative_path=path)

    def test_invalid_ranges_are_rejected(self):
        for changes in (
            {"start_line": 0},
            {"end_line": 9},
            {"end_line": None},
            {"start_line": True},
            {"start_line": 1.5},
            {"start_line": None, "end_line": None},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValidationError):
                    self.reference(**changes)

    def test_hash_must_be_a_sha256_hex_digest(self):
        with self.assertRaises(ValidationError):
            self.reference(content_hash="not-a-hash")

    def test_logical_node_still_needs_no_source(self):
        self.assertIsNone(self.node.source)

    def test_source_update_preserves_all_other_fields(self):
        before = self.node.model_dump(
            exclude={"source"},
        )

        updated = self.graph.update_node_source(
            self.node.id,
            self.reference(),
        )

        self.assertEqual(
            updated.model_dump(exclude={"source"}),
            before,
        )
        self.assertEqual(
            self.graph.get_node(self.node.id),
            updated,
        )
        self.assertIsNone(self.node.source)

    def test_line_change_preserves_identity_and_node_count(self):
        self.graph.update_node_source(
            self.node.id,
            self.reference(),
        )

        updated = self.graph.update_node_source(
            self.node.id,
            self.reference(
                start_line=30,
                end_line=50,
                content_hash="b" * 64,
            ),
        )

        self.assertEqual(updated.id, self.node.id)
        self.assertEqual(updated.source.start_line, 30)
        self.assertEqual(len(self.graph.list_nodes()), 1)

    def test_source_update_preserves_edges(self):
        edge = Edge(
            source_node_id=self.node.id,
            target_node_id=self.node.id,
            relation_type="calls",
        )

        self.graph.add_edge(edge)

        self.graph.update_node_source(
            self.node.id,
            self.reference(),
        )

        self.assertEqual(
            self.graph.list_edges(),
            (edge,),
        )

    def test_invalid_update_leaves_graph_unchanged(self):
        invalid = self.reference().model_copy(
            update={"end_line": 1},
        )

        with self.assertRaises(ValidationError):
            self.graph.update_node_source(
                self.node.id,
                invalid,
            )

        self.assertEqual(
            self.graph.get_node(self.node.id),
            self.node,
        )

    def test_missing_node_update_is_rejected(self):
        with self.assertRaises(GraphError):
            self.graph.update_node_source(
                uuid4(),
                self.reference(),
            )

        self.assertEqual(len(self.graph.list_nodes()), 1)

    def test_legacy_file_loads_without_rewriting_or_changing_id(self):
        legacy = {
            "schema_version": 1,
            "nodes": [
                self.node.model_dump(
                    mode="json",
                    exclude={"source"},
                )
            ],
            "edges": [],
        }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graph.json"
            original = json.dumps(legacy).encode("utf-8")
            path.write_bytes(original)

            repository = LocalRepository(path)
            loaded = repository.load()

            self.assertEqual(
                path.read_bytes(),
                original,
            )
            self.assertEqual(
                loaded.get_node(self.node.id),
                self.node,
            )

            loaded.update_node_source(
                self.node.id,
                self.reference(),
            )
            repository.save(loaded)

            self.assertEqual(
                json.loads(
                    path.read_text(encoding="utf-8")
                )["schema_version"],
                2,
            )
            self.assertEqual(
                repository.load().get_node(self.node.id).source,
                self.reference(),
            )

    def test_source_data_with_legacy_version_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graph.json"

            path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "nodes": [
                        self.node.model_dump(mode="json")
                    ],
                    "edges": [],
                }),
                encoding="utf-8",
            )

            with self.assertRaises(StorageError):
                LocalRepository(path).load()


if __name__ == "__main__":
    unittest.main()
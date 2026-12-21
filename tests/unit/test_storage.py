"""Test snapshot round trips, corrupted documents, and failed replacements."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from project_org.model.edge import Edge
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, Responsibility
from project_org.storage.local import LocalRepository
from project_org.storage.repository import StorageError


class StorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.path = Path(temporary.name) / "graph.json"
        self.repo = LocalRepository(self.path)
        self.graph = ProjectGraph()

        self.parent = Node(
            name="Vocabulary app",
            node_type="project",
            responsibility=Responsibility(
                purpose="Manage vocabulary learning."
            ),
        )

        self.child = Node(
            name="Word review",
            node_type="capability",
            responsibility=Responsibility(
                purpose="Schedule word reviews."
            ),
        )

        self.graph.add_node(self.parent)
        self.graph.add_node(self.child)

        self.edge = Edge(
            source_node_id=self.parent.id,
            target_node_id=self.child.id,
            relation_type="contains",
        )
        self.graph.add_edge(self.edge)

    def saved_data(self):
        self.repo.save(self.graph)
        return json.loads(self.path.read_text(encoding="utf-8"))

    def assert_invalid_document(self, data):
        self.path.write_text(
            json.dumps(data),
            encoding="utf-8",
        )

        with self.assertRaises(StorageError):
            self.repo.load()

    def test_round_trip_preserves_ids_fields_and_queries(self):
        self.repo.save(self.graph)
        restored = self.repo.load()

        self.assertEqual(
            restored.list_nodes(),
            self.graph.list_nodes(),
        )
        self.assertEqual(
            restored.list_edges(),
            self.graph.list_edges(),
        )
        self.assertEqual(
            restored.get_parent(self.child.id),
            self.parent,
        )
        self.assertEqual(
            restored.get_edge(self.edge.id),
            self.edge,
        )
        self.assertIsNot(restored, self.graph)

    def test_empty_graph_round_trip(self):
        self.repo.save(ProjectGraph())
        restored = self.repo.load()

        self.assertEqual(restored.list_nodes(), ())
        self.assertEqual(restored.list_edges(), ())

    def test_unicode_round_trip(self):
        data = self.child.model_dump()
        data["id"] = uuid4()
        data["name"] = "单词复习"

        node = Node.model_validate(data)
        self.graph.add_node(node)
        self.repo.save(self.graph)

        self.assertEqual(
            self.repo.load().get_node(node.id).name,
            "单词复习",
        )

    def test_missing_parent_directories_are_created(self):
        repo = LocalRepository(
            self.path.parent / "nested" / "data" / "graph.json"
        )
        repo.save(self.graph)

        self.assertEqual(
            repo.load().list_nodes(),
            self.graph.list_nodes(),
        )

    def test_save_replaces_snapshot_instead_of_appending(self):
        self.repo.save(self.graph)
        self.repo.save(ProjectGraph())

        self.assertEqual(self.repo.load().list_nodes(), ())

    def test_missing_file_raises_error(self):
        with self.assertRaises(StorageError):
            self.repo.load()

        self.assertFalse(self.path.exists())

    def test_corrupt_json_and_invalid_encoding_are_rejected(self):
        for payload in (b"{broken", b"\xff"):
            with self.subTest(payload=payload):
                self.path.write_bytes(payload)

                with self.assertRaises(StorageError):
                    self.repo.load()

    def test_unsupported_or_ambiguous_versions_are_rejected(self):
        for version in (3, "1", True, 1.0, None):
            with self.subTest(version=version):
                self.assert_invalid_document({
                    "schema_version": version,
                    "nodes": [],
                    "edges": [],
                })

    def test_missing_collections_and_extra_fields_are_rejected(self):
        for data in (
            {
                "schema_version": 1,
                "nodes": [],
            },
            {
                "schema_version": 1,
                "nodes": [],
                "edges": [],
                "typo": 1,
            },
        ):
            with self.subTest(data=data):
                self.assert_invalid_document(data)

    def test_stored_ids_cannot_be_silently_regenerated(self):
        for collection in ("nodes", "edges"):
            with self.subTest(collection=collection):
                data = self.saved_data()
                del data[collection][0]["id"]

                self.assert_invalid_document(data)

    def test_duplicate_nodes_are_rejected(self):
        data = self.saved_data()
        data["nodes"].append(data["nodes"][0])

        self.assert_invalid_document(data)

    def test_dangling_edges_are_rejected(self):
        data = self.saved_data()
        data["edges"][0]["target_node_id"] = str(uuid4())

        self.assert_invalid_document(data)

    def test_containment_cycles_are_rejected(self):
        data = self.saved_data()
        data["edges"].append({
            "id": str(uuid4()),
            "source_node_id": str(self.child.id),
            "target_node_id": str(self.parent.id),
            "relation_type": "contains",
        })

        self.assert_invalid_document(data)

    def test_duplicate_json_keys_are_rejected(self):
        self.path.write_text(
            '{"schema_version": 2, "schema_version": 1, '
            '"nodes": [], "edges": []}',
            encoding="utf-8",
        )

        with self.assertRaises(StorageError):
            self.repo.load()

    def test_nonstandard_json_constants_are_rejected(self):
        self.path.write_text(
            '{"schema_version": NaN, "nodes": [], "edges": []}',
            encoding="utf-8",
        )

        with self.assertRaises(StorageError):
            self.repo.load()

    def test_failed_replacement_preserves_old_file_and_cleans_temp(self):
        self.repo.save(self.graph)
        previous = self.path.read_bytes()

        with patch(
            "project_org.storage.local.os.replace",
            side_effect=OSError("Blocked"),
        ):
            with self.assertRaises(StorageError):
                self.repo.save(ProjectGraph())

        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(
            self.repo.load().list_nodes(),
            self.graph.list_nodes(),
        )
        self.assertEqual(
            list(self.path.parent.glob(".graph.json.*.tmp")),
            [],
        )


if __name__ == "__main__":
    unittest.main()
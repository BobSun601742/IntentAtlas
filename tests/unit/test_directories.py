"""Verify directory migration, preservation, and project synchronization."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from project_org.indexing.python_parser import PythonParser
from project_org.knowledge.directories import prepare_directories
from project_org.knowledge.project_sync import prepare_project_sync
from project_org.knowledge.sync import sync_parsed_file
from project_org.model.edge import Edge
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import Node, Responsibility, SourceReference


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)

        (self.path / "src/pkg").mkdir(parents=True)
        (self.path / "src/pkg/app.py").write_text(
            "def run(): pass\n",
            encoding="utf-8",
        )

        self.graph = ProjectGraph()
        self.root = Node(
            name="Example",
            node_type="project",
            responsibility=Responsibility(
                purpose="Example project.",
            ),
        )
        self.graph.add_node(self.root)

        self.parsed = PythonParser().parse_file(
            self.path,
            "src/pkg/app.py",
        )
        self.flat = sync_parsed_file(
            self.graph,
            self.root.id,
            self.parsed,
        ).graph

    def test_migration_preserves_nodes_and_edge_identities(self):
        result = prepare_directories(
            self.flat,
            self.root.id,
            ["src/pkg/app.py"],
        )
        self.assertEqual(result.created, 2)
        self.assertEqual(result.moved_files, 1)

        for node in self.flat.list_nodes():
            self.assertEqual(result.graph.get_node(node.id), node)

        file = next(
            node for node in self.flat.list_nodes()
            if node.node_type == "file"
        )

        for edge in self.flat.list_edges():
            after = result.graph.get_edge(edge.id)
            if edge.target_node_id == file.id:
                self.assertNotEqual(
                    after.source_node_id,
                    edge.source_node_id,
                )
                self.assertEqual(
                    after.model_dump(exclude={"source_node_id"}),
                    edge.model_dump(exclude={"source_node_id"}),
                )
            else:
                self.assertEqual(after, edge)

        self.assertEqual(
            self.flat.get_parent(file.id).id,
            self.root.id,
        )

    def test_directory_hierarchy_and_repeat_are_stable(self):
        first = prepare_directories(
            self.flat,
            self.root.id,
            [],
        )
        second = prepare_directories(
            first.graph,
            self.root.id,
            [],
        )

        self.assertEqual(second.created, 0)
        self.assertEqual(second.moved_files, 0)
        self.assertEqual(
            second.graph.list_nodes(),
            first.graph.list_nodes(),
        )
        self.assertEqual(
            second.graph.list_edges(),
            first.graph.list_edges(),
        )

        root_children = first.graph.list_children(self.root.id)
        self.assertEqual(
            [node.name for node in root_children],
            ["src"],
        )
        self.assertEqual(
            first.graph.list_children(root_children[0].id)[0].name,
            "pkg",
        )

    def test_confirmed_or_explained_edges_are_not_moved(self):
        for change in (
            {"status": "confirmed"},
            {"meaning": "Manually organized."},
        ):
            graph = ProjectGraph()
            for node in self.flat.list_nodes():
                graph.add_node(node)

            for edge in self.flat.list_edges():
                data = edge.model_dump()
                if edge.source_node_id == self.root.id:
                    data.update(change)
                graph.add_edge(Edge.model_validate(data))

            before = graph.list_edges()
            with self.assertRaises(GraphError):
                prepare_directories(graph, self.root.id, [])
            self.assertEqual(graph.list_edges(), before)

    def test_custom_parent_is_not_overwritten(self):
        graph = ProjectGraph()
        custom = Node(
            name="Custom",
            node_type="capability",
            responsibility=Responsibility(
                purpose="Custom organization.",
            ),
        )

        for node in (*self.flat.list_nodes(), custom):
            graph.add_node(node)

        for edge in self.flat.list_edges():
            data = edge.model_dump()
            if edge.source_node_id == self.root.id:
                data["source_node_id"] = custom.id
            graph.add_edge(Edge.model_validate(data))

        with self.assertRaises(GraphError):
            prepare_directories(graph, self.root.id, [])

    def test_duplicate_directory_sources_are_rejected(self):
        for name in ("One", "Two"):
            self.flat.add_node(Node(
                name=name,
                node_type="directory",
                responsibility=Responsibility(
                    purpose="Directory.",
                ),
                source=SourceReference(relative_path="src"),
            ))

        with self.assertRaises(GraphError):
            prepare_directories(self.flat, self.root.id, [])

    def test_project_sync_handles_nested_files_and_is_idempotent(self):
        first, report = prepare_project_sync(
            self.graph,
            self.path,
        )

        self.assertFalse(report["blocked"])
        self.assertEqual(report["created_directories"], 2)
        self.assertEqual(report["created_nodes"], 4)
        self.assertEqual(report["retained_unobserved_nodes"], 0)

        second, report = prepare_project_sync(first, self.path)

        self.assertFalse(report["candidate_changed"])
        self.assertEqual(report["created_nodes"], 0)
        self.assertEqual(second.list_nodes(), first.list_nodes())
        self.assertEqual(second.list_edges(), first.list_edges())

    def test_parse_failure_does_not_return_partial_migration(self):
        (self.path / "src/pkg/app.py").write_text(
            "def broken(\n",
            encoding="utf-8",
        )

        candidate, report = prepare_project_sync(
            self.flat,
            self.path,
        )

        self.assertTrue(report["blocked"])
        self.assertIs(candidate, self.flat)
        self.assertEqual(len(self.flat.list_nodes()), 3)

    def test_missing_files_and_root_files_are_retained(self):
        (self.path / "src/pkg/app.py").unlink()
        (self.path / "main.py").write_text(
            "pass\n",
            encoding="utf-8",
        )

        candidate, report = prepare_project_sync(
            self.flat,
            self.path,
        )

        self.assertFalse(report["blocked"])
        self.assertEqual(report["retained_unobserved_nodes"], 2)

        root_children = candidate.list_children(self.root.id)
        self.assertEqual(
            {node.name for node in root_children},
            {"src", "main.py"},
        )

    def test_single_file_sync_rejects_wrong_directory(self):
        directories = prepare_directories(
            self.graph,
            self.root.id,
            ["src/pkg/app.py"],
        )
        wrong = next(
            node for node in directories.graph.list_nodes()
            if node.name == "src"
        )

        result = sync_parsed_file(
            directories.graph,
            self.root.id,
            self.parsed,
            file_parent_id=wrong.id,
        )

        self.assertFalse(result.applied)


if __name__ == "__main__":
    unittest.main()
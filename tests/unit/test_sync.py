"""Verify source synchronization and preservation of existing knowledge."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from project_org.indexing.python_parser import PythonParser
from project_org.knowledge.sync import sync_parsed_file
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, NodeType, Responsibility, ReviewStatus
from project_org.storage.local import LocalRepository


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.graph = ProjectGraph()
        self.root = Node(name="Example", node_type=NodeType.PROJECT,
                         responsibility=Responsibility(purpose="Example project."))
        self.graph.add_node(self.root)

    def parse(self, text):
        (self.directory / "sample.py").write_text(text, encoding="utf-8")
        return PythonParser().parse_file(self.directory, "sample.py")

    def sync(self, graph, parsed):
        return sync_parsed_file(graph, self.root.id, parsed)

    def test_hierarchy_and_repeated_sync(self):
        parsed = self.parse("class Box:\n    def run(self):\n        pass\n")
        first = self.sync(self.graph, parsed)
        self.assertTrue(first.applied)
        self.assertEqual(len(first.created), 3)
        self.assertEqual(len(self.graph.list_nodes()), 1)
        nodes = {n.name: n for n in first.graph.list_nodes()}
        self.assertEqual(first.graph.get_parent(nodes["run"].id).id, nodes["Box"].id)
        second = self.sync(first.graph, parsed)
        self.assertEqual(second.created, ())
        self.assertEqual(second.updated, ())
        self.assertEqual(second.graph.list_edges(), first.graph.list_edges())
        self.assertEqual(second.graph.list_nodes(), first.graph.list_nodes())

    def test_line_changes_preserve_semantics_and_id(self):
        first = self.sync(self.graph, self.parse("def run():\n    pass\n"))
        edited = ProjectGraph()
        for node in first.graph.list_nodes():
            if node.name == "run":
                node = node.model_copy(update={"responsibility": Responsibility(
                    purpose="Execute the planned task.", status=ReviewStatus.CONFIRMED,
                )})
            edited.add_node(node)
        for edge in first.graph.list_edges():
            edited.add_edge(edge)
        second = self.sync(edited, self.parse("\n\ndef run():\n    pass\n"))
        self.assertEqual(second.created, ())
        self.assertEqual(len(second.updated), 2)
        for before in edited.list_nodes():
            after = second.graph.get_node(before.id)
            self.assertEqual(before.model_dump(exclude={"source"}),
                             after.model_dump(exclude={"source"}))
        self.assertEqual(second.graph.list_edges(), edited.list_edges())

    def test_duplicate_names_reject_entire_file(self):
        parsed = self.parse("def run(): pass\ndef run(): pass\n")
        result = self.sync(self.graph, parsed)
        self.assertFalse(result.applied)
        self.assertIs(result.graph, self.graph)

    def test_parse_error_preserves_existing_graph(self):
        first = self.sync(self.graph, self.parse("def run(): pass\n"))
        result = self.sync(first.graph, self.parse("def broken(\n"))
        self.assertFalse(result.applied)
        self.assertIs(result.graph, first.graph)

    def test_missing_declarations_are_retained(self):
        first = self.sync(self.graph, self.parse("def run(): pass\n"))
        result = self.sync(first.graph, self.parse("# Empty for now.\n"))
        self.assertTrue(result.applied)
        self.assertEqual(len(result.retained), 1)
        self.assertTrue(result.issues)
        self.assertEqual(len(result.graph.list_nodes()), 3)

    def test_kind_change_is_not_silently_merged(self):
        first = self.sync(self.graph, self.parse("def run(): pass\n"))
        result = self.sync(first.graph, self.parse("class run: pass\n"))
        self.assertFalse(result.applied)
        self.assertIs(result.graph, first.graph)

    def test_parent_order_and_missing_parent(self):
        parsed = self.parse("class Box:\n    def run(self): pass\n")
        result = self.sync(self.graph, replace(parsed, symbols=parsed.symbols[::-1]))
        self.assertTrue(result.applied)
        broken = replace(parsed.symbols[0], parent_key="missing")
        result = self.sync(self.graph, replace(parsed, symbols=(broken,)))
        self.assertFalse(result.applied)

    def test_existing_containment_is_not_overwritten(self):
        parsed = self.parse("def run(): pass\n")
        first = self.sync(self.graph, parsed)
        other = Node(name="Other", node_type=NodeType.PROJECT,
                     responsibility=Responsibility(purpose="Another project."))
        first.graph.add_node(other)
        result = sync_parsed_file(first.graph, other.id, parsed)
        self.assertFalse(result.applied)

    def test_duplicate_stored_references_are_rejected(self):
        parsed = self.parse("def run(): pass\n")
        first = self.sync(self.graph, parsed)
        original = next(n for n in first.graph.list_nodes() if n.name == "run")
        first.graph.add_node(Node(name="Duplicate", node_type=NodeType.FUNCTION,
                                  responsibility=original.responsibility,
                                  source=original.source))
        self.assertFalse(self.sync(first.graph, parsed).applied)

    def test_saved_result_can_be_loaded_and_resynced(self):
        parsed = self.parse("def run(): pass\n")
        first = self.sync(self.graph, parsed)
        repository = LocalRepository(self.directory / "graph.json")
        repository.save(first.graph)
        result = self.sync(repository.load(), parsed)
        self.assertTrue(result.applied)
        self.assertEqual(result.created, ())
        self.assertEqual(result.updated, ())


if __name__ == "__main__":
    unittest.main()
"""Verify search scope, literal matching, bounded results, and CLI reads."""

import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from tempfile import TemporaryDirectory
from uuid import uuid4

from project_org.bootstrap import build_repository
from project_org.interfaces.cli import main
from project_org.model.edge import Edge
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import Node, Responsibility, SourceReference
from project_org.query.search import search_nodes


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.graph = ProjectGraph()
        self.root = self.add("Project", "project")
        self.left = self.add("Left", "directory", self.root)
        self.right = self.add("Right", "directory", self.root)
        self.first = self.add(
            "Run", "function", self.left, "Review vocabulary.",
        )
        self.second = self.add("run", "function", self.right)

        self.graph.add_edge(Edge(
            source_node_id=self.first.id,
            target_node_id=self.second.id,
            relation_type="calls",
        ))

    def add(
        self,
        name,
        kind,
        parent=None,
        purpose="Example.",
        source=None,
    ):
        node = Node(
            name=name,
            node_type=kind,
            responsibility=Responsibility(purpose=purpose),
            source=source,
        )
        self.graph.add_node(node)

        if parent is not None:
            self.graph.add_edge(Edge(
                source_node_id=parent.id,
                target_node_id=node.id,
                relation_type="contains",
            ))

        return node

    def test_scope_never_follows_calls_or_includes_other_branches(self):
        result = search_nodes(
            self.graph, "RUN", within=self.left.id,
        )

        self.assertEqual(
            [node["id"] for node in result["items"]],
            [str(self.first.id)],
        )
        self.assertEqual(result["scope_node_count"], 2)
        self.assertEqual(
            search_nodes(self.graph, "run")["total"],
            2,
        )

    def test_scope_includes_selected_node(self):
        result = search_nodes(
            self.graph, "left", within=self.left.id,
        )

        self.assertEqual(result["total"], 1)
        self.assertEqual(
            result["items"][0]["id"],
            str(self.left.id),
        )

    def test_purpose_path_and_qualified_name_are_searchable(self):
        self.assertEqual(
            search_nodes(self.graph, "VOCABULARY")["total"],
            1,
        )

        node = self.add(
            "Execute",
            "method",
            self.left,
            source=SourceReference(
                relative_path="src/worker.py",
                qualified_name="Worker.execute",
                start_line=1,
                end_line=2,
            ),
        )

        for query, field in (
            ("src/worker.py", "source_path"),
            ("worker.execute", "qualified_name"),
        ):
            result = search_nodes(self.graph, query)
            self.assertEqual(
                result["items"][0]["id"],
                str(node.id),
            )
            self.assertIn(
                field,
                result["items"][0]["matched_fields"],
            )

    def test_type_filter_and_literal_matching(self):
        self.add("Run.*", "class", self.left)

        self.assertEqual(
            search_nodes(
                self.graph, "run", node_type="class",
            )["total"],
            1,
        )
        self.assertEqual(
            search_nodes(self.graph, ".*")["total"],
            1,
        )
        self.assertEqual(
            search_nodes(self.graph, "missing")["items"],
            [],
        )

    def test_pagination_is_stable_and_unique(self):
        for index in reversed(range(23)):
            self.add(
                f"Match-{index:02}",
                "function",
                self.left,
            )

        first = search_nodes(self.graph, "match")
        second = search_nodes(
            self.graph,
            "match",
            offset=first["next_offset"],
        )

        self.assertEqual(len(first["items"]), 20)
        self.assertEqual(len(second["items"]), 3)
        self.assertFalse(second["has_more"])
        self.assertEqual(
            len({
                node["id"]
                for node in first["items"] + second["items"]
            }),
            23,
        )

    def test_location_and_long_paths_are_bounded(self):
        parent = self.left
        for index in range(10):
            parent = self.add(
                f"Layer-{index}",
                "directory",
                parent,
            )

        node = self.add(
            "needle" + "x" * 500,
            "function",
            parent,
        )
        item = search_nodes(
            self.graph, "needle",
        )["items"][0]

        self.assertEqual(item["id"], str(node.id))
        self.assertEqual(item["parent_id"], str(parent.id))
        self.assertEqual(len(item["ancestors"]), 8)
        self.assertGreater(item["omitted_ancestor_count"], 0)
        self.assertTrue(item["name"]["truncated"])
        self.assertEqual(len(item["name"]["text"]), 240)

    def test_invalid_arguments_and_missing_scope(self):
        for query in ("", "   ", "x" * 257):
            with self.assertRaises(ValueError):
                search_nodes(self.graph, query)

        for options in (
            {"limit": 0},
            {"offset": -1},
            {"node_type": "invalid"},
        ):
            with self.assertRaises(ValueError):
                search_nodes(self.graph, "run", **options)

        with self.assertRaises(GraphError):
            search_nodes(
                self.graph, "run", within=uuid4(),
            )

    def test_default_scope_does_not_include_orphans_or_other_roots(self):
        self.add("Run orphan", "function")
        self.assertEqual(
            search_nodes(self.graph, "run")["total"],
            2,
        )

        self.add("Other", "project")
        with self.assertRaises(ValueError):
            search_nodes(self.graph, "run")

        self.assertEqual(
            search_nodes(
                self.graph,
                "run",
                within=self.root.id,
            )["total"],
            2,
        )

    def test_cli_filters_results_without_writing(self):
        with TemporaryDirectory() as temporary:
            repository = build_repository(temporary)
            repository.create(self.graph)
            before = repository.path.read_bytes()
            output = io.StringIO()

            with redirect_stdout(output):
                code = main([
                    "search", "run",
                    "--within", str(self.left.id),
                    "--type", "function",
                    "--limit", "1",
                    "--project", temporary,
                ])

            self.assertEqual(code, 0)
            result = json.loads(output.getvalue())
            self.assertEqual(
                result["items"][0]["id"],
                str(self.first.id),
            )
            self.assertEqual(
                result["scope"]["id"],
                str(self.left.id),
            )
            self.assertEqual(
                repository.path.read_bytes(),
                before,
            )

        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                main([
                    "search", "run",
                    "--within", "invalid",
                ])

        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
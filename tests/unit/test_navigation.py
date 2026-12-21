"""Verify bounded navigation, pagination, and explicit detail access."""

import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory

from project_org.bootstrap import build_repository
from project_org.interfaces.cli import main
from project_org.model.edge import Edge
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, Responsibility
from project_org.query.context import node_summary, page
from project_org.query.navigation import browse_node, list_node_page


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.graph = ProjectGraph()
        self.root = self.add("Project", "project")
        self.children = [
            self.add(f"file-{i:02}", "file", self.root)
            for i in reversed(range(25))
        ]
        self.leaf = self.add("Nested", "function", self.children[0])

    def add(self, name, kind, parent=None):
        node = Node(
            name=name,
            node_type=kind,
            responsibility=Responsibility(purpose="Example purpose."),
        )
        self.graph.add_node(node)
        if parent is not None:
            self.graph.add_edge(Edge(
                source_node_id=parent.id,
                target_node_id=node.id,
                relation_type="contains",
            ))
        return node

    def test_default_returns_only_direct_children(self):
        result = browse_node(self.graph)
        children = result["children"]

        self.assertEqual(children["total"], 25)
        self.assertEqual(len(children["items"]), 20)
        self.assertEqual(children["next_offset"], 20)

        ids = {item["id"] for item in children["items"]}
        self.assertNotIn(str(self.leaf.id), ids)
        self.assertNotIn("contract", result["node"])

    def test_pages_have_stable_order_without_duplicates(self):
        first = browse_node(self.graph)["children"]
        second = browse_node(self.graph, offset=20)["children"]
        items = first["items"] + second["items"]

        self.assertEqual(len({item["id"] for item in items}), 25)
        self.assertEqual(
            [item["name"]["text"] for item in items],
            [f"file-{i:02}" for i in range(25)],
        )
        self.assertFalse(second["has_more"])
        self.assertIsNone(second["next_offset"])

    def test_leaf_shows_ancestry_and_empty_children(self):
        result = browse_node(self.graph, self.leaf.id)

        self.assertEqual(
            result["parent_id"],
            str(self.children[0].id),
        )
        self.assertEqual(
            [item["id"] for item in result["ancestors"]],
            [str(self.root.id), str(self.children[0].id)],
        )
        self.assertEqual(result["children"]["items"], [])

    def test_deep_paths_are_explicitly_shortened(self):
        current = self.leaf
        for i in range(12):
            current = self.add(str(i), "function", current)

        result = browse_node(self.graph, current.id)

        self.assertEqual(len(result["ancestors"]), 8)
        self.assertGreater(result["omitted_ancestor_count"], 0)
        self.assertEqual(
            result["ancestors"][-1]["id"],
            result["parent_id"],
        )

    def test_long_text_is_shortened_without_modifying_node(self):
        node = self.add("x" * 1000, "file")
        result = node_summary(node)

        self.assertEqual(len(result["name"]["text"]), 240)
        self.assertTrue(result["name"]["truncated"])
        self.assertEqual(
            len(self.graph.get_node(node.id).name),
            1000,
        )

    def test_invalid_paging_and_out_of_range_offset(self):
        for limit, offset in ((0, 0), (101, 0), (20, -1), (True, 0)):
            with self.assertRaises(ValueError):
                page([], limit, offset)

        result = list_node_page(self.graph, offset=999)
        self.assertEqual(result["items"], [])
        self.assertFalse(result["has_more"])

    def test_multiple_roots_require_explicit_entry(self):
        other = self.add("Other", "project")

        with self.assertRaises(ValueError):
            browse_node(self.graph)

        self.assertEqual(
            browse_node(self.graph, other.id)["node"]["id"],
            str(other.id),
        )

    def test_cli_queries_preserve_storage_and_support_explicit_details(self):
        with TemporaryDirectory() as temporary:
            repository = build_repository(temporary)
            repository.create(self.graph)
            before = repository.path.read_bytes()

            def run(*args):
                output = io.StringIO()
                with redirect_stdout(output):
                    code = main([*args, "--project", temporary])
                self.assertEqual(code, 0)
                return json.loads(output.getvalue())

            self.assertEqual(
                len(run("browse")["children"]["items"]),
                20,
            )
            self.assertEqual(len(run("nodes")["items"]), 20)
            self.assertEqual(run("nodes", "--all")["total"], 27)
            self.assertIn(
                "contract",
                run("show", str(self.root.id), "--full")["node"],
            )
            self.assertEqual(
                run("show", str(self.root.id), "--edges")["edges"]["total"],
                25,
            )
            self.assertEqual(repository.path.read_bytes(), before)

    def test_sync_summary_and_paged_details(self):
        with TemporaryDirectory() as temporary:
            repository = build_repository(temporary)
            repository.create(self.graph)

            for i in range(3):
                Path(temporary, f"sample{i}.py").write_text(
                    "pass\n",
                    encoding="utf-8",
                )

            before = repository.path.read_bytes()
            options = (
                [],
                ["--details", "files", "--limit", "1"],
                ["--full-report"],
            )

            for flags in options:
                output = io.StringIO()
                with redirect_stdout(output):
                    code = main([
                        "sync", "--dry-run",
                        "--project", temporary,
                        *flags,
                    ])

                self.assertEqual(code, 0)
                result = json.loads(output.getvalue())

                if "--details" in flags:
                    self.assertEqual(
                        len(result["details"]["items"]),
                        1,
                    )
                    self.assertEqual(
                        result["details"]["next_offset"],
                        1,
                    )
                elif "--full-report" in flags:
                    self.assertEqual(len(result["files"]), 3)
                else:
                    self.assertNotIn("files", result)
                    self.assertEqual(
                        result["detail_counts"]["files"],
                        3,
                    )

            self.assertEqual(repository.path.read_bytes(), before)

    def test_cli_rejects_invalid_limit_before_loading(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                main(["browse", "--limit", "0"])

        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
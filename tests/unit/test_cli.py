"""Test the real CLI orchestration using isolated temporary projects."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from uuid import uuid4

from project_org.bootstrap import build_repository
from project_org.storage.sqlite import insert_node, insert_edge
from project_org.interfaces.cli import main
from project_org.model.edge import Edge
from project_org.model.node import Node, Responsibility


class CliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.project = Path(temporary.name) / "Vocabulary App"
        self.project.mkdir()
        self.repository = build_repository(self.project)

    def run_cli(self, *arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()

        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = main([
                    *arguments,
                    "--project",
                    str(self.project),
                ])
            except SystemExit as exc:
                code = exc.code

        return code, stdout.getvalue(), stderr.getvalue()

    def initialize(self):
        code, output, error = self.run_cli("init")
        self.assertEqual(code, 0, error)
        return json.loads(output)

    def test_init_creates_one_project_root(self):
        result = self.initialize()
        graph = self.repository.load()

        self.assertEqual(len(graph.list_nodes()), 1)
        self.assertEqual(graph.list_edges(), ())

        root = graph.list_nodes()[0]

        self.assertEqual(str(root.id), result["root_node_id"])
        self.assertEqual(root.name, "Vocabulary App")
        self.assertEqual(root.node_type.value, "project")
        self.assertEqual(
            root.responsibility.status.value,
            "proposed",
        )

    def test_init_accepts_explicit_name_and_purpose(self):
        code, _, error = self.run_cli(
            "init",
            "--name",
            "Word Garden",
            "--purpose",
            "Help users review words.",
        )

        self.assertEqual(code, 0, error)

        root = self.repository.load().list_nodes()[0]

        self.assertEqual(root.name, "Word Garden")
        self.assertEqual(
            root.responsibility.purpose,
            "Help users review words.",
        )

    def test_repeated_init_preserves_existing_bytes(self):
        self.initialize()
        original = self.repository.path.read_bytes()

        code, output, error = self.run_cli("init")

        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("refusing to overwrite", error)
        self.assertEqual(
            self.repository.path.read_bytes(),
            original,
        )

    def test_init_does_not_overwrite_corrupt_file(self):
        self.repository.path.parent.mkdir()
        self.repository.path.write_bytes(b"broken")

        code, _, _ = self.run_cli("init")

        self.assertEqual(code, 1)
        self.assertEqual(
            self.repository.path.read_bytes(),
            b"broken",
        )

    def test_nodes_lists_stored_root(self):
        root = self.initialize()
        code, output, error = self.run_cli("nodes")

        self.assertEqual(code, 0, error)
        result = json.loads(output)
        self.assertEqual(result["total"], 1)
        self.assertEqual(
            result["items"][0]["id"],
            root["root_node_id"],
        )
        self.assertEqual(
            result["items"][0]["name"]["text"],
            "Vocabulary App",
        )

    def test_show_includes_node_and_relationships(self):
        self.initialize()
        graph = self.repository.load()
        root = graph.list_nodes()[0]

        child = Node(
            name="Review",
            node_type="capability",
            responsibility=Responsibility(purpose="Review words."),
        )
        graph.add_node(child)

        edge = Edge(
            source_node_id=root.id,
            target_node_id=child.id,
            relation_type="contains",
        )
        graph.add_edge(edge)
        with self.repository.transaction(0) as db:
            insert_node(db, child)
            insert_edge(db, edge)

        code, output, error = self.run_cli("show", str(child.id))
        self.assertEqual(code, 0, error)

        result = json.loads(output)
        self.assertEqual(result["node"]["id"], str(child.id))
        self.assertEqual(result["parent_id"], str(root.id))
        self.assertEqual(result["edge_count"], 1)

        code, output, error = self.run_cli(
            "show", str(child.id), "--edges",
        )
        self.assertEqual(code, 0, error)
        self.assertEqual(
            json.loads(output)["edges"]["items"][0]["id"],
            str(edge.id),
        )

        code, output, error = self.run_cli("show", str(root.id))
        self.assertEqual(code, 0, error)
        self.assertEqual(
            json.loads(output)["children"]["items"][0]["id"],
            str(child.id),
        )

    def test_check_reports_structural_scope_and_counts(self):
        self.initialize()
        code, output, error = self.run_cli("check")

        self.assertEqual(code, 0, error)
        self.assertEqual(
            json.loads(output),
            {
                "status": "valid",
                "scope": "stored_graph_structure",
                "node_count": 1,
                "edge_count": 0,
            },
        )

    def test_read_commands_do_not_modify_snapshot(self):
        root = self.initialize()
        original = self.repository.path.read_bytes()

        for command in (
            ("nodes",),
            ("check",),
            ("show", root["root_node_id"]),
        ):
            with self.subTest(command=command):
                code, _, error = self.run_cli(*command)

                self.assertEqual(code, 0, error)
                self.assertEqual(
                    self.repository.path.read_bytes(),
                    original,
                )

    def test_uninitialized_project_reports_error(self):
        code, output, error = self.run_cli("nodes")

        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("Cannot load graph", error)
        self.assertFalse(self.repository.path.exists())

    def test_missing_project_directory_is_not_created(self):
        missing = self.project / "missing"

        with self.assertRaises(ValueError):
            build_repository(missing)

        self.assertFalse(missing.exists())

    def test_invalid_uuid_is_usage_error(self):
        code, output, error = self.run_cli(
            "show",
            "not-a-uuid",
        )

        self.assertEqual(code, 2)
        self.assertEqual(output, "")
        self.assertIn("error", error)

    def test_absent_node_is_operational_error(self):
        self.initialize()

        code, output, error = self.run_cli(
            "show",
            str(uuid4()),
        )

        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("Node does not exist", error)

    def test_blank_name_does_not_create_snapshot(self):
        code, _, _ = self.run_cli(
            "init",
            "--name",
            "   ",
        )

        self.assertEqual(code, 1)
        self.assertFalse(self.repository.path.exists())

    def test_check_rejects_damaged_graph(self):
        self.initialize()
        self.repository.path.write_text(
            "{}",
            encoding="utf-8",
        )

        code, output, error = self.run_cli("check")

        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("Cannot load graph", error)

    def test_module_entry_uses_current_directory_by_default(self):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "project_org.interfaces.cli",
                "init",
            ],
            cwd=self.project,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )
        self.assertEqual(
            json.loads(result.stdout)["name"],
            "Vocabulary App",
        )
        self.assertTrue(self.repository.path.is_file())


if __name__ == "__main__":
    unittest.main()
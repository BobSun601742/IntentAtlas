"""Exercise preview, persistence, and failure handling through the CLI."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from project_org.bootstrap import build_repository
from project_org.storage.sqlite import insert_node, insert_edge
from project_org.indexing.scanner import ScanIssue, ScanResult
from project_org.interfaces.cli import main
from project_org.model.node import Node, NodeType, Responsibility


class CliSyncTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.repository = build_repository(self.project)

        code, _, error = self.run_cli("init", "--name", "Example")
        self.assertEqual(code, 0, error)

        self.source = self.project / "sample.py"
        self.source.write_text("def run(): pass\n", encoding="utf-8")

    def run_cli(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([*arguments, "--project", str(self.project)])
        output = stdout.getvalue()
        return code, json.loads(output) if output else None, stderr.getvalue()

    def test_preview_preserves_exact_file_bytes(self):
        before = self.repository.path.read_bytes()

        code, report, error = self.run_cli("sync", "--dry-run")

        self.assertEqual(code, 0, error)
        self.assertEqual(report["status"], "preview")
        self.assertEqual(report["created_nodes"], 2)
        self.assertFalse(report["saved"])
        self.assertEqual(self.repository.path.read_bytes(), before)

    def test_save_then_repeat_does_not_rewrite(self):
        code, report, error = self.run_cli("sync")

        self.assertEqual(code, 0, error)
        self.assertTrue(report["saved"])
        self.assertEqual(len(self.repository.load().list_nodes()), 3)

        before = self.repository.path.read_bytes()
        with patch("project_org.knowledge.incremental.Delta.apply") as save:
            code, report, error = self.run_cli("sync")
            save.assert_not_called()

        self.assertEqual(code, 0, error)
        self.assertEqual(report["status"], "unchanged")
        self.assertEqual(report["created_nodes"], 0)
        self.assertEqual(self.repository.path.read_bytes(), before)

    def test_parse_failure_blocks_the_whole_save(self):
        (self.project / "broken.py").write_text(
            "def broken(\n", encoding="utf-8",
        )
        before = self.repository.path.read_bytes()

        code, report, _ = self.run_cli("sync")

        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["skipped_files"], 1)
        self.assertFalse(report["saved"])
        self.assertEqual(report["detail_counts"]["files"], 2)
        self.assertEqual(self.repository.path.read_bytes(), before)

    def test_ambiguous_declarations_block_preview(self):
        self.source.write_text(
            "def run(): pass\ndef run(): pass\n", encoding="utf-8",
        )

        code, report, _ = self.run_cli("sync", "--dry-run")

        self.assertEqual(code, 1)
        self.assertTrue(report["blocked"])
        self.assertFalse(report["saved"])

    def test_scan_error_blocks_save(self):
        scan = ScanResult(self.project, (), (
            ScanIssue("restricted", "directory_error", "Access denied."),
        ), 0, 0, False)
        before = self.repository.path.read_bytes()

        with patch(
            "project_org.knowledge.project_sync.scan_project",
            return_value=scan,
        ):
            code, report, _ = self.run_cli("sync")

        self.assertEqual(code, 1)
        self.assertEqual(report["detail_counts"]["scan_issues"], 1)
        self.assertEqual(self.repository.path.read_bytes(), before)

    def test_deleted_file_is_retained_and_reported(self):
        """Remove source caches without deleting graph knowledge."""

        self.run_cli("sync")

        before = self.repository.load()

        self.source.unlink()

        code, report, error = self.run_cli("sync")

        self.assertEqual(
            code,
            0,
            error,
        )

        self.assertTrue(
            report["saved"]
        )

        self.assertEqual(
            report["retained_unobserved_nodes"],
            2,
        )

        self.assertEqual(
            report["detail_counts"]["unobserved_source_paths"],
            1,
        )

        after = self.repository.load()

        for node in before.list_nodes():
            self.assertEqual(
                after.get_node(node.id),
                node,
            )

        for edge in before.list_edges():
            self.assertEqual(
                after.get_edge(edge.id),
                edge,
            )

        with self.repository.connect() as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM files"
                ).fetchone()[0],
                0,
            )

        self.assertFalse(
            self.run_cli("sync")[1]["saved"]
        )

    def test_mixed_sync(self):
        for name, code in {
            "a.js": "export class Box { run() {} }",
            "b.ts": "export const id = (n: number) => n;",
            "c.tsx": "export const App = () => <div/>;",
        }.items():
            (self.project / name).write_text(code, encoding="utf-8")
        code, report, error = self.run_cli("sync")
        self.assertEqual(code, 0, error)
        self.assertEqual(report["parsed_files"], 4)
        self.assertEqual(report["created_nodes"], 9)
        self.assertEqual(self.run_cli("sync")[1]["cached_files"], 4)
        before = self.repository.path.read_bytes()
        self.source.write_text("def changed(): pass", encoding="utf-8")
        (self.project / "b.ts").write_bytes(b"function broken(")
        code, report, _ = self.run_cli("sync")
        self.assertEqual(code, 1)
        self.assertTrue(report["blocked"])
        self.assertEqual(self.repository.path.read_bytes(), before)

    def test_unsupported_files_are_reported_without_execution(self):
        (self.project / "app.txt").write_text(
            "export {};", encoding="utf-8",
        )
        self.source.write_text(
            "raise RuntimeError('Do not execute')\n", encoding="utf-8",
        )

        code, report, error = self.run_cli("sync")

        self.assertEqual(code, 0, error)
        self.assertEqual(report["unsupported_file_count"], 1)

    def test_multiple_project_roots_are_rejected(self):
        graph = self.repository.load()
        graph.add_node(Node(
            name="Other",
            node_type=NodeType.PROJECT,
            responsibility=Responsibility(purpose="Other project."),
        ))
        with self.repository.transaction(0) as db:
            insert_node(db, graph.list_nodes()[-1])
        before = self.repository.path.read_bytes()

        code, _, error = self.run_cli("sync")

        self.assertEqual(code, 1)
        self.assertIn("exactly one project root", error)
        self.assertEqual(self.repository.path.read_bytes(), before)

    def test_missing_knowledge_file_is_not_initialized_implicitly(self):
        self.repository.path.unlink()

        code, _, _ = self.run_cli("sync")

        self.assertEqual(code, 1)
        self.assertFalse(self.repository.path.exists())


if __name__ == "__main__":
    unittest.main()

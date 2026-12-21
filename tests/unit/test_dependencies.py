"""Test persistent dependency resolution and incremental invalidation."""

import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from project_org.bootstrap import build_repository
from project_org.knowledge.incremental import synchronize
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, Responsibility
from project_org.storage import dependencies, imports


class DependencyTests(unittest.TestCase):

    def setUp(self):
        tmp = TemporaryDirectory()

        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)

        self.repo = build_repository(self.root)

        graph = ProjectGraph()

        graph.add_node(
            Node(
                name="Demo",
                node_type="project",
                responsibility=Responsibility(
                    purpose="Test"
                ),
            )
        )

        self.repo.create(graph)

        self.app = self.root / "app.ts"

        self.app.write_text(
            "import './b';",
            encoding="utf-8",
        )

        self.js = self.root / "b.js"
        self.ts = self.root / "b.ts"

    def sync(self):
        return synchronize(
            self.repo,
            False,
        )

    def rows(self):
        with self.repo.connect() as db:
            return [
                tuple(row)
                for row in db.execute(
                    """
                    SELECT status, target
                    FROM import_resolutions
                    ORDER BY source, ordinal, part
                    """
                )
            ]

    def test_membership(self):
        """Resolve cached imports after candidate files change."""

        (self.root / "other.py").touch()

        self.sync()

        self.assertEqual(
            self.rows(),
            [("unresolved", None)],
        )

        self.js.touch()

        report = self.sync()

        self.assertEqual(
            report["parsed_files"],
            1,
        )

        self.assertEqual(
            report["dependency_files"],
            2,
        )

        self.assertEqual(
            self.rows(),
            [("resolved", "b.js")],
        )

        self.ts.touch()

        self.sync()

        self.assertEqual(
            self.rows(),
            [("ambiguous", None)],
        )

        self.js.unlink()

        self.sync()

        self.assertEqual(
            self.rows(),
            [("resolved", "b.ts")],
        )

        self.ts.unlink()

        self.assertEqual(
            self.sync()["parsed_files"],
            0,
        )

        self.assertEqual(
            self.rows(),
            [("unresolved", None)],
        )

    def test_changes(self):
        """Update changed imports and remove stale results."""

        self.js.touch()

        self.sync()

        self.js.write_bytes(
            b"export const n = 1;"
        )

        self.assertEqual(
            self.sync()["dependency_files"],
            1,
        )

        self.assertEqual(
            self.rows(),
            [("resolved", "b.js")],
        )

        self.app.write_bytes(
            b"import 'react';"
        )

        self.sync()

        self.assertEqual(
            self.rows(),
            [("unsupported", None)],
        )

        self.app.unlink()

        self.sync()

        self.assertEqual(
            self.rows(),
            [],
        )

    def test_python(self):
        """Resolve multiple Python imports and invalidate changed rules."""

        self.app.unlink()

        (self.root / "src").mkdir()

        (self.root / "src/b.py").touch()

        (self.root / "a.py").write_bytes(
            b"import b, missing"
        )

        self.sync()

        self.assertEqual(
            self.rows(),
            [
                ("resolved", "src/b.py"),
                ("unresolved", None),
            ],
        )

        self.assertFalse(
            self.sync()["saved"]
        )

        with patch.object(
            dependencies,
            "RULE",
            "next",
        ):
            report = self.sync()

            self.assertTrue(
                report["dependency_rebuild"]
            )

            self.assertEqual(
                report["parsed_files"],
                0,
            )

    def test_atomic(self):
        """Preserve dependency facts when a transaction fails."""

        self.sync()

        self.js.touch()

        self.assertFalse(
            synchronize(
                self.repo,
                True,
            )["saved"]
        )

        with patch.object(
            dependencies.Plan,
            "apply",
            side_effect=RuntimeError,
        ):
            with self.assertRaises(RuntimeError):
                self.sync()

        self.assertEqual(
            self.rows(),
            [("unresolved", None)],
        )

        self.js.write_bytes(
            b"function broken("
        )

        self.assertTrue(
            self.sync()["blocked"]
        )

        self.assertEqual(
            self.rows(),
            [("unresolved", None)],
        )

        with self.repo.connect() as db:
            self.assertIsNone(
                imports.read_imports(
                    db,
                    "b.js",
                )
            )
"""Test persistent import facts and SQLite schema upgrades."""

import hashlib
import sqlite3
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from project_org.bootstrap import build_repository
from project_org.indexing.registry import default_registry
from project_org.knowledge.incremental import synchronize
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, Responsibility
from project_org.storage import imports

from project_org.storage.sqlite import (
    SCHEMA,
    SQLiteRepository,
    insert_node,
    validate,
)


class ImportStorageTests(unittest.TestCase):

    def setUp(self):
        tmp = TemporaryDirectory()

        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)

        self.repo = build_repository(self.root)

        self.node = Node(
            name="Demo",
            node_type="project",
            responsibility=Responsibility(
                purpose="Keep",
                status="confirmed",
            ),
        )

        self.file = self.root / "a.py"

        self.file.write_text(
            "from .b import x as y\n"
            "import os, sys\n",
            encoding="utf-8",
        )

    def legacy(self):
        """Create a schema-1 database with a matching legacy hash."""

        self.repo.path.parent.mkdir()

        db = sqlite3.connect(self.repo.path)

        try:
            db.executescript(SCHEMA)

            insert_node(db, self.node)

            key = default_registry().resolve(
                "a.py"
            ).cache_key

            digest = hashlib.sha256(
                self.file.read_bytes()
            ).hexdigest()

            db.execute(
                "INSERT INTO files VALUES('a.py',?,?,0)",
                (digest, key),
            )

            db.commit()

        finally:
            db.close()

    def test_upgrade(self):
        """Upgrade a legacy database and preserve existing knowledge."""

        self.legacy()

        before = self.repo.path.read_bytes()

        self.assertTrue(
            synchronize(
                self.repo,
                True,
            )["schema_upgrade"]
        )

        self.assertEqual(
            self.repo.path.read_bytes(),
            before,
        )

        report = synchronize(
            self.repo,
            False,
        )

        backup = SQLiteRepository(
            Path(report["backup_path"])
        )

        with backup.connect() as db:
            self.assertEqual(
                imports.version(db),
                1,
            )

            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM files"
                ).fetchone()[0],
                1,
            )

        self.assertEqual(
            self.repo.load().get_node(self.node.id),
            self.node,
        )

        with self.repo.connect() as db:
            self.assertEqual(
                imports.version(db),
                3,
            )

            a, b = imports.read_imports(
                db,
                "a.py",
            )

            self.assertEqual(
                (
                    a.module,
                    a.relative_level,
                    a.names[0].alias,
                ),
                ("b", 1, "y"),
            )

            self.assertEqual(
                [name.name for name in b.names],
                ["os", "sys"],
            )

        self.assertEqual(
            synchronize(
                self.repo,
                False,
            )["cached_files"],
            1,
        )

    def test_rollback(self):
        """Roll back schema changes after an interrupted write."""

        self.legacy()

        with patch.object(
            imports,
            "replace_files",
            side_effect=RuntimeError,
        ):
            with self.assertRaises(RuntimeError):
                synchronize(
                    self.repo,
                    False,
                )

        with self.repo.connect() as db:
            self.assertEqual(
                imports.version(db),
                1,
            )

            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM files"
                ).fetchone()[0],
                1,
            )

            self.assertEqual(
                validate(db)["node_count"],
                1,
            )

            self.assertEqual(
                db.execute(
                    "SELECT revision FROM meta"
                ).fetchone()[0],
                0,
            )

    def test_blocked(self):
        """Do not upgrade when parsing fails."""

        self.legacy()

        self.file.write_bytes(
            b"def broken("
        )

        before = self.repo.path.read_bytes()

        self.assertTrue(
            synchronize(
                self.repo,
                False,
            )["blocked"]
        )

        self.assertEqual(
            self.repo.path.read_bytes(),
            before,
        )

        self.assertFalse(
            list(
                self.repo.path.parent.glob(
                    "graph-v1-*"
                )
            )
        )

    def test_snapshot(self):
        """Replace changed imports while retaining historical nodes."""

        graph = ProjectGraph()

        graph.add_node(self.node)

        self.repo.create(graph)

        web = self.root / "b.ts"

        web.write_bytes(
            b"import {x as y} from './c';"
        )

        synchronize(
            self.repo,
            False,
        )

        with self.repo.connect() as db:
            self.assertEqual(
                imports.read_imports(
                    db,
                    "b.ts",
                )[0].module,
                "./c",
            )

        self.file.write_bytes(b"pass")

        web.unlink()

        synchronize(
            self.repo,
            False,
        )

        with self.repo.connect() as db:
            self.assertEqual(
                imports.read_imports(
                    db,
                    "a.py",
                ),
                (),
            )

            self.assertIsNone(
                imports.read_imports(
                    db,
                    "b.ts",
                )
            )

            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM imports"
                ).fetchone()[0],
                0,
            )

            self.assertEqual(
                validate(db)["node_count"],
                3,
            )
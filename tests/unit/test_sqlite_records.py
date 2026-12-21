"""Regression coverage for migration, record access and atomic updates."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from project_org.bootstrap import build_repository
from project_org.knowledge.incremental import synchronize
from project_org.model.edge import Edge
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, Responsibility, SourceReference
from project_org.query.navigation import browse_node
from project_org.query.search import search_nodes
from project_org.storage.local import LocalRepository
from project_org.storage.repository import StorageError
from project_org.storage.sqlite import (
    SQLiteRepository, RevisionConflict, insert_edge, insert_node, revision, validate,
)


class RecordTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.repo = build_repository(self.path)
        self.root = Node(name="World", node_type="project",
                         responsibility=Responsibility(purpose="Test", status="confirmed"))
        self.graph = ProjectGraph()
        self.graph.add_node(self.root)
        self.file = Node(name="Straße", node_type="file",
                         source=SourceReference(relative_path="src/main.py"),
                         responsibility=Responsibility(purpose="Compute", status="confirmed"),
                         contract={"postconditions": {"status": "confirmed", "items": ["Keep me"]}})
        self.graph.add_node(self.file)
        self.edge = Edge(source_node_id=self.root.id, target_node_id=self.file.id,
                         relation_type="contains")
        self.graph.add_edge(self.edge)
        self.graph.add_edge(Edge(source_node_id=self.file.id, target_node_id=self.root.id,
                                 relation_type="depends_on", meaning="Important", status="confirmed"))
        LocalRepository(self.repo.legacy).save(self.graph)
        self.before = self.repo.legacy.read_bytes()

    def test_migration_failure_and_repeat(self):
        with patch("project_org.storage.sqlite.validate", side_effect=StorageError("bad")):
            with self.assertRaises(StorageError):
                self.repo.migrate()
        self.assertFalse(self.repo.path.exists())
        self.repo.migrate()
        with self.assertRaises(StorageError):
            self.repo.migrate()
        self.assertEqual(self.repo.legacy.read_bytes(), self.before)

    def test_no_implicit_migration(self):
        with self.assertRaises(StorageError):
            with self.repo.queries():
                self.fail()
        self.assertFalse(self.repo.path.exists())
        with self.assertRaises(StorageError):
            self.repo.create(self.graph)

    def test_bounded_queries_match_legacy(self):
        self.repo.migrate()
        with patch.object(SQLiteRepository, "load", side_effect=AssertionError), self.repo.queries() as q:
            statements = []
            q.db.set_trace_callback(statements.append)
            browse = q.browse()
            search = q.search("STRASSE")
            self.assertFalse(any("design" in sql.lower() for sql in statements))
            self.assertEqual(browse.pop("revision"), 0)
            browse["children"].pop("revision")
            search.pop("revision")
            self.assertEqual(browse, browse_node(self.graph))
            self.assertEqual(search, search_nodes(self.graph, "STRASSE"))

    def test_rollback_after_partial_write(self):
        self.repo.migrate()
        with self.assertRaises(StorageError):
            with self.repo.transaction(0) as db:
                insert_node(db, Node(name="Transient", node_type="module",
                                     responsibility=self.root.responsibility))
                insert_edge(db, Edge(source_node_id=self.file.id, target_node_id=self.root.id,
                                     relation_type="contains"))
        with self.repo.connect() as db:
            self.assertEqual(revision(db), 0)
            self.assertEqual(validate(db)["node_count"], 2)

    def test_conflict_between_two_repositories_and_old_page(self):
        self.repo.migrate()
        other = build_repository(self.path)
        with other.queries(1) as q:
            first = q.nodes()
        with self.repo.transaction(0) as db:
            insert_node(db, Node(name="New", node_type="module", responsibility=self.root.responsibility))
            with other.queries() as q:
                self.assertEqual(q.nodes()["total"], 2)
        with self.assertRaises(RevisionConflict):
            with other.transaction(first["revision"]):
                self.fail()
        with self.assertRaises(RevisionConflict):
            with other.queries(1, first["next_offset"], first["revision"]):
                self.fail()

    def test_incremental_and_reparent(self):
        self.repo.migrate()
        (self.path / "src").mkdir()
        source = self.path / "src/main.py"
        source.write_text("def a(): pass")
        (self.path / "other.py").write_text("pass")
        with patch.object(SQLiteRepository, "load", side_effect=AssertionError):
            first = synchronize(self.repo, False)
            self.assertEqual(first["reparented_files"], 1)
            with patch("ast.parse", side_effect=AssertionError):
                self.assertEqual(synchronize(self.repo, False)["parsed_files"], 0)
            source.write_text("def b(): pass")
            second = synchronize(self.repo, False)
            self.assertEqual((second["parsed_files"], second["cached_files"]), (1, 1))
            self.assertEqual(synchronize(self.repo, False)["retained_unobserved_nodes"], 1)
        with self.repo.connect() as db:
            validate(db)
        graph = self.repo.load()
        self.assertEqual(graph.get_node(self.file.id).contract, self.file.contract)
        self.assertEqual(graph.get_node(self.file.id).responsibility, self.file.responsibility)
        self.assertNotEqual(graph.get_edge(self.edge.id).source_node_id, self.root.id)
        self.assertEqual(self.before, self.repo.legacy.read_bytes())

    def test_backup_and_export(self):
        self.repo.migrate()
        backup, export = self.path / "backup.db", self.path / "export.json"
        self.repo.copy_to(backup, export=False)
        self.repo.copy_to(export, export=True)
        for graph in (SQLiteRepository(backup).load(), LocalRepository(export).load()):
            self.assertEqual(graph.get_node(self.file.id), self.file)
            for edge in self.graph.list_edges():
                self.assertEqual(graph.get_edge(edge.id), edge)
        with self.assertRaises(FileExistsError):
            self.repo.copy_to(export, export=True)

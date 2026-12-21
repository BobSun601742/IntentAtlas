"""Record storage, guarded commits and validated snapshot conversion."""

import json
import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from project_org.model.edge import Edge
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node
from project_org.storage import dependencies, imports
from project_org.storage.local import LocalRepository
from project_org.storage.repository import StorageError

SCHEMA = """
PRAGMA user_version=1;
CREATE TABLE meta(singleton INTEGER PRIMARY KEY CHECK(singleton=1), revision INTEGER NOT NULL);
INSERT INTO meta VALUES(1,0);
CREATE TABLE nodes(id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
    sort_key TEXT NOT NULL, purpose TEXT NOT NULL, review TEXT NOT NULL,
    interface_status TEXT NOT NULL, path TEXT, qualified TEXT, first_line INTEGER,
    last_line INTEGER, digest TEXT);
CREATE INDEX names ON nodes(sort_key,id);
CREATE INDEX kinds ON nodes(kind,id);
CREATE INDEX sources ON nodes(path,qualified);
CREATE TABLE design(id TEXT PRIMARY KEY NOT NULL REFERENCES nodes(id), details TEXT NOT NULL);
CREATE TABLE edges(id TEXT PRIMARY KEY NOT NULL, src TEXT NOT NULL REFERENCES nodes(id),
    dst TEXT NOT NULL REFERENCES nodes(id), rel TEXT NOT NULL, status TEXT NOT NULL,
    meaning TEXT, sort_key TEXT NOT NULL, UNIQUE(src,rel,dst));
CREATE UNIQUE INDEX one_parent ON edges(dst) WHERE rel='contains';
CREATE INDEX children ON edges(src,rel,sort_key,dst);
CREATE INDEX incoming ON edges(dst,rel,src);
CREATE TABLE files(path TEXT PRIMARY KEY NOT NULL, digest TEXT NOT NULL,
    parser TEXT NOT NULL, retained INTEGER NOT NULL);
CREATE TABLE counts(id TEXT PRIMARY KEY NOT NULL REFERENCES nodes(id),
    children INTEGER NOT NULL DEFAULT 0, incident INTEGER NOT NULL DEFAULT 0);
CREATE TRIGGER add_counts AFTER INSERT ON nodes BEGIN
    INSERT INTO counts(id) VALUES(NEW.id);
END;
CREATE TRIGGER count_insert AFTER INSERT ON edges BEGIN
    UPDATE counts SET incident=incident+1,children=children+(NEW.rel='contains' AND id=NEW.src)
        WHERE id IN (NEW.src,NEW.dst);
END;
CREATE TRIGGER count_delete AFTER DELETE ON edges BEGIN
    UPDATE counts SET incident=incident-1,children=children-(OLD.rel='contains' AND id=OLD.src)
        WHERE id IN (OLD.src,OLD.dst);
END;
CREATE TRIGGER no_cycle BEFORE INSERT ON edges WHEN NEW.rel='contains'
BEGIN
    SELECT RAISE(ABORT,'Containment cycle') WHERE EXISTS(
        WITH RECURSIVE ancestors(id) AS (
            SELECT NEW.src UNION SELECT src FROM edges JOIN ancestors ON dst=ancestors.id
            WHERE rel='contains'
        ) SELECT 1 FROM ancestors WHERE id=NEW.dst
    );
END;
CREATE TRIGGER immutable_edge BEFORE UPDATE ON edges
BEGIN SELECT RAISE(ABORT,'Replace edges via validated insert'); END;
"""


class RevisionConflict(StorageError):
    """The plan or page was prepared against an older revision."""


def revision(db: sqlite3.Connection, expected: int | None = None) -> int:
    row = db.execute("SELECT revision FROM meta WHERE singleton=1").fetchone()
    if not row or type(row[0]) is not int or row[0] < 0:
        raise StorageError("Invalid graph revision")
    if expected is not None and expected != row[0]:
        raise RevisionConflict(f"revision_conflict: expected {expected}, current {row[0]}")
    return row[0]


def source_values(node: Node) -> tuple:
    s = node.source
    return ((s.relative_path, s.qualified_name, s.start_line, s.end_line, s.content_hash)
            if s else (None,) * 5)


def insert_node(db: sqlite3.Connection, node: Node) -> None:
    data = node.model_dump(mode="json")
    details = dict(operations=data["operations"], contract=data["contract"],
                   non_responsibilities=data["responsibility"]["non_responsibilities"])
    db.execute("INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (str(node.id), node.name, node.node_type.value, node.name.casefold(),
                node.responsibility.purpose, node.responsibility.status.value,
                node.interface_status.value, *source_values(node)))
    db.execute("INSERT INTO design VALUES(?,?)", (str(node.id), json.dumps(details)))


def insert_edge(db: sqlite3.Connection, edge: Edge) -> None:
    db.execute("""INSERT INTO edges VALUES(?,?,?,?,?,?,
                  (SELECT sort_key FROM nodes WHERE id=?))""",
               (str(edge.id), str(edge.source_node_id), str(edge.target_node_id),
                edge.relation_type.value, edge.status.value, edge.meaning,
                str(edge.target_node_id)))


def read_edge(r: sqlite3.Row) -> Edge:
    return Edge(id=r["id"], source_node_id=r["src"], target_node_id=r["dst"],
                relation_type=r["rel"], status=r["status"], meaning=r["meaning"])


def read_node(r: sqlite3.Row) -> Node:
    details = json.loads(r["details"])
    source = None
    if r["path"] is not None:
        source = dict(relative_path=r["path"], qualified_name=r["qualified"],
                      start_line=r["first_line"], end_line=r["last_line"],
                      content_hash=r["digest"])
    return Node(id=r["id"], name=r["name"], node_type=r["kind"],
                interface_status=r["interface_status"], source=source,
                responsibility=dict(purpose=r["purpose"], status=r["review"],
                                    non_responsibilities=details.pop("non_responsibilities")),
                **details)


FULL = "SELECT n.*, d.details FROM nodes n JOIN design d USING(id)"


def validate(db: sqlite3.Connection) -> dict:
    """Explicit full check, independent of insertion order."""
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute(
            "PRAGMA foreign_key_check").fetchone():
        raise StorageError("SQLite integrity check failed")
    
    if imports.version(db) >= 2:
        for (path,) in db.execute(
            "SELECT path FROM files"
        ):
            imports.read_imports(db, path)

    nodes = edges = 0

    for row in db.execute(FULL):
        node = read_node(row)
        if node.name.casefold() != row["sort_key"]:
            raise StorageError("Invalid node ordering key")
        nodes += 1
    if nodes != db.execute("SELECT count(*) FROM nodes").fetchone()[0]:
        raise StorageError("Missing design record")
    for row in db.execute("SELECT e.*,n.sort_key AS actual FROM edges e JOIN nodes n ON n.id=e.dst"):
        read_edge(row)
        if row["sort_key"] != row["actual"]:
            raise StorageError("Invalid child ordering key")
        edges += 1
    invalid = db.execute("""SELECT n.id FROM nodes n LEFT JOIN counts c USING(id)
        WHERE c.id IS NULL OR c.children != (SELECT count(*) FROM edges
        WHERE src=n.id AND rel='contains') OR c.incident != (SELECT count(*) FROM edges
        WHERE src=n.id OR dst=n.id) LIMIT 1""").fetchone()
    if invalid:
        raise StorageError(f"Invalid derived counts for {invalid[0]}")
    reached = db.execute("""WITH RECURSIVE tree(id) AS (
        SELECT id FROM nodes WHERE NOT EXISTS
        (SELECT 1 FROM edges WHERE dst=nodes.id AND rel='contains')
        UNION ALL SELECT e.dst FROM tree t JOIN edges e ON e.src=t.id AND e.rel='contains'
    ) SELECT count(*) FROM tree""").fetchone()[0]
    if reached != nodes:
        raise StorageError("Invalid containment forest")
    return dict(status="valid", scope="stored_graph_structure", node_count=nodes, edge_count=edges)


@contextmanager
def unpublished(target: Path):
    """Publish a closed, verified file without replacing a concurrent winner."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        tmp = Path(directory) / "candidate"
        yield tmp
        os.link(tmp, target)


class SQLiteRepository:
    def __init__(self, path: Path):
        self.path = path
        self.legacy = path.with_name("graph.json")

    @contextmanager
    def connect(self, write: bool = False):
        if not self.path.is_file():
            hint = "Run intentatlas migrate first." if self.legacy.exists() else "Run init first."
            raise StorageError(f"Cannot load graph: {hint}")
        mode = "rw" if write else "ro"
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=" + mode,
                                         uri=True, isolation_level=None, timeout=3)) as db:
                db.row_factory = sqlite3.Row
                db.create_function("fold", 1, str.casefold, deterministic=True)
                db.execute("PRAGMA foreign_keys=ON")
                if imports.version(db) not in (1, 2, 3):
                    raise StorageError(
                        "Cannot load graph: unsupported SQLite schema"
                    )
                if not write:
                    db.execute("BEGIN")
                yield db
        except sqlite3.Error as exc:
            busy = getattr(exc, "sqlite_errorcode", 0) & 255 in (5, 6)
            raise StorageError(("storage_busy: " if busy else "Cannot load graph or commit: ")
                               + str(exc)) from exc

    @contextmanager
    def transaction(self, expected_revision: int):
        """Commit a guarded transaction and track schema changes."""

        if type(expected_revision) is not int:
            raise ValueError(
                "An integer revision is required"
            )

        with self.connect(write=True) as db:
            db.execute("BEGIN IMMEDIATE")

            revision(db, expected_revision)

            previous_schema = imports.version(db)

            yield db

            if (
                db.total_changes
                or imports.version(db) != previous_schema
            ):
                db.execute(
                    "UPDATE meta SET revision=revision+1"
                )

            db.commit()

    def create(self, graph: ProjectGraph, *, migrating: bool = False) -> dict:
        if self.path.exists() or self.path.is_symlink() or (
                not migrating and (self.legacy.exists() or self.legacy.is_symlink())):
            raise StorageError("Knowledge file already exists; refusing to overwrite")
        with unpublished(self.path) as tmp:
            with closing(sqlite3.connect(tmp)) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.executescript(SCHEMA)
                with db:
                    imports.upgrade(db)

                    dependencies.upgrade(db)

                    db.execute(
                        "UPDATE meta SET resolver=?",
                        (dependencies.RULE,),
                    )

                    for node in graph.list_nodes():
                        insert_node(db, node)
                    for edge in graph.list_edges():
                        insert_edge(db, edge)
            with SQLiteRepository(tmp).connect() as db:
                counts = validate(db)
                if (counts["node_count"], counts["edge_count"]) != (
                        len(graph.list_nodes()), len(graph.list_edges())):
                    raise StorageError("Record count mismatch")
                for row in db.execute(FULL):
                    node = read_node(row)
                    if graph.get_node(node.id) != node:
                        raise StorageError(f"Node mismatch: {node.id}")
                for row in db.execute("SELECT * FROM edges"):
                    edge = read_edge(row)
                    if graph.get_edge(edge.id) != edge:
                        raise StorageError(f"Edge mismatch: {edge.id}")
        return counts

    def migrate(self) -> dict:
        if self.path.exists():
            raise StorageError("Database already exists; refusing to overwrite")
        graph = LocalRepository(self.legacy).load()
        return dict(self.create(graph, migrating=True), status="migrated",
                    knowledge_file=str(self.path), verified_by_id=True, revision=0)

    @contextmanager 
    def queries(self, limit: int = 20, offset: int = 0, expected: int | None = None):
        from project_org.query.records import Queries
        with self.connect() as db:
            yield Queries(db, limit, offset, expected)

    def load(self) -> ProjectGraph:
        """Explicit full snapshot for offline compatibility only."""
        graph = ProjectGraph()
        with self.connect() as db:
            validate(db)
            for row in db.execute(FULL):
                graph.add_node(read_node(row))
            for row in db.execute("SELECT * FROM edges"):
                graph.add_edge(read_edge(row))
        return graph

    def copy_to(self, target: Path, *, export: bool) -> dict:
        with self.connect() as db, unpublished(target) as temp:
            rev = revision(db)
            if export:
                with temp.open("w", encoding="utf-8", newline="\n") as stream:
                    stream.write('{"schema_version":2')
                    for name, sql, decode in (("nodes", FULL + " ORDER BY n.id", read_node),
                                              ("edges", "SELECT * FROM edges ORDER BY id", read_edge)):
                        stream.write(',\n"' + name + '":[\n')
                        for i, record in enumerate(db.execute(sql)):
                            if i:
                                stream.write(",\n")
                            stream.write(decode(record).model_dump_json(indent=2))
                        stream.write("]")
                    stream.write("}\n")
            else:
                with closing(sqlite3.connect(temp)) as dest:
                    db.backup(dest)
            validate(db)
        return dict(status="exported" if export else "backed_up", path=str(target), revision=rev)

"""Plan source-only deltas outside the write transaction."""

from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from sqlite3 import Connection
from uuid import UUID, uuid4

from project_org.storage import dependencies, imports

from project_org.indexing.registry import default_registry
from project_org.knowledge import project_sync
from project_org.knowledge.sync import sync_parsed_file
from project_org.model.edge import Edge
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import Node, Responsibility, SourceReference
from project_org.query.records import root_id
from project_org.storage.sqlite import (
    FULL, SQLiteRepository, insert_edge, insert_node, read_edge, read_node, revision, source_values,
)

@dataclass
class Delta:
    base: int
    schema: int = 3
    deps: dependencies.Plan = field(
        default_factory=dependencies.Plan
    )
    removed: set[str] = field(default_factory=set)
    new: dict[UUID, Node] = field(default_factory=dict)
    updates: list[Node] = field(default_factory=list)
    edges: dict[UUID, Edge] = field(default_factory=dict)
    moves: list[UUID] = field(default_factory=list)
    files: list[tuple] = field(default_factory=list)

    def attach(self, parent: Node, child: Node, old: Edge | None = None) -> Edge:
        edge = Edge(source_node_id=parent.id, target_node_id=child.id, relation_type="contains",
                    **({"id": old.id} if old else {}))
        if old:
            self.moves.append(old.id)
        self.edges[child.id] = edge
        return edge

    def apply(self, repo: SQLiteRepository) -> None:
        with repo.transaction(self.base) as db:

            if self.schema == 1:
                imports.upgrade(db)

            if self.schema < 3:
                dependencies.upgrade(db)

            for node in self.new.values():
                insert_node(db, node)
            for node in self.updates:
                cursor = db.execute("""UPDATE nodes SET path=?,qualified=?,first_line=?,
                    last_line=?,digest=? WHERE id=?""", (*source_values(node), str(node.id)))
                if cursor.rowcount != 1:
                    raise GraphError("Missing source node")
            for key in self.moves:
                db.execute("DELETE FROM edges WHERE id=?", (str(key),))
            for edge in self.edges.values():
                insert_edge(db, edge)
            imports.replace_files(
                db,
                self.removed,
                self.files,
            )

            self.deps.apply(db)


def parent_edge(db: Connection, node: Node) -> Edge | None:
    row = db.execute("SELECT * FROM edges WHERE dst=? AND rel='contains'",
                     (str(node.id),)).fetchone()
    return read_edge(row) if row else None


def directories(db: Connection, root: Node, paths: set[str], delta: Delta) -> dict:
    """Inspect only directory/file metadata, including retained legacy paths."""
    folders, files = {}, {}
    for row in db.execute("""SELECT id,kind,path,first_line FROM nodes
            WHERE kind IN ('directory','file') AND path IS NOT NULL"""):
        path = row["path"]
        node = Node(id=row["id"], name=path, node_type=row["kind"],
                    responsibility=Responsibility(purpose="Structural reference only."),
                    source=SourceReference(relative_path=path))
        group = folders if row["kind"] == "directory" else files
        if path in group or row["first_line"] is not None:
            raise GraphError(f"Ambiguous file or directory: {path}")
        group[path] = node
    paths = paths | files.keys()
    required = set(folders)
    for path in paths | required.copy():
        required.update(str(p) for p in PurePosixPath(path).parents if str(p) != ".")
    if paths & required:
        raise GraphError("A source path cannot be both a directory and a file.")
    folders["."] = root
    for path in sorted(required, key=lambda p: (p.count("/"), p)):
        if path not in folders:
            node = Node(name=PurePosixPath(path).name, node_type="directory",
                        responsibility=Responsibility(purpose="Purpose has not been documented."),
                        source=SourceReference(relative_path=path))
            folders[path] = delta.new[node.id] = node
    for path, node in [*folders.items(), *files.items()]:
        if path == ".":
            continue
        parent = folders[str(PurePosixPath(path).parent)]
        old = parent_edge(db, node)
        if old is None:
            delta.attach(parent, node)
        elif old.source_node_id != parent.id:
            if (path not in files or old.source_node_id != root.id or
                    old.status.value != "proposed" or old.meaning is not None):
                raise GraphError(f"Containment needs manual review for node: {node.id}")
            delta.attach(parent, node, old)
    return folders


def plan_file(db, delta, folders, parsed, cache_key):
    """Reuse the existing matcher on just one file and its directory chain."""
    path = parsed.relative_path
    graph = ProjectGraph()
    root = folders["."]
    graph.add_node(root)
    parent = root
    for part in reversed(PurePosixPath(path).parents):
        if str(part) == ".":
            continue
        child = folders[str(part)]
        graph.add_node(child)
        graph.add_edge(Edge(source_node_id=parent.id, target_node_id=child.id,
                            relation_type="contains"))
        parent = child
    local = [read_node(row) for row in db.execute(FULL + " WHERE path=?", (path,))]
    for node in local:
        graph.add_node(node)
    members = {n.id for n in graph.list_nodes()}
    for node in local:
        edge = delta.edges.get(node.id) or parent_edge(db, node)
        if edge:
            if edge.source_node_id not in members:
                raise GraphError(f"Cross-file containment needs review: {node.id}")
            graph.add_edge(edge)
    result = sync_parsed_file(graph, root.id, parsed, file_parent_id=parent.id)
    if result.applied:
        for key in result.created:
            delta.new[key] = result.graph.get_node(key)
        delta.updates.extend(result.graph.get_node(key) for key in result.updated)
        original = {e.id for e in graph.list_edges()}
        for edge in result.graph.list_edges():
            if edge.id not in original:
                delta.edges[edge.target_node_id] = edge
        delta.files.append(
            (
                path,
                parsed.content_hash,
                cache_key,
                len(result.retained),
                parsed.imports,
            )
        )
    return result


def synchronize(repo: SQLiteRepository, dry_run: bool, expected: int | None = None) -> dict:
    with repo.connect() as db:
        base = revision(db, expected)
        root = read_node(db.execute(FULL + " WHERE n.id=?", (root_id(db),)).fetchone())
    registry = default_registry()
    scan = project_sync.scan_project(repo.path.parent.parent, suffixes=registry.suffixes)
    paths = {f.relative_path for f in scan.files}
    delta = Delta(base)
    reports, missing = [], []
    retained = cached = skipped = 0
    with repo.connect() as db:
        revision(db, base)
        folders = directories(db, root, paths, delta)
        created_dirs = len(delta.new)
        delta.schema = imports.version(db)
        cache_index = {}
        if delta.schema >= 2:

            for path, key, digest, count in db.execute(
                "SELECT path,parser,digest,retained FROM files"
            ):
                if path in paths:
                    cache_index[path, key] = (
                        digest,
                        count,
                    )

                else:
                    delta.removed.add(path)
        for path, count in db.execute("""SELECT path,count(*) FROM nodes
                WHERE path IS NOT NULL AND kind!='directory' GROUP BY path"""):
            if path not in paths:
                missing.append(path)
                retained += count
    for file in scan.files:
        path = file.relative_path
        entry = registry.resolve(path)
        cache_key = entry.cache_key
        cache = cache_index.get((path, cache_key))
        parsed = entry.parser.parse_changed(scan.root, path, cache[0] if cache else None)
        if parsed is None:
            cached += 1
            retained += cache[1]
            reports.append(dict(path=path, status="cached", created=0, updated=0,
                                retained=cache[1], issues=[], parse_issues=[]))
            continue
        with repo.connect() as db:
            revision(db, base)
            result = plan_file(db, delta, folders, parsed, cache_key)
        skipped += int(not result.applied)
        retained += len(result.retained)
        reports.append(dict(path=path, status="prepared" if result.applied else "skipped",
                            created=len(result.created), updated=len(result.updated),
                            retained=len(result.retained), issues=list(result.issues),
                            parse_issues=[asdict(i) for i in parsed.issues]))
    blocked = bool(scan.issues or scan.truncated or skipped)
    if not blocked:
        with repo.connect() as db:

            revision(db, base)

            delta.deps = dependencies.plan(
                db,
                paths,
                delta.files,
                delta.removed,
            )

    changed = bool(
        delta.new
        or delta.updates
        or delta.edges
        or delta.files
        or delta.removed
        or delta.schema < 3
        or delta.deps.rebuild
    )

    saved = (
        changed
        and not dry_run
        and not blocked
    )

    backup = None

    if saved:
        if delta.schema < 3:

            target = repo.path.with_name(
                f"graph-v{delta.schema}-r{base}-{uuid4().hex}.sqlite3"
            )

            backup = repo.copy_to(
                target,
                export=False,
            )["path"]

        delta.apply(repo)
    else:
        with repo.connect() as db:
            revision(db, base)
    return dict(scope="source_structure", project=str(scan.root), root_node_id=str(root.id),
                knowledge_file=str(repo.path), dry_run=dry_run, saved=saved, blocked=blocked,
                status="blocked" if blocked else "preview" if dry_run else "synced" if saved else "unchanged",
                base_revision=base, revision=base + int(saved), candidate_changed=changed,
                schema_upgrade=delta.schema < 3,
                backup_path=backup,
                dependency_rebuild=delta.deps.rebuild,
                dependency_files=len(delta.deps.sources),
                resolution_rows=len(delta.deps.rows),
                scanned_files=len(paths), prepared_files=len(paths)-cached-skipped,
                parsed_files=len(paths)-cached, cached_files=cached, skipped_files=skipped,
                created_nodes=len(delta.new), updated_nodes=len(delta.updates),
                created_directories=created_dirs, reparented_files=len(delta.moves),
                retained_unobserved_nodes=retained, unobserved_source_paths=sorted(missing),
                excluded_directory_count=scan.excluded_directory_count,
                unsupported_file_count=scan.unsupported_file_count, truncated=scan.truncated,
                scan_issues=[asdict(i) for i in scan.issues], files=reports)

"""Synchronize one parsed file without mutating the input graph."""

from pathlib import PurePosixPath
from dataclasses import dataclass
from uuid import UUID, uuid4

from project_org.indexing.parser import ParsedFile
from project_org.indexing.registry import LANGUAGES
from project_org.model.edge import Edge, RelationType
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import Node, NodeType, Responsibility, SourceReference


@dataclass(frozen=True)
class SyncResult:
    graph: ProjectGraph
    applied: bool
    created: tuple[UUID, ...] = ()
    updated: tuple[UUID, ...] = ()
    retained: tuple[UUID, ...] = ()
    issues: tuple[str, ...] = ()


def sync_parsed_file(
    graph: ProjectGraph, project_id: UUID, parsed: ParsedFile,
    *, file_parent_id: UUID | None = None,
) -> SyncResult:
    """Return a new graph on success, or the unchanged input on rejection.

    Match declarations by exact path, qualified name, and node type.
    Renames are not detected. Missing declarations remain in the graph.
    Signatures and imports are not converted to semantic assertions.
    The caller decides whether to persist the returned graph.
    """
    def reject(message: str) -> SyncResult:
        return SyncResult(graph, False, issues=(message,))

    root = graph.get_node(project_id)
    if root.node_type != NodeType.PROJECT or graph.get_parent(root.id) is not None:
        return reject("The target must be a project root.")
    if parsed.status != "ok" or parsed.issues:
        return reject("Parsing failed or reported issues; the file was skipped.")
    suffix = PurePosixPath(parsed.relative_path).suffix.casefold()
    if not parsed.content_hash or LANGUAGES.get(suffix) != parsed.language:
        return reject("Missing hash or language does not match file extension.")

    try:
        file_source = SourceReference(
            relative_path=parsed.relative_path, content_hash=parsed.content_hash,
        )
        declarations = {}
        names = set()
        sources = {}
        for symbol in parsed.symbols:
            if symbol.key in declarations or symbol.qualified_name in names:
                return reject("Duplicate declaration keys or qualified names.")
            if symbol.kind not in ("class", "function", "method"):
                return reject("Unsupported declaration kind.")
            declarations[symbol.key] = symbol
            names.add(symbol.qualified_name)
            sources[symbol.key] = SourceReference(
                relative_path=file_source.relative_path,
                qualified_name=symbol.qualified_name,
                start_line=symbol.start_line, end_line=symbol.end_line,
                content_hash=parsed.content_hash,
            )
    except ValueError as error:
        return reject(f"Invalid source observation: {error}")
    file_parent = project_id if file_parent_id is None else file_parent_id

    if file_parent != project_id:
        parent = graph.get_node(file_parent)
        expected_path = str(PurePosixPath(file_source.relative_path).parent)

        if (
            parent.node_type != NodeType.DIRECTORY
            or parent.source is None
            or parent.source.relative_path != expected_path
        ):
            return reject("File parent does not match the source directory.")

        ancestor = parent
        while ancestor.id != project_id:
            ancestor = graph.get_parent(ancestor.id)
            if ancestor is None:
                return reject("File parent is outside the selected project.")

    # Sort by lexical ownership, independently of parser output order.
    pending = dict(declarations)
    ordered = []
    visited = set()
    while pending:
        ready = [s for s in pending.values()
                 if s.parent_key is None or s.parent_key in visited]
        if not ready:
            return reject("Declaration parents are missing or cyclic.")
        for symbol in ready:
            ordered.append(symbol)
            visited.add(symbol.key)
            del pending[symbol.key]

    existing = {}
    for node in graph.list_nodes():
        if node.source is None or node.source.relative_path != file_source.relative_path:
            continue
        name = node.source.qualified_name
        if name in existing:
            return reject("Multiple stored nodes refer to the same source name.")
        existing[name] = node

    # Build the complete plan before changing even the copied graph.
    plan = []
    observed_names = {None}
    symbol_ids = {}
    specs = [
        (
            None,
            file_source.relative_path,
            NodeType.FILE,
            file_source,
            file_parent,
        )
    ]
    file_node = existing.get(None)
    if file_node is None:
        file_node = Node(
            name=file_source.relative_path, node_type=NodeType.FILE,
            responsibility=Responsibility(purpose="Purpose has not been documented."),
            source=file_source,
        )
    for symbol in ordered:
        old = existing.get(symbol.qualified_name)
        symbol_ids[symbol.key] = old.id if old else uuid4()
    name_keys = {s.qualified_name: s.key for s in ordered}
    for symbol in ordered:
        parent_id = (file_node.id if symbol.parent_key is None
                     else symbol_ids[symbol.parent_key])
        specs.append((symbol.qualified_name, symbol.name, NodeType(symbol.kind),
                      sources[symbol.key], parent_id))
        observed_names.add(symbol.qualified_name)
    for name, label, kind, source, parent_id in specs:
        old = existing.get(name)
        if old is not None:
            if old.node_type != kind:
                return reject(f"Stored node type conflicts with source: {name!r}.")
            parent = graph.get_parent(old.id)
            if parent is not None and parent.id != parent_id:
                return reject(f"Stored containment conflicts with source: {name!r}.")
            node = old
        elif name is None:
            node = file_node
        else:
            key = name_keys[name]
            node = Node(
                id=symbol_ids[key], name=label, node_type=kind, source=source,
                responsibility=Responsibility(purpose="Purpose has not been documented."),
            )
        plan.append((node, source, parent_id, old is None))

    result = ProjectGraph()
    for node in graph.list_nodes():
        result.add_node(node)
    for edge in graph.list_edges():
        result.add_edge(edge)
    created, updated = [], []
    try:
        for node, source, parent_id, is_new in plan:
            if is_new:
                result.add_node(node)
                created.append(node.id)
            elif node.source != source:
                result.update_node_source(node.id, source)
                updated.append(node.id)
            if result.get_parent(node.id) is None:
                result.add_edge(Edge(source_node_id=parent_id, target_node_id=node.id,
                                     relation_type=RelationType.CONTAINS))
    except GraphError as error:
        return reject(f"Graph structure conflict: {error}")
    retained = tuple(node.id for name, node in existing.items()
                     if name not in observed_names)
    issues = (() if not retained else (
        "Some stored declarations were not observed; retained without deletion.",
    ))
    return SyncResult(result, True, tuple(created), tuple(updated), retained, issues)
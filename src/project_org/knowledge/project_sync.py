"""Prepare a project-wide source update without writing to storage."""

from dataclasses import asdict
from pathlib import Path

from project_org.indexing.registry import default_registry
from project_org.indexing.scanner import scan_project
from project_org.knowledge.directories import prepare_directories
from project_org.knowledge.sync import sync_parsed_file
from project_org.model.graph import ProjectGraph
from project_org.model.node import NodeType


def prepare_project_sync(
    graph: ProjectGraph,
    project_dir: str | Path,
) -> tuple[ProjectGraph, dict]:
    """Return a candidate graph and a report; reject incomplete updates.

    Registered source files are selected. Excluded directories and unsupported
    extensions are reported coverage boundaries, not scan errors.
    Missing declarations are retained, including those in missing files.
    This operation assumes a single writer and a reasonably stable source tree.
    """
    roots = [
        node for node in graph.list_nodes()
        if node.node_type == NodeType.PROJECT
        and graph.get_parent(node.id) is None
    ]
    if len(roots) != 1:
        raise ValueError("Sync requires exactly one project root.")

    registry = default_registry()
    scan = scan_project(project_dir, suffixes=registry.suffixes)

    directory_result = prepare_directories(
        graph,
        roots[0].id,
        [file.relative_path for file in scan.files],
    )
    candidate = directory_result.graph

    files = []
    retained = set()
    blocked = bool(scan.issues) or scan.truncated

    for source_file in scan.files:
        parser = registry.resolve(source_file.relative_path).parser
        parsed = parser.parse_file(
            scan.root,
            source_file.relative_path,
        )
        result = sync_parsed_file(
            candidate,
            roots[0].id,
            parsed,
            file_parent_id=directory_result.file_parents[
                source_file.relative_path
            ],
        )

        if result.applied:
            candidate = result.graph
        else:
            blocked = True

        retained.update(result.retained)
        files.append({
            "path": source_file.relative_path,
            "status": "prepared" if result.applied else "skipped",
            "created": len(result.created),
            "updated": len(result.updated),
            "retained": len(result.retained),
            "issues": list(result.issues),
            "parse_issues": [
                asdict(issue)
                for issue in parsed.issues
            ],
        })

    scanned_paths = {
        file.relative_path
        for file in scan.files
    }
    unobserved_paths = set()

    for node in graph.list_nodes():
        if (
            node.source is not None
            and node.node_type != NodeType.DIRECTORY
            and node.source.relative_path not in scanned_paths
        ):
            retained.add(node.id)
            unobserved_paths.add(node.source.relative_path)

    changed = (
        candidate.list_nodes() != graph.list_nodes()
        or candidate.list_edges() != graph.list_edges()
    )

    report = {
        "scope": "source_structure",
        "project": str(scan.root),
        "root_node_id": str(roots[0].id),
        "blocked": blocked,
        "candidate_changed": changed,
        "scanned_files": len(scan.files),
        "prepared_files": sum(
            file["status"] == "prepared"
            for file in files
        ),
        "skipped_files": sum(
            file["status"] == "skipped"
            for file in files
        ),
        "created_nodes": (
            directory_result.created
            + sum(file["created"] for file in files)
        ),
        "created_directories": directory_result.created,
        "reparented_files": directory_result.moved_files,
        "updated_nodes": sum(
            file["updated"]
            for file in files
        ),
        "retained_unobserved_nodes": len(retained),
        "unobserved_source_paths": sorted(unobserved_paths),
        "excluded_directory_count": scan.excluded_directory_count,
        "unsupported_file_count": scan.unsupported_file_count,
        "truncated": scan.truncated,
        "scan_issues": [
            asdict(issue)
            for issue in scan.issues
        ],
        "files": files,
    }

    # Never expose a partially prepared graph as the update to save.
    return (graph if blocked else candidate), report
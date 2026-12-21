"""Expose project initialization and graph inspection through a small CLI."""

import argparse
import json
import sys
import sqlite3
from pathlib import Path
from uuid import UUID

from project_org.bootstrap import build_repository
from project_org.knowledge.incremental import synchronize
from project_org.model.graph import GraphError, ProjectGraph
from project_org.model.node import Node, NodeType, Responsibility
from project_org.storage.repository import StorageError
from project_org.query.context import bounded_detail, page
from project_org.storage.sqlite import revision, validate


def positive_limit(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError("limit must be between 1 and 100")
    return number


def nonnegative_offset(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("offset must be nonnegative")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="intentatlas",
        description="Manage and inspect project knowledge.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser(
        "init", help="Create a project knowledge file.",
    )
    init.add_argument(
        "--name",
        help="Project display name; defaults to directory name.",
    )
    init.add_argument(
        "--purpose",
        help="Proposed responsibility of the project.",
    )

    nodes = commands.add_parser(
        "nodes", help="List stored nodes as JSON.",
    )
    nodes.add_argument(
        "--all", action="store_true",
        help="Export all node summaries.",
    )

    show = commands.add_parser(
        "show", help="Show one node and its relationships.",
    )
    show.add_argument("node_id", type=UUID, help="The node UUID.")
    show.add_argument(
        "--full", action="store_true",
        help="Return the full node document.",
    )
    show.add_argument(
        "--edges", action="store_true",
        help="Return a page of incident edges.",
    )

    browse = commands.add_parser(
        "browse", help="Inspect one containment level.",
    )
    browse.add_argument(
        "node_id", type=UUID, nargs="?",
        help="Defaults to the project root.",
    )

    check = commands.add_parser(
        "check", help="Validate the stored graph structure.",
    )

    sync = commands.add_parser(
        "sync", help="Synchronize Python, JavaScript, TypeScript and TSX source structure.",
    )
    sync.add_argument(
        "--dry-run", action="store_true",
        help="Preview changes without saving.",
    )
    sync.add_argument(
        "--details",
        choices=("files", "scan_issues", "unobserved_source_paths"),
        help="Include a page from one report section.",
    )
    sync.add_argument(
        "--full-report", action="store_true",
        help="Export the full report.",
    )

    search = commands.add_parser(
        "search",
        help="Find nodes inside a containment subtree.",
    )
    search.add_argument(
        "query",
        help="Case-insensitive literal text; not a regular expression.",
    )
    search.add_argument(
        "--within",
        type=UUID,
        help="Scope node UUID; defaults to the project root.",
    )
    search.add_argument(
        "--type",
        dest="node_type",
        choices=[kind.value for kind in NodeType],
    )

    migrate = commands.add_parser("migrate", help="Validate and import legacy graph.json once.")
    backup = commands.add_parser("backup", help="Create a consistent SQLite backup.")
    export = commands.add_parser("export", help="Export graph JSON in stable ID order.")
    for command in (backup, export):
        command.add_argument("output", type=Path, help="New output file; refuses overwrite.")
    for command in (nodes, show, browse, sync, search):
        command.add_argument("--revision", type=nonnegative_offset,
                             help="Require this revision; mandatory for graph page continuation.")
        command.add_argument(
            "--limit", type=positive_limit, default=20,
        )
        command.add_argument(
            "--offset", type=nonnegative_offset, default=0,
        )

    for command in (init, nodes, show, check, sync, browse, search, migrate, backup, export):
        command.add_argument(
            "--project", default=".", metavar="DIRECTORY",
            help="Existing project directory; defaults to the current directory.",
        )

    return parser


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    """Return 0 for success, 1 for operational errors; argparse uses 2 for usage errors.

    Initialization follows the repository's single-writer contract.
    It does not scan source code or infer application capabilities.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "show" and args.full and args.edges:
        parser.error("--full and --edges cannot be combined")
    if args.command == "sync" and args.full_report and args.details:
        parser.error("--full-report and --details cannot be combined")

    try:
        repository = build_repository(args.project)

        if args.command == "init":
            if repository.path.exists() or repository.path.is_symlink():
                raise StorageError(
                    "Knowledge file already exists; refusing to overwrite: "
                    f"{repository.path}"
                )

            project_name = (
                args.name if args.name is not None
                else repository.path.parent.parent.name
            )
            purpose = (
                args.purpose if args.purpose is not None
                else f"Organize project knowledge for {project_name}."
            )
            root = Node(
                name=project_name,
                node_type=NodeType.PROJECT,
                responsibility=Responsibility(purpose=purpose),
            )
            graph = ProjectGraph()
            graph.add_node(root)
            repository.create(graph)

            _print_json({
                "status": "initialized",
                "knowledge_file": str(repository.path),
                "root_node_id": str(root.id),
                "name": root.name,
            })
            return 0

        if args.command == "migrate":
            _print_json(repository.migrate())
            return 0

        if args.command in ("backup", "export"):
            _print_json(repository.copy_to(args.output, export=args.command == "export"))
            return 0

        if args.command == "sync":
            report = synchronize(repository, args.dry_run, args.revision)
            if not args.full_report:
                sections = {
                    key: report.pop(key)
                    for key in (
                        "files",
                        "scan_issues",
                        "unobserved_source_paths",
                    )
                }
                report["detail_counts"] = {
                    key: len(value)
                    for key, value in sections.items()
                }

                if args.details:
                    details = page(
                        sections[args.details],
                        args.limit,
                        args.offset,
                    )
                    details["items"] = [
                        bounded_detail(item)
                        for item in details["items"]
                    ]
                    report["detail_section"] = args.details
                    report["details"] = details

                report["detail_hint"] = (
                    "Use --details SECTION; "
                    "use --full-report for unabridged export."
                )

            _print_json(report)
            return 1 if report["blocked"] else 0

        if args.command == "check":
            with repository.connect() as db:
                revision(db)
                result = validate(db)
        else:
            with repository.queries(args.limit, args.offset, args.revision) as query:
                if args.command == "nodes":
                    result = query.nodes(args.all)
                elif args.command == "search":
                    result = query.search(args.query, args.within, args.node_type)
                elif args.command == "show":
                    result = query.browse(args.node_id, full=args.full, edges=args.edges)
                else:
                    result = query.browse(args.node_id)
        _print_json(result)
        return 0

    except (StorageError, GraphError, ValueError, OSError, sqlite3.Error, OverflowError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
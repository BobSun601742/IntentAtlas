"""Resolve a project workspace and assemble its local repository."""

from pathlib import Path

from project_org.storage.sqlite import SQLiteRepository


def build_repository(project_dir: str | Path = ".") -> SQLiteRepository:
    """Use an existing project directory; do not create it implicitly."""
    root = Path(project_dir).expanduser().resolve()

    if not root.is_dir():
        raise ValueError(
            f"Project directory does not exist or is not a directory: {root}"
        )

    return SQLiteRepository(root / ".intentatlas" / "graph.sqlite3")
"""Discover source files without reading or executing their contents."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path


DEFAULT_EXCLUDED_DIRS = frozenset({
    ".git", ".hg", ".svn", ".intentatlas", ".venv", "venv", "env",
    "__pycache__", "node_modules", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".tox", ".nox", "build", "dist",
})


@dataclass(frozen=True)
class SourceFile:
    """Store a project-relative path and its observed size in bytes."""

    relative_path: str
    size_bytes: int


@dataclass(frozen=True)
class ScanIssue:
    """Explain why part of the project could not be included."""

    relative_path: str
    code: str
    message: str


@dataclass(frozen=True)
class ScanResult:
    """Describe selected files and coverage limitations, not parsed symbols.

    truncated indicates that max_files stopped traversal early.
    Counters describe only entries observed before traversal stopped.
    """

    root: Path
    files: tuple[SourceFile, ...]
    issues: tuple[ScanIssue, ...]
    excluded_directory_count: int
    unsupported_file_count: int
    truncated: bool


def scan_project(
    project_dir: str | Path,
    *,
    suffixes: tuple[str, ...] = (".py",),
    excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS,
    max_file_bytes: int = 2 * 1024 * 1024,
    max_files: int | None = None,
) -> ScanResult:
    """Find regular source files under an explicitly selected project root.

    Directory exclusions match exact names at every depth, case-sensitively.
    Suffix matching is case-insensitive. Supplying excluded_dirs replaces defaults.
    Descendant symlinks and Windows reparse points are skipped, not followed.
    This function does not interpret .gitignore or verify file readability.
    A scan is not an atomic filesystem snapshot; parsers must recheck file access.
    """
    if type(max_file_bytes) is not int or max_file_bytes <= 0:
        raise ValueError("max_file_bytes must be a positive integer.")

    if max_files is not None and (
        type(max_files) is not int or max_files <= 0
    ):
        raise ValueError("max_files must be a positive integer or None.")

    if not suffixes or any(
        not isinstance(suffix, str)
        or not suffix.startswith(".")
        or len(suffix) < 2
        or "/" in suffix
        or "\\" in suffix
        for suffix in suffixes
    ):
        raise ValueError(
            "suffixes must contain file extensions such as '.py'."
        )

    if any(
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or "/" in name
        or "\\" in name
        for name in excluded_dirs
    ):
        raise ValueError(
            "excluded_dirs must contain directory names, not paths."
        )

    root = Path(project_dir).expanduser().resolve()

    if not root.is_dir():
        raise ValueError(
            f"Project directory does not exist or is not a directory: {root}"
        )

    selected_suffixes = {suffix.casefold() for suffix in suffixes}

    files: list[SourceFile] = []
    issues: list[ScanIssue] = []
    excluded_count = 0
    unsupported_count = 0
    truncated = False
    pending = [root]

    while pending and not truncated:
        directory = pending.pop()
        relative_directory = directory.relative_to(root).as_posix()

        try:
            # Recheck queued directories before entering them.
            directory_stat = directory.lstat()

            if (
                stat.S_ISLNK(directory_stat.st_mode)
                or getattr(directory_stat, "st_file_attributes", 0) & 0x400
            ):
                issues.append(ScanIssue(
                    relative_directory,
                    "link_skipped",
                    "Directory link or reparse point was skipped.",
                ))
                continue

            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)

        except OSError as exc:
            issues.append(ScanIssue(
                relative_directory,
                "directory_error",
                str(exc),
            ))
            continue

        child_directories = []

        for entry in entries:
            path = Path(entry.path)
            relative_path = path.relative_to(root).as_posix()

            try:
                metadata = entry.stat(follow_symlinks=False)

            except OSError as exc:
                issues.append(ScanIssue(
                    relative_path,
                    "metadata_error",
                    str(exc),
                ))
                continue

            if (
                stat.S_ISLNK(metadata.st_mode)
                or getattr(metadata, "st_file_attributes", 0) & 0x400
            ):
                issues.append(ScanIssue(
                    relative_path,
                    "link_skipped",
                    "Symbolic link or reparse point was skipped.",
                ))

            elif stat.S_ISDIR(metadata.st_mode):
                if entry.name in excluded_dirs:
                    excluded_count += 1
                else:
                    child_directories.append(path)

            elif stat.S_ISREG(metadata.st_mode):
                if path.suffix.casefold() not in selected_suffixes:
                    unsupported_count += 1
                    continue

                if metadata.st_size > max_file_bytes:
                    issues.append(ScanIssue(
                        relative_path,
                        "file_too_large",
                        f"File exceeds {max_file_bytes} bytes.",
                    ))
                    continue

                if max_files is not None and len(files) >= max_files:
                    truncated = True
                    issues.append(ScanIssue(
                        relative_path,
                        "file_limit_reached",
                        f"Traversal stopped at {max_files} files.",
                    ))
                    break

                files.append(SourceFile(
                    relative_path,
                    metadata.st_size,
                ))

            else:
                issues.append(ScanIssue(
                    relative_path,
                    "special_file_skipped",
                    "Only regular files and directories are supported.",
                ))

        pending.extend(reversed(child_directories))

    return ScanResult(
        root=root,
        files=tuple(sorted(
            files,
            key=lambda file: file.relative_path,
        )),
        issues=tuple(sorted(
            issues,
            key=lambda issue: (issue.relative_path, issue.code),
        )),
        excluded_directory_count=excluded_count,
        unsupported_file_count=unsupported_count,
        truncated=truncated,
    )
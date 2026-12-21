"""Define parser results independently of persistent graph identities."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol


@dataclass(frozen=True)
class Parameter:
    name: str
    kind: str
    annotation: str | None
    default: str | None


@dataclass(frozen=True)
class Symbol:
    """Describe a declaration; key is local to this parse, not a Node UUID.

    Line numbers are one-based and inclusive, starting at class/def/async def.
    Decorators are recorded separately and are outside this line range.
    """

    key: str
    parent_key: str | None
    name: str
    qualified_name: str
    kind: Literal["class", "function", "method"]
    start_line: int
    end_line: int
    signature: str
    parameters: tuple[Parameter, ...] = ()
    return_annotation: str | None = None
    decorators: tuple[str, ...] = ()
    bases: tuple[str, ...] = ()
    docstring: str | None = None
    is_async: bool = False


@dataclass(frozen=True)
class ImportName:
    name: str
    alias: str | None = None


@dataclass(frozen=True)
class ImportDeclaration:
    """Record syntax only; imports are not resolved dependency edges."""

    module: str | None
    names: tuple[ImportName, ...]
    relative_level: int
    line: int
    scope_key: str | None


@dataclass(frozen=True)
class ParseIssue:
    code: str
    message: str
    line: int | None = None


@dataclass(frozen=True)
class ParsedFile:
    relative_path: str
    language: str
    status: Literal["ok", "error"]
    content_hash: str | None
    symbols: tuple[Symbol, ...] = ()
    imports: tuple[ImportDeclaration, ...] = ()
    issues: tuple[ParseIssue, ...] = ()


class SourceParser(Protocol):
    def parse_file(
        self,
        project_dir: str | Path,
        relative_path: str,
    ) -> ParsedFile:
        """Parse one project-relative file without executing it."""
        ...
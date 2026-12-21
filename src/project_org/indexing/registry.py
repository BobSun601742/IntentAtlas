"""Route project files to parsers with versioned cache keys."""

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .parser import ParsedFile, SourceParser
from .python_parser import PythonParser
from .tree_sitter_parser import GRAMMARS, TreeSitterParser

LANGUAGES = {".py": "python", **GRAMMARS}


class IncrementalParser(SourceParser, Protocol):
    def parse_changed(
        self, project_dir: str | Path, relative_path: str, known_hash: str | None
    ) -> ParsedFile | None:
        """Return None only for an unchanged file."""
        ...


@dataclass(frozen=True)
class ParserEntry:
    parser: IncrementalParser
    cache_key: str


class ParserRegistry:
    def __init__(self) -> None:
        self._entries: dict[str, ParserEntry] = {}

    @property
    def suffixes(self) -> tuple[str, ...]:
        return tuple(sorted(self._entries))

    def register(self, suffix: str, parser: IncrementalParser, cache_key: str) -> None:
        key = suffix.casefold()
        if not key or Path("file" + key).suffix != key or not cache_key.strip():
            raise ValueError("Expected a single suffix and a nonempty cache key.")
        if key in self._entries:
            raise ValueError(f"Duplicate parser for {key}")
        self._entries[key] = ParserEntry(parser, cache_key)

    def resolve(self, path: str | Path) -> ParserEntry:
        suffix = Path(path).suffix.casefold()
        if suffix not in self._entries:
            raise ValueError(f"No parser registered for {path}")
        return self._entries[suffix]


def default_registry() -> ParserRegistry:
    registry = ParserRegistry()
    version = sys.version_info
    registry.register(
        ".py", PythonParser(),
        f"python-ast-v1:{version.major}.{version.minor}:2MiB",
    )
    for suffix, language in GRAMMARS.items():
        registry.register(suffix, TreeSitterParser(language), f"ts-{language}-v1:2MiB")
    return registry

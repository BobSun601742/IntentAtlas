"""Extract Python declarations and import syntax using the standard AST."""

import ast
import hashlib
import io
import tokenize
from pathlib import Path

from project_org.indexing.parser import (
    ImportDeclaration,
    ImportName,
    Parameter,
    ParsedFile,
    ParseIssue,
    Symbol,
)


def _text(node: ast.AST | None) -> str | None:
    return ast.unparse(node) if node is not None else None


def _parameters(arguments: ast.arguments) -> tuple[Parameter, ...]:
    result = []

    positional = [
        *arguments.posonlyargs,
        *arguments.args,
    ]

    defaults = (
        [None] * (len(positional) - len(arguments.defaults))
        + list(arguments.defaults)
    )

    for index, (argument, default) in enumerate(
        zip(positional, defaults)
    ):
        kind = (
            "positional_only"
            if index < len(arguments.posonlyargs)
            else "positional_or_keyword"
        )

        result.append(Parameter(
            argument.arg,
            kind,
            _text(argument.annotation),
            _text(default),
        ))

    if arguments.vararg:
        argument = arguments.vararg

        result.append(Parameter(
            argument.arg,
            "var_positional",
            _text(argument.annotation),
            None,
        ))

    for argument, default in zip(
        arguments.kwonlyargs,
        arguments.kw_defaults,
    ):
        result.append(Parameter(
            argument.arg,
            "keyword_only",
            _text(argument.annotation),
            _text(default),
        ))

    if arguments.kwarg:
        argument = arguments.kwarg

        result.append(Parameter(
            argument.arg,
            "var_keyword",
            _text(argument.annotation),
            None,
        ))

    return tuple(result)


class _Collector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.symbols: list[Symbol] = []
        self.imports: list[ImportDeclaration] = []
        self.scope: list[Symbol] = []

    def _definition(
        self,
        node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
    ) -> None:
        parent = self.scope[-1] if self.scope else None

        qualified = (
            f"{parent.qualified_name}.{node.name}"
            if parent
            else node.name
        )

        key = f"{qualified}@{node.lineno}:{node.col_offset}"

        is_class = isinstance(node, ast.ClassDef)
        is_async = isinstance(node, ast.AsyncFunctionDef)

        if is_class:
            kind = "class"

            components = [
                ast.unparse(base)
                for base in node.bases
            ]
            components.extend(
                ast.unparse(keyword)
                for keyword in node.keywords
            )

            signature = f"class {node.name}" + (
                f"({', '.join(components)})"
                if components
                else ""
            )

            parameters = ()
            returns = None
            bases = tuple(
                ast.unparse(base)
                for base in node.bases
            )

        else:
            kind = (
                "method"
                if parent and parent.kind == "class"
                else "function"
            )

            parameters = _parameters(node.args)
            returns = _text(node.returns)

            signature = (
                f"{'async ' if is_async else ''}"
                f"def {node.name}({ast.unparse(node.args)})"
            )

            if returns is not None:
                signature += f" -> {returns}"

            bases = ()

        symbol = Symbol(
            key=key,
            parent_key=parent.key if parent else None,
            name=node.name,
            qualified_name=qualified,
            kind=kind,
            start_line=node.lineno,
            end_line=node.end_lineno or node.lineno,
            signature=signature,
            parameters=parameters,
            return_annotation=returns,
            decorators=tuple(
                ast.unparse(item)
                for item in node.decorator_list
            ),
            bases=bases,
            docstring=ast.get_docstring(node),
            is_async=is_async,
        )

        self.symbols.append(symbol)
        self.scope.append(symbol)

        for statement in node.body:
            self.visit(statement)

        self.scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._definition(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._definition(node)

    def visit_AsyncFunctionDef(
        self,
        node: ast.AsyncFunctionDef,
    ) -> None:
        self._definition(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.append(ImportDeclaration(
            module=None,
            names=tuple(
                ImportName(item.name, item.asname)
                for item in node.names
            ),
            relative_level=0,
            line=node.lineno,
            scope_key=self.scope[-1].key if self.scope else None,
        ))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.imports.append(ImportDeclaration(
            module=node.module,
            names=tuple(
                ImportName(item.name, item.asname)
                for item in node.names
            ),
            relative_level=node.level,
            line=node.lineno,
            scope_key=self.scope[-1].key if self.scope else None,
        ))


class PythonParser:
    """Extract declared syntax using the running Python version's grammar.

    No imports, annotations, decorators, defaults, or function bodies are executed.
    Docstrings are source text, not confirmed responsibilities.
    Conditional declarations are collected regardless of branch execution.
    Signatures are normalized text, not byte-for-byte source slices.
    This parser does not resolve calls, imports, inheritance, or runtime types.
    """

    def __init__(
        self,
        max_file_bytes: int = 2 * 1024 * 1024,
    ) -> None:
        if type(max_file_bytes) is not int or max_file_bytes <= 0:
            raise ValueError(
                "max_file_bytes must be a positive integer."
            )

        self.max_file_bytes = max_file_bytes

    def parse_file(
        self,
        project_dir: str | Path,
        relative_path: str,
    ) -> ParsedFile:
        parsed = self.parse_changed(project_dir, relative_path, None)
        assert parsed is not None
        return parsed

    def parse_changed(
        self, project_dir: str | Path, relative_path: str, known_hash: str | None,
    ) -> ParsedFile | None:
        """Use the same checked bytes for hashing and AST extraction."""
        normalized = Path(relative_path).as_posix()
        content_hash = None

        def failure(
            code: str,
            message: str,
            line: int | None = None,
        ) -> ParsedFile:
            return ParsedFile(
                normalized,
                "python",
                "error",
                content_hash,
                issues=(ParseIssue(code, message, line),),
            )

        try:
            root = Path(project_dir).expanduser().resolve()
            relative = Path(relative_path)

            if not root.is_dir():
                return failure(
                    "invalid_root",
                    "Project root must be an existing directory.",
                )

            if (
                relative.is_absolute()
                or relative.drive
                or ".." in relative.parts
            ):
                return failure(
                    "invalid_path",
                    "Expected a relative path without parent traversal.",
                )

            normalized = relative.as_posix()

            if relative.suffix.casefold() != ".py":
                return failure(
                    "unsupported_file",
                    "The Python parser accepts .py files only.",
                )

            path = root / relative
            current = root

            for part in relative.parts:
                current = current / part
                metadata = current.lstat()

                if (
                    current.is_symlink()
                    or getattr(metadata, "st_file_attributes", 0) & 0x400
                ):
                    return failure(
                        "link_skipped",
                        "Links and reparse points are not parsed.",
                    )

            path.resolve().relative_to(root)

            if not path.is_file():
                return failure(
                    "invalid_path",
                    "Expected a regular source file.",
                )

            with path.open("rb") as stream:
                raw = stream.read(self.max_file_bytes + 1)

            if len(raw) > self.max_file_bytes:
                return failure(
                    "file_too_large",
                    "Source exceeds the parser byte limit.",
                )

            content_hash = hashlib.sha256(raw).hexdigest()

            if content_hash == known_hash:
                return None

            encoding, _ = tokenize.detect_encoding(
                io.BytesIO(raw).readline
            )
            source = raw.decode(encoding)

        except (
            OSError,
            ValueError,
            SyntaxError,
            LookupError,
        ) as exc:
            return failure("read_error", str(exc))

        try:
            tree = ast.parse(source, filename=normalized)

            if any(
                getattr(item, "type_params", ())
                for item in ast.walk(tree)
            ):
                return failure(
                    "unsupported_syntax",
                    "Generic type parameter declarations are not supported yet.",
                )

            collector = _Collector()
            collector.visit(tree)

            return ParsedFile(
                normalized,
                "python",
                "ok",
                content_hash,
                symbols=tuple(collector.symbols),
                imports=tuple(collector.imports),
            )

        except SyntaxError as exc:
            return failure(
                "syntax_error",
                exc.msg,
                exc.lineno,
            )

        except (ValueError, RecursionError) as exc:
            return failure(
                "parse_error",
                str(exc),
            )
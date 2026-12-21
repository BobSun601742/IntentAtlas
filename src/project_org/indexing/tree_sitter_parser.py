"""Extract named JS, TS and TSX declarations without executing source."""

import hashlib
from functools import cached_property
from pathlib import Path

from tree_sitter import Language, Node, Parser

from .parser import ImportDeclaration, ImportName, Parameter, ParsedFile, ParseIssue, Symbol


LIMIT = 2 * 1024 * 1024
GRAMMARS = {
    ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "tsx",
}


def text(node: Node | None) -> str | None:
    return node.text.decode("utf-8") if node is not None else None


def annotation(node):
    return text(node).removeprefix(":").strip() if node else None


def parameters(fn):
    group = fn.child_by_field_name("parameters")
    items = group.named_children if group else [fn.child_by_field_name("parameter")]
    for item in items:
        if item is None or item.type == "comment":
            continue
        field = item.child_by_field_name
        pattern = field("pattern") or field("left") or item
        default = field("value") or field("right")
        kind = "required"
        if pattern.type == "rest_pattern":
            kind = "rest"
        elif item.type == "optional_parameter" or default is not None:
            kind = "optional"
        yield Parameter(text(pattern), kind, annotation(field("type")), text(default))


def imports(node):
    for child in node.named_children:
        if child.type in {"import_clause", "named_imports"}:
            yield from imports(child)
        elif child.type == "identifier":
            yield ImportName("default", text(child))
        elif child.type == "namespace_import":
            yield ImportName("*", text(child.named_children[-1]))
        elif child.type == "import_specifier":
            field = child.child_by_field_name
            yield ImportName(text(field("name")), text(field("alias")))


def extract(root, raw):
    symbols, dependencies = [], []
    stack = [(root, None)]
    while stack:
        node, parent = stack.pop()
        tag = node.type
        field = node.child_by_field_name
        if tag == "import_statement":
            source = text(field("source"))
            if source:
                dependencies.append(ImportDeclaration(
                    source[1:-1], tuple(imports(node)), 0, node.start_point.row + 1, None
                ))
            continue

        if tag in {"program", "export_statement", "statement_block", "class_body",
                   "lexical_declaration", "variable_declaration", "ambient_declaration"}:
            stack.extend((c, parent) for c in reversed(node.named_children))
            continue

        name = field("name")
        fn = node
        if tag in {"class_declaration", "abstract_class_declaration"}:
            kind = "class"
        elif tag in {"function_declaration", "generator_function_declaration"}:
            kind = "function"
        elif tag == "method_definition":
            kind = "method"
        elif tag in {"variable_declarator", "field_definition", "public_field_definition"}:
            name = name or field("property")
            fn = field("value")
            if not fn or fn.type not in {"arrow_function", "function_expression",
                                         "generator_function", "class"}:
                continue
            kind = "function" if tag == "variable_declarator" else "method"
            if fn.type == "class":
                kind = "class"
        else:
            continue

        if not name or name.type not in {"identifier", "type_identifier",
                                         "property_identifier", "private_property_identifier"}:
            continue
        label = text(name)
        modifiers = {c.type for c in fn.children if c.end_byte <= name.start_byte}
        qualifier = next((k for k in ("get", "set") if k in modifiers), "")
        prefix = ("static " if any(c.type == "static" for c in node.children) else "")
        local = prefix + (qualifier + " " if qualifier else "") + label
        qualified = f"{parent}.{local}" if parent else local
        body = fn.child_by_field_name("body")
        stop = body.start_byte if body else fn.end_byte
        symbols.append(Symbol(
            key=qualified, parent_key=parent, name=label, qualified_name=qualified,
            kind=kind, start_line=node.start_point.row + 1, end_line=node.end_point.row + 1,
            signature=raw[node.start_byte:stop].decode("utf-8").strip(),
            parameters=tuple(parameters(fn)),
            return_annotation=annotation(fn.child_by_field_name("return_type")),
            is_async=any(c.type == "async" for c in fn.children),
        ))
        if body and body.type in {"class_body", "statement_block"}:
            stack.append((body, qualified))
    return tuple(symbols), tuple(dependencies)


class TreeSitterParser:
    def __init__(self, language: str):
        if language not in GRAMMARS.values():
            raise ValueError(f"Unknown grammar: {language}")
        self.language = language

    @cached_property
    def engine(self) -> Parser:
        if self.language == "javascript":
            import tree_sitter_javascript as js
            grammar = js.language()
        else:
            import tree_sitter_typescript as ts
            grammar = ts.language_tsx() if self.language == "tsx" else ts.language_typescript()
        return Parser(Language(grammar))

    def parse_file(self, project_dir: str | Path, relative_path: str) -> ParsedFile:
        result = self.parse_changed(project_dir, relative_path, None)
        assert result is not None
        return result

    def parse_changed(self, project_dir: str | Path, relative_path: str,
                      known_hash: str | None) -> ParsedFile | None:
        rel = Path(relative_path)
        path = rel.as_posix()
        digest = None

        def fail(code, message, line=None):
            return ParsedFile(path, self.language, "error", digest,
                              issues=(ParseIssue(code, message, line),))

        try:
            root = Path(project_dir).expanduser().resolve(strict=True)
            if not root.is_dir() or rel.anchor or ".." in rel.parts:
                return fail("invalid_path", "Expected a project-relative path.")
            if GRAMMARS.get(rel.suffix.casefold()) != self.language:
                return fail("unsupported_file", "Wrong parser for file extension.")
            file = root
            for part in rel.parts:
                file = file / part
                if file.is_symlink() or getattr(file.lstat(), "st_file_attributes", 0) & 0x400:
                    return fail("link_skipped", "Links are not allowed.")
            file.resolve(strict=True).relative_to(root)
            if not file.is_file():
                return fail("invalid_path", "Expected a regular file.")
            with file.open("rb") as stream:
                raw = stream.read(LIMIT + 1)
            if len(raw) > LIMIT:
                return fail("file_too_large", "Source exceeds 2 MiB.")
            digest = hashlib.sha256(raw).hexdigest()
            if digest == known_hash:
                return None
            raw.decode("utf-8")
            tree = self.engine.parse(raw)
            node = tree.root_node
            if node.has_error:
                while not (node.is_error or node.is_missing):
                    child = next((c for c in node.children if c.has_error), None)
                    if child is None:
                        break
                    node = child
                return fail("syntax_error", f"Invalid syntax near {node.type}", node.start_point.row + 1)
            symbols, deps = extract(node, raw)
            return ParsedFile(path, self.language, "ok", digest, symbols, deps)
        except (OSError, ValueError, RuntimeError, ImportError, TypeError) as exc:
            return fail("parse_error", str(exc))

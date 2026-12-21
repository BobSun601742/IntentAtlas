"""Test declaration extraction without executing target source code."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from project_org.indexing.python_parser import PythonParser


class PythonParserTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.parser = PythonParser()

    def parse(self, source, name="sample.py"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            source.encode("utf-8")
            if isinstance(source, str)
            else source
        )
        return self.parser.parse_file(self.root, name)

    def test_empty_file_succeeds(self):
        result = self.parse("")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.symbols, ())
        self.assertEqual(
            result.content_hash,
            hashlib.sha256(b"").hexdigest(),
        )

    def test_function_signature_annotations_and_docstring(self):
        result = self.parse(
            'def add(a: int, b: int = 1) -> int:\n'
            '    """Add values."""\n'
            '    return a + b\n'
        )
        symbol = result.symbols[0]

        self.assertEqual(
            symbol.signature.replace(" ", ""),
            "defadd(a:int,b:int=1)->int",
        )
        self.assertEqual(symbol.docstring, "Add values.")
        self.assertEqual(
            (symbol.start_line, symbol.end_line),
            (1, 3),
        )
        self.assertEqual(symbol.parameters[1].default, "1")

    def test_all_parameter_kinds_and_required_keyword(self):
        result = self.parse(
            "def f(a, /, b=None, *items, required, "
            "option=None, **options):\n"
            "    pass\n"
        )
        parameters = result.symbols[0].parameters

        self.assertEqual(
            [p.kind for p in parameters],
            [
                "positional_only",
                "positional_or_keyword",
                "var_positional",
                "keyword_only",
                "keyword_only",
                "var_keyword",
            ],
        )
        self.assertIsNone(parameters[3].default)
        self.assertEqual(parameters[4].default, "None")

    def test_class_methods_decorators_and_inheritance(self):
        result = self.parse(
            "class Child(Base, metaclass=Meta):\n"
            "    @staticmethod\n"
            "    def run(value):\n"
            "        return value\n"
            "    async def fetch(self):\n"
            "        pass\n"
        )
        cls, method, asynchronous = result.symbols

        self.assertEqual(cls.bases, ("Base",))
        self.assertIn("metaclass=Meta", cls.signature)
        self.assertEqual(method.kind, "method")
        self.assertEqual(method.parent_key, cls.key)
        self.assertEqual(method.decorators, ("staticmethod",))
        self.assertEqual(method.start_line, 3)
        self.assertTrue(asynchronous.is_async)

    def test_nested_functions_keep_scope(self):
        result = self.parse(
            "def outer():\n"
            "    def inner():\n"
            "        pass\n"
            "    return inner\n"
        )
        outer, inner = result.symbols

        self.assertEqual(inner.parent_key, outer.key)
        self.assertEqual(inner.qualified_name, "outer.inner")
        self.assertEqual(inner.kind, "function")

    def test_nested_function_inside_method_is_not_method(self):
        result = self.parse(
            "class A:\n"
            "    def run(self):\n"
            "        def helper():\n"
            "            pass\n"
        )

        self.assertEqual(
            [s.kind for s in result.symbols],
            ["class", "method", "function"],
        )

    def test_redefinitions_keep_distinct_local_keys(self):
        result = self.parse(
            "if flag:\n"
            "    def f(): pass\n"
            "else:\n"
            "    def f(): pass\n"
        )
        first, second = result.symbols

        self.assertEqual(
            first.qualified_name,
            second.qualified_name,
        )
        self.assertNotEqual(first.key, second.key)

    def test_imports_aliases_relative_level_and_scope(self):
        result = self.parse(
            "import os as operating, sys\n"
            "from ..tools import run as execute\n"
            "from . import local\n"
            "def f():\n"
            "    import json\n"
        )

        self.assertEqual(
            result.imports[0].names[0].alias,
            "operating",
        )
        self.assertEqual(result.imports[1].module, "tools")
        self.assertEqual(result.imports[1].relative_level, 2)
        self.assertIsNone(result.imports[2].module)
        self.assertEqual(result.imports[2].relative_level, 1)
        self.assertEqual(
            result.imports[3].scope_key,
            result.symbols[0].key,
        )

    def test_source_is_not_executed(self):
        marker = self.root / "executed.txt"

        result = self.parse(
            f"open({str(marker)!r}, 'w').write('bad')\n"
            "import nonexistent_intentatlas_module\n"
            "@missing_decorator\n"
            "def f(a=missing_factory()) -> MissingType:\n"
            "    pass\n"
        )

        self.assertEqual(result.status, "ok")
        self.assertFalse(marker.exists())

    def test_declared_non_utf8_encoding(self):
        result = self.parse(
            '# coding: latin-1\n'
            'def f():\n'
            '    """café"""\n'
            '    pass\n'
            .encode("latin-1")
        )

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.symbols[0].docstring,
            "café",
        )

    def test_syntax_error_is_reported_without_partial_symbols(self):
        result = self.parse(
            "def good(): pass\n"
            "def broken(\n"
        )

        self.assertEqual(result.status, "error")
        self.assertEqual(result.symbols, ())
        self.assertEqual(
            result.issues[0].code,
            "syntax_error",
        )
        self.assertIsNotNone(result.issues[0].line)
        self.assertIsNotNone(result.content_hash)

    def test_invalid_encoding_is_reported(self):
        result = self.parse(b"\xff\n")

        self.assertEqual(result.status, "error")
        self.assertEqual(
            result.issues[0].code,
            "read_error",
        )

    def test_missing_and_unsupported_files(self):
        self.assertEqual(
            self.parser.parse_file(
                self.root,
                "missing.py",
            ).status,
            "error",
        )
        self.assertEqual(
            self.parse("", "test.js").issues[0].code,
            "unsupported_file",
        )

    def test_outside_and_absolute_paths_are_rejected(self):
        for path in (
            "../outside.py",
            str(self.root / "absolute.py"),
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    self.parser.parse_file(
                        self.root,
                        path,
                    ).issues[0].code,
                    "invalid_path",
                )

    def test_size_limit_is_rechecked_at_parse_time(self):
        self.parse("# longer than four bytes\n")

        result = PythonParser(
            max_file_bytes=4,
        ).parse_file(
            self.root,
            "sample.py",
        )

        self.assertEqual(
            result.issues[0].code,
            "file_too_large",
        )
        self.assertIsNone(result.content_hash)

    def test_same_bytes_have_same_hash(self):
        first = self.parse("def f(): pass\n")
        second = self.parser.parse_file(
            self.root,
            "sample.py",
        )

        self.assertEqual(first, second)

        third = self.parse(
            "def f():\n"
            "    return 1\n"
        )

        self.assertNotEqual(
            first.content_hash,
            third.content_hash,
        )

    def test_symbolic_links_are_rejected(self):
        self.parse("def f(): pass\n")

        try:
            (self.root / "alias.py").symlink_to(
                self.root / "sample.py"
            )
        except (OSError, NotImplementedError):
            self.skipTest(
                "Creating symlinks is unavailable in this environment."
            )

        result = self.parser.parse_file(
            self.root,
            "alias.py",
        )

        self.assertEqual(
            result.issues[0].code,
            "link_skipped",
        )

    def test_invalid_size_limit_is_rejected(self):
        for value in (0, -1, True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    PythonParser(max_file_bytes=value)


if __name__ == "__main__":
    unittest.main()
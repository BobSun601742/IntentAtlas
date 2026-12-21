import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from project_org.indexing.registry import default_registry


class WebTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = default_registry()

    def parse(self, path, code):
        (self.root / path).write_text(code, encoding="utf-8")
        result = self.registry.resolve(path).parser.parse_file(self.root, path)
        self.assertEqual(result.status, "ok", result.issues)
        return result

    def test_js(self):
        result = self.parse("a.js", 'import {a as b} from "./lib"; export class Box { run() {} }')
        self.assertEqual(result.imports[0].names[0].alias, "b")
        self.assertEqual(result.symbols[1].qualified_name, "Box.run")

    def test_ts(self):
        result = self.parse("a.ts", "export async function add(x: number): Promise<number> {return x}")
        fn = result.symbols[0]
        self.assertTrue(fn.is_async)
        self.assertEqual(fn.parameters[0].annotation, "number")
        self.assertEqual(fn.return_annotation, "Promise<number>")

    def test_components(self):
        for path in ("a.jsx", "a.TSX"):
            result = self.parse(path, "const App = () => <div>Hello</div>;")
            self.assertEqual(result.symbols[0].name, "App")
            parser = self.registry.resolve(path).parser
            self.assertIsNone(parser.parse_changed(self.root, path, result.content_hash))

    def test_failure(self):
        parser = self.registry.resolve("a.ts").parser
        self.assertEqual(parser.parse_file(self.root, "../a.ts").status, "error")
        (self.root / "a.ts").write_bytes(b"function broken(")
        self.assertEqual(parser.parse_file(self.root, "a.ts").issues[0].code, "syntax_error")

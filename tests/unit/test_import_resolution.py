import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from project_org.indexing.import_resolution import ImportResolver
from project_org.indexing.parser import ImportDeclaration, ImportName
from project_org.indexing.registry import default_registry


def decl(module, level=0, names=()):
    return ImportDeclaration(module, tuple(ImportName(n) for n in names), level, 7, None)


class ResolutionTests(unittest.TestCase):
    def test_python(self):
        src = "src/pkg/sub/a.py"
        r = ImportResolver([src, "src/pkg/b.py", "src/pkg/__init__.py",
                            "src/pkg/sub/c.py"], python_roots=("src",))
        self.assertEqual(r.resolve(src, decl("pkg"))[0].target, "src/pkg/__init__.py")
        self.assertEqual(r.resolve(src, decl("b", 2))[0].target, "src/pkg/b.py")
        self.assertEqual(r.resolve(src, decl(None, 1, ["c"]))[0].target, "src/pkg/sub/c.py")
        self.assertEqual(r.resolve(src, decl("b", 3))[0].status, "unsupported")

    def test_multiple_imports(self):
        r = ImportResolver(["a.py", "b.py"])
        a, b = r.resolve("a.py", decl(None, names=["b", "missing"]))
        self.assertEqual(a.target, "b.py")
        self.assertEqual(b.status, "unresolved")
        self.assertEqual(b.declaration.line, 7)

    def test_roots(self):
        r = ImportResolver(["a.py", "b.py", "src/b.py"], python_roots=("src", "."))
        result, = r.resolve("a.py", decl("b"))
        self.assertEqual(result.status, "ambiguous")
        self.assertEqual(result.candidates, ("b.py", "src/b.py"))
        self.assertIsNone(result.target)

    def test_web(self):
        r = ImportResolver(["ui/App.tsx", "api/index.ts", "ui/x.jsx", "ui/x.js"])
        def lookup(spec):
            return r.resolve("ui/App.tsx", decl(spec))[0]
        self.assertEqual(lookup("../api").target, "api/index.ts")
        self.assertEqual(lookup("./x.jsx").target, "ui/x.jsx")
        self.assertEqual(lookup("./x").status, "ambiguous")
        for spec in ["../../a", "@/lib", "react", "./a.css"]:
            self.assertEqual(lookup(spec).status, "unsupported")

    def test_snapshot_change(self):
        d = decl("./b")
        for targets, status in [
            ([], "unresolved"), (["b.js"], "resolved"),
            (["b.js", "b.ts"], "ambiguous"), ([], "unresolved"),
        ]:
            r = ImportResolver(["a.js", *targets])
            self.assertEqual(r.resolve("a.js", d)[0].status, status)

    def test_invalid_path(self):
        for path in ("../a.py", "/a.py", "C:/a.py"):
            with self.assertRaises(ValueError):
                ImportResolver([path])

    def test_real_parsers(self):
        files = {
            "a.py": "from b import run as go",
            "a.js": "import './b.ts';",
            "a.ts": "import { run } from './b';",
            "a.tsx": "import run from './b';",
        }
        r = ImportResolver([*files, "b.py", "b.ts"])
        registry = default_registry()
        with TemporaryDirectory() as root:
            for path, code in files.items():
                Path(root, path).write_text(code, encoding="utf-8")
                parsed = registry.resolve(path).parser.parse_file(root, path)
                self.assertEqual(parsed.status, "ok", parsed.issues)
                result, = r.resolve(path, parsed.imports[0])
                self.assertEqual(result.target, "b.py" if path == "a.py" else "b.ts")

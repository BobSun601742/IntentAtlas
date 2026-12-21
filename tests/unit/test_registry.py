import unittest

from project_org.indexing.registry import default_registry


class RegistryTests(unittest.TestCase):
    def test_dispatch(self):
        registry = default_registry()
        entry = registry.resolve("src/main.PY")
        self.assertEqual(registry.suffixes, (".js", ".jsx", ".py", ".ts", ".tsx"))
        self.assertIs(entry, registry.resolve("a.py"))
        with self.assertRaises(ValueError):
            registry.register(".PY", entry.parser, "other")
        with self.assertRaises(ValueError):
            registry.resolve("README.md")
        registry.register(".demo", entry.parser, "demo-v1")
        self.assertEqual(registry.resolve("a.demo").cache_key, "demo-v1")
        self.assertNotIn(".demo", default_registry().suffixes)

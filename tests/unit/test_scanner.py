"""Verify file selection, exclusions, limits, and reported scan gaps."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from project_org.indexing.scanner import DEFAULT_EXCLUDED_DIRS, scan_project


class ScannerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def write(self, relative_path, content=b"pass\n"):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def test_empty_project(self):
        result = scan_project(self.root)

        self.assertEqual(result.files, ())
        self.assertEqual(result.issues, ())
        self.assertFalse(result.truncated)

    def test_nested_sources_have_relative_paths_and_sizes(self):
        self.write("src/z.py", b"x = 1\n")
        self.write("tests/test_a.py")
        self.write("a.py")

        result = scan_project(self.root)

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["a.py", "src/z.py", "tests/test_a.py"],
        )
        self.assertEqual(result.files[1].size_bytes, 6)
        self.assertEqual(result.root, self.root)

    def test_default_directories_are_excluded(self):
        for name in DEFAULT_EXCLUDED_DIRS:
            self.write(f"{name}/hidden.py")

        self.write("src/visible.py")
        result = scan_project(self.root)

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["src/visible.py"],
        )
        self.assertEqual(
            result.excluded_directory_count,
            len(DEFAULT_EXCLUDED_DIRS),
        )

    def test_exclusions_apply_at_every_depth(self):
        self.write("src/.intentatlas/generated.py")
        self.write("src/venv_old/keep.py")

        result = scan_project(self.root)

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["src/venv_old/keep.py"],
        )

    def test_custom_exclusions_replace_defaults(self):
        self.write("vendor/a.py")
        self.write("build/b.py")

        result = scan_project(
            self.root,
            excluded_dirs=frozenset({"vendor"}),
        )

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["build/b.py"],
        )

    def test_suffix_selection_and_unsupported_count(self):
        self.write("a.PY")
        self.write("b.js")
        self.write("notes.txt")

        result = scan_project(
            self.root,
            suffixes=(".py", ".js"),
        )

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["a.PY", "b.js"],
        )
        self.assertEqual(result.unsupported_file_count, 1)

    def test_oversized_files_are_reported(self):
        self.write("big.py", b"123456")
        self.write("small.py", b"12345")

        result = scan_project(
            self.root,
            max_file_bytes=5,
        )

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["small.py"],
        )
        self.assertEqual(
            result.issues[0].code,
            "file_too_large",
        )

    def test_file_limit_reports_truncation(self):
        for name in ("a.py", "b.py", "c.py"):
            self.write(name)

        result = scan_project(
            self.root,
            max_files=2,
        )

        self.assertTrue(result.truncated)
        self.assertEqual(len(result.files), 2)
        self.assertEqual(
            result.issues[0].code,
            "file_limit_reached",
        )

    def test_exact_file_limit_is_not_truncated(self):
        self.write("a.py")

        self.assertFalse(
            scan_project(self.root, max_files=1).truncated
        )

    def test_contents_are_neither_read_nor_executed(self):
        marker = self.root / "executed.txt"

        self.write(
            "danger.py",
            (
                "from pathlib import Path\n"
                f"Path({str(marker)!r}).write_text('executed')\n"
            ).encode("utf-8"),
        )
        self.write("invalid.py", b"\xff\x00")

        with patch.object(
            Path,
            "read_text",
            side_effect=AssertionError("No reads"),
        ):
            result = scan_project(self.root)

        self.assertEqual(len(result.files), 2)
        self.assertFalse(marker.exists())

    def test_directory_errors_are_reported(self):
        blocked = self.root / "blocked"
        blocked.mkdir()
        self.write("ok.py")

        original = os.scandir

        def controlled(path):
            if Path(path) == blocked:
                raise PermissionError("Access denied")
            return original(path)

        with patch(
            "project_org.indexing.scanner.os.scandir",
            side_effect=controlled,
        ):
            result = scan_project(self.root)

        self.assertEqual(len(result.files), 1)
        self.assertEqual(
            result.issues[0].code,
            "directory_error",
        )

    def test_descendant_symlinks_are_not_followed(self):
        source = self.write("real.py")

        try:
            (self.root / "alias.py").symlink_to(source)
            (self.root / "loop").symlink_to(
                self.root,
                target_is_directory=True,
            )
        except (OSError, NotImplementedError):
            self.skipTest(
                "Creating symlinks is unavailable in this environment."
            )

        result = scan_project(self.root)

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["real.py"],
        )
        self.assertEqual(
            [i.code for i in result.issues],
            ["link_skipped", "link_skipped"],
        )

    def test_windows_reparse_points_are_skipped(self):
        entry = SimpleNamespace(
            name="junction",
            path=str(self.root / "junction"),
            stat=lambda **kwargs: SimpleNamespace(
                st_mode=0o040755,
                st_file_attributes=0x400,
            ),
        )

        class FakeDirectory:
            def __enter__(self):
                return iter([entry])

            def __exit__(self, *args):
                return False

        with patch(
            "project_org.indexing.scanner.os.scandir",
            return_value=FakeDirectory(),
        ):
            result = scan_project(self.root)

        self.assertEqual(result.files, ())
        self.assertEqual(
            result.issues[0].code,
            "link_skipped",
        )

    def test_missing_root_and_file_root_are_rejected(self):
        file = self.write("file.py")

        for root in (self.root / "missing", file):
            with self.subTest(root=root):
                with self.assertRaises(ValueError):
                    scan_project(root)

    def test_invalid_options_are_rejected(self):
        for options in (
            {"max_files": 0},
            {"max_files": True},
            {"max_file_bytes": -1},
            {"suffixes": ()},
            {"suffixes": ("py",)},
            {"excluded_dirs": frozenset({"src/vendor"})},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    scan_project(self.root, **options)

    def test_gitignore_is_not_silently_applied(self):
        self.write(".gitignore", b"ignored.py\n")
        self.write("ignored.py")

        result = scan_project(self.root)

        self.assertEqual(
            [f.relative_path for f in result.files],
            ["ignored.py"],
        )


if __name__ == "__main__":
    unittest.main()
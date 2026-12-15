"""Tests for the scan pipeline as a whole and the scan.py command line."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scan_runner import SCAN_SCRIPT
from support import write_project

from code_map import scanner
from code_map.scanner import ScanError, ScanOptions, scan

PROJECT = {
    "src/main/java/p/A.java": "package p;\n@Service public class A { public void run() { new B().go(); } }",
    "src/main/java/p/B.java": "package p;\npublic class B { public void go() { } }",
}


class ScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        write_project(self.root, PROJECT)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_scan(self, **options: object) -> dict:
        with contextlib.redirect_stdout(io.StringIO()):
            return scan(ScanOptions(root=str(self.root), **options))  # type: ignore[arg-type]

    def test_writes_data_cache_and_history(self) -> None:
        data = self.run_scan()
        output = self.root / ".project-map"
        self.assertEqual(sorted(path.name for path in output.iterdir()), ["cache.json", "data.json", "history.json"])
        self.assertEqual(json.loads((output / "data.json").read_text()), data)
        self.assertEqual(data["meta"]["javaFiles"], 2)
        self.assertEqual(data["meta"]["reparsed"], 2)
        self.assertTrue(data["changes"]["first"])
        self.assertEqual(len(json.loads((output / "history.json").read_text())), 1)

    def test_classes_with_the_same_full_name_are_reported(self) -> None:
        write_project(self.root, {"legacy/src/main/java/p/B.java": "package p;\npublic class B { }"})
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            data = self.run_scan()
        self.assertEqual(data["classes"]["p.B"]["file"], "src/main/java/p/B.java")
        self.assertIn("1 class(es) have the same full name", errors.getvalue())
        self.assertIn("p.B in src/main/java/p/B.java hides the one in legacy/src/main/java/p/B.java", errors.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as quiet:
            self.run_scan(exclude=["legacy/"])
        self.assertEqual(quiet.getvalue(), "")

    def test_rescan_only_parses_changed_files(self) -> None:
        self.run_scan()
        unchanged = self.run_scan()
        self.assertEqual(unchanged["meta"]["reparsed"], 0)
        (self.root / "src/main/java/p/B.java").write_text("package p;\npublic class B { public void go() { stop(); } }")
        changed = self.run_scan()
        self.assertEqual(changed["meta"]["reparsed"], 1)
        self.assertEqual(changed["changes"]["changed"], ["p.B#go()"])
        history = json.loads((self.root / ".project-map/history.json").read_text())
        self.assertEqual(len(history), 2)  # the unchanged re-scan adds no history line

    def test_unchanged_rescan_says_so(self) -> None:
        self.run_scan()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            scan(ScanOptions(root=str(self.root)))
        self.assertIn("No changes since last scan.", printed.getvalue())

    def test_overloads_with_same_simple_types_keep_both_methods(self) -> None:
        (self.root / "src/main/java/p/D.java").write_text(
            "package p;\npublic class D {\n  void f(java.util.Date d) { }\n  void f(java.sql.Date d) { }\n}"
        )
        data = self.run_scan()
        self.assertEqual(data["classes"]["p.D"]["methods"], ["p.D#f(Date)", "p.D#f(Date)@4"])
        self.assertEqual(data["methods"]["p.D#f(Date)@4"]["line"], 4)

    def test_changing_snippet_options_reparses(self) -> None:
        self.run_scan()
        self.assertEqual(self.run_scan(include_snippets=False)["meta"]["reparsed"], 2)

    def test_excluded_paths_are_skipped(self) -> None:
        data = self.run_scan(exclude=["B.java"])
        self.assertEqual(list(data["classes"]), ["p.A"])

    def test_unparseable_file_is_skipped_with_a_warning(self) -> None:
        real_parse = scanner.parse_java_file

        def failing_parse(source: str, relative_path: str, options: object) -> object:
            if relative_path.endswith("B.java"):
                raise ValueError("boom")
            return real_parse(source, relative_path, options)  # type: ignore[arg-type]

        stderr = io.StringIO()
        with mock.patch.object(scanner, "parse_java_file", failing_parse), contextlib.redirect_stderr(stderr):
            data = self.run_scan()
        self.assertEqual(list(data["classes"]), ["p.A"])
        self.assertIn("could not parse src/main/java/p/B.java: boom", stderr.getvalue())
        # The failure is not cached: once the parser copes with the file, the next scan picks it up.
        self.assertEqual(list(self.run_scan()["classes"]), ["p.A", "p.B"])

    def test_files_saved_by_windows_and_legacy_editors(self) -> None:
        java_folder = self.root / "src/main/java/p"
        (java_folder / "B.java").write_bytes(b"\xef\xbb\xbfpackage p;\r\npublic class B { public void go() { } }\r\n")
        latin1 = "package p;\r\n/** G\u00e8re le caf\u00e9 */\r\npublic class C {\r\n\tpublic void f() { }\r\n}\r\n"
        (java_folder / "C.java").write_bytes(latin1.encode("latin-1"))
        data = self.run_scan()
        self.assertEqual(list(data["classes"]), ["p.A", "p.B", "p.C"], "a byte order mark hid the package")
        self.assertEqual(data["methods"]["p.A#run()"]["calls"][0]["to"], "p.B#go()")
        self.assertEqual(data["classes"]["p.C"]["doc"], "G\u00e8re le caf\u00e9")
        self.assertEqual(data["methods"]["p.C#f()"]["line"], 4)

    def test_input_errors(self) -> None:
        with self.assertRaisesRegex(ScanError, "Not a folder"):
            scan(ScanOptions(root=str(self.root / "missing")))
        with self.assertRaisesRegex(ScanError, "No .java files"):
            scan(ScanOptions(root=str(self.root), exclude=["src"]))

    def test_corrupt_previous_output_is_ignored(self) -> None:
        output = self.root / ".project-map"
        output.mkdir()
        (output / "data.json").write_text("[]")
        (output / "history.json").write_text("{")
        (output / "cache.json").write_text("nonsense")
        data = self.run_scan()
        self.assertTrue(data["changes"]["first"])


class CommandLineTest(unittest.TestCase):
    def test_help_and_bad_root(self) -> None:
        help_text = subprocess.run(
            [sys.executable, str(SCAN_SCRIPT), "--help"], capture_output=True, text=True, check=True
        ).stdout
        self.assertIn("--group-by", help_text)
        failed = subprocess.run(
            [sys.executable, str(SCAN_SCRIPT), "/no/such/folder"], capture_output=True, text=True, check=False
        )
        self.assertEqual(failed.returncode, 1)
        self.assertIn("Not a folder", failed.stderr)


if __name__ == "__main__":
    unittest.main()

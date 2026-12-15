"""Unit tests for file discovery, build info, properties, the parse cache, JSON files and change tracking."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from support import write_project

from code_map.changes import compare_with_previous, diff_scans, has_real_change, update_history
from code_map.json_files import read_json, write_json
from code_map.parse_cache import CACHE_FORMAT_VERSION, ParseCache, options_cache_key
from code_map.project_files import (
    build_module_of,
    decode_source,
    find_java_files,
    is_excluded,
    load_spring_properties,
    parse_properties,
    parse_simple_yaml,
    read_build_versions,
)


class TemporaryFolderTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()


class FindJavaFilesTest(TemporaryFolderTest):
    def test_skips_build_output_hidden_folders_tests_and_package_info(self) -> None:
        write_project(
            self.root,
            {
                "src/main/java/a/A.java": "class A {}",
                "src/main/java/a/package-info.java": "package a;",
                "src/test/java/a/ATest.java": "class ATest {}",
                "svc/src/test/java/BTest.java": "class BTest {}",
                "target/generated-sources/G.java": "class G {}",
                ".hidden/H.java": "class H {}",
                "svc/src/main/java/B.java": "class B {}",
            },
        )
        found = [
            os.path.relpath(path, self.root).replace(os.sep, "/") for path in find_java_files(str(self.root), False)
        ]
        self.assertEqual(found, ["src/main/java/a/A.java", "svc/src/main/java/B.java"])
        with_tests = find_java_files(str(self.root), True)
        self.assertEqual(len(with_tests), 4)

    def test_packages_named_like_build_folders_are_scanned(self) -> None:
        write_project(
            self.root,
            {
                "src/main/java/com/acme/build/BuildService.java": "class BuildService {}",
                "src/main/java/com/acme/out/Outbox.java": "class Outbox {}",
                "src/main/java/com/acme/generated/Gen.java": "class Gen {}",
                "build/classes/java/main/Copied.java": "class Copied {}",
                "svc/target/src/main/java/Stale.java": "class Stale {}",
            },
        )
        found = [
            os.path.relpath(path, self.root).replace(os.sep, "/") for path in find_java_files(str(self.root), False)
        ]
        self.assertEqual(
            found, ["src/main/java/com/acme/build/BuildService.java", "src/main/java/com/acme/out/Outbox.java"]
        )

    def test_is_excluded_matches_path_parts(self) -> None:
        self.assertTrue(is_excluded("legacy-batch/src/A.java", ["legacy-batch"]))
        self.assertFalse(is_excluded("src/A.java", ["legacy"]))
        self.assertFalse(is_excluded("src/A.java", []))

    def test_build_module_of(self) -> None:
        self.assertEqual(build_module_of("src/main/java/A.java"), ".")
        self.assertEqual(build_module_of("orders/src/main/java/A.java"), "orders")
        self.assertEqual(build_module_of("services/billing/src/main/kotlin/A.kt"), "services/billing")
        self.assertEqual(build_module_of("A.java"), ".")


class BuildVersionsTest(TemporaryFolderTest):
    def test_maven_parent_and_java_version(self) -> None:
        write_project(
            self.root,
            {
                "pom.xml": """
            <parent><artifactId>spring-boot-starter-parent</artifactId>
              <version> 2.7.18 </version></parent>
            <properties><maven.compiler.release>11</maven.compiler.release></properties>
        """
            },
        )
        self.assertEqual(
            read_build_versions(str(self.root), ["."]), {"springBoot": "2.7.18", "java": "11", "buildTool": "Maven"}
        )

    def test_gradle_in_sub_module_fills_gaps(self) -> None:
        write_project(
            self.root,
            {
                "pom.xml": "<project/>",
                "api/build.gradle.kts": 'plugins { id("org.springframework.boot") version "3.3.0" }\n'
                "java { toolchain { languageVersion.set(JavaLanguageVersion.of(21)) } }",
            },
        )
        self.assertEqual(
            read_build_versions(str(self.root), ["api"]), {"springBoot": "3.3.0", "java": "21", "buildTool": "Maven"}
        )

    def test_gradle_java_version_constant(self) -> None:
        write_project(self.root, {"build.gradle": "sourceCompatibility = JavaVersion.VERSION_1_8"})
        self.assertEqual(read_build_versions(str(self.root), ["."])["java"], "1.8")

    def test_gradle_kotlin_toolchain_assignment(self) -> None:
        write_project(
            self.root, {"build.gradle.kts": "java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }"}
        )
        self.assertEqual(read_build_versions(str(self.root), ["."])["java"], "21")

    def test_gradle_compile_release(self) -> None:
        write_project(self.root, {"build.gradle": "tasks.withType(JavaCompile) { options.release = 17 }"})
        self.assertEqual(read_build_versions(str(self.root), ["."])["java"], "17")

    def test_maven_compiler_plugin_release(self) -> None:
        pom = """<project><build><plugins>
            <plugin><artifactId>maven-surefire-plugin</artifactId></plugin>
            <plugin><artifactId>maven-compiler-plugin</artifactId>
              <configuration><release>17</release></configuration></plugin>
            </plugins></build></project>"""
        write_project(self.root, {"pom.xml": pom})
        self.assertEqual(read_build_versions(str(self.root), ["."])["java"], "17")

    def test_maven_compiler_plugin_placeholder_is_not_a_version(self) -> None:
        pom = """<project><build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>
              <configuration><source>${jdk}</source></configuration></plugin>
            <plugin><artifactId>other</artifactId><configuration><source>x</source></configuration></plugin>
            </plugins></build></project>"""
        write_project(self.root, {"pom.xml": pom})
        self.assertIsNone(read_build_versions(str(self.root), ["."])["java"])

    def test_no_build_file(self) -> None:
        self.assertEqual(
            read_build_versions(str(self.root), ["."]), {"springBoot": None, "java": None, "buildTool": None}
        )


class DecodeSourceTest(unittest.TestCase):
    def test_encodings_and_line_ends(self) -> None:
        self.assertEqual(decode_source("caf\u00e9\r\nx".encode()), "caf\u00e9\nx")
        self.assertEqual(decode_source(b"\xef\xbb\xbfpackage p;"), "package p;")
        self.assertEqual(decode_source("caf\u00e9 \u201cq\u201d".encode("cp1252")), "caf\u00e9 \u201cq\u201d")
        self.assertEqual(decode_source(b"a\rb\r\nc"), "a\nb\nc")


class PropertiesTest(TemporaryFolderTest):
    def test_parse_properties(self) -> None:
        text = "# comment\n! other\na.b=1\nc: two words \nbad line\n"
        self.assertEqual(parse_properties(text), [("a.b", "1"), ("c", "two words")])

    def test_parse_simple_yaml(self) -> None:
        text = "app:\n  topic: orders  # main\n  name: 'x'\n  list:\n    - a\n  text: |\n    long\n---\nserver:\n  port: 80\n"
        self.assertEqual(parse_simple_yaml(text), [("app.topic", "orders"), ("app.name", "x"), ("server.port", "80")])

    def test_yaml_quoted_hash_and_block_text(self) -> None:
        text = 'a:\n  topic: "orders#v1"  # note\n  sql: |\n    select: 1\n    from: t\n  next: "ok"\nb: 2\n'
        self.assertEqual(parse_simple_yaml(text), [("a.topic", "orders#v1"), ("a.next", "ok"), ("b", "2")])

    def test_main_file_wins_over_profiles_and_first_key_wins(self) -> None:
        write_project(
            self.root,
            {
                "src/main/resources/application-dev.yml": "a: dev",
                "src/main/resources/application.yml": "a: main\nb: yml",
                "src/main/resources/application.properties": "b=properties",
                "src/main/resources/other.yml": "c: ignored",
            },
        )
        self.assertEqual(load_spring_properties(str(self.root), ["."]), {"b": "properties", "a": "main"})


class JsonFilesTest(TemporaryFolderTest):
    def test_write_then_read(self) -> None:
        path = str(self.root / "x.json")
        write_json(path, {"a": [1, 2]})
        self.assertEqual((self.root / "x.json").read_text(), '{"a":[1,2]}')
        write_json(path, [1], indent=1)
        self.assertEqual(read_json(path), [1])
        self.assertEqual([p.name for p in self.root.iterdir()], ["x.json"])  # no temporary file left

    @unittest.skipIf(os.name == "nt", "Windows files have no Unix permission bits")
    def test_written_files_keep_normal_permissions(self) -> None:
        new_file, existing = self.root / "new.json", self.root / "shared.json"
        umask = os.umask(0o022)
        try:
            write_json(str(new_file), {})
        finally:
            os.umask(umask)
        self.assertEqual(new_file.stat().st_mode & 0o777, 0o644)
        existing.write_text("{}")
        existing.chmod(0o664)
        write_json(str(existing), {"a": 1})
        self.assertEqual(existing.stat().st_mode & 0o777, 0o664)

    def test_read_missing_or_corrupt_returns_default(self) -> None:
        (self.root / "bad.json").write_text("{not json")
        self.assertEqual(read_json(str(self.root / "bad.json"), default={}), {})
        self.assertIsNone(read_json(str(self.root / "missing.json")))


class ParseCacheTest(TemporaryFolderTest):
    def test_hit_miss_and_save(self) -> None:
        path = str(self.root / "cache.json")
        key = options_cache_key(True, 80, 1)
        cache = ParseCache(path, key)
        record = {"package": "p", "imports": [], "classes": []}
        cache.put("A.java", "h1", record)  # type: ignore[arg-type]
        cache.save()
        reloaded = ParseCache(path, key)
        self.assertEqual(reloaded.get("A.java", "h1"), record)
        self.assertIsNone(reloaded.get("A.java", "changed"))
        self.assertIsNone(ParseCache(path, options_cache_key(False, 80, 1)).get("A.java", "h1"))
        self.assertIsNone(ParseCache(path, options_cache_key(True, 80, 2)).get("A.java", "h1"))

    def test_other_format_version_is_ignored(self) -> None:
        path = self.root / "cache.json"
        key = options_cache_key(True, 80, 1)
        path.write_text(
            json.dumps({"_v": CACHE_FORMAT_VERSION - 1, "_opts": key, "files": {"A.java": {"h": "h", "r": {}}}})
        )
        self.assertIsNone(ParseCache(str(path), key).get("A.java", "h"))

    def test_corrupt_cache_is_ignored(self) -> None:
        (self.root / "cache.json").write_text("[1, 2]")
        self.assertIsNone(ParseCache(str(self.root / "cache.json"), "k").get("A.java", "h"))


class ChangesTest(TemporaryFolderTest):
    PREVIOUS = {
        "meta": {"scannedAt": "t0"},
        "classes": {"A": {"name": "A"}, "Gone": {"name": "Gone"}},
        "methods": {
            "A#f()": {"name": "f", "cls": "A", "hash": "1"},
            "A#old()": {"name": "old", "cls": "A", "hash": "1"},
            "R#save(*)": {"name": "save", "cls": "R", "hash": "builtin", "builtin": True},
        },
        "changes": {"added": ["X"], "addedClasses": [], "removedClasses": [], "changed": [], "removed": []},
    }

    def test_first_scan(self) -> None:
        changes, changed = compare_with_previous(None, {}, {}, "t1")
        self.assertTrue(changes["first"])
        self.assertFalse(changed)

    def test_diff(self) -> None:
        classes: Dict[str, Any] = {"A": {}, "New": {}}
        methods = {"A#f()": {"hash": "2"}, "A#g()": {"hash": "1"}}
        changes, changed = compare_with_previous(self.PREVIOUS, classes, methods, "t1")
        self.assertTrue(changed)
        self.assertEqual(changes["since"], "t0")
        self.assertEqual(changes["addedClasses"], ["New"])
        self.assertEqual(changes["removedClasses"], [{"id": "Gone", "name": "Gone"}])
        self.assertEqual(changes["added"], ["A#g()"])
        self.assertEqual(changes["changed"], ["A#f()"])
        self.assertEqual(changes["removed"], [{"id": "A#old()", "name": "old", "cls": "A"}])  # built-in ignored

    def test_no_change_keeps_previous_change_set(self) -> None:
        classes: Dict[str, Any] = {"A": {}, "Gone": {}}
        methods = {"A#f()": {"hash": "1"}, "A#old()": {"hash": "1"}}
        changes, changed = compare_with_previous(self.PREVIOUS, classes, methods, "t1")
        self.assertFalse(changed)
        self.assertEqual(changes["added"], ["X"])
        self.assertEqual(changes["lastCheck"], "t1")
        self.assertFalse(has_real_change(diff_scans(self.PREVIOUS, classes, methods, "t1")))

    def test_history_appends_and_trims(self) -> None:
        path = str(self.root / "history.json")
        for number in range(55):
            update_history(path, {"n": number})
        update_history(path, None)
        history = read_json(path)
        self.assertEqual(len(history), 50)
        self.assertEqual(history[-1], {"n": 54})


if __name__ == "__main__":
    unittest.main()

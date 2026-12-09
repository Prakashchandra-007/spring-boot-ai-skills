"""Shared helpers for the unit tests: makes ``scripts/`` importable and builds small projects from Java text."""

from __future__ import annotations

import os
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Dict, Iterator, Optional

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from contextlib import contextmanager  # noqa: E402

from code_map.class_index import ClassIndex  # noqa: E402
from code_map.java_parser import ParseOptions, parse_java_file  # noqa: E402
from code_map.model import ProjectClass  # noqa: E402
from code_map.parse_cache import ParseCache  # noqa: E402
from code_map.records import ClassRecord  # noqa: E402
from code_map.scanner import ProjectModel, ScanOptions, build_model, parse_project  # noqa: E402


def java(source: str) -> str:
    """Dedent an inline Java snippet."""
    return textwrap.dedent(source).lstrip("\n")


def parse_class(source: str, name: Optional[str] = None) -> ClassRecord:
    """Parse one Java snippet and return its first class (or the class with this simple name)."""
    classes = parse_java_file(java(source), "Test.java", ParseOptions())["classes"]
    if name is None:
        return classes[0]
    return next(record for record in classes if record["simple_name"] == name)


def index_of(*sources: str) -> ClassIndex:
    """A linked ClassIndex for some Java snippets (all in build module ``.``)."""
    classes: Dict[str, ProjectClass] = {}
    for number, source in enumerate(sources):
        for record in parse_java_file(java(source), f"F{number}.java", ParseOptions())["classes"]:
            classes[record["fqcn"]] = ProjectClass(record, ".")
    index = ClassIndex(classes)
    index.link_supertypes()
    return index


def write_project(root: Path, files: Dict[str, str]) -> None:
    for relative_path, content in files.items():
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(java(content), encoding="utf-8")


@contextmanager
def project_model(files: Dict[str, str], **options: object) -> Iterator[ProjectModel]:
    """Run parsing and model building (no output files) on a temporary project made of ``files``."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_project(root, files)
        scan_options = ScanOptions(root=str(root), **options)  # type: ignore[arg-type]
        cache = ParseCache(os.path.join(tmp, "unused-cache.json"), "test")
        yield build_model(str(root), parse_project(str(root), scan_options, cache), scan_options)

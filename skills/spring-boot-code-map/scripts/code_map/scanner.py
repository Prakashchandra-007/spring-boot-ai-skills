"""The scan pipeline: parse files, build the project model, resolve wiring and calls, write data.json."""

from __future__ import annotations

import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from . import aspects, cross_links
from .call_graph import CallGraphBuilder
from .changes import compare_with_previous, update_history
from .class_index import ClassIndex
from .entry_points import EntryPointReader, feign_service_name, feign_target
from .java_parser import ParseOptions, parse_java_file
from .json_files import read_json, write_json
from .layers import assign_layers, promote_bean_classes
from .model import ProjectClass
from .modules import ModuleLayout, assign_modules
from .output import builtin_method_entry, class_entry, method_entry
from .parse_cache import ParseCache, options_cache_key
from .project_files import (
    build_module_of,
    decode_source,
    find_java_files,
    is_excluded,
    load_spring_properties,
    read_build_versions,
)
from .records import FileRecord
from .spring_wiring import BeanRegistry, ValueResolver, collect_effective_annotations

PARSER_VERSION = 11  # shown in data.json; bump when the scan output changes meaning
OUTPUT_FOLDER = ".project-map"
EMPTY_FILE_RECORD: FileRecord = {"package": "", "imports": [], "classes": []}
JAVAX_EE_PACKAGES = re.compile(r"javax\.(persistence|validation|servlet|annotation|transaction|inject)")


@dataclass
class ScanOptions:
    root: str
    group_by: str = "auto"  # auto | package | name
    base_package: Optional[str] = None
    snippet_lines: int = 80
    include_snippets: bool = True
    include_tests: bool = False
    beans_file: Optional[str] = None  # JSON from /actuator/beans
    exclude: List[str] = field(default_factory=list)  # path parts to skip


@dataclass
class ParsedProject:
    files: List[str]  # relative paths, sorted
    classes: Dict[str, ProjectClass]
    reparsed: int


class ScanError(Exception):
    """A problem with the scan's input that should stop the scan with a message."""


@dataclass
class ProjectModel:
    """Everything known about the project once parsing, layering, module grouping and wiring are done."""

    root: str
    files: List[str]
    reparsed: int
    index: ClassIndex
    layout: ModuleLayout
    properties: Dict[str, str]
    values: ValueResolver
    beans: BeanRegistry
    builtin_methods: Dict[str, Dict[str, Any]]


@dataclass
class LinkedOutput:
    """The data.json classes and methods, with the counts of cross links and aspects added to them."""

    classes: Dict[str, Any]
    methods: Dict[str, Any]
    links: Dict[str, int]
    advice_count: int
    advised_count: int


def scan(options: ScanOptions) -> Dict[str, Any]:
    """Scan the project and write data.json, cache.json and history.json. Returns the data written."""
    root = os.path.abspath(options.root)
    if not os.path.isdir(root):
        raise ScanError("Not a folder: " + root)
    output_folder = os.path.join(root, OUTPUT_FOLDER)
    os.makedirs(output_folder, exist_ok=True)
    cache = ParseCache(
        os.path.join(output_folder, "cache.json"),
        options_cache_key(options.include_snippets, options.snippet_lines, PARSER_VERSION),
    )
    model = build_model(root, parse_project(root, options, cache), options)
    output = build_output(model)
    data_path = os.path.join(output_folder, "data.json")
    previous = read_json(data_path, default=None)
    previous = previous if isinstance(previous, dict) else None
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    changes, changed = compare_with_previous(previous, output.classes, output.methods, now)
    data = {
        "meta": _meta(model, output, now),
        "modules": sorted(model.layout.modules.values(), key=lambda module: (module["group"] or "", module["name"])),
        "classes": output.classes,
        "methods": output.methods,
        "changes": changes,
    }
    write_json(data_path, data)
    update_history(
        os.path.join(output_folder, "history.json"),
        _history_entry(data, now) if previous is None or changed else None,
    )
    _print_summary(data, output, changed, previous, data_path)
    return data


def build_model(root: str, project: ParsedProject, options: ScanOptions) -> ProjectModel:
    """Link classes, decide layers and modules, read configuration, wire beans and resolve all calls."""
    index = ClassIndex(project.classes)
    index.link_supertypes()
    assign_layers(index)
    layout = assign_modules(list(project.classes.values()), options.group_by, options.base_package)
    properties = load_spring_properties(root, layout.build_modules)
    values = ValueResolver(index, properties)
    assign_method_ids(index)
    beans = _wire_beans(index, options.beans_file)
    promote_bean_classes(index, beans.created_by)
    call_graph = CallGraphBuilder(index, beans, values)
    call_graph.build()
    return ProjectModel(
        root,
        project.files,
        project.reparsed,
        index,
        layout,
        properties,
        values,
        beans,
        call_graph.builtin_repository_methods,
    )


def build_output(model: ProjectModel) -> LinkedOutput:
    """data.json entries for every class and method, plus Feign, messaging and aspect links."""
    classes, methods = _output_entries(model.index, model.beans, EntryPointReader(model.values))
    listeners = cross_links.find_listeners(model.index, model.values)
    links = {
        "feign": cross_links.link_feign_clients(classes, methods, _feign_service_names(model.index)),
        "messaging": cross_links.link_messages_to_listeners(methods, listeners, model.index),
    }
    advice_count, advised_count, links["aspects"] = aspects.apply_aspects(
        model.index, model.beans.names_of(), set(model.beans.created_by), methods
    )
    _add_builtin_methods(model.builtin_methods, classes, methods)
    return LinkedOutput(classes, methods, links, advice_count, advised_count)


def _meta(model: ProjectModel, output: LinkedOutput, now: str) -> Dict[str, Any]:
    build_modules = model.layout.build_modules
    versions = read_build_versions(model.root, build_modules)
    return {
        "project": os.path.basename(model.root),
        "root": model.root,
        "scannedAt": now,
        "parser": PARSER_VERSION,
        "javaFiles": len(model.files),
        "reparsed": model.reparsed,
        "groups": build_modules if len(build_modules) > 1 else [],
        "apps": [class_id for class_id, entry in output.classes.items() if entry["layer"] == "app"],
        "modes": model.layout.modes,
        "basePackages": model.layout.bases,
        "springBoot": versions["springBoot"],
        "java": versions["java"],
        "buildTool": versions["buildTool"],
        "namespace": _ee_namespace(model.index),
        "counts": _count_layers(output.classes),
        "methods": sum(1 for entry in output.methods.values() if not entry.get("builtin")),
        "endpoints": sum(1 for entry in output.methods.values() if entry.get("endpoint")),
        "links": output.links,
        "properties": len(model.properties),
    }


def _history_entry(data: Dict[str, Any], now: str) -> Dict[str, Any]:
    changes = data["changes"]
    return {
        "at": now,
        "classes": len(data["classes"]),
        "methods": data["meta"]["methods"],
        "added": len(changes["added"]),
        "changed": len(changes["changed"]),
        "removed": len(changes["removed"]),
    }


def parse_project(root: str, options: ScanOptions, cache: ParseCache) -> ParsedProject:
    """Parse every Java file (or take it from the cache) and index the classes by fqcn."""
    parse_options = ParseOptions(options.include_snippets, options.snippet_lines)
    paths = find_java_files(root, options.include_tests)
    relative_paths = [os.path.relpath(path, root).replace(os.sep, "/") for path in paths]
    if options.exclude:
        relative_paths = [path for path in relative_paths if not is_excluded(path, options.exclude)]
    if not relative_paths:
        raise ScanError("No .java files found under " + root)
    classes: Dict[str, ProjectClass] = {}
    duplicates: List[Tuple[str, str, str]] = []  # (fqcn, file kept out of the map, file shown)
    reparsed = 0
    for relative_path in relative_paths:
        content = _read_bytes(os.path.join(root, relative_path))
        if content is None:
            continue
        content_hash = hashlib.sha1(content).hexdigest()
        record = cache.get(relative_path, content_hash)
        if record is None:
            record = _parse_safely(content, relative_path, parse_options)
            reparsed += 1
        if record is not None:
            cache.put(relative_path, content_hash, record)
        else:
            record = EMPTY_FILE_RECORD  # not cached, so the next scan tries this file again
        for class_record in record["classes"]:
            earlier = classes.get(class_record["fqcn"])
            if earlier is not None and earlier.record["file"] != relative_path:
                duplicates.append((class_record["fqcn"], earlier.record["file"], relative_path))
            classes[class_record["fqcn"]] = ProjectClass(class_record, build_module_of(relative_path))
    cache.save()
    if duplicates:
        _warn_about_duplicates(duplicates)
    return ParsedProject(relative_paths, classes, reparsed)


def _warn_about_duplicates(duplicates: List[Tuple[str, str, str]]) -> None:
    """Say which classes share a full name: the map has one entry per name, so only the last file is shown."""
    fqcn, hidden, shown = duplicates[0]
    print(
        f"  ! {len(duplicates)} class(es) have the same full name as a class in another file; the map shows only "
        f"one of each. For example {fqcn} in {shown} hides the one in {hidden}. "
        "Use --exclude to choose which files to scan.",
        file=sys.stderr,
    )


def _read_bytes(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def _parse_safely(content: bytes, relative_path: str, options: ParseOptions) -> Optional[FileRecord]:
    """Parse one file; an unexpected error skips the file with a warning (returns None) instead of stopping the scan."""
    try:
        return parse_java_file(decode_source(content), relative_path, options)
    except Exception as error:  # one odd file must never stop the scan of a large codebase
        print(f"  ! could not parse {relative_path}: {error}", file=sys.stderr)
        return None


def assign_method_ids(index: ClassIndex) -> None:
    """Give every method its id, ``fqcn#name(SimpleParamTypes)``.

    Overloads whose parameter types share simple names (``f(java.util.Date)`` and ``f(java.sql.Date)``)
    would get the same id; the later one gets ``@<line>`` appended so neither is lost.
    """
    used: Set[str] = set()
    for project_class in index.classes.values():
        for method in project_class.methods:
            method_id = method.signature_id()
            if method_id in used:
                method_id += "@" + str(method.record["line"])
            used.add(method_id)
            method.id = method_id


def _wire_beans(index: ClassIndex, beans_file: Optional[str]) -> BeanRegistry:
    beans = BeanRegistry(index)
    beans.register_annotated_classes()
    if beans_file:
        beans.load_actuator_beans(beans_file)
    collect_effective_annotations(index)
    beans.register_bean_methods()
    return beans


def _output_entries(
    index: ClassIndex, beans: BeanRegistry, entry_points: EntryPointReader
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    classes: Dict[str, Any] = {}
    methods: Dict[str, Any] = {}
    for fqcn, project_class in index.classes.items():
        feign = feign_target(project_class, entry_points.values)
        classes[fqcn] = class_entry(project_class, index, beans, feign)
        for method in project_class.methods:
            methods[method.id] = method_entry(project_class, method, entry_points, feign)
    return classes, methods


def _feign_service_names(index: ClassIndex) -> Dict[str, str]:
    """Class id -> service name, for every Feign client interface."""
    names = {fqcn: feign_service_name(project_class) for fqcn, project_class in index.classes.items()}
    return {fqcn: name for fqcn, name in names.items() if name}


def _add_builtin_methods(builtins: Dict[str, Dict[str, Any]], classes: Dict[str, Any], methods: Dict[str, Any]) -> None:
    for method_id, builtin in builtins.items():
        class_id = builtin["cls"]
        methods[method_id] = builtin_method_entry(method_id, class_id, builtin["name"], classes[class_id]["line"])
        classes[class_id]["methods"].append(method_id)


def _ee_namespace(index: ClassIndex) -> Optional[str]:
    """``jakarta`` or ``javax``: which Jakarta EE namespace the code imports more (Spring Boot 3 vs 2)."""
    imports = [imported for project_class in index.classes.values() for imported in project_class.imports]
    jakarta = sum(1 for imported in imports if imported.startswith("jakarta."))
    javax = sum(1 for imported in imports if JAVAX_EE_PACKAGES.match(imported))
    if jakarta > javax:
        return "jakarta"
    return "javax" if javax else None


def _count_layers(classes: Dict[str, Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for entry in classes.values():
        counts[entry["layer"]] = counts.get(entry["layer"], 0) + 1
    return counts


def _print_summary(
    data: Dict[str, Any],
    output: LinkedOutput,
    changed: bool,
    previous: Optional[Dict[str, Any]],
    data_path: str,
) -> None:
    meta = data["meta"]
    changes = data["changes"]
    build_modules = f" in {len(meta['groups'])} build modules" if meta["groups"] else ""
    print(
        f"Scanned {meta['javaFiles']} Java files ({meta['reparsed']} re-parsed), {len(data['classes'])} classes, "
        f"{meta['methods']} functions, {meta['endpoints']} API endpoints, "
        f"{len(data['modules'])} modules{build_modules}."
    )
    print(f"Spring Boot {meta['springBoot'] or '?'}, Java {meta['java'] or '?'}, {meta['namespace'] or '?'} imports.")
    if meta["links"]["feign"]:
        print(f"Linked {meta['links']['feign']} Feign client calls to the API they call in another service.")
    if meta["links"]["messaging"]:
        print(
            f"Linked {meta['links']['messaging']} message/event sends to their listeners "
            "(Kafka, JMS, RabbitMQ, Spring events)."
        )
    if output.advice_count:
        print(f"Found {output.advice_count} aspect advice(s) wrapping {output.advised_count} functions.")
    if previous and not changed:
        print("No changes since last scan.")
    elif previous:
        print(
            f"Changes since last scan: {len(changes['addedClasses'])} new classes, "
            f"{len(changes['removedClasses'])} removed classes, {len(changes['added'])} new / "
            f"{len(changes['changed'])} changed / {len(changes['removed'])} removed functions."
        )
    print("Wrote " + data_path)

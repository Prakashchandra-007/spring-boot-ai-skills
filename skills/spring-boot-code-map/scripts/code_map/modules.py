"""Group classes into business modules ("Order", "Payment", ...), the first level of the map.

Two strategies, chosen per build module:

* ``package``: feature-first code (``com.acme.order.*``, ``com.acme.payment.*``) is grouped by the first
  package below the base package.
* ``name``: layer-first code (``com.acme.controller.*``, ``com.acme.service.*``) is grouped by the
  business word in the class name (OrderController + OrderService -> "Order").
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set

from .model import ProjectClass

# Package or folder names that describe a technical layer rather than a business area.
LAYER_WORDS = {
    "controller",
    "controllers",
    "service",
    "services",
    "repository",
    "repositories",
    "repo",
    "repos",
    "dao",
    "daos",
    "entity",
    "entities",
    "model",
    "models",
    "dto",
    "dtos",
    "config",
    "configuration",
    "configs",
    "util",
    "utils",
    "web",
    "api",
    "rest",
    "domain",
    "impl",
    "mapper",
    "mappers",
    "exception",
    "exceptions",
    "security",
    "client",
    "clients",
    "listener",
    "listeners",
    "job",
    "jobs",
    "scheduler",
    "consumer",
    "producer",
    "common",
    "core",
    "helper",
    "helpers",
    "constants",
    "enums",
    "request",
    "response",
    "resource",
    "resources",
    "integration",
    "adapter",
    "adapters",
    "messaging",
    "kafka",
    "event",
    "events",
    "handler",
    "handlers",
    "filter",
}
# Technical suffixes removed from class names to find the business word, longest first.
NAME_SUFFIXES = sorted(
    [
        "Controller",
        "RestController",
        "Resource",
        "ServiceImpl",
        "Service",
        "Impl",
        "Repository",
        "Repo",
        "Dao",
        "DAO",
        "Entity",
        "Dto",
        "DTO",
        "Request",
        "Response",
        "Mapper",
        "Converter",
        "Client",
        "Gateway",
        "Adapter",
        "Listener",
        "Consumer",
        "Producer",
        "Publisher",
        "Job",
        "Scheduler",
        "Task",
        "Validator",
        "Helper",
        "Util",
        "Utils",
        "Config",
        "Configuration",
        "Exception",
        "Handler",
        "Facade",
        "Manager",
        "Processor",
        "Event",
        "Filter",
        "Properties",
    ],
    key=len,
    reverse=True,
)
NAME_PREFIXES = re.compile(r"^(Abstract|Base|Default|I(?=[A-Z][a-z]))")
FIRST_WORD = re.compile(r"[A-Z]{2,}(?=[A-Z][a-z])|[A-Z][a-z0-9]*|[a-z0-9]+")
# Classes in these layers belong to the shared "core" module rather than a business module.
CORE_LAYERS = ("config", "app", "errorhandler", "security", "util")
SHARED_MODULE = "shared"
CORE_MODULE = "core"
# Above this many business words, related words are merged by their first word (OmsOrder + OmsCart -> Oms).
MAX_NAME_MODULES_BEFORE_MERGING = 12
LAYERED_PACKAGE_SHARE = 0.6


def common_package_prefix(packages: List[str]) -> str:
    """Longest dotted prefix shared by all non-empty packages."""
    split = [package.split(".") for package in packages if package]
    if not split:
        return ""
    common = []
    for segments in zip(*split):
        if all(segment == segments[0] for segment in segments):
            common.append(segments[0])
        else:
            break
    return ".".join(common)


def title_case(text: str) -> str:
    """``order_items`` / ``orderItems`` -> ``Order Items``."""
    text = re.sub(r"[_\-]+", " ", text)
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return " ".join(word[:1].upper() + word[1:] for word in text.split()) or text


def name_stem(class_name: str) -> str:
    """The business word of a class name: ``DefaultOrderServiceImpl`` -> ``Order``."""
    stem = NAME_PREFIXES.sub("", class_name.rsplit(".", maxsplit=1)[-1])
    removed = True
    while removed:
        removed = False
        for suffix in NAME_SUFFIXES:
            if stem.endswith(suffix) and len(stem) > len(suffix):
                stem = stem[: -len(suffix)]
                removed = True
                break
    return stem


def first_word(stem: str) -> str:
    """``OmsOrder`` -> ``Oms``; ``HTTPClient`` -> ``HTTP``."""
    if not stem:
        return stem
    match = FIRST_WORD.match(stem)
    return match.group(0) if match else stem


def _top_level_stem(project_class: ProjectClass) -> str:
    """Stem of the outermost class, so nested classes join their outer class's module."""
    outer = project_class.record["outer_class"]
    return name_stem((outer or project_class.simple_name).split(".")[0])


def _package_below(package: str, base: str) -> str:
    return package[len(base) :].lstrip(".") if package.startswith(base) else package


def base_packages(classes: List[ProjectClass], build_modules: List[str], forced: Optional[str]) -> Dict[str, str]:
    """Base package per build module: ``--base-package``, else the @SpringBootApplication package(s), else all."""
    bases = {}
    for build_module in build_modules:
        if forced:
            bases[build_module] = forced
            continue
        members = [c for c in classes if c.build_module == build_module]
        app_packages = [c.package for c in members if "SpringBootApplication" in c.annotation_names]
        bases[build_module] = common_package_prefix(app_packages or [c.package for c in members])
    return bases


def grouping_modes(classes: List[ProjectClass], bases: Dict[str, str], forced: str) -> Dict[str, str]:
    """``package`` or ``name`` per build module: ``name`` when most first sub-packages are layer words."""
    modes = {}
    for build_module, base in bases.items():
        if forced != "auto":
            modes[build_module] = forced
            continue
        first_segments = []
        for project_class in classes:
            if project_class.build_module != build_module:
                continue
            below = _package_below(project_class.package, base)
            if below:
                first_segments.append(below.split(".")[0].lower())
        layered = sum(1 for segment in first_segments if segment in LAYER_WORDS)
        modes[build_module] = (
            "name" if first_segments and layered / len(first_segments) > LAYERED_PACKAGE_SHARE else "package"
        )
    return modes


def name_module_keys(classes: List[ProjectClass]) -> Dict[str, str]:
    """For one build module in ``name`` mode: business stem -> module name.

    A stem shared by at least two top-level classes is a module; others go to ``shared``. Very large
    apps merge stems by first word, and modules that end up tiny are folded into ``shared``.
    """
    counts: Dict[str, int] = {}
    for project_class in classes:
        if not project_class.record["outer_class"]:
            stem = name_stem(project_class.simple_name)
            counts[stem] = counts.get(stem, 0) + 1
    real_modules = [stem for stem, count in counts.items() if count >= 2]
    keys: Dict[str, str] = {}
    if len(real_modules) > MAX_NAME_MODULES_BEFORE_MERGING:
        stems_by_first_word: Dict[str, Set[str]] = {}
        for stem in counts:
            stems_by_first_word.setdefault(first_word(stem), set()).add(stem)
        for stem in counts:
            word = first_word(stem)
            keys[stem] = word if len(stems_by_first_word[word]) >= 2 else stem
    else:
        for stem, count in counts.items():
            keys[stem] = stem if count >= 2 else SHARED_MODULE
    sizes: Dict[str, int] = {}
    for stem, key in keys.items():
        sizes[key] = sizes.get(key, 0) + counts[stem]
    minimum_size = 3 if len(sizes) > 20 else 2
    for stem, key in list(keys.items()):
        if sizes.get(key, 0) < minimum_size:
            keys[stem] = SHARED_MODULE
    return keys


def _package_mode_segment(project_class: ProjectClass, base: str) -> str:
    package = project_class.package
    if not base:
        below = package
    elif package.startswith(base):
        below = package[len(base) :].lstrip(".")
    else:
        below = ""  # outside the base package: treated as core
    segment = below.split(".")[0] if below else CORE_MODULE
    if segment.lower() in LAYER_WORDS and segment.lower() not in ("common", "core"):
        # A layer folder next to feature folders: core classes go to core, others use their name's stem.
        if project_class.layer in CORE_LAYERS:
            return CORE_MODULE
        stem = _top_level_stem(project_class)
        return stem if stem and stem[0].isupper() else segment
    return segment


def assign_modules(classes: List[ProjectClass], group_by: str, base_package: Optional[str]) -> Dict[str, object]:
    """Set ``module`` on every class and return the module list plus how modules were formed.

    Returns ``{"modules": {id: {...}}, "build_modules": [...], "bases": {...}, "modes": {...}}``.
    """
    build_modules = sorted({c.build_module for c in classes})
    multi = len(build_modules) > 1
    bases = base_packages(classes, build_modules, base_package)
    modes = grouping_modes(classes, bases, group_by)
    stem_keys = {
        build_module: name_module_keys([c for c in classes if c.build_module == build_module])
        for build_module in build_modules
        if modes[build_module] == "name"
    }
    modules: Dict[str, Dict[str, Optional[str]]] = {}
    for project_class in classes:
        build_module = project_class.build_module
        if modes[build_module] == "package":
            segment = _package_mode_segment(project_class, bases[build_module])
        elif project_class.layer in CORE_LAYERS:
            segment = CORE_MODULE
        else:
            segment = stem_keys[build_module].get(_top_level_stem(project_class), SHARED_MODULE)
        module_id = (build_module + "/" if multi else "") + segment.lower()
        project_class.module = module_id
        if module_id not in modules:
            modules[module_id] = {
                "id": module_id,
                "name": title_case(segment),
                "group": build_module if multi else None,
            }
    return {"modules": modules, "build_modules": build_modules, "bases": bases, "modes": modes}

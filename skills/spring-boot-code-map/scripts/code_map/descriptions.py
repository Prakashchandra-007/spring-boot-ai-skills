"""Which classes, functions and modules need a plain-English description, and what to show the writer.

``descriptions.json`` maps an id to ``{"text": ..., "hash": ...}``. The hash is the code hash the text was
written for, so a description whose code changed since is reported as out of date. Used by ``describe.py``
and ``build.py``.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Iterable, List, NamedTuple, Optional

ScanData = Dict[str, Any]  # the content of data.json
Descriptions = Dict[str, Dict[str, str]]

# Layers whose functions are described in the default "core" scope.
CORE_LAYERS = frozenset("controller service listener scheduler client security errorhandler component aspect".split())
# Layers described at class level only: their methods are accessors or plain data.
CLASS_ONLY_LAYERS = frozenset(["entity", "model", "exception"])
# Order in which descriptions are asked for: entry points first, plumbing last.
LAYER_ORDER = (
    "controller listener scheduler service client component aspect security errorhandler repository mapper "
    "config util other"
).split()
UNRANKED_LAYER = 20

OBJECT_METHODS = frozenset(["equals", "hashCode", "toString", "main"])
ACCESSOR_NAME = re.compile(r"^(get|set|is|has|with)[A-Z]")
ACCESSOR_BODY = re.compile(r"\s*(return\s+(this\.)?\w+\s*;|this\.\w+\s*=\s*\w+\s*;(\s*return\s+this\s*;)?)\s*")
MAX_ACCESSOR_LINES = 3
MAX_TRIVIAL_CONSTRUCTOR_LINES = 6
MIN_CORE_PRIVATE_LINES = 5


class Target(NamedTuple):
    id: str
    kind: str  # class | function | module | app
    hash: str


class Progress(NamedTuple):
    missing: List[Target]
    outdated: List[Target]
    done: int


def readable_descriptions(saved: Any) -> Descriptions:
    """The entries of a loaded descriptions.json that can be used, as ``{"text": ..., "hash": ...}``.

    The file is meant to be written by ``describe.py apply``, but it may be edited by hand. A plain
    ``"id": "text"`` entry is kept as a description of unknown code, so it shows as out of date and is
    asked for again; entries that are neither are left out.
    """
    if not isinstance(saved, dict):
        return {}
    descriptions: Descriptions = {}
    for item_id, entry in saved.items():
        if isinstance(entry, str):
            descriptions[item_id] = {"text": entry, "hash": ""}
        elif isinstance(entry, dict) and isinstance(entry.get("text"), str):
            descriptions[item_id] = entry
    return descriptions


def short_id(method_id: str) -> str:
    """``com.acme.OrderService#place(Order)`` -> ``OrderService.place``."""
    class_id, method = method_id.split("#", 1)
    return class_id.split(".")[-1] + "." + method.split("(")[0]


def call_note(call: Dict[str, Any]) -> str:
    """How a call is made, in brackets, when it is not a plain method call; otherwise an empty string."""
    notes = []
    if call.get("via"):
        notes.append(f"via {call['via']} {call.get('topic') or ''}".strip())
    if call.get("remote"):
        notes.append("over HTTP to another service")
    if call.get("maybe"):
        notes.append(f"one of {call.get('of')} implementations")
    if call.get("selfCall"):
        notes.append(f"same-class call: {', '.join(call['selfCall'])} NOT applied")
    return f" [{'; '.join(notes)}]" if notes else ""


def line_span(method: Dict[str, Any]) -> int:
    return int(method.get("endLine") or method["line"]) - int(method["line"])


def _is_plain_accessor(method: Dict[str, Any], data: ScanData) -> bool:
    if not ACCESSOR_NAME.match(method["name"]) or line_span(method) > MAX_ACCESSOR_LINES:
        return False
    snippet = method.get("snippet") or ""
    if not snippet:
        # No code to check (snippets turned off): trust the name outside the core layers.
        return data["classes"].get(method["cls"], {}).get("layer") not in CORE_LAYERS
    body = snippet[snippet.find("{") + 1 : snippet.rfind("}")] if "{" in snippet else ""
    return ACCESSOR_BODY.fullmatch(body) is not None


def is_trivial(method: Dict[str, Any], data: ScanData) -> bool:
    """True for functions not worth a description: accessors, short constructors, ``toString`` and the like."""
    if method.get("builtin") or method["name"] in OBJECT_METHODS or _is_plain_accessor(method, data):
        return True
    if method.get("ctor") and line_span(method) <= MAX_TRIVIAL_CONSTRUCTOR_LINES:
        return True
    owner = data["classes"].get(method["cls"], {})
    if owner.get("layer") in CLASS_ONLY_LAYERS:
        return True
    # An interface method is described on its implementation.
    return owner.get("kind") == "interface" and bool(owner.get("implementedBy"))


def module_hash(data: ScanData, module_id: str) -> str:
    """Changes when a class joins or leaves the module, so the module description is asked for again."""
    class_ids = sorted(class_id for class_id, cls in data["classes"].items() if cls["module"] == module_id)
    return hashlib.sha1("|".join(class_ids).encode()).hexdigest()[:16]


def app_hash(data: ScanData) -> str:
    return hashlib.sha1("|".join(sorted(module["id"] for module in data["modules"])).encode()).hexdigest()[:16]


def _layer_rank(layer: str) -> int:
    return LAYER_ORDER.index(layer) if layer in LAYER_ORDER else UNRANKED_LAYER


def description_targets(data: ScanData, scope: str) -> List[Target]:
    """Everything that should have a description, in the order to write them.

    Classes come first, then functions (endpoints and triggers before the rest), then modules, whose
    descriptions are built from the class descriptions, and last the whole app. ``scope`` is ``core``
    (functions of the core layers, without short private helpers) or ``all``.
    """
    classes = [
        (_layer_rank(cls["layer"]), class_id, Target(class_id, "class", cls["hash"]))
        for class_id, cls in data["classes"].items()
        if cls["layer"] != "app"
    ]
    functions = []
    for method_id, method in data["methods"].items():
        if is_trivial(method, data):
            continue
        layer = data["classes"][method["cls"]]["layer"]
        if scope == "core" and (
            layer not in CORE_LAYERS or ("private" in method["mods"] and line_span(method) < MIN_CORE_PRIVATE_LINES)
        ):
            continue
        is_entry_point = bool(method.get("endpoint") or method.get("trigger"))
        sort_key = (0 if is_entry_point else 1, _layer_rank(layer), method_id)
        functions.append((sort_key, Target(method_id, "function", method["hash"])))

    targets = [target for _, _, target in sorted(classes, key=lambda item: item[:2])]
    targets += [target for _, target in sorted(functions, key=lambda item: item[0])]
    targets += [
        Target("module:" + module["id"], "module", module_hash(data, module["id"])) for module in data["modules"]
    ]
    targets.append(Target("app", "app", app_hash(data)))
    return targets


def progress(data: ScanData, descriptions: Descriptions, scope: str) -> Progress:
    """Which items in ``scope`` still need a description (missing) or a new one (their code changed)."""
    missing, outdated, done = [], [], 0
    for target in description_targets(data, scope):
        written = descriptions.get(target.id)
        if not written:
            missing.append(target)
        elif written.get("hash") != target.hash:
            outdated.append(target)
        else:
            done += 1
    return Progress(missing, outdated, done)


def next_batch(state: Progress, limit: int) -> List[Target]:
    """Out-of-date items first, then new ones. Modules and the app wait until every class and function is done."""
    queue = state.outdated + state.missing
    code_items = [target for target in queue if target.kind in ("class", "function")]
    return code_items[:limit] if code_items else queue[:limit]


def _description_text(descriptions: Descriptions, item_id: str) -> Optional[str]:
    return (descriptions.get(item_id) or {}).get("text")


def pending_item(data: ScanData, descriptions: Descriptions, target: Target) -> Dict[str, Any]:
    """What the description writer gets for one item: signature, annotations, calls, code, and so on."""
    if target.kind == "class":
        return _class_item(data, target.id)
    if target.kind == "function":
        return _function_item(data, target.id)
    if target.kind == "module":
        module_id = target.id.split(":", 1)[1]
        members = [cls for cls in data["classes"].values() if cls["module"] == module_id]
        return {
            "id": target.id,
            "kind": "module",
            "classes": [
                {"name": cls["name"], "layer": cls["layer"], "description": _description_text(descriptions, cls["id"])}
                for cls in members
            ],
        }
    return {
        "id": "app",
        "kind": "app",
        "project": data["meta"]["project"],
        "modules": [
            {"name": module["name"], "description": _description_text(descriptions, "module:" + module["id"])}
            for module in data["modules"]
        ],
        "endpoints": data["meta"]["endpoints"],
    }


def _class_item(data: ScanData, class_id: str) -> Dict[str, Any]:
    cls = data["classes"][class_id]
    return {
        "id": class_id,
        "kind": "class",
        "layer": cls["layer"],
        "type": cls["kind"],
        "annotations": cls["anns"],
        "annotationArgs": cls.get("annArgs", {}),
        "javadoc": cls.get("doc") or None,
        "extends": cls.get("extends"),
        "implements": cls.get("implements"),
        "fields": [f"{field['type']} {field['name']}" for field in cls["fields"]][:40],
        "functions": [
            data["methods"][method_id]["name"] for method_id in cls["methods"] if method_id in data["methods"]
        ][:60],
        "file": cls["file"],
    }


def _function_item(data: ScanData, method_id: str) -> Dict[str, Any]:
    method = data["methods"][method_id]
    owner = data["classes"][method["cls"]]
    parameters = ", ".join(f"{param['type']} {param['name']}" for param in method["params"])
    aspect_wraps = None
    if method.get("advises"):
        sample = ", ".join(short_id(advised) for advised in method.get("advisesSample", [])[:8])
        aspect_wraps = f"{method['advises']} functions, e.g. {sample}"
    return {
        "id": method_id,
        "kind": "function",
        "class": owner["name"],
        "classLayer": owner["layer"],
        "signature": f"{method['ret']} {method['name']}({parameters})",
        "annotations": method.get("annArgs") or method["anns"],
        "endpoint": method.get("endpoint"),
        "trigger": method.get("trigger"),
        "javadoc": method.get("doc") or None,
        "calls": [short_id(call["to"]) + call_note(call) for call in method["calls"]],
        "wrappedByAspects": [short_id(aspect) for aspect in method.get("advisedBy", [])] or None,
        "aspectWraps": aspect_wraps,
        "outside": [f"{ext['type']}.{ext['call']} {ext.get('target') or ''}" for ext in method.get("ext", [])],
        "code": method.get("snippet", "")[:4000],
    }


def _simple_class(class_id: str) -> str:
    return class_id.rsplit(".", 1)[-1]


def likely_earlier_id(item_id: str, orphan_ids: Iterable[str]) -> Optional[str]:
    """The described id that ``item_id`` most likely had before a rename or move, if exactly one fits.

    ``orphan_ids`` are described ids that no longer exist in the scan. A function renamed in its class keeps
    its parameter list (``Service#getCustomer(Long)`` -> ``Service#findCustomer(Long)``); a class moved to
    another package keeps its simple name, and so do its functions. Only a single candidate counts, so a
    guess is never offered when several old items could match.
    """
    class_id, _, member = item_id.partition("#")
    if not member:
        same_name = [
            orphan for orphan in orphan_ids if "#" not in orphan and _simple_class(orphan) == _simple_class(class_id)
        ]
        return same_name[0] if len(same_name) == 1 else None
    parameters = member[member.find("(") :]
    renamed, moved = [], []
    for orphan in orphan_ids:
        orphan_class, _, orphan_member = orphan.partition("#")
        if not orphan_member:
            continue
        if orphan_class == class_id and orphan_member[orphan_member.find("(") :] == parameters:
            renamed.append(orphan)
        elif orphan_member == member and _simple_class(orphan_class) == _simple_class(class_id):
            moved.append(orphan)
    for candidates in (renamed, moved):
        if candidates:
            return candidates[0] if len(candidates) == 1 else None
    return None


def current_hashes(data: ScanData) -> Dict[str, str]:
    """The hash every description id is checked against: classes, functions, modules and the app."""
    hashes = {class_id: cls["hash"] for class_id, cls in data["classes"].items()}
    hashes.update((method_id, method["hash"]) for method_id, method in data["methods"].items())
    for module in data["modules"]:
        hashes["module:" + module["id"]] = module_hash(data, module["id"])
    hashes["app"] = app_hash(data)
    return hashes

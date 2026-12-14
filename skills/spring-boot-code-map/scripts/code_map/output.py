"""Convert project classes and methods to the dictionaries stored in ``data.json``.

The key names here are the file format read by describe.py and the HTML viewer; keep them stable.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .class_index import ClassIndex
from .entry_points import EntryPointReader
from .model import ProjectClass, ProjectMethod
from .spring_wiring import BeanRegistry


def class_entry(
    project_class: ProjectClass, index: ClassIndex, beans: BeanRegistry, feign: Optional[str]
) -> Dict[str, Any]:
    """The ``classes`` entry of data.json for one class; ``feign`` is what a Feign client calls (``feign_target``)."""
    record = project_class.record
    fqcn = project_class.fqcn
    return {
        "id": fqcn,
        "name": record["name"],
        "pkg": record["package"],
        "kind": record["kind"],
        "layer": project_class.layer,
        "module": project_class.module,
        "group": project_class.build_module,
        "file": record["file"],
        "line": record["line"],
        "anns": [name for name, _ in record["annotations"]],
        "annArgs": {name: args for name, args in record["annotations"] if args},
        "doc": record["doc"],
        "extends": project_class.superclass or record["extends"],
        "implements": project_class.interfaces or record["implements"],
        "implementedBy": index.implementations.get(fqcn, []),
        "fields": [
            {"name": field["name"], "type": field["type"], "ref": index.resolve(field["type"], project_class)}
            for field in record["fields"]
        ],
        "methods": [method.id for method in project_class.methods],
        "hash": record["hash"],
        "feign": feign,
        "createdBy": beans.created_by.get(fqcn, []),
        "primary": fqcn in beans.primary,
    }


def method_entry(
    project_class: ProjectClass, method: ProjectMethod, entry_points: EntryPointReader, feign: Optional[str]
) -> Dict[str, Any]:
    """The ``methods`` entry of data.json for one method; a Feign client method becomes an outside call."""
    record = method.record
    entry: Dict[str, Any] = {
        "id": method.id,
        "cls": project_class.fqcn,
        "name": record["name"],
        "ctor": record["is_constructor"],
        "ret": record["return_type"],
        "params": record["params"],
        "mods": record["modifiers"],
        "anns": [name for name, _ in record["annotations"]],
        "annArgs": {name: args for name, args in record["annotations"] if args},
        "doc": record["doc"],
        "line": record["line"],
        "endLine": record["end_line"],
        "abstract": record["is_abstract"],
        "hash": record["hash"],
        "calls": method.calls,
        "ext": method.external_calls,
        "endpoint": entry_points.endpoint(project_class, method),
        "trigger": entry_points.trigger(project_class, method),
    }
    if project_class.layer == "client" and feign and entry["endpoint"]:
        # A Feign interface method describes a call to another service, not an endpoint of this one.
        endpoint = entry["endpoint"]
        entry["ext"] = [
            {
                "kind": "http",
                "type": "Feign",
                "call": endpoint["verb"] + " " + endpoint["path"],
                "target": feign,
                "line": record["line"],
            }
        ]
        entry["outbound"] = endpoint
        entry["endpoint"] = None
    if "snippet" in record:
        entry["snippet"] = record["snippet"]
    return entry


def builtin_method_entry(method_id: str, class_id: str, name: str, class_line: int) -> Dict[str, Any]:
    """Entry for an inherited Spring Data method (save, findById, ...) that has no source in the project."""
    return {
        "id": method_id,
        "cls": class_id,
        "name": name,
        "ctor": False,
        "ret": "",
        "params": [],
        "mods": ["public"],
        "anns": [],
        "annArgs": {},
        "doc": "",
        "line": class_line,
        "endLine": None,
        "abstract": True,
        "hash": "builtin",
        "calls": [],
        "ext": [],
        "endpoint": None,
        "trigger": None,
        "builtin": True,
    }

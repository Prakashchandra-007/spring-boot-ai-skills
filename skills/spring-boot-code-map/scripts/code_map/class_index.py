"""Look up project classes by name, resolve type names to classes, and walk inheritance."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set

from .model import ProjectClass, ProjectMethod
from .records import FieldRecord

MAX_SUPERCLASS_DEPTH_FOR_FIELDS = 5
MAX_INHERITANCE_DEPTH_FOR_METHODS = 6


class ClassIndex:
    """All project classes by fqcn, with name lookup, inheritance links and method lookup."""

    def __init__(self, classes: Dict[str, ProjectClass]) -> None:
        self.classes = classes
        self._fqcns_by_name: Dict[str, List[str]] = {}
        for fqcn, project_class in classes.items():
            self._fqcns_by_name.setdefault(project_class.simple_name, []).append(fqcn)
            if project_class.name != project_class.simple_name:
                self._fqcns_by_name.setdefault(project_class.name, []).append(fqcn)
        self.implementations: Dict[str, List[str]] = {}  # interface fqcn -> implementing class fqcns

    def __contains__(self, fqcn: object) -> bool:
        return fqcn in self.classes

    def __getitem__(self, fqcn: str) -> ProjectClass:
        return self.classes[fqcn]

    def get(self, fqcn: Optional[str]) -> Optional[ProjectClass]:
        return self.classes.get(fqcn) if fqcn else None

    def resolve(self, type_text: Optional[str], context: Optional[ProjectClass]) -> Optional[str]:
        """The fqcn a type name refers to, as seen from ``context``; None when it is not a project class.

        When several classes share the name, prefer in order: an explicit import, a wildcard import,
        the same package, the same build module, then the first one found.
        """
        if not type_text:
            return None
        raw = re.sub(r"<.*", "", type_text.strip()).replace("[]", "").strip()
        if raw in self.classes:
            return raw
        candidates = self._fqcns_by_name.get(raw) or self._fqcns_by_name.get(raw.split(".")[-1])
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        if context:
            preferred = self._preferred_candidate(candidates, context)
            if preferred:
                return preferred
        return candidates[0]

    def _preferred_candidate(self, candidates: List[str], context: ProjectClass) -> Optional[str]:
        for imported in context.imports:
            if imported in candidates:
                return imported
            if imported.endswith(".*"):
                for candidate in candidates:
                    if candidate.rsplit(".", 1)[0] == imported[:-2]:
                        return candidate
        for candidate in candidates:
            if self.classes[candidate].package == context.package:
                return candidate
        for candidate in candidates:
            if self.classes[candidate].build_module == context.build_module:
                return candidate
        return None

    def link_supertypes(self) -> None:
        """Resolve every class's superclass and interfaces and record who implements each interface."""
        for fqcn, project_class in self.classes.items():
            superclass = project_class.record["extends"]
            project_class.superclass = self.resolve(superclass, project_class) if superclass else None
            resolved = (self.resolve(name, project_class) for name in project_class.record["implements"])
            project_class.interfaces = [interface for interface in resolved if interface]
            for interface in project_class.interfaces:
                self.implementations.setdefault(interface, []).append(fqcn)

    def find_field(self, fqcn: Optional[str], name: str, depth: int = 0) -> Optional[FieldRecord]:
        """A field declared in the class or one of its project superclasses."""
        project_class = self.get(fqcn)
        if not project_class or depth > MAX_SUPERCLASS_DEPTH_FOR_FIELDS:
            return None
        for field_record in project_class.fields:
            if field_record["name"] == name:
                return field_record
        return self.find_field(project_class.superclass, name, depth + 1) if project_class.superclass else None

    def visible_field_types(self, fqcn: str) -> Dict[str, str]:
        """Field name -> type for every field code in this class can use without a receiver.

        Includes superclass fields and, for nested classes, fields of the enclosing class (own fields win).
        """
        return self._visible_field_types(fqcn, set())

    def _visible_field_types(self, fqcn: Optional[str], seen: Set[str]) -> Dict[str, str]:
        if fqcn in seen or fqcn not in self.classes:
            return {}
        seen.add(fqcn)
        project_class = self.classes[fqcn]
        types: Dict[str, str] = {}
        if project_class.superclass:
            types.update(self._visible_field_types(project_class.superclass, seen))
        outer = project_class.outer_class_fqcn
        if outer:
            for name, type_text in self._visible_field_types(outer, seen).items():
                types.setdefault(name, type_text)
        for field_record in project_class.fields:
            types[field_record["name"]] = field_record["type"]
        return types

    def find_method(self, fqcn: Optional[str], name: str, arg_count: int, depth: int = 0) -> Optional[str]:
        """Id of the method a call ``name(...)`` with ``arg_count`` arguments reaches on this class.

        Looks in the class first, then up its superclass and interfaces. Among overloads, prefers one
        with the same number of parameters, then a varargs/array one, then the first. ``arg_count`` -1
        (a method reference) matches any overload.
        """
        if fqcn not in self.classes or depth > MAX_INHERITANCE_DEPTH_FOR_METHODS:
            return None
        project_class = self.classes[fqcn]
        same_name = [method for method in project_class.methods if method.name == name]
        if same_name:
            return _best_overload(same_name, arg_count).id
        if project_class.superclass:
            found = self.find_method(project_class.superclass, name, arg_count, depth + 1)
            if found:
                return found
        for interface in project_class.interfaces:
            found = self.find_method(interface, name, arg_count, depth + 1)
            if found:
                return found
        return None

    def superclass_chain(self, fqcn: str) -> List[str]:
        """The class followed by its project superclasses, nearest first (stops at a cycle)."""
        chain = [fqcn]
        current = fqcn
        while (
            current in self.classes
            and self.classes[current].superclass
            and self.classes[current].superclass not in chain
        ):
            current = self.classes[current].superclass  # type: ignore[assignment]
            chain.append(current)
        return chain


def _best_overload(methods: List[ProjectMethod], arg_count: int) -> ProjectMethod:
    same_arity = [method for method in methods if len(method.record["params"]) == arg_count or arg_count < 0]
    if same_arity:
        return same_arity[0]
    varargs = [
        method
        for method in methods
        if any("..." in parameter["type"] or "[]" in parameter["type"] for parameter in method.record["params"])
    ]
    return (varargs or methods)[0]

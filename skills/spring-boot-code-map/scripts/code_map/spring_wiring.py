"""Static knowledge of how Spring wires the app: bean names, @Primary, @Qualifier, @Bean factories,
optional Actuator bean data, String constants and ``${...}`` configuration values."""

from __future__ import annotations

import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

from .class_index import ClassIndex
from .java_source import first_string_argument
from .json_files import read_json
from .model import ProjectClass

STEREOTYPE_ANNOTATIONS = {
    "Component",
    "Service",
    "Repository",
    "Controller",
    "RestController",
    "Named",
    "Configuration",
}
# Annotations that only take effect through a Spring proxy, so calls from the same class bypass them.
PROXY_ANNOTATIONS = {
    "Transactional",
    "Async",
    "Cacheable",
    "CachePut",
    "CacheEvict",
    "Retryable",
    "PreAuthorize",
    "Secured",
    "RolesAllowed",
    "Timed",
    "CircuitBreaker",
    "RateLimiter",
    "Bulkhead",
}
QUALIFIER_ANNOTATIONS = ("Qualifier", "Resource", "Named")
MAX_POSSIBLE_IMPLEMENTATIONS = 6
MAX_PLACEHOLDER_DEPTH = 8  # nesting / property-to-property hops followed before giving up (and against cycles)
QUOTED_STRING = re.compile(r'"([^"]*)"')
CONSTANT_REFERENCE = re.compile(r"(?:([A-Z][\w$.]*)\.)?([A-Za-z_$][\w$]*)")
CGLIB_SUFFIX = re.compile(r"\$\$.*$")


def default_bean_name(class_name: str) -> str:
    """Spring's default bean name: ``OrderService`` -> ``orderService``, but ``URLParser`` stays ``URLParser``."""
    if len(class_name) > 1 and class_name[0].isupper() and class_name[1].isupper():
        return class_name
    return class_name[:1].lower() + class_name[1:]


class ValueResolver:
    """Turns an annotation value or call argument into the plain string it stands for, when that is static.

    Handles string literals, String constants (``Topics.ORDERS`` or ``ORDERS``), ``@Value`` fields and
    ``${key:default}`` placeholders filled from application properties.
    """

    def __init__(self, index: ClassIndex, properties: Dict[str, str]) -> None:
        self._index = index
        self._properties = properties
        self._constants: Dict[Tuple[str, str], str] = {}
        self._constants_by_name: Dict[str, List[str]] = {}
        for fqcn, project_class in index.classes.items():
            for field_record in project_class.fields:
                value = field_record["constant_value"]
                if value is None:
                    continue
                self._constants[(fqcn, field_record["name"])] = value
                if field_record["is_static"] or project_class.kind in ("interface", "annotation"):
                    # Only real constants are matched by bare name from other classes: an instance field
                    # elsewhere says nothing about a parameter or local variable with the same name.
                    self._constants_by_name.setdefault(field_record["name"], []).append(value)

    def resolve(self, expression: Optional[str], context: Optional[ProjectClass]) -> Optional[str]:
        """The string value of ``expression`` as seen from ``context``, or None when it cannot be known."""
        if expression is None:
            return None
        expression = expression.strip()
        literal = QUOTED_STRING.fullmatch(expression)
        value = literal.group(1) if literal else self._constant_value(expression, context)
        if value is None:
            return None
        return self._fill_placeholders(value, 0)

    def _constant_value(self, expression: str, context: Optional[ProjectClass]) -> Optional[str]:
        reference = CONSTANT_REFERENCE.fullmatch(expression)
        if not reference:
            return None
        class_name, name = reference.groups()
        if class_name:
            owner = self._index.resolve(class_name, context)
            return self._constants.get((owner, name)) if owner else None
        value = None
        if context and (context.fqcn, name) in self._constants:
            value = self._constants[(context.fqcn, name)]
        elif context:
            value = self._value_annotated_field(context, name)
        if value is None:
            # An unqualified name used in a single place: accept it if every constant with that name agrees.
            candidates = self._constants_by_name.get(name, [])
            if len(set(candidates)) == 1:
                value = candidates[0]
        return value

    @staticmethod
    def _value_annotated_field(context: ProjectClass, name: str) -> Optional[str]:
        value = None
        for field_record in context.fields:
            if field_record["name"] == name and "Value" in field_record["annotation_args"]:
                value = first_string_argument(field_record["annotation_args"]["Value"])
        return value

    def fill_placeholders(self, text: str) -> str:
        """``text`` with its ``${key}`` / ``${key:default}`` placeholders filled from the properties when possible."""
        return self._fill_placeholders(text, 0)

    def _fill_placeholders(self, text: str, depth: int) -> str:
        """``text`` with each ``${key}`` / ``${key:default}`` replaced from the properties when possible.

        Placeholders may nest (``${a:${b:x}}``) and property values may contain placeholders of their own.
        One that cannot be filled is kept as written.
        """
        if depth > MAX_PLACEHOLDER_DEPTH:
            return text
        pieces: List[str] = []
        copied_up_to = 0
        start = text.find("${")
        while start >= 0:
            end = _placeholder_end(text, start)
            if end < 0:
                break
            pieces.append(text[copied_up_to:start])
            pieces.append(self._fill_placeholder(text[start + 2 : end], text[start : end + 1], depth))
            copied_up_to = end + 1
            start = text.find("${", copied_up_to)
        pieces.append(text[copied_up_to:])
        return "".join(pieces)

    def _fill_placeholder(self, inner: str, written: str, depth: int) -> str:
        colon = _top_level_colon(inner)
        key, has_default, default = (inner, False, "") if colon < 0 else (inner[:colon], True, inner[colon + 1 :])
        value = self._properties.get(self._fill_placeholders(key, depth + 1).strip())
        if value is not None:
            return self._fill_placeholders(value, depth + 1)
        return self._fill_placeholders(default, depth + 1) if has_default else written


def _top_level_colon(inner: str) -> int:
    """Index of the ``:`` separating key and default in a placeholder's text, skipping nested ones; -1 if none."""
    depth = 0
    index = 0
    while index < len(inner):
        if inner.startswith("${", index):
            depth += 1
            index += 2
            continue
        if inner[index] == "}":
            depth -= 1
        elif inner[index] == ":" and depth == 0:
            return index
        index += 1
    return -1


def _placeholder_end(text: str, start: int) -> int:
    """Index of the ``}`` closing the ``${`` at ``start`` (counting nested ``${...}``), or -1."""
    depth = 0
    index = start
    while index < len(text):
        if text.startswith("${", index):
            depth += 1
            index += 2
            continue
        if text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


class BeanRegistry:
    """Bean names, @Primary beans, @Bean factory methods and (optionally) Actuator bean dependencies."""

    def __init__(self, index: ClassIndex) -> None:
        self._index = index
        self.names: Dict[str, str] = {}  # bean name -> fqcn
        self.primary: Set[str] = set()
        self.created_by: Dict[str, List[str]] = {}  # fqcn -> ids of the @Bean methods that create it
        self.dependencies: Dict[str, Set[str]] = {}  # fqcn -> fqcns it is injected with (from Actuator)

    def register_annotated_classes(self) -> None:
        """Beans declared with @Component, @Service, ... and @Primary classes."""
        for fqcn, project_class in self._index.classes.items():
            annotation_names = project_class.annotation_names
            if annotation_names & STEREOTYPE_ANNOTATIONS:
                explicit_name = None
                for name, args in project_class.annotations:
                    if name in STEREOTYPE_ANNOTATIONS and args:
                        explicit_name = first_string_argument(args, ("value",))
                self.names[explicit_name or default_bean_name(project_class.simple_name)] = fqcn
            if "Primary" in annotation_names:
                self.primary.add(fqcn)

    def load_actuator_beans(self, path: str) -> None:
        """Use the JSON of ``/actuator/beans`` to learn real bean names and which beans each bean receives."""
        data = read_json(path, default=None)
        if data is None:
            print(f"  ! could not read --beans file: {path}", file=sys.stderr)
            return
        try:
            beans = _actuator_beans(data)
        except (AttributeError, TypeError) as error:
            print(f"  ! unexpected --beans file format: {error}", file=sys.stderr)
            return
        for bean_name, bean in beans.items():
            bean_type = bean_type_fqcn(bean.get("type"))
            if bean_type in self._index:
                self.names[bean_name] = bean_type
        for bean in beans.values():
            bean_type = bean_type_fqcn(bean.get("type"))
            if bean_type in self._index:
                self.dependencies[bean_type] = {
                    bean_type_fqcn(beans[dependency].get("type"))
                    for dependency in bean.get("dependencies", [])
                    if dependency in beans
                }
        print(f"Read {len(beans)} beans from {path}")

    def register_bean_methods(self) -> None:
        """Beans made by ``@Bean`` methods: named after the method (or ``@Bean(name)``), typed by what they create."""
        for project_class in self._index.classes.values():
            for method in project_class.methods:
                if "Bean" not in method.annotation_names:
                    continue
                created = self._created_type(
                    method.record["created_types"], method.record["return_type"], project_class
                )
                if not created:
                    continue
                bean_args = dict((name, args) for name, args in method.annotations).get("Bean", "")
                self.names[first_string_argument(bean_args, ("name", "value")) or method.name] = created
                if "Primary" in method.annotation_names:
                    self.primary.add(created)
                self.created_by.setdefault(created, []).append(method.id)

    def _created_type(self, created_types: List[str], return_type: str, context: ProjectClass) -> Optional[str]:
        """Class a @Bean method produces: its first ``new X(...)`` of a project class, else its return type."""
        for type_name in created_types:
            resolved = self._index.resolve(type_name, context)
            if resolved:
                return resolved
        return self._index.resolve(return_type, context)

    def names_of(self) -> Dict[str, List[str]]:
        """fqcn -> its bean names."""
        names: Dict[str, List[str]] = {}
        for bean_name, fqcn in self.names.items():
            names.setdefault(fqcn, []).append(bean_name)
        return names

    def pick_implementations(self, interface: str, caller: str, receiver: Optional[str]) -> Tuple[List[str], bool]:
        """Which implementations of ``interface`` a call from ``caller`` through field ``receiver`` reaches.

        Decided by, in order: @Qualifier / @Resource / @Named on the field, a bean named like the field,
        Actuator dependencies, @Primary. Returns (implementations, is_guess); when undecided, up to six
        implementations with is_guess=True.
        """
        implementations = self._index.implementations.get(interface, [])
        if len(implementations) <= 1:
            return implementations, False
        field_record = self._index.find_field(caller, receiver) if receiver else None
        if field_record:
            annotation_args = field_record["annotation_args"]
            qualifier = next(
                (annotation_args[name] for name in QUALIFIER_ANNOTATIONS if annotation_args.get(name)), None
            )
            qualifier_name = first_string_argument(qualifier, ("value", "name")) if qualifier else None
            for bean_name in (qualifier_name, field_record["name"]):
                if bean_name and self.names.get(bean_name) in implementations:
                    return [self.names[bean_name]], False
        injected = self.dependencies.get(caller)
        if injected:
            matching = [fqcn for fqcn in implementations if fqcn in injected]
            if len(matching) == 1:
                return matching, False
        primary = [fqcn for fqcn in implementations if fqcn in self.primary]
        if len(primary) == 1:
            return primary, False
        return implementations[:MAX_POSSIBLE_IMPLEMENTATIONS], True


def _actuator_beans(data: object) -> Dict[str, Dict[str, Any]]:
    beans: Dict[str, Dict[str, Any]] = {}
    contexts = data.get("contexts", {}) if isinstance(data, dict) else {}
    for context in contexts.values():
        beans.update(context.get("beans", {}))
    return beans


def bean_type_fqcn(bean_type: Optional[str]) -> str:
    """The fqcn of a bean type as the scanner writes it.

    Drops the CGLIB proxy suffix (``Foo$$SpringCGLIB$$0`` -> ``Foo``) and writes a nested class the Java
    source way (``Config$Clock`` -> ``Config.Clock``), since the JVM separates nested classes with ``$``.
    """
    return CGLIB_SUFFIX.sub("", bean_type or "").replace("$", ".")


def collect_effective_annotations(index: ClassIndex) -> None:
    """Annotations that apply to each method: its own, plus proxy annotations of its class (non-private methods)."""
    for project_class in index.classes.values():
        class_proxy_annotations = project_class.annotation_names & PROXY_ANNOTATIONS
        for method in project_class.methods:
            annotations = set(method.annotation_names)
            if "private" not in method.modifiers and not method.is_constructor:
                annotations |= class_proxy_annotations
            method.effective_annotations = annotations

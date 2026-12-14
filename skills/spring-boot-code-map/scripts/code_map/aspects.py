"""Which methods each AOP advice (@Around, @Before, ...) wraps, by evaluating its pointcut statically.

Supported pointcut designators: ``execution``, ``within``, ``@annotation``, ``@within``, ``@target``,
``bean`` and references to ``@Pointcut`` methods, combined with ``&&`` / ``||`` / ``and`` / ``or``.
Designators that need runtime information (``args``, ``this``, ``target``, negation) cannot narrow
the match and are ignored inside ``&&``; an expression made only of them matches nothing.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

from .class_index import ClassIndex
from .java_source import find_closing_bracket, first_string_argument, simple_type_name

ADVICE_ANNOTATIONS = ("Around", "Before", "After", "AfterReturning", "AfterThrowing")
# Layers whose classes are Spring beans and can therefore be advised.
BEAN_LAYERS = {
    "controller",
    "service",
    "repository",
    "component",
    "client",
    "listener",
    "scheduler",
    "security",
    "errorhandler",
    "mapper",
}
MAX_POINTCUT_NESTING = 8
DESIGNATOR = re.compile(r"(execution|within|@annotation|@within|@target|bean|args|this|target|@args)\s*\((.*)\)$", re.S)
POINTCUT_REFERENCE = re.compile(r"([\w.$]+)\s*\(.*\)$", re.S)
METHOD_PATTERN = re.compile(r"(.*?)([\w.*$+]+)\s*\((.*)\)\s*(?:throws.*)?$", re.S)
PARAMETER_NAME = re.compile(r"[a-z_$][\w$]*")
RUNTIME_DESIGNATORS = ("args", "this", "target", "@args")


class AdviceTarget(NamedTuple):
    """A method an aspect could wrap: a public-or-package, non-static method of a Spring bean."""

    method_id: str
    class_fqcn: str
    type_names: List[str]  # the class, its project superclasses and their interfaces
    method_name: str
    method_annotations: Set[str]
    class_annotations: Set[str]
    bean_names: List[str]
    modifiers: List[str]


class Advice(NamedTuple):
    method_id: str
    kind: str  # Around, Before, ...
    pointcut: str
    aspect_fqcn: str
    parameter_types: Dict[str, str]


class Pointcut(NamedTuple):
    expression: str
    aspect_fqcn: str


def glob_pattern(pattern: str) -> re.Pattern[str]:
    """Shell-style ``*`` pattern -> regex over the whole text."""
    return re.compile("^" + re.escape(pattern).replace(r"\*", ".*") + "$")


def type_pattern(pattern: str) -> re.Pattern[str]:
    """AspectJ type pattern -> regex over a fully qualified (or simple) class name.

    ``*`` matches one name segment, ``..`` any number of packages; a trailing ``+`` (subtypes) is ignored.
    """
    pattern = pattern.strip().rstrip("+")
    if pattern in ("*", "..*", "*..*"):
        return re.compile(r".*")
    regex = re.escape(pattern).replace(r"\.\.", "\x00").replace(r"\*", "[^.]*").replace("\x00", r"(?:\.[^.]+)*\.")
    return re.compile("^" + regex + "$")


def type_or_below_pattern(pattern: str) -> re.Pattern[str]:
    """``com.acme`` written as ``com.acme..`` before a method name: that type or package, or anything below it.

    AspectJ reads ``execution(* com.acme..*(..))`` as every method of every type in ``com.acme`` and its
    sub-packages, so ``..`` right before the method name works like ``..*`` on the type.
    """
    regex = type_pattern(pattern).pattern
    if not regex.endswith("$"):
        return re.compile(r".*")
    return re.compile(regex[:-1] + r"(?:\..+)?$")


def split_operators(expression: str, operators: Tuple[str, ...]) -> List[str]:
    """Split a pointcut expression on operators that are outside parentheses."""
    parts: List[str] = []
    depth = 0
    current = ""
    index = 0
    while index < len(expression):
        char = expression[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        operator = (
            next((candidate for candidate in operators if expression.startswith(candidate, index)), None)
            if depth == 0
            else None
        )
        if operator:
            parts.append(current)
            current = ""
            index += len(operator)
            continue
        current += char
        index += 1
    parts.append(current)
    return [part.strip() for part in parts if part.strip()]


def find_advice_targets(
    index: ClassIndex, bean_names: Dict[str, List[str]], bean_classes: Set[str]
) -> List[AdviceTarget]:
    """Every method an aspect could wrap: the non-private, non-static methods of Spring beans, not constructors."""
    targets = []
    for fqcn, project_class in index.classes.items():
        if project_class.layer not in BEAN_LAYERS and fqcn not in bean_classes:
            continue
        type_names = index.superclass_chain(fqcn)
        type_names += [interface for name in type_names if name in index for interface in index[name].interfaces]
        for method in project_class.methods:
            if method.is_constructor or "private" in method.modifiers or "static" in method.modifiers:
                continue
            targets.append(
                AdviceTarget(
                    method.id,
                    fqcn,
                    type_names,
                    method.name,
                    method.effective_annotations,
                    project_class.annotation_names,
                    bean_names.get(fqcn, []),
                    method.modifiers,
                )
            )
    return targets


def find_aspects(index: ClassIndex) -> Tuple[Dict[str, Pointcut], List[Advice]]:
    """Named @Pointcut methods (by name, Class.name and fqcn.name) and every advice method."""
    pointcuts: Dict[str, Pointcut] = {}
    advice: List[Advice] = []
    for fqcn, project_class in index.classes.items():
        if "Aspect" not in project_class.annotation_names:
            continue
        for method in project_class.methods:
            for name, args in method.annotations:
                expression = first_string_argument(args, ("value", "pointcut"))
                if not expression:
                    continue
                if name == "Pointcut":
                    for key in (method.name, project_class.simple_name + "." + method.name, fqcn + "." + method.name):
                        pointcuts[key] = Pointcut(expression, fqcn)
                if name in ADVICE_ANNOTATIONS:
                    advice.append(Advice(method.id, name, expression, fqcn, method.parameter_types))
    return pointcuts, advice


class PointcutMatcher:
    """Evaluates pointcut expressions against the advice targets."""

    def __init__(self, targets: List[AdviceTarget], pointcuts: Dict[str, Pointcut]) -> None:
        self._targets = targets
        self._pointcuts = pointcuts
        # Targets of one class share its type names, so execution() checks the types once per class.
        # Each type name is kept with its simple name, as patterns may match either.
        by_class: Dict[str, List[AdviceTarget]] = {}
        for target in targets:
            by_class.setdefault(target.class_fqcn, []).append(target)
        self._targets_by_class = [
            ([(name, name.rsplit(".", 1)[-1]) for name in class_targets[0].type_names], class_targets)
            for class_targets in by_class.values()
        ]

    def matches(
        self, expression: str, aspect_fqcn: str, parameter_types: Dict[str, str], depth: int = 0
    ) -> Optional[Set[str]]:
        """Ids of the methods the expression matches, or None when it cannot restrict anything statically."""
        expression = expression.strip()
        if depth > MAX_POINTCUT_NESTING or not expression:
            return None
        while expression.startswith("(") and find_closing_bracket(expression, 0) == len(expression) - 1:
            expression = expression[1:-1].strip()
        alternatives = split_operators(expression, ("||", " or "))
        if len(alternatives) > 1:
            results = [self.matches(part, aspect_fqcn, parameter_types, depth + 1) for part in alternatives]
            if any(result is None for result in results):
                return None
            return set().union(*(result for result in results if result is not None))
        conditions = split_operators(expression, ("&&", " and "))
        if len(conditions) > 1:
            known = [
                result
                for result in (self.matches(part, aspect_fqcn, parameter_types, depth + 1) for part in conditions)
                if result is not None
            ]
            return set.intersection(*known) if known else None
        if expression.startswith("!"):
            return None
        designator = DESIGNATOR.match(expression)
        if not designator:
            return self._named_pointcut(expression, aspect_fqcn, parameter_types, depth)
        return self._designator(designator.group(1), designator.group(2).strip(), parameter_types)

    def _named_pointcut(
        self, expression: str, aspect_fqcn: str, parameter_types: Dict[str, str], depth: int
    ) -> Optional[Set[str]]:
        reference = POINTCUT_REFERENCE.match(expression)
        if not reference:
            return None
        name = reference.group(1)
        pointcut = (
            self._pointcuts.get(aspect_fqcn + "." + name)
            or self._pointcuts.get(name)
            or self._pointcuts.get(name.split(".")[-1])
        )
        if not pointcut:
            return None
        return self.matches(pointcut.expression, pointcut.aspect_fqcn, parameter_types, depth + 1)

    def _designator(self, kind: str, inner: str, parameter_types: Dict[str, str]) -> Optional[Set[str]]:
        if kind in RUNTIME_DESIGNATORS:
            return None
        if kind in ("@annotation", "@within", "@target"):
            annotation = inner
            if PARAMETER_NAME.fullmatch(annotation) and annotation in parameter_types:
                annotation = parameter_types[annotation]  # @annotation(tracked) bound to a Tracked parameter
            annotation = simple_type_name(annotation)
            if kind == "@annotation":
                return {target.method_id for target in self._targets if annotation in target.method_annotations}
            return {target.method_id for target in self._targets if annotation in target.class_annotations}
        if kind == "bean":
            pattern = glob_pattern(inner)
            return {
                target.method_id for target in self._targets if any(pattern.match(name) for name in target.bean_names)
            }
        if kind == "within":
            pattern = type_pattern(inner)
            return {
                target.method_id
                for target in self._targets
                if pattern.match(target.class_fqcn) or pattern.match(target.class_fqcn.split(".")[-1])
            }
        return self._execution(inner)

    def _execution(self, inner: str) -> Optional[Set[str]]:
        """``execution([modifiers] return-type [declaring-type.]method(params))``."""
        method_pattern = METHOD_PATTERN.match(inner)
        if not method_pattern:
            return None
        prefix_words = method_pattern.group(1).split()
        # execution(@Audited * *(..)) only matches methods carrying that annotation.
        required_annotations = {simple_type_name(word[1:]) for word in prefix_words if word.startswith("@")}
        declaring = method_pattern.group(2)
        if "." in declaring:
            type_part, name_part = declaring.rsplit(".", 1)
        else:
            type_part, name_part = "*", declaring
        # In "com.acme..*(..)" the ".." stands right before the method name.
        below = type_part.endswith(".")
        type_regex = type_or_below_pattern(type_part[:-1]) if below else type_pattern(type_part)
        name_regex = glob_pattern(name_part)
        public_only = "public" in prefix_words

        name_matches: Dict[str, bool] = {}  # many methods share a name: match each name once
        matched: Set[str] = set()
        for type_names, class_targets in self._targets_by_class:
            if not any(type_regex.match(name) or type_regex.match(simple) for name, simple in type_names):
                continue
            for target in class_targets:
                name_matched = name_matches.get(target.method_name)
                if name_matched is None:
                    name_matched = name_matches[target.method_name] = name_regex.match(target.method_name) is not None
                if not name_matched or not required_annotations <= target.method_annotations:
                    continue
                if not public_only or "public" in target.modifiers or "default" in target.modifiers:
                    matched.add(target.method_id)
        return matched


def apply_aspects(
    index: ClassIndex, bean_names: Dict[str, List[str]], bean_classes: Set[str], methods: Dict[str, Dict[str, Any]]
) -> Tuple[int, int, int]:
    """Mark advice and advised methods in the output.

    Sets ``advises`` / ``advisesSample`` / ``adviceKind`` on advice methods and ``advisedBy`` on the
    methods they wrap. Calls to an advised method on the caller's own object (``save()``, ``this.save()``,
    ``super.save()``, also of an inherited method) get ``selfCall: aspect``, because those bypass the proxy.
    Returns (advice count, advised method count, links).
    """
    pointcuts, advice_list = find_aspects(index)
    matcher = PointcutMatcher(find_advice_targets(index, bean_names, bean_classes), pointcuts)
    advised_by: Dict[str, List[str]] = {}
    links = 0
    for advice in advice_list:
        matched = matcher.matches(advice.pointcut, advice.aspect_fqcn, advice.parameter_types)
        if not matched:
            continue
        matched.discard(advice.method_id)
        methods[advice.method_id]["advises"] = len(matched)
        methods[advice.method_id]["advisesSample"] = sorted(matched)[:200]
        methods[advice.method_id]["adviceKind"] = advice.kind
        for method_id in matched:
            advised_by.setdefault(method_id, []).append(advice.method_id)
            links += 1
    for method_id, advice_ids in advised_by.items():
        if method_id in methods:
            methods[method_id]["advisedBy"] = advice_ids
    for project_class in index.classes.values():
        for project_method in project_class.methods:
            for call in methods[project_method.id]["calls"]:
                if call["to"] in advised_by and call["to"] in project_method.own_object_calls:
                    call["selfCall"] = sorted(set(call.get("selfCall", [])) | {"aspect"})
    return len(advice_list), len(advised_by), links

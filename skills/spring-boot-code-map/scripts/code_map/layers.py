"""Decide each class's architectural layer (controller, service, repository, ...) from annotations and names."""

from __future__ import annotations

import re
from typing import Callable, Iterable, List, Optional, Set, Tuple

from .class_index import ClassIndex
from .model import ProjectClass

MESSAGE_LISTENER_ANNOTATIONS = {"KafkaListener", "JmsListener", "RabbitListener", "SqsListener", "StreamListener"}
ENTITY_ANNOTATIONS = {"Entity", "Table", "Document", "MappedSuperclass", "Embeddable"}
CONFIG_ANNOTATIONS = {"Configuration", "EnableWebSecurity", "ConfigurationProperties"}
LOMBOK_DATA_ANNOTATIONS = {"Data", "Value", "Builder", "Getter", "Setter", "AllArgsConstructor", "NoArgsConstructor"}
MODEL_PACKAGE_NAMES = {
    "model",
    "models",
    "entity",
    "entities",
    "domain",
    "dto",
    "dtos",
    "vo",
    "po",
    "bo",
    "bean",
    "beans",
    "pojo",
    "param",
    "params",
    "request",
    "response",
    "payload",
    "form",
    "query",
    "result",
}
ACCESSOR_OR_VALUE_METHOD = re.compile(
    r"^(get|set|is|has)[A-Z_]|^(equals|hashCode|toString|canEqual|builder|of|from|valueOf|values|clone)$"
)
# An interface in one of these layers takes the layer of its implementation instead.
VAGUE_INTERFACE_LAYERS = ("other", "model", "util", "component")
# A nested class in one of these layers takes the layer of its outer class instead.
VAGUE_NESTED_LAYERS = ("other", "util", "component")


class _Facts:
    """What the layer rules look at for one class."""

    def __init__(self, project_class: ProjectClass, method_annotations: Set[str]) -> None:
        record = project_class.record
        self.annotations = project_class.annotation_names
        self.method_annotations = method_annotations
        self.name = project_class.simple_name
        self.kind = project_class.kind
        self.supertypes = " ".join([record["extends"] or ""] + record["implements"])
        self.uses_mapstruct = any(imported.startswith("org.mapstruct") for imported in project_class.imports)
        self.package_tail = project_class.package.split(".")[-1].lower() if project_class.package else ""
        self.method_names = [method.name for method in project_class.methods if not method.is_constructor]
        self.has_fields = bool(project_class.fields)

    def name_ends_with(self, pattern: str) -> bool:
        return re.search("(" + pattern + ")$", self.name) is not None

    def extends_or_implements(self, pattern: str) -> bool:
        return re.search(pattern, self.supertypes) is not None


def _is_repository(facts: _Facts) -> bool:
    return bool(
        "Repository" in facts.annotations
        or facts.extends_or_implements(r"\b\w*(Repository|JpaSpecificationExecutor|BaseMapper|IService)\b")
        or (facts.kind == "interface" and facts.name_ends_with("Repository|Repo|Dao|DAO"))
        or (
            facts.kind == "interface"
            and not facts.uses_mapstruct
            and ("Mapper" in facts.annotations or facts.name_ends_with("Mapper"))
        )
        or (facts.kind == "class" and facts.name_ends_with("Dao|DAO|DaoImpl|RepositoryImpl"))
    )


def _is_listener(facts: _Facts) -> bool:
    return bool(facts.method_annotations & MESSAGE_LISTENER_ANNOTATIONS) or facts.name_ends_with("Listener|Consumer")


def _is_scheduler(facts: _Facts) -> bool:
    if "Service" in facts.annotations:
        return False
    return "Scheduled" in facts.method_annotations or facts.name_ends_with("Job|Scheduler|Task")


def _is_web_filter(facts: _Facts) -> bool:
    return facts.name_ends_with("Filter|Interceptor") or facts.extends_or_implements(
        r"\b(OncePerRequestFilter|Filter|HandlerInterceptor)\b"
    )


def _is_data_class(facts: _Facts) -> bool:
    if facts.kind in ("enum", "record") or facts.annotations & LOMBOK_DATA_ANNOTATIONS:
        return True
    if facts.name_ends_with("Dto|DTO|Request|Response|Event|Command|Payload|Model|Vo|VO|Form"):
        return True
    if facts.package_tail in MODEL_PACKAGE_NAMES:
        return True
    only_accessors = all(ACCESSOR_OR_VALUE_METHOD.match(name) for name in facts.method_names)
    return facts.kind == "class" and (facts.has_fields or bool(facts.method_names)) and only_accessors


# Checked in order; the first rule that matches decides the layer.
LAYER_RULES: List[Tuple[str, Callable[[_Facts], bool]]] = [
    ("app", lambda facts: "SpringBootApplication" in facts.annotations),
    ("errorhandler", lambda facts: bool(facts.annotations & {"RestControllerAdvice", "ControllerAdvice"})),
    ("aspect", lambda facts: "Aspect" in facts.annotations),
    ("controller", lambda facts: bool(facts.annotations & {"RestController", "Controller"})),
    ("client", lambda facts: bool(facts.annotations & {"FeignClient", "HttpExchange"})),
    ("repository", _is_repository),
    ("entity", lambda facts: bool(facts.annotations & ENTITY_ANNOTATIONS)),
    ("config", lambda facts: bool(facts.annotations & CONFIG_ANNOTATIONS)),
    ("listener", _is_listener),
    ("scheduler", _is_scheduler),
    ("security", _is_web_filter),
    (
        "service",
        lambda facts: "Service" in facts.annotations or facts.name_ends_with("Service|ServiceImpl|Facade|Manager"),
    ),
    ("client", lambda facts: facts.name_ends_with("Client|Gateway|Adapter|Connector|Proxy|Publisher|Producer|Sender")),
    (
        "mapper",
        lambda facts: facts.name_ends_with("Mapper|Converter|Assembler|Transformer") or "Mapper" in facts.annotations,
    ),
    (
        "exception",
        lambda facts: (
            facts.name_ends_with("Exception|Error") or facts.extends_or_implements(r"(Exception|Throwable)\b")
        ),
    ),
    ("component", lambda facts: bool(facts.annotations & {"Component", "Named"})),
    ("model", _is_data_class),
    ("component", lambda facts: facts.name_ends_with("Validator")),
    ("util", lambda facts: facts.name_ends_with("Util|Utils|Helper|Constants")),
    ("util", lambda facts: facts.kind == "annotation"),
]


def classify(project_class: ProjectClass, method_annotations: Set[str]) -> str:
    """The layer of one class judged on its own; ``method_annotations`` is every annotation on its methods."""
    facts = _Facts(project_class, method_annotations)
    for layer, rule in LAYER_RULES:
        if rule(facts):
            return layer
    return "other"


def assign_layers(index: ClassIndex) -> None:
    """Set ``layer`` on every class.

    After each class is classified on its own, interfaces with a vague layer take the layer of their
    first implementation, and vague nested classes follow their outer class (a nested class of an
    entity or model is a model).
    """
    for project_class in index.classes.values():
        method_annotations: Set[str] = set()
        for method in project_class.methods:
            method_annotations |= method.annotation_names
        project_class.layer = classify(project_class, method_annotations)
    for fqcn, project_class in index.classes.items():
        implementations = index.implementations.get(fqcn, [])
        if project_class.kind == "interface" and project_class.layer in VAGUE_INTERFACE_LAYERS and implementations:
            project_class.layer = index[implementations[0]].layer
    for project_class in index.classes.values():
        outer = _outer_class(index, project_class)
        if outer is not None and project_class.layer in VAGUE_NESTED_LAYERS:
            project_class.layer = "model" if outer.layer in ("model", "entity") else outer.layer


def _outer_class(index: ClassIndex, project_class: ProjectClass) -> Optional[ProjectClass]:
    outer = project_class.outer_class_fqcn
    return index.get(outer) if outer else None


def promote_bean_classes(index: ClassIndex, bean_classes: Iterable[str]) -> None:
    """Classes Spring creates through ``@Bean`` methods are Spring components, even without an annotation."""
    for fqcn in bean_classes:
        if index[fqcn].layer in ("other", "util", "model"):
            index[fqcn].layer = "component"

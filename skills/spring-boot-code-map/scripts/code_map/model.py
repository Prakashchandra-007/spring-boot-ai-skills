"""The project-wide view of a class or method: the parsed record plus what is learned from the whole project."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from .java_source import Annotation, simple_type_name
from .records import ClassRecord, FieldRecord, MethodRecord


@dataclass
class ProjectMethod:
    """A method or constructor, with its id and (after call resolution) its outgoing calls."""

    record: MethodRecord
    owner: str  # fqcn of the declaring class
    id: str = ""  # "com.acme.OrderService#place(Long,List)"
    effective_annotations: Set[str] = field(default_factory=set)  # own + proxy annotations inherited from the class
    calls: List[Dict[str, Any]] = field(default_factory=list)  # resolved edges, as written to data.json
    external_calls: List[Dict[str, Any]] = field(default_factory=list)  # Kafka, HTTP, SQL ... as written to data.json

    @property
    def name(self) -> str:
        return self.record["name"]

    @property
    def is_constructor(self) -> bool:
        return self.record["is_constructor"]

    @property
    def modifiers(self) -> List[str]:
        return self.record["modifiers"]

    @property
    def annotations(self) -> List[Annotation]:
        return self.record["annotations"]

    @property
    def annotation_names(self) -> Set[str]:
        return {name for name, _ in self.record["annotations"]}

    @property
    def parameter_types(self) -> Dict[str, str]:
        """Parameter name -> declared type."""
        return {parameter["name"]: parameter["type"] for parameter in self.record["params"]}

    def signature_id(self) -> str:
        """Id built from the owner, name and simple parameter types."""
        types = ",".join(simple_type_name(parameter["type"]) for parameter in self.record["params"])
        return f"{self.owner}#{self.record['name']}({types})"


@dataclass
class ProjectClass:
    """A class / interface / enum / record, with the project-wide facts the scanner derives for it."""

    record: ClassRecord
    build_module: str  # "." or the Maven/Gradle sub-project folder ("orders-service")
    superclass: Optional[str] = None  # resolved fqcn, when the superclass is part of the project
    interfaces: List[str] = field(default_factory=list)  # resolved fqcns of project interfaces
    layer: str = "other"
    module: str = ""
    methods: List[ProjectMethod] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.methods = [ProjectMethod(method, self.fqcn) for method in self.record["methods"]]

    @property
    def fqcn(self) -> str:
        return self.record["fqcn"]

    @property
    def name(self) -> str:
        return self.record["name"]

    @property
    def simple_name(self) -> str:
        return self.record["simple_name"]

    @property
    def kind(self) -> str:
        return self.record["kind"]

    @property
    def package(self) -> str:
        return self.record["package"]

    @property
    def imports(self) -> List[str]:
        return self.record["imports"]

    @property
    def fields(self) -> List[FieldRecord]:
        return self.record["fields"]

    @property
    def annotations(self) -> List[Annotation]:
        return self.record["annotations"]

    @property
    def annotation_names(self) -> Set[str]:
        return {name for name, _ in self.record["annotations"]}

    def annotation_args(self, annotation_name: str) -> Optional[str]:
        """Arguments of the last annotation with this name, or None when it is absent."""
        found = None
        for name, args in self.record["annotations"]:
            if name == annotation_name:
                found = args
        return found

    @property
    def outer_class_fqcn(self) -> Optional[str]:
        """fqcn of the enclosing class for a nested class, else None."""
        outer = self.record["outer_class"]
        if not outer:
            return None
        return (self.package + "." if self.package else "") + outer

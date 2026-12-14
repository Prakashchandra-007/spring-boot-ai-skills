"""Shapes of the per-file parse results.

These are plain dictionaries (``TypedDict``) because they are stored as-is in ``.project-map/cache.json``
and reloaded on the next scan. Anything derived from the whole project (layers, modules, resolved
calls) lives on the classes in ``model.py`` instead.
"""

from __future__ import annotations

from typing import Dict, List, Optional, TypedDict

from .java_source import Annotation


class ParameterRecord(TypedDict):
    type: str
    name: str


class ChainStep(TypedDict):
    """One call in a chain such as ``orders.find(id).total()``: here ``find`` with 1 argument."""

    method: str
    arg_count: int


class RawCall(TypedDict, total=False):
    """A call or method reference found in a method body, before it is resolved to a target."""

    receiver: Optional[str]  # "orders" in orders.save(x); None for a bare call like save(x)
    method: str
    arg_count: int  # -1 for a method reference (Type::method), whose arguments are unknown
    line: int
    first_string: Optional[str]  # the first argument when it is a string literal
    args: List[str]  # argument source text (max 4); only for calls with a receiver
    # For a call on the result of other calls, those calls in order: total() in orders.find(id).total()
    # has receiver "orders" and via [find]. The receiver is None when the chain starts with a bare call.
    via: List[ChainStep]


class FieldRecord(TypedDict):
    type: str
    name: str
    annotations: List[str]
    annotation_args: Dict[str, str]
    constant_value: Optional[str]  # the literal for String X = "..."
    is_static: bool


class MethodRecord(TypedDict, total=False):
    name: str  # "<init>" for constructors
    is_constructor: bool
    return_type: str
    params: List[ParameterRecord]
    modifiers: List[str]
    annotations: List[Annotation]
    doc: str
    line: int
    end_line: int
    is_abstract: bool
    hash: str
    calls: List[RawCall]
    local_types: Dict[str, str]  # local variable name -> declared type
    created_types: List[str]  # types instantiated with "new", in order of first appearance (max 20)
    snippet: str


class ClassRecord(TypedDict):
    name: str  # nested classes include their outer class: "Outer.Inner"
    simple_name: str
    kind: str  # class | interface | enum | record | annotation
    package: str
    fqcn: str
    outer_class: Optional[str]
    annotations: List[Annotation]
    extends: Optional[str]
    implements: List[str]
    line: int
    file: str
    doc: str
    fields: List[FieldRecord]
    methods: List[MethodRecord]
    imports: List[str]
    hash: str


class FileRecord(TypedDict):
    package: str
    imports: List[str]
    classes: List[ClassRecord]

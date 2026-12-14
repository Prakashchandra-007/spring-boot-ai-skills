"""Resolve every raw call found in a method body to the project method it reaches, or to an outside system.

For ``orderRepository.save(order)`` the receiver's type is looked up (local variable, parameter, then
field), resolved to a project class, and the method found on it or its supertypes. Calls on an
interface are routed to the implementation Spring would inject (see ``BeanRegistry.pick_implementations``).
Calls on well-known Spring clients (KafkaTemplate, RestTemplate, JdbcTemplate, ...) become "external"
calls with their topic / URL / SQL when it can be read statically.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .class_index import ClassIndex
from .java_source import simple_type_name
from .model import ProjectClass, ProjectMethod
from .records import RawCall
from .spring_wiring import PROXY_ANNOTATIONS, BeanRegistry, ValueResolver

# Spring / JDK client types whose calls leave the application, and the kind of system they reach.
OUTSIDE_SYSTEM_CLIENTS = {
    "KafkaTemplate": "kafka",
    "RestTemplate": "http",
    "WebClient": "http",
    "RestClient": "http",
    "JdbcTemplate": "sql",
    "NamedParameterJdbcTemplate": "sql",
    "JmsTemplate": "jms",
    "RabbitTemplate": "rabbit",
    "AmqpTemplate": "rabbit",
    "MongoTemplate": "mongo",
    "RedisTemplate": "redis",
    "StringRedisTemplate": "redis",
    "ApplicationEventPublisher": "event",
    "ApplicationContext": "event",
    "EntityManager": "sql",
    "StreamBridge": "stream",
    "JavaMailSender": "mail",
    "S3Client": "aws",
    "AmazonS3": "aws",
    "SqsTemplate": "aws",
    "SnsTemplate": "aws",
    "ElasticsearchOperations": "search",
    "HttpClient": "http",
    "OkHttpClient": "http",
    "CloseableHttpClient": "http",
}
OBJECT_METHODS = ("toString", "hashCode", "equals")
DESTINATION_FIRST_KINDS = ("kafka", "jms", "stream", "aws")  # send(destination, ...)
PRODUCER_RECORD = re.compile(r"new\s+ProducerRecord\s*(?:<[^>]*>)?\s*\(\s*([^,]+)")
NEW_OBJECT = re.compile(r"new\s+([A-Z][\w$.]*)")
VARIABLE_NAME = re.compile(r"[a-z_$][\w$]*")


class _Caller:
    """The method whose calls are being resolved, with the variable types visible in it."""

    def __init__(self, project_class: ProjectClass, method: ProjectMethod, field_types: Dict[str, str]) -> None:
        self.project_class = project_class
        self.method = method
        self.field_types = field_types
        self.parameter_types = method.parameter_types

    def type_of_variable(self, name: str) -> Optional[str]:
        """Declared type of a local variable, parameter or field visible in the method."""
        return (
            self.method.record["local_types"].get(name) or self.parameter_types.get(name) or self.field_types.get(name)
        )


class CallGraphBuilder:
    """Fills ``calls`` and ``external_calls`` on every project method."""

    def __init__(self, index: ClassIndex, beans: BeanRegistry, values: ValueResolver) -> None:
        self._index = index
        self._beans = beans
        self._values = values
        # Ids of inherited Spring Data methods (save, findById, ...) that exist only as calls.
        self.builtin_repository_methods: Dict[str, Dict[str, Any]] = {}
        self._methods_by_id = {
            method.id: method for project_class in index.classes.values() for method in project_class.methods
        }

    def build(self) -> None:
        for project_class in self._index.classes.values():
            field_types = self._index.visible_field_types(project_class.fqcn)
            for method in project_class.methods:
                self._resolve_method(_Caller(project_class, method, field_types))

    def _resolve_method(self, caller: _Caller) -> None:
        edges: List[Dict[str, Any]] = []
        external: List[Dict[str, Any]] = []
        already_linked: Set[str] = set()
        for call in caller.method.record["calls"]:
            if "via" in call:
                # The result of another call: only followed into project classes, never shown as an
                # outside-system call (webClient.get().uri(...) is one HTTP call, not three).
                chain_class = self._chain_result_class(call, caller)
                if chain_class:
                    edges.extend(self._edges_to_project_method(call, chain_class, caller, already_linked))
                continue
            target_class, receiver_type = self._receiver_class(call, caller)
            if target_class:
                edges.extend(self._edges_to_project_method(call, target_class, caller, already_linked))
                continue
            outside = self._outside_system_call(call, receiver_type, caller)
            if outside is not None:
                external.append(outside)
        caller.method.calls = edges
        caller.method.external_calls = external

    def _receiver_class(self, call: RawCall, caller: _Caller) -> Tuple[Optional[str], Optional[str]]:
        """(project class the call goes to, declared receiver type) - either may be None."""
        receiver = call["receiver"]
        if receiver is None or receiver == "this":
            return caller.project_class.fqcn, None
        if receiver == "super":
            return caller.project_class.superclass, None
        receiver_type = caller.type_of_variable(receiver)
        if receiver_type is None and receiver[:1].isupper():
            receiver_type = receiver  # a static call such as OrderLine.of(...)
        if receiver_type:
            return self._index.resolve(receiver_type, caller.project_class), receiver_type
        return None, receiver_type

    def _chain_result_class(self, call: RawCall, caller: _Caller) -> Optional[str]:
        """Project class returned by the calls in ``call["via"]``, followed from the receiver; None if unknown."""
        current_class, _ = self._receiver_class(call, caller)
        for position, step in enumerate(call["via"]):
            method_id = self._index.find_method(current_class, step["method"], step["arg_count"])
            if method_id is None and position == 0 and call["receiver"] is None:
                # A chain that starts with a bare call in a nested class may call a method of the outer class.
                outer_class = caller.project_class.outer_class_fqcn
                method_id = self._index.find_method(outer_class, step["method"], step["arg_count"])
            method = self._methods_by_id.get(method_id) if method_id else None
            if method is None:
                return None
            current_class = self._index.resolve(method.record["return_type"], self._index.get(method.owner))
        return current_class

    def _effective_annotations(self, method_id: str) -> Set[str]:
        method = self._methods_by_id.get(method_id)
        return method.effective_annotations if method else set()

    def _edges_to_project_method(
        self, call: RawCall, target_class: str, caller: _Caller, already_linked: Set[str]
    ) -> List[Dict[str, Any]]:
        receiver = call["receiver"]
        on_call_result = "via" in call  # the object is whatever the earlier calls returned
        is_bare_call = receiver is None and not on_call_result
        on_own_object = receiver in (None, "this", "super") and not on_call_result
        receiver_field = None if on_call_result or receiver in (None, "this", "super") else receiver
        target = self._index.find_method(target_class, call["method"], call["arg_count"])
        if target is None and is_bare_call and caller.project_class.outer_class_fqcn:
            target = self._index.find_method(caller.project_class.outer_class_fqcn, call["method"], call["arg_count"])
        if target is None and self._index[target_class].layer == "repository" and (receiver_field or on_call_result):
            target = self._builtin_repository_method(target_class, call["method"])
        if target is None:
            return []
        targets = self._route_to_implementations(target, target_class, call, caller, receiver_field)
        # Methods of the class and of its superclasses run on the same object, so calling them bypasses the proxy.
        own_object = self._index.superclass_chain(caller.project_class.fqcn) if on_own_object else []
        edges = []
        for target_id, flags in targets:
            if target_id == caller.method.id and not is_bare_call:
                continue  # obj.sameMethod() on another instance is not followed as recursion
            if target_id in already_linked:
                continue
            already_linked.add(target_id)
            edge: Dict[str, Any] = {"to": target_id, "line": call["line"]}
            edge.update(flags)
            if target_id.split("#")[0] in own_object:
                caller.method.own_object_calls.add(target_id)
                bypassed = sorted(self._effective_annotations(target_id) & PROXY_ANNOTATIONS)
                if bypassed:
                    edge["selfCall"] = bypassed  # same-class call: @Transactional & co. do not apply
            edges.append(edge)
        return edges

    def _builtin_repository_method(self, repository: str, name: str) -> str:
        method_id = f"{repository}#{name}(*)"
        self.builtin_repository_methods.setdefault(method_id, {"cls": repository, "name": name})
        return method_id

    def _route_to_implementations(
        self, target: str, target_class: str, call: RawCall, caller: _Caller, receiver_field: Optional[str]
    ) -> List[Tuple[str, Dict[str, Any]]]:
        """For a call on an interface, the implementation method(s) it reaches; else just ``target``."""
        interface = self._index.get(target_class)
        if not (interface and interface.kind == "interface" and self._index.implementations.get(target_class)):
            return [(target, {})]
        implementations, is_guess = self._beans.pick_implementations(
            target_class, caller.project_class.fqcn, receiver_field
        )
        routed: List[Tuple[str, Dict[str, Any]]] = []
        for implementation in implementations:
            method_id = self._index.find_method(implementation, call["method"], call["arg_count"])
            if method_id:
                routed.append((method_id, {"maybe": True, "of": len(implementations)} if is_guess else {}))
        return routed or [(target, {})]

    def _outside_system_call(
        self, call: RawCall, receiver_type: Optional[str], caller: _Caller
    ) -> Optional[Dict[str, Any]]:
        """An external call entry for calls on Kafka / HTTP / SQL / ... clients, else None."""
        client_type = simple_type_name(receiver_type) if receiver_type else ""
        if client_type not in OUTSIDE_SYSTEM_CLIENTS or call["method"] in OBJECT_METHODS:
            return None
        kind = OUTSIDE_SYSTEM_CLIENTS[client_type]
        if kind == "event" and call["method"] != "publishEvent":
            return None
        args = call.get("args") or []
        entry: Dict[str, Any] = {
            "kind": kind,
            "type": client_type,
            "call": call["method"],
            "target": self._destination(kind, args, call.get("first_string"), caller),
            "line": call["line"],
        }
        if kind == "event":
            event_type = self._published_event_type(args, caller)
            entry["eventType"] = self._index.resolve(event_type, caller.project_class) if event_type else None
            entry["target"] = simple_type_name(event_type) if event_type else entry["target"]
        return entry

    def _destination(self, kind: str, args: List[str], first_string: Optional[str], caller: _Caller) -> Optional[str]:
        """Topic / queue / exchange routing key a send goes to; for other clients, the first string argument."""
        context = caller.project_class
        if args and kind in DESTINATION_FIRST_KINDS:
            record = PRODUCER_RECORD.match(args[0])
            return self._values.resolve(record.group(1) if record else args[0], context) or first_string
        if args and kind == "rabbit":
            # convertAndSend(exchange, routingKey, message) or convertAndSend(routingKey, message)
            return self._values.resolve(args[1] if len(args) >= 3 else args[0], context) or first_string
        return first_string

    @staticmethod
    def _published_event_type(args: List[str], caller: _Caller) -> Optional[str]:
        """Type of the event in ``publishEvent(new X(...))`` or ``publishEvent(variable)``."""
        if not args:
            return None
        created = NEW_OBJECT.match(args[0])
        if created:
            return created.group(1)
        if VARIABLE_NAME.fullmatch(args[0]):
            return caller.type_of_variable(args[0])
        return None

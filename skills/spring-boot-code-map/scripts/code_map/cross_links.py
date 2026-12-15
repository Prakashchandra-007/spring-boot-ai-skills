"""Links that are not plain method calls: Feign client -> the API it calls, and message / event senders ->
the listeners that receive them. Both work on the output dictionaries (``data.json`` shape)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

from .class_index import ClassIndex
from .entry_points import PATH_SEPARATOR, VERB_SEPARATOR, listened_event_types
from .java_source import argument_expressions
from .spring_wiring import ValueResolver

MESSAGE_LISTENERS = {"KafkaListener": "kafka", "JmsListener": "jms", "RabbitListener": "rabbit", "SqsListener": "aws"}
EVENT_LISTENERS = ("EventListener", "TransactionalEventListener")
LISTENER_DESTINATION_ATTRIBUTES = ("topics", "destination", "queues", "value")
MESSAGE_KINDS = ("kafka", "jms", "rabbit", "aws", "stream")
SEND_METHOD = re.compile(r"(send|convertAndSend|publish)")
PATH_VARIABLE = re.compile(r"\{[^}]*\}")
STARTS_WITH_WORD = re.compile(r"/[A-Za-z]")

ListenerKey = Tuple[str, str]  # (kind, topic / queue / event class fqcn)
OutputClasses = Dict[str, Dict[str, Any]]
OutputMethods = Dict[str, Dict[str, Any]]


class _Endpoint(NamedTuple):
    class_id: str
    verb: str
    path: str  # normalised: path variables as {}, no trailing slash
    method_id: str


def normalise_path(path: str) -> str:
    """``/orders/{id}/`` -> ``/orders/{}`` so client and server paths compare equal."""
    return PATH_VARIABLE.sub("{}", (path or "/").rstrip("/") or "/")


def link_feign_clients(
    classes: OutputClasses, methods: OutputMethods, service_names: Optional[Dict[str, str]] = None
) -> int:
    """Add a ``remote`` call from each Feign client method to the controller method serving that path.

    Prefers controllers in the build module named like the service the client calls (``service_names``:
    class id -> ``@FeignClient(name)``; else the class's ``feign`` entry); matches the exact path, else
    the longest controller path the client path ends with. Returns the number of links added.
    """
    endpoints = [
        _Endpoint(method["cls"], method["endpoint"]["verb"], normalise_path(path), method_id)
        for method_id, method in methods.items()
        if method.get("endpoint")
        for path in method["endpoint"]["path"].split(PATH_SEPARATOR)
    ]
    linked = 0
    for method_id, method in methods.items():
        outbound = method.get("outbound")
        if not outbound:
            continue
        service_name = (service_names or {}).get(method["cls"]) or classes[method["cls"]].get("feign") or ""
        best = _best_endpoint(outbound, service_name.strip(), endpoints, classes)
        if best and best.method_id != method_id:
            method["calls"].append({"to": best.method_id, "line": method["line"], "remote": True})
            linked += 1
    return linked


def _best_endpoint(
    outbound: Dict[str, str], service_name: str, endpoints: List[_Endpoint], classes: OutputClasses
) -> Any:
    client_verbs = set(outbound["verb"].split(VERB_SEPARATOR))
    same_verb = [
        endpoint
        for endpoint in endpoints
        if endpoint.verb == "ANY" or client_verbs & set(endpoint.verb.split(VERB_SEPARATOR))
    ]
    in_named_service = [
        endpoint
        for endpoint in same_verb
        if service_name and _build_module_is(classes[endpoint.class_id]["group"], service_name)
    ]
    client_path = normalise_path(outbound["path"].split(PATH_SEPARATOR)[0])  # a client mapped twice calls the first
    best = None
    for endpoint in in_named_service or same_verb:
        if endpoint.path == client_path:
            return endpoint
        is_suffix = client_path.endswith(endpoint.path) and endpoint.path != "/"
        plausible = in_named_service or STARTS_WITH_WORD.search(endpoint.path)
        if is_suffix and plausible and (best is None or len(endpoint.path) > len(best.path)):
            best = endpoint
    return best


def _build_module_is(build_module: str, service_name: str) -> bool:
    return build_module == service_name or build_module.rsplit("/", maxsplit=1)[-1] == service_name


def find_listeners(index: ClassIndex, values: ValueResolver) -> Dict[ListenerKey, List[str]]:
    """Every listener method by what it listens to: (kafka, topic), (rabbit, queue), (event, event class)."""
    listeners: Dict[ListenerKey, List[str]] = {}
    for project_class in index.classes.values():
        for method in project_class.methods:
            for name, args in method.annotations:
                if name in MESSAGE_LISTENERS:
                    for expression in argument_expressions(args, LISTENER_DESTINATION_ATTRIBUTES):
                        resolved = values.resolve(expression, project_class)
                        for destination in re.split(r"\s*,\s*", resolved) if resolved else []:
                            listeners.setdefault((MESSAGE_LISTENERS[name], destination), []).append(method.id)
                if name in EVENT_LISTENERS:
                    for type_name in listened_event_types(method, args):
                        event_class = index.resolve(type_name, project_class)
                        if event_class:
                            listeners.setdefault(("event", event_class), []).append(method.id)
            if method.name == "onApplicationEvent" and method.record["params"]:
                event_class = index.resolve(method.record["params"][0]["type"], project_class)
                if event_class:
                    listeners.setdefault(("event", event_class), []).append(method.id)
    return listeners


def link_messages_to_listeners(
    methods: OutputMethods, listeners: Dict[ListenerKey, List[str]], index: ClassIndex
) -> int:
    """Add a ``via`` call from each message send / event publish to every listener that receives it.

    An event also reaches listeners of its superclasses. Returns the number of links added.
    """
    linked = 0
    for method_id, method in methods.items():
        called: Optional[Set[str]] = None  # targets of the method's calls, collected on first need
        for external in method.get("ext", []):
            for key in _listener_keys(external, index):
                for listener_id in listeners.get(key, []):
                    if called is None:
                        called = {call["to"] for call in method["calls"]}
                    if listener_id == method_id or listener_id in called:
                        continue
                    called.add(listener_id)
                    method["calls"].append(
                        {
                            "to": listener_id,
                            "line": external["line"],
                            "via": external["kind"],
                            "topic": external.get("target"),
                        }
                    )
                    external["linked"] = True
                    linked += 1
    return linked


def _listener_keys(external: Dict[str, Any], index: ClassIndex) -> List[ListenerKey]:
    if external["kind"] in MESSAGE_KINDS and external.get("target") and SEND_METHOD.match(external["call"]):
        return [(external["kind"], external["target"])]
    if external["kind"] == "event" and external.get("eventType"):
        return [("event", event_class) for event_class in index.superclass_chain(external["eventType"])]
    return []

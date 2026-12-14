"""How code is started from outside: HTTP endpoints, scheduled jobs, message and event listeners, Feign clients."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from .java_source import argument_expressions, named_argument, simple_type_name, string_literals
from .model import ProjectClass, ProjectMethod
from .spring_wiring import ValueResolver

HTTP_MAPPINGS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "DeleteMapping": "DELETE",
    "PatchMapping": "PATCH",
    "RequestMapping": None,
}
TRIGGER_KINDS = {
    "Scheduled": "scheduled",
    "KafkaListener": "kafka",
    "JmsListener": "jms",
    "RabbitListener": "rabbit",
    "EventListener": "event",
    "TransactionalEventListener": "event",
    "SqsListener": "aws",
    "StreamListener": "stream",
    "PostConstruct": "startup",
}
EVENT_LISTENER_ANNOTATIONS = ("EventListener", "TransactionalEventListener")
SCHEDULE_ATTRIBUTES = ("cron", "fixedRate", "fixedDelay", "fixedRateString", "fixedDelayString")
DESTINATION_ATTRIBUTES = ("topics", "queues", "destination", "value")
REQUEST_METHOD = re.compile(r"RequestMethod\.(\w+)")
PATH_SEPARATOR = ", "  # between the paths of an endpoint mapped to several, e.g. "/a, /b"


def listened_event_types(method: ProjectMethod, args: str) -> List[str]:
    """Event classes an @EventListener handles: ``@EventListener(X.class)`` or else its first parameter type."""
    types = [
        expression[: -len(".class")]
        for expression in argument_expressions(args, ("classes", "value"))
        if expression.endswith(".class")
    ]
    if not types and method.record["params"]:
        types = [method.record["params"][0]["type"]]
    return types


class EntryPointReader:
    """Reads endpoints and triggers from annotations, resolving constants and ``${...}`` values."""

    def __init__(self, values: ValueResolver) -> None:
        self._values = values

    def mapping_paths(self, project_class: ProjectClass, args: str) -> List[str]:
        """Paths of a ``@RequestMapping`` / ``@GetMapping`` ... annotation, with constants and ``${...}`` resolved.

        ``{"/a", "/b"}`` gives both paths; an unresolvable constant is shown by name; no path gives [""].
        """
        expressions = argument_expressions(args, ("value", "path"))
        if not expressions:
            return [""]
        return [self._values.resolve(expression, project_class) or expression.strip('"') for expression in expressions]

    def endpoint(self, project_class: ProjectClass, method: ProjectMethod) -> Optional[Dict[str, str]]:
        """``{"verb": "GET", "path": "/orders/{id}"}`` for a request-mapped method, else None.

        A method mapped to several paths (on the class or the method) gets them all, joined by ``PATH_SEPARATOR``.
        """
        base_paths = [""]
        for name, args in project_class.annotations:
            if name == "RequestMapping":
                base_paths = self.mapping_paths(project_class, args)
        for name, args in method.annotations:
            if name not in HTTP_MAPPINGS:
                continue
            verb = HTTP_MAPPINGS[name]
            if verb is None:
                declared = REQUEST_METHOD.search(args)
                verb = declared.group(1) if declared else "ANY"
            method_paths = self.mapping_paths(project_class, args)
            paths = [_join_paths(base_path, path) for base_path in base_paths for path in method_paths]
            return {"verb": verb, "path": PATH_SEPARATOR.join(dict.fromkeys(paths))}
        return None

    def trigger(self, project_class: ProjectClass, method: ProjectMethod) -> Optional[Dict[str, str]]:
        """How a method is started other than by HTTP: schedule, message listener, event listener, startup."""
        for name, args in method.annotations:
            if name == "Scheduled":
                return {"kind": "scheduled", "detail": self._schedule_detail(project_class, args)}
            if name not in TRIGGER_KINDS:
                continue
            if name in EVENT_LISTENER_ANNOTATIONS:
                types = [simple_type_name(type_name) for type_name in listened_event_types(method, args)]
                return {"kind": "event", "detail": ", ".join(types)}
            destinations = [
                self._describe_destination(expression, project_class)
                for expression in argument_expressions(args, DESTINATION_ATTRIBUTES)
            ]
            return {"kind": TRIGGER_KINDS[name], "detail": ", ".join(destinations) or (args or "")}
        return None

    def _schedule_detail(self, project_class: ProjectClass, args: str) -> str:
        """``cron = 0 0 3 * * *`` for ``@Scheduled(cron = "${app.cron}")``, with constants and ``${...}`` resolved."""
        for attribute in SCHEDULE_ATTRIBUTES:
            expressions = argument_expressions(args, (attribute,))
            if expressions:
                value = self._values.resolve(expressions[0], project_class) or named_argument(args, attribute)
                time_unit = named_argument(args, "timeUnit")  # fixedRate & co. count milliseconds unless set
                return f"{attribute} = {value}" + (f", timeUnit = {time_unit}" if time_unit else "")
        return args

    def _describe_destination(self, expression: str, project_class: ProjectClass) -> str:
        """``orders.v1`` for a literal; ``orders.v1 (Topics.ORDERS)`` when it came from a constant or property."""
        written = expression.strip('"')
        resolved = self._values.resolve(expression, project_class)
        if not resolved:
            return written
        return resolved if resolved == written else f"{resolved} ({written})"


def _join_paths(base_path: str, path: str) -> str:
    """``/api/`` + ``orders`` -> ``/api/orders``; empty parts are skipped, the result always starts with ``/``."""
    return "/" + "/".join(part.strip("/") for part in (base_path, path) if part and part.strip("/"))


def feign_target(project_class: ProjectClass) -> Optional[str]:
    """URL or service name a ``@FeignClient`` interface calls, else None."""
    target = None
    for name, args in project_class.annotations:
        if name == "FeignClient":
            literals = string_literals(args)
            target = (
                named_argument(args, "url")
                or named_argument(args, "name")
                or named_argument(args, "value")
                or (literals[0] if literals else args)
            )
    return target

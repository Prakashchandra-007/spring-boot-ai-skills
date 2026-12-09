"""What changed since the previous scan, and the short scan history kept in ``history.json``."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from .json_files import read_json, write_json

CHANGE_LISTS = ("addedClasses", "removedClasses", "added", "changed", "removed")
MAX_HISTORY_ENTRIES = 50


def compare_with_previous(
    previous: Optional[Dict[str, Any]], classes: Dict[str, Any], methods: Dict[str, Any], now: str
) -> Tuple[Dict[str, Any], bool]:
    """The ``changes`` section of data.json, and whether anything changed since ``previous``.

    Without a previous scan this is an empty "first" change set. When nothing changed, the last real
    change set is kept (so the page keeps showing it) with ``lastCheck`` set to now.
    """
    if not previous:
        first: Dict[str, Any] = {
            "since": None,
            "at": now,
            "first": True,
            "addedClasses": [],
            "removedClasses": [],
            "added": [],
            "changed": [],
            "removed": [],
        }
        return first, False
    changes = diff_scans(previous, classes, methods, now)
    if has_real_change(changes):
        return changes, True
    kept = dict(previous.get("changes") or changes)
    kept["lastCheck"] = now
    return kept, False


def diff_scans(previous: Dict[str, Any], classes: Dict[str, Any], methods: Dict[str, Any], now: str) -> Dict[str, Any]:
    """Added / removed classes and added / changed / removed methods (Spring Data built-ins are ignored)."""
    old_classes = previous.get("classes", {})
    old_methods = previous.get("methods", {})
    return {
        "since": previous.get("meta", {}).get("scannedAt"),
        "at": now,
        "addedClasses": sorted(class_id for class_id in classes if class_id not in old_classes),
        "removedClasses": sorted(
            [{"id": class_id, "name": old["name"]} for class_id, old in old_classes.items() if class_id not in classes],
            key=lambda item: item["id"],
        ),
        "added": sorted(
            method_id
            for method_id, method in methods.items()
            if method_id not in old_methods and not method.get("builtin")
        ),
        "changed": sorted(
            method_id
            for method_id, method in methods.items()
            if method_id in old_methods and old_methods[method_id].get("hash") != method["hash"]
        ),
        "removed": sorted(
            [
                {"id": method_id, "name": old["name"], "cls": old["cls"]}
                for method_id, old in old_methods.items()
                if method_id not in methods and not old.get("builtin")
            ],
            key=lambda item: item["id"],
        ),
    }


def has_real_change(changes: Dict[str, Any]) -> bool:
    return any(changes[name] for name in CHANGE_LISTS)


def update_history(path: str, new_entry: Optional[Dict[str, Any]]) -> None:
    """Append ``new_entry`` (if any) to history.json and keep only the most recent 50 entries."""
    history = read_json(path, default=[])
    if not isinstance(history, list):
        history = []
    if new_entry is not None:
        history.append(new_entry)
    write_json(path, history[-MAX_HISTORY_ENTRIES:], indent=1)

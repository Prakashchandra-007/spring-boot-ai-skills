"""Reading and writing the JSON files in ``.project-map/``."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Optional


def read_json(path: str, default: Any = None) -> Any:
    """Parsed content of a JSON file, or ``default`` when it is missing or unreadable."""
    if not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(path: str, value: Any, indent: Optional[int] = None, sort_keys: bool = False) -> None:
    """Write JSON atomically: to a temporary file first, then renamed over ``path``.

    An interrupted scan therefore never leaves a half-written data.json behind. ``json.dumps`` is
    used rather than ``json.dump`` because it runs the C encoder, several times faster on large maps.
    """
    separators = None if indent is not None else (",", ":")
    text = json.dumps(value, indent=indent, separators=separators, sort_keys=sort_keys)
    folder = os.path.dirname(path) or "."
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as output:
            output.write(text)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise

"""Reading and writing the JSON files in ``.project-map/``."""

from __future__ import annotations

import json
import os
import stat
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


def read_hand_edited_json(path: str, default: Any = None) -> Any:
    """Parsed content of a JSON file that people or the assistant edit, or ``default`` when it is missing.

    Unlike ``read_json`` this raises ``ValueError`` naming the file and the place of the error when the file
    exists but is not valid JSON, so a typo is reported instead of silently dropping the file's content.
    """
    if not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except UnicodeDecodeError as error:
        raise ValueError(f"{path} is not UTF-8 text ({error})") from error
    except ValueError as error:
        raise ValueError(f"{path} is not valid JSON ({error})") from error


def _file_mode(path: str) -> int:
    """The permission bits of ``path`` if it exists, else those of a new file under the current umask."""
    try:
        return stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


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
        # mkstemp makes the file readable by its owner only; give it the permissions a normally written
        # file would have (or the ones it had), so a shared descriptions.json stays readable by the team.
        os.chmod(temporary, _file_mode(path))
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise

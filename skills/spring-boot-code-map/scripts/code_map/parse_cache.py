"""Per-file parse cache (``.project-map/cache.json``) so re-scans only parse files whose content changed."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, cast

from .json_files import read_json, write_json
from .records import FileRecord

# Bump when the shape of FileRecord changes, so caches written by older versions are ignored.
CACHE_FORMAT_VERSION = 7


class ParseCache:
    """Maps a file's relative path to (content hash, parse result) for one set of parse options."""

    def __init__(self, path: str, options_key: str) -> None:
        self._path = path
        self._options_key = options_key
        self._previous: Dict[str, Dict[str, Any]] = self._load()
        self._current: Dict[str, Dict[str, Any]] = {}

    def _load(self) -> Dict[str, Dict[str, Any]]:
        cached = read_json(self._path, default={})
        if not isinstance(cached, dict):
            return {}
        if cached.get("_v") != CACHE_FORMAT_VERSION or cached.get("_opts") != self._options_key:
            return {}
        files = cached.get("files", {})
        return files if isinstance(files, dict) else {}

    def get(self, relative_path: str, content_hash: str) -> Optional[FileRecord]:
        """The cached parse of this file if its content is unchanged, else None."""
        entry = self._previous.get(relative_path)
        if entry and entry.get("h") == content_hash:
            return cast(FileRecord, entry["r"])
        return None

    def put(self, relative_path: str, content_hash: str, record: FileRecord) -> None:
        self._current[relative_path] = {"h": content_hash, "r": record}

    def save(self) -> None:
        """Write only the files seen in this scan, so deleted files drop out of the cache."""
        write_json(self._path, {"_v": CACHE_FORMAT_VERSION, "_opts": self._options_key, "files": self._current})


def options_cache_key(include_snippets: bool, snippet_lines: int, parser_version: int) -> str:
    """Cache key for what changes how a file is parsed: the options and the parser version.

    Including the parser version means an upgraded scanner re-parses every file once, instead of mixing
    records from the old parser (for unchanged files) with records from the new one.
    """
    return json.dumps(
        {"parser": parser_version, "snippet_lines": snippet_lines, "snippets": include_snippets}, sort_keys=True
    )

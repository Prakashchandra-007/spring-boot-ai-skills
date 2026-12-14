"""Low-level helpers for reading Java source text without a full Java parser.

The scanner works on regular expressions over source text. To make that safe, it first produces
two "masked" copies of a file in which comments (and, in one copy, string contents) are replaced by
spaces. Both copies have exactly the same length and line breaks as the original, so a position
found in a masked copy points at the same character in the original.
"""

from __future__ import annotations

import hashlib
import html
import re
from typing import List, NamedTuple, Optional, Sequence

# An annotation as found in source: [simple name, argument text without the parentheses].
# It is a list rather than a tuple because it round-trips through the JSON parse cache.
Annotation = List[str]

ANNOTATION_PATTERN = re.compile(r"@\s*([A-Za-z_][\w.]*)")
_SPECIAL_CHARACTER = re.compile(r"[/\"']")
_CLOSING_BRACKET = {"(": ")", "{": "}", "[": "]"}
_WHITESPACE = " \t\r\n"
_HIDE_ANGLES = str.maketrans("<>", "\x01\x02")
_SHOW_ANGLES = str.maketrans("\x01\x02", "<>")


class Javadoc(NamedTuple):
    """A ``/** ... */`` comment: where it starts and ends in the file, and its raw text."""

    start: int
    end: int
    text: str


class MaskedSource(NamedTuple):
    """A Java file in three aligned forms, plus its Javadoc comments.

    ``without_comments`` keeps string literals but blanks comments; ``code_only`` also blanks the
    contents of string and character literals (the quotes stay). Use ``code_only`` to look for
    structure such as braces and calls, and ``without_comments`` to read literal values.
    """

    original: str
    without_comments: str
    code_only: str
    javadocs: List[Javadoc]


def mask_source(source: str) -> MaskedSource:
    """Blank out comments and string contents while keeping every character position unchanged.

    >>> mask_source('a = "x // y"; // note').code_only
    'a = "      ";        '
    """
    length = len(source)
    without_comments = list(source)
    code_only = list(source)
    javadocs: List[Javadoc] = []
    position = 0
    while True:
        match = _SPECIAL_CHARACTER.search(source, position)
        if match is None:
            break
        position = match.start()
        char = source[position]
        if source.startswith("//", position):
            end = source.find("\n", position)
            end = length if end == -1 else end
            _blank(without_comments, position, end, keep_newlines=False)
            _blank(code_only, position, end, keep_newlines=False)
            position = end
        elif source.startswith("/*", position):
            end = source.find("*/", position + 2)
            end = length if end == -1 else end + 2
            if source.startswith("/**", position) and not source.startswith("/**/", position):
                javadocs.append(Javadoc(position, end, source[position:end]))
            _blank(without_comments, position, end, keep_newlines=True)
            _blank(code_only, position, end, keep_newlines=True)
            position = end
        elif char == "/":
            position += 1
        elif source.startswith('"""', position):
            end = source.find('"""', position + 3)
            end = length if end == -1 else end + 3
            _blank(code_only, position + 3, max(position + 3, end - 3), keep_newlines=True)
            position = end
        else:
            end = _end_of_quoted_literal(source, position)
            _blank(code_only, position + 1, min(end, length), keep_newlines=False)
            position = end + 1
    return MaskedSource(source, "".join(without_comments), "".join(code_only), javadocs)


def _end_of_quoted_literal(source: str, quote_index: int) -> int:
    """Index of the quote closing a "string" or 'c' literal (or of the line end if it is unclosed)."""
    quote = source[quote_index]
    index = quote_index + 1
    length = len(source)
    while index < length and source[index] != quote and source[index] != "\n":
        if source[index] == "\\":
            index += 1
        index += 1
    return index


def _blank(chars: List[str], start: int, end: int, keep_newlines: bool) -> None:
    for index in range(start, end):
        if not (keep_newlines and chars[index] == "\n"):
            chars[index] = " "


def find_closing_bracket(text: str, open_index: int) -> int:
    """Index of the bracket that closes the ``(``, ``[`` or ``{`` at ``open_index``.

    Returns the last index of ``text`` when the bracket is never closed.
    """
    opening = text[open_index]
    closing = _CLOSING_BRACKET[opening]
    depth = 0
    for index in range(open_index, len(text)):
        char = text[index]
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return index
    return len(text) - 1


def split_top_level(text: str, separator: str = ",", split_generics: bool = False) -> List[str]:
    """Split on ``separator`` only where it is not inside brackets; parts are stripped, empties dropped.

    With ``split_generics`` angle brackets count as brackets too, so ``Map<K, V> m, int x`` splits in two.
    """
    openers = "([{<" if split_generics else "([{"
    closers = ")]}>" if split_generics else ")]}"
    parts: List[str] = []
    current: List[str] = []
    depth = 0
    for char in text:
        if char in openers:
            depth += 1
        elif char in closers:
            depth -= 1
        if char == separator and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _skip_whitespace(text: str, index: int) -> int:
    while index < len(text) and text[index] in _WHITESPACE:
        index += 1
    return index


def parse_annotations(without_comments: str, code_only: str) -> List[Annotation]:
    """All annotations in a declaration header, as ``[simple name, arguments]``.

    ``code_only`` locates them; ``without_comments`` (same span) supplies argument text with strings.
    ``@interface`` (an annotation type declaration) is not an annotation and is skipped.
    """
    annotations: List[Annotation] = []
    position = 0
    while True:
        match = ANNOTATION_PATTERN.search(code_only, position)
        if match is None:
            return annotations
        qualified_name = match.group(1)
        position = match.end()
        if qualified_name == "interface":
            continue
        arguments = ""
        paren = _skip_whitespace(code_only, position)
        if paren < len(code_only) and code_only[paren] == "(":
            close = find_closing_bracket(code_only, paren)
            arguments = " ".join(without_comments[paren + 1 : close].split())
            position = close + 1
        annotations.append([qualified_name.split(".")[-1], arguments])


def _annotation_end(code_only: str, index: int) -> Optional[int]:
    """End of the annotation (and its argument list) starting with the ``@`` at ``index``; None if it is not one."""
    match = ANNOTATION_PATTERN.match(code_only, index)
    if not match or match.group(1) == "interface":
        return None
    paren = _skip_whitespace(code_only, match.end())
    if paren < len(code_only) and code_only[paren] == "(":
        return find_closing_bracket(code_only, paren) + 1
    return match.end()


def remove_annotations(code_only: str) -> str:
    """The text with every annotation (and its argument list) replaced by one space."""
    pieces: List[str] = []
    copied_up_to = 0  # code_only[:copied_up_to] is already in pieces
    index = code_only.find("@")
    while index >= 0:
        end = _annotation_end(code_only, index)
        if end is None:
            index = code_only.find("@", index + 1)
            continue
        pieces.append(code_only[copied_up_to:index])
        pieces.append(" ")
        copied_up_to = end
        index = code_only.find("@", end)
    pieces.append(code_only[copied_up_to:])
    return "".join(pieces)


def first_paren_outside_annotations(code_only: str) -> int:
    """Index of the first ``(`` that does not open an annotation's arguments (a parameter list), or -1."""
    index = 0
    while index < len(code_only):
        char = code_only[index]
        if char == "(":
            return index
        end = _annotation_end(code_only, index) if char == "@" else None
        index = end if end is not None else index + 1
    return -1


def simple_type_name(type_text: Optional[str]) -> str:
    """``java.util.List<Order>[]`` -> ``List``; ``Order...`` -> ``Order``."""
    if not type_text:
        return ""
    raw = re.sub(r"<.*", "", type_text.strip()).replace("[]", "").replace("...", "").strip()
    return raw.split(".")[-1] if raw else ""


def clean_javadoc(raw: str) -> str:
    """The first descriptive part of a Javadoc comment as one plain line (tags and HTML removed, max 400 chars).

    >>> clean_javadoc("/** Returns the <b>open</b> orders as {@code List<Order>}, newest first. */")
    'Returns the open orders as List<Order>, newest first.'
    """
    body = re.sub(r"^/\*\*|\*/$", "", raw.strip())
    lines = []
    for raw_line in body.splitlines():
        line = re.sub(r"^\s*\*\s?", "", raw_line).strip()
        if line.startswith("@"):
            break
        lines.append(line)
    text = " ".join(" ".join(lines).split())
    # Code in {@code List<Order>} is shown as written, so its <...> must survive the removal of HTML tags.
    text = re.sub(r"\{@(?:code|literal)\s+([^}]*)\}", lambda code: code.group(1).translate(_HIDE_ANGLES), text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\{@inheritDoc\}", "", text).strip()
    text = re.sub(r"\{@\w+\s+([^}]*)\}", r"\1", text)
    return html.unescape(text.translate(_SHOW_ANGLES))[:400]


def string_literals(text: Optional[str]) -> List[str]:
    """Contents of every ``"..."`` literal in the text."""
    return re.findall(r'"([^"]*)"', text or "")


def _named_argument_pattern(name: str) -> re.Pattern[str]:
    return re.compile(r"\b" + name + r"\s*=\s*(\{[^}]*\}|\"[^\"]*\"|[^,)]+)")


def named_argument(arguments: Optional[str], name: str) -> Optional[str]:
    """Value of ``name = ...`` in annotation arguments; string literals are unquoted and joined with ", "."""
    match = _named_argument_pattern(name).search(arguments or "")
    if not match:
        return None
    value = match.group(1).strip()
    literals = string_literals(value)
    return ", ".join(literals) if literals else value


def first_string_argument(arguments: Optional[str], keys: Sequence[str] = ("value",)) -> Optional[str]:
    """First string an annotation was given: ``@X("a")``, ``@X(value = "a")`` or ``@X(name = "a")``."""
    if not arguments:
        return None
    for key in keys:
        value = named_argument(arguments, key)
        if value:
            return value.split(", ")[0]
    if not re.match(r"\s*\w+\s*=", arguments):
        literals = string_literals(arguments)
        return literals[0] if literals else None
    return None


def argument_expressions(arguments: Optional[str], keys: Sequence[str]) -> List[str]:
    """Raw expressions given for the first matching key, e.g. ``topics = {"a", B.C}`` -> ``['"a"', 'B.C']``.

    Without a ``key =`` the whole argument text is used (``@X("a")``); with only other keys, nothing.
    """
    if not arguments:
        return []
    value = None
    for key in keys:
        match = _named_argument_pattern(key).search(arguments)
        if match:
            value = match.group(1).strip()
            break
    if value is None:
        if re.match(r"\s*\w+\s*=", arguments):
            return []
        value = arguments.strip()
    if value.startswith("{"):
        return split_top_level(value[1:-1])
    return [value]


def text_hash(text: str) -> str:
    """Short, stable fingerprint of a piece of text (first 16 hex digits of SHA-1)."""
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]

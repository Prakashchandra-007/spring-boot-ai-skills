"""Turn the text of one .java file into class, field and method records.

This is a deliberately small, regex-based reader rather than a full Java grammar: it has no
dependencies, never fails on code it does not understand (it just records less), and is fast enough
for codebases with thousands of files. It finds:

* type declarations (class, interface, enum, record, @interface), including nested ones;
* fields, with their annotations and String constant values;
* methods and constructors, with parameters, Javadoc, a code snippet, local variable types and
  every call / method reference in the body (resolved to targets later, in ``call_graph.py``).
"""

from __future__ import annotations

import bisect
import json
import re
from typing import Dict, List, NamedTuple, Optional, Tuple

from .java_source import (
    Annotation,
    Javadoc,
    MaskedSource,
    clean_javadoc,
    find_closing_bracket,
    first_paren_outside_annotations,
    mask_source,
    parse_annotations,
    remove_annotations,
    split_top_level,
    text_hash,
)
from .records import ChainStep, ClassRecord, FieldRecord, FileRecord, MethodRecord, ParameterRecord, RawCall

# "record" is only a keyword before a name and its components, "record Point(" or "record Pair<A, B>(": elsewhere
# it can be a variable, as in "if (record instanceof Order order) {".
TYPE_DECLARATION = re.compile(
    r"(?<![\w.$@])(?:(class|interface|enum)\s+([A-Za-z_$][\w$]*)|(record)\s+([A-Za-z_$][\w$]*)(?=\s*[<(]))"
    r"|@\s*interface\s+([A-Za-z_$][\w$]*)"
)
DECLARES_TYPE = re.compile(
    r"(?<![\w.$@])(?:(?:class|interface|enum)\s+[A-Za-z_$]|record\s+[A-Za-z_$][\w$]*\s*[<(])|@\s*interface\s"
)
METHOD_SIGNATURE = re.compile(
    r"^\s*(?P<mods>(?:(?:public|protected|private|static|final|abstract|synchronized|native|default|strictfp)\s+)*)"
    r"(?:<(?P<tp>[^()]*?)>\s*)?"
    r"(?:(?P<ret>[A-Za-z_$][\w.$]*(?:\s*<[^()]*>)?(?:\s*\[\s*\])*)\s+)?"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>.*)\)\s*(?:\[\s*\])*\s*(?:throws\s+[\w.$,\s<>]+)?\s*(?:default\s+.*)?$",
    re.S,
)
FIELD_MODIFIERS = re.compile(r"\b(public|protected|private|static|final|transient|volatile)\b")
TYPE_AND_NAME = re.compile(r"^(.+?)\s+([A-Za-z_$][\w$]*)$")
LOCAL_VARIABLE = re.compile(
    r"(?<![\w.$])([A-Z][\w$]*(?:\.[A-Z][\w$]*)*(?:\s*<[^;(){}=]*?>)?(?:\s*\[\s*\])*)\s+([a-z_$][\w$]*)\s*(?=[=;:,)])"
)
VAR_WITH_NEW = re.compile(r"\bvar\s+([a-z_$][\w$]*)\s*=\s*new\s+([A-Z][\w$]*)")
CALL_WITH_RECEIVER = re.compile(r"(?<![\w.$])(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\.\s*([A-Za-z_$][\w$]*)\s*\(")
BARE_CALL = re.compile(r"(?<![\w.$@:])([a-z_$][\w$]*)\s*\(")
CALL_ON_CALL_RESULT = re.compile(r"\)\s*\.\s*([A-Za-z_$][\w$]*)\s*\(")
# What stands before the "(" of a call: "new Type" / "new Type<>" (a constructor) or a method name.
CALLED_NAME = re.compile(r"(?:\bnew\s+([A-Za-z_$][\w$.]*)\s*(?:<[^()]*>)?|([A-Za-z_$][\w$]*))\s*$")
RECEIVER_BEFORE_DOT = re.compile(r"(?<![\w$.])(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\.\s*$")
METHOD_REFERENCE = re.compile(r"(?<![\w.$])(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)\s*::\s*([A-Za-z_$][\w$]*)")
NEW_INSTANCE = re.compile(r"\bnew\s+([A-Z][\w$]*(?:\.[A-Z][\w$]*)*)\s*[<(]")
ENDS_WITH_NEW = re.compile(r"\bnew\s*$")
LEADING_STRING_LITERAL = re.compile(r'\s*"([^"]*)"')
PACKAGE_DECLARATION = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
IMPORT_DECLARATION = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;", re.M)
EXTENDS_CLAUSE = re.compile(r"\bextends\s+(.+?)(?=\s+implements\b|\s+permits\b|$)")
IMPLEMENTS_CLAUSE = re.compile(r"\bimplements\s+(.+?)(?=\s+permits\b|$)")

# Words that look like a bare call "name(" but are Java syntax.
NOT_A_CALL = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "return",
    "new",
    "synchronized",
    "super",
    "this",
    "throw",
    "try",
    "else",
    "do",
    "assert",
    "case",
    "instanceof",
    "yield",
}
# Words the signature pattern can mistake for a return type in statements such as "return foo(x)".
NOT_A_RETURN_TYPE = ("new", "return", "else")
MAX_CALL_ARGUMENTS_KEPT = 4
MAX_ARGUMENT_TEXT = 160
MAX_CREATED_TYPES = 20
LOOK_BEHIND_CHARACTERS = 200  # how far back from a "(" to look for the called name and its receiver


class ParseOptions(NamedTuple):
    include_snippets: bool = True
    snippet_lines: int = 80


class LineIndex:
    """Converts a character position in a file to a 1-based line number."""

    def __init__(self, text: str) -> None:
        self._newlines = [index for index, char in enumerate(text) if char == "\n"]

    def line_of(self, position: int) -> int:
        return bisect.bisect_right(self._newlines, position - 1) + 1


class TypeDeclaration(NamedTuple):
    """Where a type is declared in the file. Positions index into the file text."""

    kind: str
    name: str
    qualified_name: str  # "Outer.Inner" for nested types
    outer_name: Optional[str]
    statement_start: int  # first character after the previous ; { or } (where annotations begin)
    keyword_start: int  # position of "class" / "interface" / ...
    body_start: int  # the opening {
    body_end: int  # the closing }
    annotations: List[Annotation]
    header: str  # text between the name and the {, e.g. "<T> extends Base implements Api"


class _FileContext(NamedTuple):
    """Everything about the file that member parsing needs, passed as one value."""

    masked: MaskedSource
    lines: LineIndex
    javadoc_starts: List[int]
    options: ParseOptions

    def last_javadoc_within(self, start: int, end: int) -> Optional[Javadoc]:
        """The last Javadoc comment lying completely inside [start, end)."""
        javadocs = self.masked.javadocs
        found = None
        index = bisect.bisect_left(self.javadoc_starts, start)
        while index < len(javadocs) and javadocs[index].end <= end:
            found = javadocs[index]
            index += 1
        return found


def parse_java_file(source: str, relative_path: str, options: ParseOptions) -> FileRecord:
    """Parse one Java file. ``source`` must use ``\\n`` line endings."""
    masked = mask_source(source)
    context = _FileContext(masked, LineIndex(source), [doc.start for doc in masked.javadocs], options)
    package_match = PACKAGE_DECLARATION.search(masked.code_only)
    package = package_match.group(1) if package_match else ""
    imports = IMPORT_DECLARATION.findall(masked.code_only)
    classes = [
        _build_class(declaration, package, imports, relative_path, context)
        for declaration in find_type_declarations(masked)
    ]
    return {"package": package, "imports": imports, "classes": classes}


def find_type_declarations(masked: MaskedSource) -> List[TypeDeclaration]:
    """Every type declared in the file with a body, ordered by position, with nesting resolved."""
    code = masked.code_only
    found = []
    for match in TYPE_DECLARATION.finditer(code):
        body_start = _find_type_body_start(code, match.end())
        if body_start is None:
            continue
        statement_start = _statement_start(code, match.start())
        found.append((match, statement_start, body_start, find_closing_bracket(code, body_start)))
    found.sort(key=lambda item: item[2])

    declarations: List[TypeDeclaration] = []
    enclosing: List[TypeDeclaration] = []
    for match, statement_start, body_start, body_end in found:
        while enclosing and not (enclosing[-1].body_start < body_start < enclosing[-1].body_end):
            enclosing.pop()
        kind = match.group(1) or match.group(3) or "annotation"
        name = match.group(2) or match.group(4) or match.group(5)
        outer = enclosing[-1].qualified_name if enclosing else None
        declaration = TypeDeclaration(
            kind=kind,
            name=name,
            qualified_name=outer + "." + name if outer else name,
            outer_name=outer,
            statement_start=statement_start,
            keyword_start=match.start(),
            body_start=body_start,
            body_end=body_end,
            annotations=parse_annotations(
                masked.without_comments[statement_start : match.start()], code[statement_start : match.start()]
            ),
            header=" ".join(remove_annotations(code[match.end() : body_start]).split()),
        )
        declarations.append(declaration)
        enclosing.append(declaration)
    return declarations


def _find_type_body_start(code: str, position: int) -> Optional[int]:
    """Position of the { that opens a type body, skipping generics and record components; None if a ; comes first."""
    depth = 0
    for index in range(position, len(code)):
        char = code[index]
        if char in "(<":
            depth += 1
        elif char in ")>":
            depth -= 1
        elif char == "{" and depth <= 0:
            return index
        elif char == ";" and depth <= 0:
            return None
    return None


def _statement_start(code: str, position: int) -> int:
    """First character after the closest ; { or } before ``position`` that is not inside parentheses.

    Braces inside an annotation's arguments, as in ``@ComponentScan({"a", "b"})``, do not end the search.
    """
    index = position - 1
    paren_depth = 0
    while index >= 0:
        char = code[index]
        if char == ")":
            paren_depth += 1
        elif char == "(":
            if paren_depth == 0:
                break  # an unclosed "(" also ends the statement
            paren_depth -= 1
        elif char in ";{}" and paren_depth == 0:
            break
        index -= 1
    return index + 1


def split_supertypes(header: str, kind: str) -> Tuple[Optional[str], List[str]]:
    """(superclass, interfaces) named in a type header. For an interface, ``extends`` lists interfaces."""
    superclass = None
    interfaces: List[str] = []
    extends_match = EXTENDS_CLAUSE.search(header)
    if extends_match:
        supertypes = split_top_level(extends_match.group(1), split_generics=True)
        if kind == "interface":
            interfaces += supertypes
        else:
            superclass = supertypes[0] if supertypes else None
    implements_match = IMPLEMENTS_CLAUSE.search(header)
    if implements_match:
        interfaces += split_top_level(implements_match.group(1), split_generics=True)
    return superclass, interfaces


def _build_class(
    declaration: TypeDeclaration, package: str, imports: List[str], relative_path: str, context: _FileContext
) -> ClassRecord:
    superclass, interfaces = split_supertypes(declaration.header, declaration.kind)
    javadoc = context.last_javadoc_within(declaration.statement_start, declaration.keyword_start)
    record: ClassRecord = {
        "name": declaration.qualified_name,
        "simple_name": declaration.name,
        "kind": declaration.kind,
        "package": package,
        "fqcn": (package + "." if package else "") + declaration.qualified_name,
        "outer_class": declaration.outer_name,
        "annotations": declaration.annotations,
        "extends": superclass,
        "implements": interfaces,
        "line": context.lines.line_of(declaration.keyword_start),
        "file": relative_path,
        "doc": clean_javadoc(javadoc.text) if javadoc else "",
        "fields": [],
        "methods": [],
        "imports": imports,
        "hash": "",
    }
    _parse_members(record, declaration, context)
    record["hash"] = _class_hash(declaration.header, record)
    return record


def _class_hash(header: str, record: ClassRecord) -> str:
    """Changes when the class header, annotations, field list or any method's code changes."""
    return text_hash(
        header
        + "|"
        + json.dumps(record["annotations"])
        + "|"
        + "|".join(field["type"] + " " + field["name"] for field in record["fields"])
        + "|"
        + "|".join(method["hash"] for method in record["methods"])
    )


def _parse_members(record: ClassRecord, declaration: TypeDeclaration, context: _FileContext) -> None:
    """Walk the type body and hand each top-level member (ended by ``;`` or a ``{...}`` block) to the parser.

    Nested types are skipped here (they are parsed as declarations of their own), as are blocks that
    belong to an expression (field initialisers, lambdas) and enum constant bodies. In an enum, the
    first ``;`` ends the constant list and is not a member.
    """
    code = context.masked.code_only
    index = declaration.body_start + 1
    member_start = index
    paren_depth = 0
    in_enum_constants = declaration.kind == "enum"
    while index < declaration.body_end:
        char = code[index]
        if char == "(":
            paren_depth += 1
        elif char == ")":
            paren_depth -= 1
        elif paren_depth == 0 and char == ";":
            if in_enum_constants:
                in_enum_constants = False
            else:
                _parse_member(record, member_start, index, None, context)
            member_start = index + 1
        elif paren_depth == 0 and char == "{":
            block_end = find_closing_bracket(code, index)
            header = remove_annotations(code[member_start:index])
            declares_type = DECLARES_TYPE.search(header) is not None
            is_enum_constant_body = in_enum_constants and "(" not in header.split("{")[0] and not declares_type
            is_expression_block = "=" in header or "->" in header
            if is_enum_constant_body or is_expression_block:
                index = block_end + 1  # keep reading the same member until its ";"
                continue
            if not declares_type:
                _parse_member(record, member_start, index, (index, block_end), context)
            index = block_end + 1
            member_start = index
            continue
        index += 1


def _parse_member(
    record: ClassRecord, start: int, end: int, body: Optional[Tuple[int, int]], context: _FileContext
) -> None:
    """Parse the member whose header is code[start:end]; ``body`` is the (open, close) of its block, if any."""
    masked = context.masked
    header_code = masked.code_only[start:end]
    if not header_code.strip():
        return
    header_with_strings = masked.without_comments[start:end]
    signature = " ".join(remove_annotations(header_code).split())
    if not signature or signature == "static":
        return
    first_paren = signature.find("(")
    first_equals = signature.find("=")
    if first_paren == -1 or (first_equals != -1 and first_equals < first_paren):
        annotations = parse_annotations(header_with_strings, header_code)
        record["fields"].extend(_parse_fields(signature, header_with_strings, annotations))
        return
    # Parameter annotations (@PathVariable, @Valid ...) belong to the parameters, not the method.
    parameters_start = first_paren_outside_annotations(header_code)
    annotations = parse_annotations(header_with_strings[:parameters_start], header_code[:parameters_start])
    method = _parse_method(record, signature, annotations, start, end, body, context)
    if method is not None:
        record["methods"].append(method)


def _parse_fields(signature: str, header_with_strings: str, annotations: List[Annotation]) -> List[FieldRecord]:
    """The fields of one declaration, e.g. ``private static final String TOPIC = "orders"`` or ``int a, b = 2``."""
    first_end = _end_of_first_declarator(signature)
    declaration = FIELD_MODIFIERS.sub(" ", signature[:first_end]).strip()
    match = TYPE_AND_NAME.match(" ".join(declaration.split()))
    if not match:
        return []
    field_type = " ".join(match.group(1).split())
    names = [match.group(2)]
    # Further declarators: ", b" or ", c = 3" after the first one and its initialiser, if it has one.
    rest = signature[first_end:]
    later_declarators = split_top_level(rest, split_generics=True)[1 if rest.startswith("=") else 0 :]
    for declarator in later_declarators:
        later_name = re.match(r"[A-Za-z_$][\w$]*", declarator)
        if later_name:
            names.append(later_name.group(0))
    text_with_strings = " ".join(header_with_strings.split())
    fields: List[FieldRecord] = []
    for name in names:
        constant = re.search(r"\b" + re.escape(name) + r"\s*=\s*\"([^\"]*)\"\s*(?:,|$)", text_with_strings)
        fields.append(
            {
                "type": field_type,
                "name": name,
                "annotations": [annotation_name for annotation_name, _ in annotations],
                "annotation_args": {annotation_name: args for annotation_name, args in annotations if args},
                "constant_value": constant.group(1) if constant else None,
                "is_static": " static " in " " + signature + " ",
            }
        )
    return fields


def _end_of_first_declarator(signature: str) -> int:
    """Index of the first ``,`` or ``=`` outside generics and brackets (the end of ``Map<K, V> name``)."""
    depth = 0
    for index, char in enumerate(signature):
        if char in "<([{":
            depth += 1
        elif char in ">)]}":
            depth -= 1
        elif char in ",=" and depth == 0:
            return index
    return len(signature)


def parse_parameters(parameter_text: str) -> List[ParameterRecord]:
    """``final Long id, @Valid List<String> items, int... rest`` -> type/name pairs (varargs become arrays)."""
    parameters: List[ParameterRecord] = []
    for raw_parameter in split_top_level(parameter_text, split_generics=True):
        parameter = " ".join(remove_annotations(raw_parameter).replace("final ", " ").split())
        if not parameter:
            continue
        match = TYPE_AND_NAME.match(parameter.replace("...", "[] "))
        if match:
            parameters.append({"type": " ".join(match.group(1).split()), "name": match.group(2)})
    return parameters


def _parse_method(
    record: ClassRecord,
    signature: str,
    annotations: List[Annotation],
    start: int,
    end: int,
    body: Optional[Tuple[int, int]],
    context: _FileContext,
) -> Optional[MethodRecord]:
    match = METHOD_SIGNATURE.match(signature)
    if not match:
        return None
    name = match.group("name")
    return_type = match.group("ret")
    is_constructor = return_type is None and name == record["simple_name"]
    if return_type is None and not is_constructor:
        return None
    if return_type is not None and return_type.strip() in NOT_A_RETURN_TYPE:
        return None

    source = context.masked.original
    javadoc = context.last_javadoc_within(start, end)
    code_start = _skip_whitespace(source, javadoc.end if javadoc else start, end)
    code_end = body[1] + 1 if body else end + 1
    code = source[code_start:code_end]
    method: MethodRecord = {
        "name": "<init>" if is_constructor else name,
        "is_constructor": is_constructor,
        "return_type": " ".join(return_type.split()) if return_type else "",
        "params": parse_parameters(match.group("params")),
        "modifiers": match.group("mods").split(),
        "annotations": annotations,
        "doc": clean_javadoc(javadoc.text) if javadoc else "",
        "line": context.lines.line_of(code_start),
        "end_line": context.lines.line_of(code_end - 1),
        "is_abstract": body is None,
        "hash": text_hash(" ".join(code.split())),
        "calls": [],
        "local_types": {},
        "created_types": [],
    }
    if context.options.include_snippets:
        snippet = make_snippet(code, context.options.snippet_lines)
        if snippet is not None:
            method["snippet"] = snippet
    if body:
        body_start, body_end = body
        body_code = context.masked.code_only[body_start : body_end + 1]
        body_with_strings = context.masked.without_comments[body_start : body_end + 1]
        method["local_types"] = local_variable_types(body_code)
        method["calls"] = find_calls(body_code, body_with_strings, body_start, context.lines)
        method["created_types"] = list(dict.fromkeys(NEW_INSTANCE.findall(body_code)))[:MAX_CREATED_TYPES]
    return method


def _skip_whitespace(text: str, index: int, limit: int) -> int:
    while index < limit and text[index] in " \t\r\n":
        index += 1
    return index


def make_snippet(code: str, max_lines: int) -> Optional[str]:
    """The method's code with its common indentation removed, cut to ``max_lines`` lines."""
    lines = code.splitlines()
    if not lines:
        return None
    indent = min((len(line) - len(line.lstrip()) for line in lines[1:] if line.strip()), default=0)
    body = [lines[0]] + [line[indent:] if len(line) >= indent else line.lstrip() for line in lines[1:]]
    if len(body) > max_lines:
        body = [*body[:max_lines], f"    // ... ({len(body) - max_lines} more lines)"]
    return "\n".join(body)


def local_variable_types(body_code: str) -> Dict[str, str]:
    """Declared type of each local variable / lambda or catch parameter in a method body."""
    types: Dict[str, str] = {}
    for match in LOCAL_VARIABLE.finditer(body_code):
        if match.group(1) not in NOT_A_RETURN_TYPE:
            types[match.group(2)] = " ".join(match.group(1).split())
    for match in VAR_WITH_NEW.finditer(body_code):
        types[match.group(1)] = match.group(2)
    return types


class _Body(NamedTuple):
    """A method body in its two masked forms, with where it starts in the file."""

    code: str
    with_strings: str
    offset: int
    lines: LineIndex

    def call(self, receiver: Optional[str], method: str, name_start: int, paren: int, keep_args: bool) -> RawCall:
        """The call of ``method`` whose name starts at ``name_start`` and whose ``(`` is at ``paren``."""
        arg_count, first_string = _argument_count_and_first_string(self.code, self.with_strings, paren)
        call: RawCall = {
            "receiver": receiver,
            "method": method,
            "arg_count": arg_count,
            "line": self.lines.line_of(self.offset + name_start),
            "first_string": first_string,
        }
        if keep_args:
            call["args"] = _argument_texts(self.code, self.with_strings, paren)
        return call


def find_calls(body_code: str, body_with_strings: str, body_offset: int, lines: LineIndex) -> List[RawCall]:
    """Every call and ``Type::method`` reference in a body, ordered by line.

    ``receiver.method(...)``, bare ``method(...)``, calls on a call result (``load(id).total()``) and
    method references are found separately and merged.
    """
    body = _Body(body_code, body_with_strings, body_offset, lines)
    calls = [*_calls_on_names(body), *_bare_calls(body), *_calls_on_call_results(body), *_method_references(body)]
    calls.sort(key=lambda call: call["line"])
    return calls


def _calls_on_names(body: _Body) -> List[RawCall]:
    """``orders.save(order)``, ``this.orders.save(order)``, ``Order.of(...)``."""
    return [
        body.call(match.group(1), match.group(2), match.start(), match.end() - 1, keep_args=True)
        for match in CALL_WITH_RECEIVER.finditer(body.code)
    ]


def _bare_calls(body: _Body) -> List[RawCall]:
    """``save(order)``: a method of the class itself (or of an outer class)."""
    calls = []
    for match in BARE_CALL.finditer(body.code):
        name = match.group(1)
        if name in NOT_A_CALL or ENDS_WITH_NEW.search(body.code[max(0, match.start() - 8) : match.start()]):
            continue
        calls.append(body.call(None, name, match.start(), match.end() - 1, keep_args=False))
    return calls


def _calls_on_call_results(body: _Body) -> List[RawCall]:
    """``total()`` in ``orders.load(id).total()``, with the calls it is made on in ``via``."""
    calls = []
    for match in CALL_ON_CALL_RESULT.finditer(body.code):
        chain = _call_chain(body.code, match.start())
        if chain is None:
            continue
        receiver, via = chain
        call = body.call(receiver, match.group(1), match.start(1), match.end() - 1, keep_args=True)
        if via:
            call["via"] = via
        calls.append(call)
    return calls


def _method_references(body: _Body) -> List[RawCall]:
    """``Order::total`` and ``this::check``; their arguments are unknown (``arg_count`` -1)."""
    return [
        {
            "receiver": match.group(1),
            "method": match.group(2),
            "arg_count": -1,
            "line": body.lines.line_of(body.offset + match.start()),
            "first_string": None,
        }
        for match in METHOD_REFERENCE.finditer(body.code)
        if match.group(2) != "new"
    ]


def _call_chain(code: str, close_paren: int) -> Optional[Tuple[Optional[str], List[ChainStep]]]:
    """Where the value of the call ending at ``close_paren`` comes from, as (receiver, calls made from it).

    ``orders.find(id)`` gives ("orders", [find]); ``load().items()`` gives (None, [load, items]);
    ``new Cart()`` gives ("Cart", []), read like a static call on the type. None when the value comes
    from something else, such as a cast in parentheses or a qualified name.
    """
    open_paren = _find_opening_paren(code, close_paren)
    if open_paren < 0:
        return None
    window_start = max(0, open_paren - LOOK_BEHIND_CHARACTERS)
    called = CALLED_NAME.search(code, window_start, open_paren)
    if called is None:
        return None
    if called.group(1):
        return called.group(1).split(".")[-1], []
    name = called.group(2)
    if name in NOT_A_CALL:
        return None
    step: ChainStep = {"method": name, "arg_count": _argument_count(code[open_paren + 1 : close_paren])}
    before_name = code[window_start : called.start()].rstrip()
    if not before_name.endswith("."):
        # A bare call, unless the name follows a method reference "::" or explicit type arguments "<T>".
        is_bare_call = before_name.endswith("->") or not before_name.endswith(("@", "::", ">"))
        return (None, [step]) if is_bare_call else None
    before_dot = before_name[:-1].rstrip()
    if before_dot.endswith(")"):
        earlier = _call_chain(code, window_start + len(before_dot) - 1)
        return (earlier[0], [*earlier[1], step]) if earlier else None
    receiver = RECEIVER_BEFORE_DOT.search(before_name)
    return (receiver.group(1), [step]) if receiver else None


def _find_opening_paren(code: str, close_paren: int) -> int:
    """Index of the ``(`` matching the ``)`` at ``close_paren``, or -1."""
    depth = 0
    for index in range(close_paren, -1, -1):
        char = code[index]
        if char == ")":
            depth += 1
        elif char == "(":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _argument_count(arguments: str) -> int:
    """Number of arguments in the text between a call's parentheses."""
    return len(split_top_level(arguments)) if arguments.strip() else 0


def _argument_count_and_first_string(code: str, with_strings: str, paren: int) -> Tuple[int, Optional[str]]:
    """Argument count of the call whose ``(`` is at ``paren``, and its first argument if it is a string literal."""
    close = find_closing_bracket(code, paren)
    count = _argument_count(code[paren + 1 : close])
    literal = LEADING_STRING_LITERAL.match(with_strings[paren + 1 : close])
    return count, literal.group(1) if literal else None


def _argument_texts(code: str, with_strings: str, paren: int) -> List[str]:
    """Source text of the first few arguments of a call (whitespace collapsed, each cut to 160 chars)."""
    close = find_closing_bracket(code, paren)
    texts = []
    depth = 0
    argument_start = paren + 1
    for index in range(paren + 1, close):
        char = code[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            texts.append(" ".join(with_strings[argument_start:index].split())[:MAX_ARGUMENT_TEXT])
            argument_start = index + 1
    last = " ".join(with_strings[argument_start:close].split())
    if last:
        texts.append(last[:MAX_ARGUMENT_TEXT])
    return texts[:MAX_CALL_ARGUMENTS_KEPT]

#!/usr/bin/env python3
"""Spring Boot code map: manage the plain-English descriptions in .project-map/descriptions.json.

Each description remembers the code hash it was written for, so after a re-scan only new or changed
code shows up as pending.

Commands:
  status    <root>                         counts: described / new / out of date
  pending   <root> [--limit 40] [--scope core|all]
                                           writes .project-map/pending.json (the next batch to describe)
  apply     <root> [--file answers.json]   merges {"id": "description", ...} into descriptions.json
  endpoints <root>                         lists every API endpoint, job and listener with its function
  trace     <root> <text> [--depth 6]      prints the call tree of a function (matched by id substring)
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import AbstractSet, Any, Callable, Dict, List, Set

from code_map.descriptions import (
    Descriptions,
    ScanData,
    call_note,
    current_hashes,
    description_targets,
    likely_earlier_id,
    next_batch,
    pending_item,
    progress,
    readable_descriptions,
    short_id,
)
from code_map.json_files import read_hand_edited_json, read_json, write_json

OUTPUT_FOLDER = ".project-map"
SCOPES = ("core", "all")
# Calls left out of a trace: they only read or build data and would bury the interesting calls.
DATA_CLASS_LAYERS = ("model", "entity")
DATA_ACCESSOR_NAME = re.compile(r"^(get|set|is|has)[A-Z]|^(builder|build|of|valueOf|values|toString|equals|hashCode)$")


class ProjectMap:
    """The scan result and the descriptions of one project."""

    def __init__(self, root: str) -> None:
        self.folder = os.path.join(root, OUTPUT_FOLDER)
        data = read_json(os.path.join(self.folder, "data.json"))
        if data is None:
            sys.exit("No scan found. Run scan.py first.")
        self.data: ScanData = data
        self.descriptions_path = os.path.join(self.folder, "descriptions.json")
        self.descriptions: Descriptions = _read_descriptions(self.descriptions_path)


def _read_descriptions(path: str) -> Descriptions:
    """The saved descriptions. Stops when the file exists but cannot be read, so ``apply`` never overwrites it.

    The file is often kept in git, so a merge conflict or a hand edit can leave it as invalid JSON.
    """
    try:
        descriptions = read_hand_edited_json(path, {})
    except ValueError as error:
        sys.exit(f"Cannot read descriptions: {error}. A merge conflict? Fix the file and run again.")
    if not isinstance(descriptions, dict):
        sys.exit(f"Cannot read {path}: it is not a JSON object. Fix the file and run again.")
    return readable_descriptions(descriptions)


def show_status(args: argparse.Namespace) -> None:
    project = ProjectMap(args.root)
    for scope in SCOPES:
        state = progress(project.data, project.descriptions, scope)
        print(
            f"{scope:<4} scope: {state.done} described, {len(state.missing)} new to describe, "
            f"{len(state.outdated)} out of date (code changed)"
        )


def write_pending(args: argparse.Namespace) -> None:
    project = ProjectMap(args.root)
    state = progress(project.data, project.descriptions, args.scope)
    batch = next_batch(state, args.limit)
    hashes = current_hashes(project.data)
    orphan_ids = [item_id for item_id in project.descriptions if item_id not in hashes]
    items = []
    for target in batch:
        item = pending_item(project.data, project.descriptions, target)
        if target.id in project.descriptions:
            item["previousDescription"] = project.descriptions[target.id].get("text")
        else:
            earlier_id = likely_earlier_id(target.id, orphan_ids)
            if earlier_id:  # probably renamed or moved: its old description may still fit
                item["previousId"] = earlier_id
                item["previousDescription"] = project.descriptions[earlier_id].get("text")
        items.append(item)
    remaining = len(state.outdated) + len(state.missing) - len(batch)
    pending_path = os.path.join(project.folder, "pending.json")
    write_json(pending_path, {"remaining_after_this_batch": remaining, "items": items}, indent=1)
    outdated = sum(1 for target in batch if target in state.outdated)
    print(f"{len(batch)} items in this batch ({outdated} out of date), {remaining} more after it. Wrote {pending_path}")
    if not batch:
        print(f"Nothing to describe - all done for scope '{args.scope}'.")


def apply_answers(args: argparse.Namespace) -> None:
    project = ProjectMap(args.root)
    answers_path = args.file or os.path.join(project.folder, "answers.json")
    try:
        answers = read_hand_edited_json(answers_path)
    except ValueError as error:
        sys.exit(f"Cannot read answers: {error}. Fix it and run apply again.")
    if not isinstance(answers, dict):
        sys.exit(f"No answers file at {answers_path}, or it is not a JSON object of {{id: description}}.")
    data = project.data
    hashes = {target.id: target.hash for target in description_targets(data, "all")}
    saved, unknown, empty = 0, [], []
    for item_id, text in answers.items():
        if not isinstance(text, str) or not text.strip():
            empty.append(item_id)
            continue
        # Trivial functions and classes are not targets but may still be described on request.
        code = data["methods"].get(item_id) or data["classes"].get(item_id) or {}
        code_hash = hashes.get(item_id) or code.get("hash")
        if code_hash is None:
            unknown.append(item_id)
            continue
        project.descriptions[item_id] = {"text": " ".join(text.split()), "hash": code_hash}
        saved += 1
    write_json(project.descriptions_path, project.descriptions, indent=0, sort_keys=True)
    if args.file is None:
        os.remove(answers_path)  # the default answers file is a one-batch hand-over
    skipped = f" Unknown ids skipped: {', '.join(unknown[:10])}" if unknown else ""
    if empty:
        skipped += f" Empty or non-text descriptions skipped: {', '.join(empty[:10])}"
    print(f"Saved {saved} descriptions.{skipped}")
    state = progress(data, project.descriptions, args.scope)
    print(f"Remaining in '{args.scope}' scope: {len(state.missing)} new, {len(state.outdated)} out of date.")


def list_endpoints(args: argparse.Namespace) -> None:
    methods = ProjectMap(args.root).data["methods"]
    endpoints = sorted(
        (method["endpoint"]["path"], method["endpoint"]["verb"], method_id)
        for method_id, method in methods.items()
        if method.get("endpoint")
    )
    for path, verb, method_id in endpoints:
        print(f"{verb:<7} {path:<45} {method_id}")
    triggers = sorted(
        (method["trigger"]["kind"], method["trigger"]["detail"], method_id)
        for method_id, method in methods.items()
        if method.get("trigger")
    )
    if triggers:
        print("\nTriggered automatically:")
        for kind, detail, method_id in triggers:
            print(f"{kind:<10} {detail[:35]:<35} {method_id}")


def find_trace_start(methods: Dict[str, Any], text: str) -> List[str]:
    """Function ids matching ``text``: an exact id, the only id containing it, or the only same-named function."""
    if text in methods:
        return [text]
    matches = [method_id for method_id in methods if text in method_id]
    if len(matches) > 1:
        name = text.rpartition("#")[2].partition("(")[0]
        same_name = [method_id for method_id in matches if method_id.partition("#")[2].startswith(name + "(")]
        if len(same_name) == 1:
            return same_name
    return matches


class CallTreePrinter:
    """Prints what a function calls, depth first, with descriptions, aspects and outside calls.

    A function's calls are listed the first time it appears; later appearances point back to it, so a
    helper called from many places does not repeat its whole subtree each time (which grows exponentially).
    """

    def __init__(self, project: ProjectMap, max_depth: int) -> None:
        self.methods = project.data["methods"]
        self.classes = project.data["classes"]
        self.descriptions = project.descriptions
        self.max_depth = max_depth
        self.expanded: Set[str] = set()  # functions whose calls are already listed above

    def print_tree(self, method_id: str, depth: int = 0, path: AbstractSet[str] = frozenset(), how: str = "") -> None:
        method = self.methods.get(method_id)
        if not method:
            return
        indent = "  " * (depth + 1)
        print("  " * depth + "- " + method_id + self._entry_label(method) + how + self._summary(method_id, method))
        for aspect in method.get("advisedBy", []):
            print(indent + "~ wrapped by aspect " + short_id(aspect))
        for ext in method.get("ext", []):
            print(indent + f"=> outside: {ext['type']}.{ext['call']} {ext.get('target') or ''}")
        if depth >= self.max_depth:
            if method["calls"]:
                print(indent + "...")
            return
        self.expanded.add(method_id)
        path = path | {method_id}
        for call in method["calls"]:
            if self._is_data_accessor(call["to"]):
                continue
            if call["to"] in path:
                print(indent + "- " + call["to"] + call_note(call) + "  (recursive, see above)")
            elif call["to"] in self.expanded:
                print(indent + "- " + call["to"] + call_note(call) + "  (its calls are listed above)")
            else:
                self.print_tree(call["to"], depth + 1, path, call_note(call))

    def _summary(self, method_id: str, method: Dict[str, Any]) -> str:
        text = (self.descriptions.get(method_id) or {}).get("text") or method.get("doc") or ""
        return "  -- " + text[:120] if text else ""

    @staticmethod
    def _entry_label(method: Dict[str, Any]) -> str:
        if method.get("trigger"):
            return f" [{method['trigger']['kind']}: {method['trigger']['detail']}]"
        if method.get("endpoint"):
            return f" [{method['endpoint']['verb']} {method['endpoint']['path']}]"
        return ""

    def _is_data_accessor(self, method_id: str) -> bool:
        target = self.methods.get(method_id)
        return bool(
            target
            and self.classes[target["cls"]]["layer"] in DATA_CLASS_LAYERS
            and DATA_ACCESSOR_NAME.match(target["name"])
        )


def print_trace(args: argparse.Namespace) -> None:
    project = ProjectMap(args.root)
    matches = find_trace_start(project.data["methods"], args.text)
    if not matches:
        sys.exit("No function id contains: " + args.text)
    if len(matches) > 1:
        print("Several matches, be more specific:")
        for method_id in matches[:30]:
            print("  " + method_id)
        return
    CallTreePrinter(project, args.depth).print_tree(matches[0])


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def add_command(name: str, summary: str, run: Callable[[argparse.Namespace], None]) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=summary)
        command.add_argument("root", help="project folder that was scanned")
        command.set_defaults(run=run)
        return command

    add_command("status", "count described, new and out-of-date items", show_status)
    pending = add_command("pending", "write the next batch to .project-map/pending.json", write_pending)
    pending.add_argument("--limit", type=int, default=40)
    pending.add_argument("--scope", default="core", choices=SCOPES)
    apply = add_command("apply", "save the descriptions from answers.json", apply_answers)
    apply.add_argument("--file", help="answers file to read instead of .project-map/answers.json (kept afterwards)")
    apply.add_argument("--scope", default="core", choices=SCOPES)
    add_command("endpoints", "list API endpoints, jobs and listeners", list_endpoints)
    trace = add_command("trace", "print the call tree of a function", print_trace)
    trace.add_argument("text", help="function id, or part of one such as 'OrderController#place'")
    trace.add_argument("--depth", type=int, default=6)

    args = parser.parse_args()
    args.root = os.path.abspath(args.root)
    return args


def main() -> None:
    args = parse_arguments()
    args.run(args)


if __name__ == "__main__":
    main()

"""Builds the self-contained HTML page from data.json, descriptions.json, flows.json and the viewer template."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from .descriptions import ScanData, current_hashes, readable_descriptions

DATA_PLACEHOLDER = "/*__DATA__*/null"


def viewer_descriptions(data: ScanData, saved: Any) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """Descriptions in the page's short form, ``{"t": text, "s": out of date}``, and how many are out of date.

    ``saved`` is the content of descriptions.json. Descriptions of code that no longer exists are left out.
    """
    hashes = current_hashes(data)
    shown, outdated = {}, 0
    for item_id, written in readable_descriptions(saved).items():
        if item_id not in hashes:
            continue
        is_outdated = written.get("hash") != hashes[item_id]
        outdated += is_outdated
        shown[item_id] = {"t": written.get("text", ""), "s": is_outdated}
    return shown, outdated


def viewer_flows(data: ScanData, flows: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Flows without the steps whose function was removed, and the titles of the flows that lost steps.

    ``flows`` is the content of flows.json, which is written by hand: anything that is not a flow with a
    list of ``{"m": function id}`` steps is left out (and counted as broken). Ids, titles and step texts are
    made strings, and a flow without an id gets one, so the page can always start and show it.
    """
    if not isinstance(flows, list):
        return [], (["flows.json (not a list of flows)"] if flows else [])
    shown: List[Dict[str, Any]] = []
    broken: List[str] = []
    for number, flow in enumerate(flows, start=1):
        if not isinstance(flow, dict):
            broken.append(f"flow {number} (not a flow)")
            continue
        flow_id = str(flow.get("id") or f"flow-{number}")
        title = str(flow.get("title") or flow_id)
        all_steps = flow.get("steps")
        if not isinstance(all_steps, list):
            all_steps = []
        steps = [
            {**step, "text": str(step.get("text") or "")}
            for step in all_steps
            if isinstance(step, dict) and isinstance(step.get("m"), str) and step["m"] in data["methods"]
        ]
        lost_steps = len(steps) < len(all_steps) or not all_steps
        if lost_steps:
            broken.append(title)
        if steps:
            shown.append({**flow, "id": flow_id, "title": title, "steps": steps, "outdated": lost_steps})
    return shown, broken


def render_page(template: str, data: ScanData) -> str:
    """The template with the data embedded as a JavaScript literal."""
    if DATA_PLACEHOLDER not in template:
        raise ValueError(f"viewer template has no {DATA_PLACEHOLDER} placeholder")
    # "</" is escaped so a "</script>" inside code snippets cannot end the page's script element, and "<!--"
    # so that "<!--" followed by "<script" cannot put the HTML parser in a state where the real end tag is
    # ignored. Both only occur inside JSON strings, where the escaped forms mean the same text.
    literal = (
        json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")
    )
    return template.replace(DATA_PLACEHOLDER, literal, 1)

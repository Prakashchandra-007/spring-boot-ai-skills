"""Builds the self-contained HTML page from data.json, descriptions.json, flows.json and the viewer template."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from .descriptions import Descriptions, ScanData, current_hashes

DATA_PLACEHOLDER = "/*__DATA__*/null"


def viewer_descriptions(data: ScanData, descriptions: Descriptions) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """Descriptions in the page's short form, ``{"t": text, "s": out of date}``, and how many are out of date.

    Descriptions of code that no longer exists are left out.
    """
    hashes = current_hashes(data)
    shown, outdated = {}, 0
    for item_id, written in descriptions.items():
        if item_id not in hashes:
            continue
        is_outdated = written.get("hash") != hashes[item_id]
        outdated += is_outdated
        shown[item_id] = {"t": written.get("text", ""), "s": is_outdated}
    return shown, outdated


def viewer_flows(data: ScanData, flows: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Flows without the steps whose function was removed, and the titles of the flows that lost steps."""
    shown, broken = [], []
    for flow in flows:
        all_steps = flow.get("steps", [])
        steps = [step for step in all_steps if step.get("m") in data["methods"]]
        lost_steps = len(steps) < len(all_steps)
        if lost_steps:
            broken.append(str(flow.get("title", flow.get("id"))))
        if steps:
            shown.append({**flow, "steps": steps, "outdated": lost_steps})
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

#!/usr/bin/env python3
"""Spring Boot code map: write .project-map/project-map.html, one page that opens offline in any browser.

Combines data.json (from scan.py), descriptions.json and flows.json with assets/viewer.html.

Usage: python3 build.py <project_root> [--title "My App"]
"""

from __future__ import annotations

import argparse
import os
import sys

from code_map.json_files import read_hand_edited_json, read_json
from code_map.page import render_page, viewer_descriptions, viewer_flows

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "viewer.html")
OUTPUT_FOLDER = ".project-map"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", help="project folder that was scanned")
    parser.add_argument("--title", help="name shown at the top of the page (default: the project folder name)")
    args = parser.parse_args()

    folder = os.path.join(os.path.abspath(args.root), OUTPUT_FOLDER)
    data = read_json(os.path.join(folder, "data.json"))
    if data is None:
        sys.exit("No scan found. Run scan.py first.")
    try:
        saved_descriptions = read_hand_edited_json(os.path.join(folder, "descriptions.json"), {})
        saved_flows = read_hand_edited_json(os.path.join(folder, "flows.json"), [])
    except ValueError as error:
        # Building anyway would replace a good page with one that has no descriptions or flows.
        sys.exit(f"Cannot build the page: {error}. Fix the file and run build.py again.")
    descriptions, outdated = viewer_descriptions(data, saved_descriptions)
    flows, broken_flows = viewer_flows(data, saved_flows)
    data["desc"] = descriptions
    data["flows"] = flows
    if args.title:
        data["meta"]["title"] = args.title

    with open(TEMPLATE, encoding="utf-8") as template:
        page = render_page(template.read(), data)
    page_path = os.path.join(folder, "project-map.html")
    with open(page_path, "w", encoding="utf-8") as output:
        output.write(page)

    size_mb = len(page.encode("utf-8")) / 1e6
    broken = (
        f" - flows to fix (steps whose function no longer exists, or no steps): {', '.join(broken_flows)}"
        if broken_flows
        else ""
    )
    print(
        f"Wrote {page_path} ({size_mb:.1f} MB). {len(descriptions)} descriptions ({outdated} out of date), "
        f"{len(flows)} flows{broken}."
    )


if __name__ == "__main__":
    main()

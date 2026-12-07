#!/usr/bin/env python3
"""
Spring Boot code map - page builder (stdlib only, offline).

Combines .project-map/data.json + descriptions.json + flows.json with the viewer template and writes
one self-contained file: .project-map/project-map.html (no internet needed to open it).

Usage: python3 build.py <project_root> [--title "My App"]
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "..", "assets", "viewer.html")
OUT_DIR = ".project-map"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    out = os.path.join(root, OUT_DIR)
    dp = os.path.join(out, "data.json")
    if not os.path.isfile(dp):
        sys.exit("No scan found. Run scan.py first.")
    data = json.load(open(dp, encoding="utf-8"))
    desc_p = os.path.join(out, "descriptions.json")
    desc = json.load(open(desc_p, encoding="utf-8")) if os.path.isfile(desc_p) else {}
    flows_p = os.path.join(out, "flows.json")
    flows = json.load(open(flows_p, encoding="utf-8")) if os.path.isfile(flows_p) else []

    # current hashes, to flag descriptions written for older code
    cur = {}
    for k, c in data["classes"].items():
        cur[k] = c["hash"]
    for k, m in data["methods"].items():
        cur[k] = m["hash"]
    for m in data["modules"]:
        ids = sorted(c for c, v in data["classes"].items() if v["module"] == m["id"])
        cur["module:" + m["id"]] = hashlib.sha1("|".join(ids).encode()).hexdigest()[:16]
    cur["app"] = hashlib.sha1("|".join(sorted(m["id"] for m in data["modules"])).encode()).hexdigest()[:16]
    vdesc, stale = {}, 0
    for k, d in desc.items():
        if k not in cur:
            continue  # code was removed
        s = d.get("hash") != cur[k]
        stale += s
        vdesc[k] = {"t": d.get("text", ""), "s": bool(s)}

    vflows, broken = [], []
    for f in flows:
        steps = [s for s in f.get("steps", []) if s.get("m") in data["methods"]]
        if len(steps) < len(f.get("steps", [])):
            broken.append(f.get("title", f.get("id")))
        if steps:
            g = dict(f)
            g["steps"] = steps
            g["outdated"] = len(steps) < len(f.get("steps", []))
            vflows.append(g)

    data["desc"] = vdesc
    data["flows"] = vflows
    if a.title:
        data["meta"]["title"] = a.title
    js = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    tpl = open(TEMPLATE, encoding="utf-8").read()
    if "/*__DATA__*/null" not in tpl:
        sys.exit("Template placeholder missing")
    html = tpl.replace("/*__DATA__*/null", js, 1)
    op = os.path.join(out, "project-map.html")
    open(op, "w", encoding="utf-8").write(html)
    print("Wrote %s (%.1f MB). %d descriptions (%d out of date), %d flows%s." % (
        op, len(html.encode("utf-8")) / 1e6, len(vdesc), stale, len(vflows),
        (" - flows with removed steps: " + ", ".join(broken)) if broken else ""))


if __name__ == "__main__":
    main()

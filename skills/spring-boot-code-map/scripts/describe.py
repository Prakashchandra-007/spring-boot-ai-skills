#!/usr/bin/env python3
"""
Spring Boot code map - description helper (stdlib only, offline).

Keeps .project-map/descriptions.json: one plain-English description per class, function, module and
for the whole app. Each description remembers the code hash it was written for, so after a re-scan
only new or changed code shows up as pending.

Commands:
  status   <root>                          counts: described / pending / out of date
  pending  <root> [--limit 40] [--scope core|all]
                                           writes .project-map/pending.json (a batch to describe)
  apply    <root> [--file answers.json]    merges {"id": "description", ...} into descriptions.json
  endpoints <root>                         lists every API endpoint and its handler
  trace    <root> <text> [--depth 6]       prints the call tree of a function (match by id substring)
"""
import argparse
import hashlib
import json
import os
import re
import sys

OUT_DIR = ".project-map"
CORE_LAYERS = {"controller", "service", "listener", "scheduler", "client", "security", "errorhandler", "component", "aspect"}
NO_METHOD_LAYERS = {"entity", "model", "exception"}


def load(root):
    out = os.path.join(root, OUT_DIR)
    dp = os.path.join(out, "data.json")
    if not os.path.isfile(dp):
        sys.exit("No scan found. Run scan.py first.")
    data = json.load(open(dp, encoding="utf-8"))
    desc_p = os.path.join(out, "descriptions.json")
    desc = json.load(open(desc_p, encoding="utf-8")) if os.path.isfile(desc_p) else {}
    return out, data, desc, desc_p


def short(mid):
    cls, rest = mid.split("#", 1)
    return cls.split(".")[-1] + "." + rest.split("(")[0]


def note(c):
    """Short text for how a call is made, when it isn't a plain method call."""
    bits = []
    if c.get("via"):
        bits.append("via %s %s" % (c["via"], c.get("topic") or ""))
    if c.get("remote"):
        bits.append("over HTTP to another service")
    if c.get("maybe"):
        bits.append("one of %s implementations" % c.get("of"))
    if c.get("selfCall"):
        bits.append("same-class call: %s NOT applied" % ", ".join(c["selfCall"]))
    return (" [" + "; ".join(b.strip() for b in bits) + "]") if bits else ""


def is_trivial(m, data):
    if m.get("builtin"):
        return True
    n = m["name"]
    span = (m.get("endLine") or m["line"]) - m["line"]
    if n in ("equals", "hashCode", "toString", "main"):
        return True
    if re.match(r"^(get|set|is|has|with)[A-Z]", n) and span <= 3:
        snip = m.get("snippet") or ""
        body = snip[snip.find("{") + 1:snip.rfind("}")] if "{" in snip else ""
        if re.fullmatch(r"\s*(return\s+(this\.)?\w+\s*;|this\.\w+\s*=\s*\w+\s*;(\s*return\s+this\s*;)?)\s*", body) or \
                (not snip and data["classes"].get(m["cls"], {}).get("layer") not in CORE_LAYERS):
            return True
    if m.get("ctor") and span <= 6:
        return True
    cls = data["classes"].get(m["cls"], {})
    if cls.get("layer") in NO_METHOD_LAYERS:
        return True
    if cls.get("kind") == "interface" and cls.get("implementedBy"):
        return True  # described on the implementation
    return False


def module_hash(data, mid):
    ids = sorted(c for c, v in data["classes"].items() if v["module"] == mid)
    return hashlib.sha1("|".join(ids).encode()).hexdigest()[:16]


def app_hash(data):
    return hashlib.sha1("|".join(sorted(m["id"] for m in data["modules"])).encode()).hexdigest()[:16]


def targets(data, scope):
    """All (id, kind, hash) that should have a description, in the order they should be written."""
    cls_items, meth_items = [], []
    for cid, c in data["classes"].items():
        if c["layer"] == "app":
            continue
        cls_items.append((cid, "class", c["hash"], c["layer"]))
    layer_rank = {l: i for i, l in enumerate(["controller", "listener", "scheduler", "service", "client",
                                              "component", "aspect", "security", "errorhandler", "repository", "mapper",
                                              "config", "util", "other"])}
    for mid, m in data["methods"].items():
        if is_trivial(m, data):
            continue
        c = data["classes"][m["cls"]]
        if scope == "core":
            if c["layer"] not in CORE_LAYERS:
                continue
            span = (m.get("endLine") or m["line"]) - m["line"]
            if "private" in m["mods"] and span < 5:
                continue
        meth_items.append((mid, "function", m["hash"], c["layer"]))
    cls_items.sort(key=lambda x: (layer_rank.get(x[3], 20), x[0]))
    meth_items.sort(key=lambda x: (0 if data["methods"][x[0]].get("endpoint") or data["methods"][x[0]].get("trigger") else 1,
                                   layer_rank.get(x[3], 20), x[0]))
    mods = [("module:" + m["id"], "module", module_hash(data, m["id"]), "") for m in data["modules"]]
    return [(i, k, h) for i, k, h, _ in cls_items + meth_items] + [(i, k, h) for i, k, h, _ in mods] + \
           [("app", "app", app_hash(data))]


def state(data, desc, scope):
    todo, stale, done = [], [], 0
    for i, k, h in targets(data, scope):
        d = desc.get(i)
        if not d:
            todo.append((i, k, h))
        elif d.get("hash") != h:
            stale.append((i, k, h))
        else:
            done += 1
    return todo, stale, done


def item_payload(data, desc, i, k):
    if k == "class":
        c = data["classes"][i]
        return {"id": i, "kind": "class", "layer": c["layer"], "type": c["kind"], "annotations": c["anns"],
                "annotationArgs": c.get("annArgs", {}), "javadoc": c.get("doc") or None,
                "extends": c.get("extends"), "implements": c.get("implements"),
                "fields": ["%s %s" % (f["type"], f["name"]) for f in c["fields"]][:40],
                "functions": [data["methods"][m]["name"] for m in c["methods"] if m in data["methods"]][:60],
                "file": c["file"]}
    if k == "function":
        m = data["methods"][i]
        return {"id": i, "kind": "function", "class": data["classes"][m["cls"]]["name"],
                "classLayer": data["classes"][m["cls"]]["layer"],
                "signature": "%s %s(%s)" % (m["ret"], m["name"], ", ".join("%s %s" % (p["type"], p["name"]) for p in m["params"])),
                "annotations": m.get("annArgs") or m["anns"], "endpoint": m.get("endpoint"),
                "trigger": m.get("trigger"), "javadoc": m.get("doc") or None,
                "calls": [short(c["to"]) + note(c) for c in m["calls"]],
                "wrappedByAspects": [short(x) for x in m.get("advisedBy", [])] or None,
                "aspectWraps": ("%d functions, e.g. %s" % (m["advises"], ", ".join(short(x) for x in m.get("advisesSample", [])[:8]))) if m.get("advises") else None,
                "outside": ["%s.%s %s" % (e["type"], e["call"], e.get("target") or "") for e in m.get("ext", [])],
                "code": m.get("snippet", "")[:4000]}
    if k == "module":
        mid = i.split(":", 1)[1]
        cls = [c for c in data["classes"].values() if c["module"] == mid]
        return {"id": i, "kind": "module", "classes": [{"name": c["name"], "layer": c["layer"],
                                                        "description": (desc.get(c["id"]) or {}).get("text")} for c in cls]}
    return {"id": "app", "kind": "app", "project": data["meta"]["project"],
            "modules": [{"name": m["name"], "description": (desc.get("module:" + m["id"]) or {}).get("text")}
                        for m in data["modules"]],
            "endpoints": data["meta"]["endpoints"]}


def cmd_status(a):
    out, data, desc, _ = load(a.root)
    for scope in ("core", "all"):
        todo, stale, done = state(data, desc, scope)
        print("%-4s scope: %d described, %d new to describe, %d out of date (code changed)" % (scope, done, len(todo), len(stale)))


def cmd_pending(a):
    out, data, desc, _ = load(a.root)
    todo, stale, done = state(data, desc, a.scope)
    queue = stale + todo
    # modules and app go last: they need class descriptions first
    first = [q for q in queue if q[1] in ("class", "function")]
    later = [q for q in queue if q[1] not in ("class", "function")]
    batch = (first[:a.limit]) if first else later[:a.limit]
    items = [item_payload(data, desc, i, k) for i, k, h in batch]
    for it, (i, k, h) in zip(items, batch):
        if i in desc:
            it["previousDescription"] = desc[i].get("text")
    pp = os.path.join(out, "pending.json")
    json.dump({"remaining_after_this_batch": len(queue) - len(batch), "items": items}, open(pp, "w", encoding="utf-8"), indent=1)
    print("%d items in this batch (%d out of date), %d more after it. Wrote %s" %
          (len(batch), sum(1 for b in batch if b in stale), len(queue) - len(batch), pp))
    if not batch:
        print("Nothing to describe - all done for scope '%s'." % a.scope)


def cmd_apply(a):
    out, data, desc, desc_p = load(a.root)
    fp = a.file or os.path.join(out, "answers.json")
    if not os.path.isfile(fp):
        sys.exit("No answers file at " + fp)
    ans = json.load(open(fp, encoding="utf-8"))
    hashes = {i: h for i, k, h in targets(data, "all")}
    ok, bad = 0, []
    for i, text in ans.items():
        if not isinstance(text, str) or not text.strip():
            continue
        if i in hashes:
            h = hashes[i]
        elif i in data["methods"]:
            h = data["methods"][i]["hash"]
        elif i in data["classes"]:
            h = data["classes"][i]["hash"]
        else:
            bad.append(i)
            continue
        desc[i] = {"text": " ".join(text.split()), "hash": h}
        ok += 1
    json.dump(desc, open(desc_p, "w", encoding="utf-8"), indent=0, sort_keys=True)
    if fp.endswith("answers.json"):
        os.remove(fp)
    print("Saved %d descriptions." % ok + (" Unknown ids skipped: %s" % ", ".join(bad[:10]) if bad else ""))
    todo, stale, done = state(data, desc, a.scope)
    print("Remaining in '%s' scope: %d new, %d out of date." % (a.scope, len(todo), len(stale)))


def cmd_endpoints(a):
    out, data, desc, _ = load(a.root)
    rows = [(m["endpoint"]["path"], m["endpoint"]["verb"], mid) for mid, m in data["methods"].items() if m.get("endpoint")]
    for path, verb, mid in sorted(rows):
        print("%-7s %-45s %s" % (verb, path, mid))
    trig = [(m["trigger"]["kind"], m["trigger"]["detail"], mid) for mid, m in data["methods"].items() if m.get("trigger")]
    if trig:
        print("\nTriggered automatically:")
        for k, d, mid in sorted(trig):
            print("%-10s %-35s %s" % (k, d[:35], mid))


def cmd_trace(a):
    out, data, desc, _ = load(a.root)
    hits = [mid for mid in data["methods"] if a.text in mid]
    if not hits:
        sys.exit("No function id contains: " + a.text)
    if len(hits) > 1 and not any(h == a.text for h in hits):
        exact = [h for h in hits if h.split("#")[1].startswith(a.text.split("#")[-1].split("(")[0] + "(")]
        if len(hits) > 1 and len(exact) != 1:
            print("Several matches, be more specific:")
            for h in hits[:30]:
                print("  " + h)
            return
        hits = exact
    root_id = hits[0] if a.text not in data["methods"] else a.text

    def walk(mid, depth, path, how=""):
        m = data["methods"].get(mid)
        if not m:
            return
        d = (desc.get(mid) or {}).get("text") or m.get("doc") or ""
        tag = ""
        if m.get("endpoint"):
            tag = " [%s %s]" % (m["endpoint"]["verb"], m["endpoint"]["path"])
        if m.get("trigger"):
            tag = " [%s: %s]" % (m["trigger"]["kind"], m["trigger"]["detail"])
        print("  " * depth + "- " + mid + tag + how + (("  -- " + d[:120]) if d else ""))
        for adv in m.get("advisedBy", []):
            print("  " * (depth + 1) + "~ wrapped by aspect " + short(adv))
        for e in m.get("ext", []):
            print("  " * (depth + 1) + "=> outside: %s.%s %s" % (e["type"], e["call"], e.get("target") or ""))
        if depth >= a.depth:
            if m["calls"]:
                print("  " * (depth + 1) + "...")
            return
        for c in m["calls"]:
            t = data["methods"].get(c["to"])
            if t and data["classes"][t["cls"]]["layer"] in ("model", "entity") and re.match(r"^(get|set|is|has)[A-Z]|^(builder|build|of|valueOf|values|toString|equals|hashCode)$", t["name"]):
                continue
            if c["to"] in path:
                print("  " * (depth + 1) + "- " + c["to"] + note(c) + "  (recursive, see above)")
                continue
            walk(c["to"], depth + 1, path | {c["to"]}, note(c))

    walk(root_id, 0, {root_id})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status"); p.add_argument("root"); p.set_defaults(f=cmd_status)
    p = sub.add_parser("pending"); p.add_argument("root"); p.add_argument("--limit", type=int, default=40)
    p.add_argument("--scope", default="core", choices=["core", "all"]); p.set_defaults(f=cmd_pending)
    p = sub.add_parser("apply"); p.add_argument("root"); p.add_argument("--file")
    p.add_argument("--scope", default="core", choices=["core", "all"]); p.set_defaults(f=cmd_apply)
    p = sub.add_parser("endpoints"); p.add_argument("root"); p.set_defaults(f=cmd_endpoints)
    p = sub.add_parser("trace"); p.add_argument("root"); p.add_argument("text"); p.add_argument("--depth", type=int, default=6)
    p.set_defaults(f=cmd_trace)
    a = ap.parse_args()
    a.root = os.path.abspath(a.root)
    a.f(a)


if __name__ == "__main__":
    main()

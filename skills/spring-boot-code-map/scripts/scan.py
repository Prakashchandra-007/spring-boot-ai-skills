#!/usr/bin/env python3
"""
Spring Boot code map - scanner.

Reads the Java source of a Spring Boot project and writes <project>/.project-map/data.json:
classes, functions, who-calls-what, API endpoints, scheduled jobs, message listeners and
calls to outside systems.

* Standard library only (Python 3.8+). No network access, nothing leaves the machine.
* Incremental: files are re-parsed only when their content changed (.project-map/cache.json).
* Records what changed since the previous scan (added / changed / removed classes and functions).

Usage:
  python3 scan.py <project_root> [--group-by auto|package|name] [--base-package com.acme]
                  [--snippet-lines 80] [--no-snippets] [--include-tests]
"""
import argparse
import bisect
import hashlib
import json
import os
import re
import sys
from datetime import datetime

PARSER_VERSION = 6
OUT_DIR = ".project-map"
SKIP_DIRS = {".git", "target", "build", "out", "node_modules", ".idea", ".gradle", ".project-map",
             "bin", ".mvn", ".vscode", "generated", "generated-sources", "dist"}
CALL_KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "new", "synchronized", "super",
                 "this", "throw", "try", "else", "do", "assert", "case", "instanceof", "yield"}
LAYER_WORDS = {"controller", "controllers", "service", "services", "repository", "repositories", "repo",
               "repos", "dao", "daos", "entity", "entities", "model", "models", "dto", "dtos", "config",
               "configuration", "configs", "util", "utils", "web", "api", "rest", "domain", "impl", "mapper",
               "mappers", "exception", "exceptions", "security", "client", "clients", "listener",
               "listeners", "job", "jobs", "scheduler", "consumer", "producer", "common", "core", "helper",
               "helpers", "constants", "enums", "request", "response", "resource", "resources", "integration",
               "adapter", "adapters", "messaging", "kafka", "event", "events", "handler", "handlers", "filter"}
NAME_SUFFIXES = sorted(["Controller", "RestController", "Resource", "ServiceImpl", "Service", "Impl", "Repository",
                        "Repo", "Dao", "DAO", "Entity", "Dto", "DTO", "Request", "Response", "Mapper", "Converter",
                        "Client", "Gateway", "Adapter", "Listener", "Consumer", "Producer", "Publisher", "Job",
                        "Scheduler", "Task", "Validator", "Helper", "Util", "Utils", "Config", "Configuration",
                        "Exception", "Handler", "Facade", "Manager", "Processor", "Event", "Filter", "Properties"],
                       key=len, reverse=True)
NOTABLE = {"KafkaTemplate": "kafka", "RestTemplate": "http", "WebClient": "http", "RestClient": "http",
           "JdbcTemplate": "sql", "NamedParameterJdbcTemplate": "sql", "JmsTemplate": "jms",
           "RabbitTemplate": "rabbit", "AmqpTemplate": "rabbit", "MongoTemplate": "mongo",
           "RedisTemplate": "redis", "StringRedisTemplate": "redis", "ApplicationEventPublisher": "event", "ApplicationContext": "event",
           "EntityManager": "sql", "StreamBridge": "stream", "JavaMailSender": "mail", "S3Client": "aws",
           "AmazonS3": "aws", "SqsTemplate": "aws", "SnsTemplate": "aws", "ElasticsearchOperations": "search",
           "HttpClient": "http", "OkHttpClient": "http", "CloseableHttpClient": "http"}
MAPPINGS = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "DeleteMapping": "DELETE",
            "PatchMapping": "PATCH", "RequestMapping": None}
TRIGGERS = {"Scheduled": "scheduled", "KafkaListener": "kafka", "JmsListener": "jms", "RabbitListener": "rabbit",
            "EventListener": "event", "TransactionalEventListener": "event", "SqsListener": "aws",
            "StreamListener": "stream", "PostConstruct": "startup", "Async": None}

# ----------------------------------------------------------------- low-level text helpers

def strip_code(src):
    """Return (kept, blank, docs). kept: comments -> spaces. blank: comments and string contents -> spaces.
    Both have exactly the same length as src so indices line up."""
    n = len(src)
    kept = list(src)
    blank = list(src)
    docs = []
    i = 0
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            j = n if j == -1 else j
            for k in range(i, j):
                kept[k] = " "
                blank[k] = " "
            i = j
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            j = n if j == -1 else j + 2
            if src.startswith("/**", i) and not src.startswith("/**/", i):
                docs.append((i, j, src[i:j]))
            for k in range(i, j):
                if src[k] != "\n":
                    kept[k] = " "
                    blank[k] = " "
            i = j
            continue
        if src.startswith('"""', i):
            j = src.find('"""', i + 3)
            j = n if j == -1 else j + 3
            for k in range(i + 3, max(i + 3, j - 3)):
                if src[k] != "\n":
                    blank[k] = " "
            i = j
            continue
        if c == '"' or c == "'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                if src[j] == "\\":
                    j += 1
                j += 1
            for k in range(i + 1, min(j, n)):
                blank[k] = " "
            i = j + 1
            continue
        i += 1
    return "".join(kept), "".join(blank), docs


def match_close(s, i):
    """Index of the bracket closing the one at s[i] ( ( [ { ). Returns len(s)-1 if unbalanced."""
    o = s[i]
    cl = {"(": ")", "{": "}", "[": "]"}[o]
    d = 0
    for j in range(i, len(s)):
        ch = s[j]
        if ch == o:
            d += 1
        elif ch == cl:
            d -= 1
            if d == 0:
                return j
    return len(s) - 1


def split_top(s, sep=",", angle=False):
    parts, depth, cur = [], 0, []
    opens = "([{<" if angle else "([{"
    closes = ")]}>" if angle else ")]}"
    for ch in s:
        if ch in opens:
            depth += 1
        elif ch in closes:
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


ANN_RE = re.compile(r"@\s*([A-Za-z_][\w.]*)")


def parse_annotations(hk, hb):
    out = []
    i = 0
    while True:
        m = ANN_RE.search(hb, i)
        if not m:
            break
        name = m.group(1)
        j = m.end()
        if name == "interface":
            i = j
            continue
        k = j
        while k < len(hb) and hb[k] in " \t\r\n":
            k += 1
        args = ""
        if k < len(hb) and hb[k] == "(":
            e = match_close(hb, k)
            args = " ".join(hk[k + 1:e].split())
            j = e + 1
        out.append([name.split(".")[-1], args])
        i = j
    return out


def remove_annotations(hb):
    res = []
    i = 0
    n = len(hb)
    while i < n:
        if hb[i] == "@":
            m = ANN_RE.match(hb, i)
            if m and m.group(1) != "interface":
                j = m.end()
                k = j
                while k < n and hb[k] in " \t\r\n":
                    k += 1
                if k < n and hb[k] == "(":
                    j = match_close(hb, k) + 1
                res.append(" ")
                i = j
                continue
        res.append(hb[i])
        i += 1
    return "".join(res)


def simple_type(t):
    if not t:
        return ""
    t = re.sub(r"<.*", "", t.strip()).replace("[]", "").replace("...", "").strip()
    return t.split(".")[-1] if t else ""


def generic_args(t):
    m = re.search(r"<(.*)>", t or "")
    return [simple_type(x) for x in split_top(m.group(1), angle=True)] if m else []


def clean_doc(text):
    text = re.sub(r"^/\*\*|\*/$", "", text.strip())
    lines = []
    for ln in text.splitlines():
        ln = re.sub(r"^\s*\*\s?", "", ln).strip()
        if ln.startswith("@"):
            break
        lines.append(ln)
    t = " ".join(" ".join(lines).split())
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\{@inheritDoc\}", "", t).strip()
    t = re.sub(r"\{@\w+\s+([^}]*)\}", r"\1", t)
    return t[:400]


def literals(args):
    return re.findall(r'"([^"]*)"', args or "")


def named_arg(args, name):
    m = re.search(r"\b" + name + r"\s*=\s*(\{[^}]*\}|\"[^\"]*\"|[^,)]+)", args or "")
    if not m:
        return None
    v = m.group(1).strip()
    lits = literals(v)
    return ", ".join(lits) if lits else v


def sha(s):
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:16]

# ----------------------------------------------------------------- file parser

TYPE_RE = re.compile(r"(?<![\w.$@])(class|interface|enum|record)\s+([A-Za-z_$][\w$]*)|@\s*interface\s+([A-Za-z_$][\w$]*)")
TYPE_IN_HEADER = re.compile(r"(?<![\w.$@])(class|interface|enum|record)\s+[A-Za-z_$]|@\s*interface\s")
METH_RE = re.compile(
    r"^\s*(?P<mods>(?:(?:public|protected|private|static|final|abstract|synchronized|native|default|strictfp)\s+)*)"
    r"(?:<(?P<tp>[^()]*?)>\s*)?"
    r"(?:(?P<ret>[A-Za-z_$][\w.$]*(?:\s*<[^()]*>)?(?:\s*\[\s*\])*)\s+)?"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>.*)\)\s*(?:\[\s*\])*\s*(?:throws\s+[\w.$,\s<>]+)?\s*(?:default\s+.*)?$",
    re.S)
FIELD_MODS = re.compile(r"\b(public|protected|private|static|final|transient|volatile)\b")
LOCAL_RE = re.compile(r"(?<![\w.$])([A-Z][\w$]*(?:\.[A-Z][\w$]*)*(?:\s*<[^;(){}=]*?>)?(?:\s*\[\s*\])*)\s+([a-z_$][\w$]*)\s*(?=[=;:,)])")
VAR_RE = re.compile(r"\bvar\s+([a-z_$][\w$]*)\s*=\s*new\s+([A-Z][\w$]*)")
RECV_RE = re.compile(r"(?<![\w.$])(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\.\s*([A-Za-z_$][\w$]*)\s*\(")
BARE_RE = re.compile(r"(?<![\w.$@:])([a-z_$][\w$]*)\s*\(")
REF_RE = re.compile(r"(?<![\w.$])(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)\s*::\s*([A-Za-z_$][\w$]*)")


def parse_params(ptext):
    out = []
    for p in split_top(ptext, angle=True):
        p = " ".join(remove_annotations(p).replace("final ", " ").split())
        if not p:
            continue
        p = p.replace("...", "[] ")
        m = re.match(r"^(.+?)\s+([A-Za-z_$][\w$]*)$", p)
        if m:
            out.append({"type": " ".join(m.group(1).split()), "name": m.group(2)})
    return out


def parse_file(src, rel, opts):
    kept, blank, docs = strip_code(src)
    nl = [i for i, ch in enumerate(src) if ch == "\n"]
    line_of = lambda idx: bisect.bisect_right(nl, idx - 1) + 1  # noqa: E731
    pkg_m = re.search(r"^\s*package\s+([\w.]+)\s*;", blank, re.M)
    pkg = pkg_m.group(1) if pkg_m else ""
    imports = re.findall(r"^\s*import\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;", blank, re.M)

    # ---- type declarations
    types = []
    for m in TYPE_RE.finditer(blank):
        kind = m.group(1) or "annotation"
        name = m.group(2) or m.group(3)
        i = m.end()
        depth = 0
        brace = None
        while i < len(blank):
            ch = blank[i]
            if ch in "(<":
                depth += 1
            elif ch in ")>":
                depth -= 1
            elif ch == "{" and depth <= 0:
                brace = i
                break
            elif ch == ";" and depth <= 0:
                break
            i += 1
        if brace is None:
            continue
        end = match_close(blank, brace)
        s = m.start() - 1
        while s >= 0 and blank[s] not in ";{}":
            s -= 1
        start = s + 1
        header_b = blank[m.end():brace]
        types.append({"kind": kind, "name": name, "start": start, "decl": m.start(), "bs": brace, "be": end,
                      "anns": parse_annotations(kept[start:m.start()], blank[start:m.start()]),
                      "header": " ".join(remove_annotations(header_b).split())})
    types.sort(key=lambda t: t["bs"])
    stack = []
    for t in types:
        while stack and not (stack[-1]["bs"] < t["bs"] < stack[-1]["be"]):
            stack.pop()
        t["parent"] = stack[-1]["name_full"] if stack else None
        t["name_full"] = (stack[-1]["name_full"] + "." + t["name"]) if stack else t["name"]
        stack.append(t)

    classes = []
    for t in types:
        h = t["header"]
        ext, impls = None, []
        em = re.search(r"\bextends\s+(.+?)(?=\s+implements\b|\s+permits\b|$)", h)
        im = re.search(r"\bimplements\s+(.+?)(?=\s+permits\b|$)", h)
        if em:
            sups = split_top(em.group(1), angle=True)
            if t["kind"] == "interface":
                impls += sups
            else:
                ext = sups[0] if sups else None
        if im:
            impls += split_top(im.group(1), angle=True)
        doc = ""
        for d0, d1, dt in docs:
            if t["start"] <= d0 and d1 <= t["decl"]:
                doc = clean_doc(dt)
        cls = {"name": t["name_full"], "simple": t["name"], "kind": t["kind"], "pkg": pkg,
               "fqcn": (pkg + "." if pkg else "") + t["name_full"], "parent": t["parent"],
               "anns": t["anns"], "extends": ext, "implements": impls, "line": line_of(t["decl"]), "file": rel,
               "doc": doc, "fields": [], "methods": [], "imports": imports}
        parse_members(cls, t, src, kept, blank, docs, line_of, opts)
        cls["hash"] = sha(t["header"] + "|" + json.dumps(cls["anns"]) + "|" +
                          "|".join(f["type"] + " " + f["name"] for f in cls["fields"]) + "|" +
                          "|".join(mm["hash"] for mm in cls["methods"]))
        classes.append(cls)
    return {"pkg": pkg, "imports": imports, "classes": classes}


def parse_members(cls, t, src, kept, blank, docs, line_of, opts):
    bs, be = t["bs"], t["be"]
    i = bs + 1
    start = i
    paren = 0
    skip_first = t["kind"] == "enum"
    while i < be:
        ch = blank[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
        elif paren == 0 and ch == ";":
            if skip_first:
                skip_first = False
            else:
                handle_member(cls, start, i, None, src, kept, blank, docs, line_of, opts)
            start = i + 1
        elif paren == 0 and ch == "{":
            close = match_close(blank, i)
            hb = remove_annotations(blank[start:i])
            if skip_first and "(" not in hb.split("{")[0] and not TYPE_IN_HEADER.search(hb):
                i = close + 1  # enum constant body
                continue
            if "=" in hb or "->" in hb:
                i = close + 1  # field initialised with a block: keep reading until ';'
                continue
            if not TYPE_IN_HEADER.search(hb):
                handle_member(cls, start, i, (i, close), src, kept, blank, docs, line_of, opts)
            i = close + 1
            start = i
            continue
        i += 1


def handle_member(cls, start, end, block, src, kept, blank, docs, line_of, opts):
    hb = blank[start:end]
    hk = kept[start:end]
    if not hb.strip():
        return
    anns = parse_annotations(hk, hb)
    sig = " ".join(remove_annotations(hb).split())
    if not sig or sig in ("static",):
        return
    first_paren = sig.find("(")
    eq = sig.find("=")
    if first_paren == -1 or (eq != -1 and eq < first_paren):
        # field
        f = FIELD_MODS.sub(" ", sig.split("=")[0]).strip()
        m = re.match(r"^(.+?)\s+([A-Za-z_$][\w$]*)$", " ".join(f.split()))
        if m and "," not in m.group(2):
            fname = m.group(2)
            vm = re.search(r"\b" + re.escape(fname) + r"\s*=\s*\"([^\"]*)\"\s*$", " ".join(hk.split()))
            cls["fields"].append({"type": " ".join(m.group(1).split()), "name": fname,
                                  "anns": [a[0] for a in anns], "annArgs": {a[0]: a[1] for a in anns if a[1]},
                                  "value": vm.group(1) if vm else None, "static": " static " in " " + sig + " "})
        return
    m = METH_RE.match(sig)
    if not m:
        return
    name = m.group("name")
    ret = m.group("ret")
    is_ctor = ret is None and name == cls["simple"]
    if ret is None and not is_ctor:
        return
    if ret is not None and ret.strip() in ("new", "return", "else"):
        return
    params = parse_params(m.group("params"))
    mods = m.group("mods").split()
    doc = ""
    for d0, d1, dt in docs:
        if start <= d0 and d1 <= end:
            doc = clean_doc(dt)
    # first non-space char of the header after the javadoc
    hs = start
    while hs < end and src[hs] in " \t\r\n":
        hs += 1
    for d0, d1, dt in docs:
        if start <= d0 and d1 <= end:
            hs = d1
            while hs < end and src[hs] in " \t\r\n":
                hs += 1
    bend = block[1] + 1 if block else end + 1
    raw = src[hs:bend]
    meth = {"name": "<init>" if is_ctor else name, "ctor": is_ctor, "ret": " ".join(ret.split()) if ret else "",
            "params": params, "mods": mods, "anns": anns, "doc": doc, "line": line_of(hs),
            "endLine": line_of(bend - 1), "abstract": block is None,
            "hash": sha(" ".join(raw.split())), "calls": [], "locals": {}}
    if opts.get("snippets", True):
        lines = raw.splitlines()
        limit = opts.get("snippet_lines", 80)
        if lines:
            ind = min((len(l) - len(l.lstrip()) for l in lines[1:] if l.strip()), default=0)
            body = [lines[0]] + [l[ind:] if len(l) >= ind else l.lstrip() for l in lines[1:]]
            if len(body) > limit:
                body = body[:limit] + ["    // ... (%d more lines)" % (len(body) - limit)]
            meth["snippet"] = "\n".join(body)
    if block:
        b0, b1 = block
        bb = blank[b0:b1 + 1]
        bk = kept[b0:b1 + 1]
        loc = {}
        for lm in LOCAL_RE.finditer(bb):
            if lm.group(1) not in ("return", "new"):
                loc[lm.group(2)] = " ".join(lm.group(1).split())
        for vm in VAR_RE.finditer(bb):
            loc[vm.group(1)] = vm.group(2)
        meth["locals"] = loc
        calls = []

        def arity_and_lit(paren_idx):
            e = match_close(bb, paren_idx)
            inner = bb[paren_idx + 1:e]
            n = 0 if not inner.strip() else len(split_top(inner))
            lm2 = re.match(r'\s*"([^"]*)"', bk[paren_idx + 1:e])
            return n, (lm2.group(1) if lm2 else None)

        def args_of(paren_idx):
            """Raw text (comments removed, strings kept) of each top-level argument, max 4."""
            e = match_close(bb, paren_idx)
            out, depth, st = [], 0, paren_idx + 1
            for j in range(paren_idx + 1, e):
                ch = bb[j]
                if ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                elif ch == "," and depth == 0:
                    out.append(" ".join(bk[st:j].split())[:160])
                    st = j + 1
            last = " ".join(bk[st:e].split())
            if last:
                out.append(last[:160])
            return out[:4]

        for cm in RECV_RE.finditer(bb):
            a, lit = arity_and_lit(cm.end() - 1)
            calls.append({"r": cm.group(1), "m": cm.group(2), "a": a, "l": line_of(b0 + cm.start()), "s": lit,
                          "args": args_of(cm.end() - 1)})
        for cm in BARE_RE.finditer(bb):
            nm = cm.group(1)
            if nm in CALL_KEYWORDS:
                continue
            if re.search(r"\bnew\s*$", bb[max(0, cm.start() - 8):cm.start()]):
                continue
            a, lit = arity_and_lit(cm.end() - 1)
            calls.append({"r": None, "m": nm, "a": a, "l": line_of(b0 + cm.start()), "s": lit})
        for cm in REF_RE.finditer(bb):
            if cm.group(2) == "new":
                continue
            calls.append({"r": cm.group(1), "m": cm.group(2), "a": -1, "l": line_of(b0 + cm.start()), "s": None})
        calls.sort(key=lambda c: c["l"])
        meth["calls"] = calls
        meth["news"] = list(dict.fromkeys(re.findall(r"\bnew\s+([A-Z][\w$]*(?:\.[A-Z][\w$]*)*)\s*[<(]", bb)))[:20]
    cls["methods"].append(meth)


def load_properties(root, groups):
    """Flatten application*/bootstrap* .properties and .yml files so ${...} placeholders can be resolved."""
    props, files = {}, []
    for g in (groups or ["."]):
        rd = os.path.join(root, g, "src", "main", "resources")
        if not os.path.isdir(rd):
            continue
        names = sorted(os.listdir(rd), key=lambda x: (not re.match(r"application\.(properties|ya?ml)$", x), x))
        for fn in names:
            if re.match(r"(application|bootstrap).*\.(properties|ya?ml)$", fn):
                files.append(os.path.join(rd, fn))
    for fp in files:
        try:
            txt = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if fp.endswith(".properties"):
            for ln in txt.splitlines():
                ln = ln.strip()
                if not ln or ln[0] in "#!":
                    continue
                m = re.match(r"([^=:\s]+)\s*[=:]\s*(.*)$", ln)
                if m:
                    props.setdefault(m.group(1), m.group(2).strip())
        else:
            stack = []
            for ln in txt.splitlines():
                st = ln.strip()
                if not st or st.startswith("#") or st == "---" or st.startswith("-"):
                    if st == "---":
                        stack = []
                    continue
                ind = len(ln) - len(ln.lstrip())
                m = re.match(r"\s*([\w.\-\[\]]+)\s*:\s*(.*)$", ln)
                if not m:
                    continue
                while stack and stack[-1][0] >= ind:
                    stack.pop()
                key = ".".join([k for _, k in stack] + [m.group(1)])
                val = m.group(2).strip()
                if val and not val.startswith(("|", ">")):
                    val = re.sub(r"\s+#.*$", "", val).strip().strip("'\"")
                    props.setdefault(key, val)
                else:
                    stack.append((ind, m.group(1)))
    return props


def ann_str(args, keys=("value",)):
    """First string value of an annotation attribute: @X("a"), @X(value = "a"), @X(name = "a")."""
    if not args:
        return None
    for k in keys:
        v = named_arg(args, k)
        if v:
            return v.split(", ")[0]
    if not re.match(r"\s*\w+\s*=", args):
        lits = literals(args)
        return lits[0] if lits else None
    return None


def ann_values(args, keys):
    """Raw values of an annotation attribute (e.g. topics = {"a", B.C}) as a list of expressions."""
    if not args:
        return []
    val = None
    for k in keys:
        m = re.search(r"\b" + k + r"\s*=\s*(\{[^}]*\}|\"[^\"]*\"|[^,)]+)", args)
        if m:
            val = m.group(1).strip()
            break
    if val is None:
        if re.match(r"\s*\w+\s*=", args):
            return []
        val = args.strip()
    if val.startswith("{"):
        return split_top(val[1:-1])
    return [val]


def glob_rx(p):
    return re.compile("^" + re.escape(p).replace(r"\*", ".*") + "$")


def type_rx(p):
    """AspectJ type pattern -> regex over a fully qualified (or simple) class name."""
    p = p.strip().rstrip("+")
    if p in ("*", "..*", "*..*"):
        return re.compile(r".*")
    rx = re.escape(p).replace(r"\.\.", "\x00").replace(r"\*", "[^.]*").replace("\x00", r"(?:\.[^.]+)*\.")
    return re.compile("^" + rx + "$")


def split_ops(expr, ops):
    """Split a pointcut expression on top-level operators (outside parentheses)."""
    parts, depth, cur, i = [], 0, "", 0
    while i < len(expr):
        ch = expr[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        hit = None
        if depth == 0:
            for op in ops:
                if expr.startswith(op, i):
                    hit = op
                    break
        if hit:
            parts.append(cur)
            cur = ""
            i += len(hit)
            continue
        cur += ch
        i += 1
    parts.append(cur)
    return [x.strip() for x in parts if x.strip()]

# ----------------------------------------------------------------- project discovery

def find_java_files(root, include_tests):
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
        rel_dp = os.path.relpath(dp, root).replace(os.sep, "/")
        if not include_tests and ("/src/test/" in "/" + rel_dp + "/" or rel_dp.startswith("src/test")):
            continue
        for fn in fns:
            if fn.endswith(".java") and fn != "package-info.java" and fn != "module-info.java":
                out.append(os.path.join(dp, fn))
    return sorted(out)


def group_of(rel):
    """Build module (Maven/Gradle sub-project) a file belongs to: the path before src/main/java."""
    p = "/" + rel
    idx = p.find("/src/main/java/")
    if idx == -1:
        idx = p.find("/src/")
    if idx <= 0:
        return "."
    return p[1:idx]


def read_versions(root, groups):
    info = {"springBoot": None, "java": None, "buildTool": None}
    cands = []
    for g in ["."] + [g for g in groups if g != "."]:
        for f in ("pom.xml", "build.gradle", "build.gradle.kts"):
            p = os.path.join(root, g, f)
            if os.path.isfile(p):
                cands.append(p)
    for p in cands:
        try:
            txt = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if p.endswith("pom.xml"):
            info["buildTool"] = info["buildTool"] or "Maven"
            m = re.search(r"<artifactId>spring-boot-starter-parent</artifactId>\s*<version>([^<]+)</version>", txt) or \
                re.search(r"<artifactId>spring-boot-dependencies</artifactId>\s*<version>([^<]+)</version>", txt) or \
                re.search(r"<spring-boot\.version>([^<]+)</spring-boot\.version>", txt)
            if m and not info["springBoot"]:
                info["springBoot"] = m.group(1).strip()
            m = re.search(r"<java\.version>([^<]+)</java\.version>", txt) or \
                re.search(r"<maven\.compiler\.(?:source|release)>([^<]+)<", txt)
            if m and not info["java"]:
                info["java"] = m.group(1).strip()
        else:
            info["buildTool"] = info["buildTool"] or "Gradle"
            m = re.search(r"org\.springframework\.boot['\"]?\)?\s*version\s*['\"]([^'\"]+)", txt)
            if m and not info["springBoot"]:
                info["springBoot"] = m.group(1)
            m = re.search(r"(?:sourceCompatibility|languageVersion\.set\(JavaLanguageVersion\.of)\s*[=(]?\s*['\"]?(?:JavaVersion\.VERSION_)?([\d_.]+)", txt)
            if m and not info["java"]:
                info["java"] = m.group(1).replace("_", ".")
    return info


def common_prefix(pkgs):
    parts = [p.split(".") for p in pkgs if p]
    if not parts:
        return ""
    out = []
    for segs in zip(*parts):
        if all(s == segs[0] for s in segs):
            out.append(segs[0])
        else:
            break
    return ".".join(out)


def title_case(s):
    s = re.sub(r"[_\-]+", " ", s)
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)
    return " ".join(w[:1].upper() + w[1:] for w in s.split()) or s


def name_stem(simple):
    s = simple.split(".")[-1]
    s = re.sub(r"^(Abstract|Base|Default|I(?=[A-Z][a-z]))", "", s)
    changed = True
    while changed:
        changed = False
        for suf in NAME_SUFFIXES:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[:-len(suf)]
                changed = True
                break
    return s

# ----------------------------------------------------------------- classification

def ann_names(c):
    return {a[0] for a in c["anns"]}


def classify(c, all_meth_anns):
    a = ann_names(c)
    n = c["simple"]
    sup = " ".join([c.get("extends") or ""] + c.get("implements", []))
    if "SpringBootApplication" in a:
        return "app"
    if a & {"RestControllerAdvice", "ControllerAdvice"}:
        return "errorhandler"
    if "Aspect" in a:
        return "aspect"
    if a & {"RestController", "Controller"}:
        return "controller"
    if "FeignClient" in a or "HttpExchange" in a:
        return "client"
    mapstruct = any(i.startswith("org.mapstruct") for i in c.get("imports", []))
    if "Repository" in a or re.search(r"\b\w*(Repository|JpaSpecificationExecutor|BaseMapper|IService)\b", sup) or \
            (c["kind"] == "interface" and re.search(r"(Repository|Repo|Dao|DAO)$", n)) or \
            (c["kind"] == "interface" and not mapstruct and ("Mapper" in a or re.search(r"Mapper$", n))) or \
            (c["kind"] == "class" and re.search(r"(Dao|DAO|DaoImpl|RepositoryImpl)$", n)):
        return "repository"
    if a & {"Entity", "Table", "Document", "MappedSuperclass", "Embeddable"}:
        return "entity"
    if a & {"Configuration", "EnableWebSecurity", "ConfigurationProperties"}:
        return "config"
    if all_meth_anns & {"KafkaListener", "JmsListener", "RabbitListener", "SqsListener", "StreamListener"} or \
            re.search(r"(Listener|Consumer)$", n):
        return "listener"
    if "Scheduled" in all_meth_anns and "Service" not in a:
        return "scheduler"
    if re.search(r"(Job|Scheduler|Task)$", n) and "Service" not in a:
        return "scheduler"
    if re.search(r"(Filter|Interceptor)$", n) or re.search(r"\b(OncePerRequestFilter|Filter|HandlerInterceptor)\b", sup):
        return "security"
    if "Service" in a or re.search(r"(Service|ServiceImpl|Facade|Manager)$", n):
        return "service"
    if re.search(r"(Client|Gateway|Adapter|Connector|Proxy)$", n):
        return "client"
    if re.search(r"(Publisher|Producer|Sender)$", n):
        return "client"
    if re.search(r"(Mapper|Converter|Assembler|Transformer)$", n) or "Mapper" in a:
        return "mapper"
    if re.search(r"(Exception|Error)$", n) or re.search(r"(Exception|Throwable)\b", sup):
        return "exception"
    if a & {"Component", "Named"}:
        return "component"
    if c["kind"] in ("enum", "record") or re.search(r"(Dto|DTO|Request|Response|Event|Command|Payload|Model|Vo|VO|Form)$", n) \
            or a & {"Data", "Value", "Builder", "Getter", "Setter", "AllArgsConstructor", "NoArgsConstructor"}:
        return "model"
    last_pkg = c["pkg"].split(".")[-1].lower() if c["pkg"] else ""
    if last_pkg in ("model", "models", "entity", "entities", "domain", "dto", "dtos", "vo", "po", "bo", "bean", "beans",
                    "pojo", "param", "params", "request", "response", "payload", "form", "query", "result", "bo"):
        return "model"
    names = [m["name"] for m in c["methods"] if not m.get("ctor")]
    if c["kind"] == "class" and (c["fields"] or names) and all(
            re.match(r"^(get|set|is|has)[A-Z_]|^(equals|hashCode|toString|canEqual|builder|of|from|valueOf|values|clone)$", x) for x in names):
        return "model"
    if re.search(r"(Util|Utils|Helper|Constants|Validator)$", n):
        return "util" if not n.endswith("Validator") else "component"
    if c["kind"] == "annotation":
        return "util"
    return "other"

# ----------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--group-by", default="auto", choices=["auto", "package", "name"])
    ap.add_argument("--base-package", default=None)
    ap.add_argument("--snippet-lines", type=int, default=80)
    ap.add_argument("--no-snippets", action="store_true")
    ap.add_argument("--include-tests", action="store_true")
    ap.add_argument("--beans", default=None, help="optional JSON from Spring Boot Actuator /actuator/beans, to resolve which implementation is injected where")
    ap.add_argument("--exclude", default="", help="comma-separated path parts to skip, e.g. generated,legacy-batch")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        sys.exit("Not a folder: " + root)
    out = os.path.join(root, OUT_DIR)
    os.makedirs(out, exist_ok=True)
    opts = {"snippets": not args.no_snippets, "snippet_lines": args.snippet_lines}
    opt_key = json.dumps(opts, sort_keys=True)

    cache_p = os.path.join(out, "cache.json")
    cache = {}
    if os.path.isfile(cache_p):
        try:
            cache = json.load(open(cache_p, encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
    if cache.get("_v") != PARSER_VERSION or cache.get("_opts") != opt_key:
        cache = {}
    files_cache = cache.get("files", {})

    files = find_java_files(root, args.include_tests)
    excl = [x.strip() for x in args.exclude.split(",") if x.strip()]
    if excl:
        files = [f for f in files if not any(x in os.path.relpath(f, root).replace(os.sep, "/") for x in excl)]
    opt_key = json.dumps(dict(opts, exclude=excl), sort_keys=True)
    if not files:
        sys.exit("No .java files found under " + root)
    parsed, reparsed, new_cache = {}, 0, {}
    for fp in files:
        rel = os.path.relpath(fp, root).replace(os.sep, "/")
        try:
            raw = open(fp, "rb").read()
        except OSError:
            continue
        h = hashlib.sha1(raw).hexdigest()
        ent = files_cache.get(rel)
        if ent and ent.get("h") == h:
            res = ent["r"]
        else:
            try:
                res = parse_file(raw.decode("utf-8", "replace").replace("\r\n", "\n"), rel, opts)
            except Exception as e:  # never let one odd file stop the scan
                print("  ! could not parse %s: %s" % (rel, e), file=sys.stderr)
                res = {"pkg": "", "imports": [], "classes": []}
            reparsed += 1
        new_cache[rel] = {"h": h, "r": res}
        parsed[rel] = res
    json.dump({"_v": PARSER_VERSION, "_opts": opt_key, "files": new_cache}, open(cache_p, "w", encoding="utf-8"),
              separators=(",", ":"))

    # ---------- global index
    classes = {}
    for rel, res in parsed.items():
        for c in res["classes"]:
            c = dict(c)
            c["group"] = group_of(rel)
            classes[c["fqcn"]] = c
    by_simple = {}
    for fq, c in classes.items():
        by_simple.setdefault(c["simple"], []).append(fq)
        if c["name"] != c["simple"]:
            by_simple.setdefault(c["name"], []).append(fq)

    def resolve_type(t, ctx):
        if not t:
            return None
        raw = re.sub(r"<.*", "", t.strip()).replace("[]", "").strip()
        if raw in classes:
            return raw
        st = raw.split(".")[-1]
        cands = by_simple.get(raw) or by_simple.get(st)
        if not cands:
            return None
        if len(cands) == 1:
            return cands[0]
        if ctx:
            for imp in ctx["imports"]:
                if imp in cands:
                    return imp
                if imp.endswith(".*"):
                    for cnd in cands:
                        if cnd.rsplit(".", 1)[0] == imp[:-2]:
                            return cnd
            for cnd in cands:
                if classes[cnd]["pkg"] == ctx["pkg"]:
                    return cnd
            for cnd in cands:
                if classes[cnd]["group"] == ctx["group"]:
                    return cnd
        return cands[0]

    # supertypes / implementations
    impls_of = {}
    for fq, c in classes.items():
        c["_super"] = resolve_type(c["extends"], c) if c["extends"] else None
        c["_ifaces"] = [x for x in (resolve_type(i, c) for i in c["implements"]) if x]
        for i in c["_ifaces"]:
            impls_of.setdefault(i, []).append(fq)

    # layers
    for fq, c in classes.items():
        mann = set()
        for m in c["methods"]:
            mann |= {a[0] for a in m["anns"]}
        c["layer"] = classify(c, mann)
    for fq, c in classes.items():  # interfaces take the layer of their implementation
        if c["kind"] == "interface" and c["layer"] in ("other", "model", "util", "component"):
            imps = impls_of.get(fq, [])
            if imps:
                c["layer"] = classes[imps[0]]["layer"]
    # nested classes default to their outer class's layer when unclassified
    for fq, c in classes.items():
        if c["parent"] and c["layer"] in ("other", "util", "component"):
            outer = (c["pkg"] + "." if c["pkg"] else "") + c["parent"]
            if outer in classes:
                c["layer"] = "model" if classes[outer]["layer"] in ("model", "entity") else classes[outer]["layer"]

    # ---------- modules
    groups = sorted({c["group"] for c in classes.values()})
    multi = len(groups) > 1
    group_base = {}
    for g in groups:
        gcls = [c for c in classes.values() if c["group"] == g]
        if args.base_package:
            group_base[g] = args.base_package
            continue
        apps = [c["pkg"] for c in gcls if "SpringBootApplication" in ann_names(c)]
        group_base[g] = common_prefix(apps) if apps else common_prefix([c["pkg"] for c in gcls])
    mode_of = {}
    for g in groups:
        gcls = [c for c in classes.values() if c["group"] == g]
        base = group_base[g]
        if args.group_by != "auto":
            mode_of[g] = args.group_by
            continue
        firsts = []
        for c in gcls:
            rest = c["pkg"][len(base):].lstrip(".") if c["pkg"].startswith(base) else c["pkg"]
            if rest:
                firsts.append(rest.split(".")[0].lower())
        layered = sum(1 for f in firsts if f in LAYER_WORDS)
        mode_of[g] = "name" if firsts and layered / len(firsts) > 0.6 else "package"
    # name-mode: group classes by the business word in their name (OrderController + OrderService -> "Order").
    # Very large layered apps get grouped by the leading domain word instead (OmsOrder, OmsCart -> "Oms").
    first_word = lambda st: (re.match(r"[A-Z]{2,}(?=[A-Z][a-z])|[A-Z][a-z0-9]*|[a-z0-9]+", st).group(0) if st else st)  # noqa: E731
    stem_key = {}
    for g in groups:
        if mode_of[g] != "name":
            continue
        cnt = {}
        for c in classes.values():
            if c["group"] == g and not c["parent"]:
                st = name_stem(c["simple"])
                cnt[st] = cnt.get(st, 0) + 1
        real = [st for st, n in cnt.items() if n >= 2]
        if len(real) > 12:
            fw_stems = {}
            for st in cnt:
                fw_stems.setdefault(first_word(st), set()).add(st)
            for st in cnt:
                fw = first_word(st)
                stem_key[(g, st)] = fw if len(fw_stems[fw]) >= 2 else st
        else:
            for st, n in cnt.items():
                stem_key[(g, st)] = st if n >= 2 else "shared"
        # tiny groups -> shared (only when there are many groups)
        sizes = {}
        for st, k in list(stem_key.items()):
            if st[0] == g:
                sizes[k] = sizes.get(k, 0) + cnt[st[1]]
        limit = 3 if len(sizes) > 20 else 2
        for st, k in list(stem_key.items()):
            if st[0] == g and sizes.get(k, 0) < limit:
                stem_key[st] = "shared"
    modules = {}
    for fq, c in classes.items():
        g = c["group"]
        base = group_base[g]
        if mode_of[g] == "package":
            rest = c["pkg"][len(base):].lstrip(".") if base and c["pkg"].startswith(base) else (c["pkg"] if not base else "")
            seg = rest.split(".")[0] if rest else "core"
            if seg.lower() in LAYER_WORDS and seg.lower() not in ("common", "core"):
                if c["layer"] in ("config", "app", "errorhandler", "security", "util"):
                    seg = "core"
                else:
                    # a layer folder sitting next to feature folders -> use class name stem instead
                    st = name_stem((c["parent"] or c["simple"]).split(".")[0])
                    seg = st if st and st[0].isupper() else seg
        else:
            st = name_stem((c["parent"] or c["simple"]).split(".")[0])
            seg = stem_key.get((g, st), "shared")
            if c["layer"] in ("config", "app", "errorhandler", "security", "exception", "util"):
                seg = "core" if c["layer"] != "exception" else seg
        mid = (g + "/" if multi else "") + seg.lower()
        c["module"] = mid
        if mid not in modules:
            modules[mid] = {"id": mid, "name": title_case(seg), "group": g if multi else None}

    # ---------- Spring configuration values, String constants and bean names (used to resolve wiring)
    props = load_properties(root, groups)
    consts, const_by_name = {}, {}
    for fq, c in classes.items():
        for f in c["fields"]:
            if f.get("value") is not None:
                consts[(fq, f["name"])] = f["value"]
                const_by_name.setdefault(f["name"], []).append(f["value"])

    def resolve_str(expr, ctx):
        """The plain string an argument / annotation value stands for, when it can be known statically."""
        if expr is None:
            return None
        e = expr.strip()
        val = None
        m0 = re.fullmatch(r'"([^"]*)"', e)
        if m0:
            val = m0.group(1)
        else:
            m1 = re.fullmatch(r"(?:([A-Z][\w$.]*)\.)?([A-Za-z_$][\w$]*)", e)
            if not m1:
                return None
            cname, n = m1.groups()
            if cname:
                cfq = resolve_type(cname, ctx)
                if cfq:
                    val = consts.get((cfq, n))
            else:
                if ctx and (ctx["fqcn"], n) in consts:
                    val = consts[(ctx["fqcn"], n)]
                elif ctx:
                    for f in ctx["fields"]:
                        if f["name"] == n and "Value" in (f.get("annArgs") or {}):
                            val = ann_str(f["annArgs"]["Value"])
            if val is None and not cname:
                cands = const_by_name.get(n, [])
                if len(set(cands)) == 1:
                    val = cands[0]
            if val is None:
                return None

        def ph(mm):
            key, colon, dflt = mm.group(1).partition(":")
            v = props.get(key.strip())
            return str(v) if v is not None else (dflt if colon else mm.group(0))
        return re.sub(r"\$\{([^}]*)\}", ph, val)

    STEREO = {"Component", "Service", "Repository", "Controller", "RestController", "Named", "Configuration"}
    decap = lambda n: n if (len(n) > 1 and n[0].isupper() and n[1].isupper()) else n[:1].lower() + n[1:]  # noqa: E731
    bean_names, primary, bean_deps = {}, set(), {}
    for fq, c in classes.items():
        an = ann_names(c)
        if an & STEREO:
            nm = None
            for a in c["anns"]:
                if a[0] in STEREO and a[1]:
                    nm = ann_str(a[1], ("value",))
            bean_names[nm or decap(c["simple"])] = fq
        if "Primary" in an:
            primary.add(fq)
    if args.beans:
        try:
            bj = json.load(open(args.beans, encoding="utf-8"))
            allb = {}
            for cv in (bj.get("contexts", {}) if isinstance(bj, dict) else {}).values():
                allb.update(cv.get("beans", {}))
            clean = lambda t: re.sub(r"\$\$.*$", "", t or "")  # noqa: E731
            for bn, b in allb.items():
                if clean(b.get("type")) in classes:
                    bean_names[bn] = clean(b.get("type"))
            for bn, b in allb.items():
                t = clean(b.get("type"))
                if t in classes:
                    bean_deps[t] = {clean(allb[d].get("type")) for d in b.get("dependencies", []) if d in allb}
            print("Read %d beans from %s" % (len(allb), args.beans))
        except (OSError, ValueError) as e:
            print("  ! could not read --beans file: %s" % e, file=sys.stderr)

    # ---------- resolve calls
    methods = {}
    meth_by_cls = {}

    def mid_of(fq, m):
        sig = ",".join(simple_type(p["type"]) for p in m["params"])
        return "%s#%s(%s)" % (fq, m["name"], sig)

    for fq, c in classes.items():
        lst = []
        for m in c["methods"]:
            mid = mid_of(fq, m)
            if mid in methods:  # duplicate signature (rare parse quirk)
                mid = mid + "@" + str(m["line"])
            m["_id"] = mid
            lst.append(m)
        meth_by_cls[fq] = lst

    created_by = {}
    PROXY_ANNS = {"Transactional", "Async", "Cacheable", "CachePut", "CacheEvict", "Retryable", "PreAuthorize",
                  "Secured", "RolesAllowed", "Timed", "CircuitBreaker", "RateLimiter", "Bulkhead"}
    method_anns = {}
    for fq, c in classes.items():
        cls_proxy = ann_names(c) & PROXY_ANNS
        for m in meth_by_cls[fq]:
            an = {a[0] for a in m["anns"]}
            if "private" not in m["mods"] and not m["ctor"]:
                an |= cls_proxy
            method_anns[m["_id"]] = an
            if "Bean" in an:
                produced = None
                for nw in m.get("news", []):
                    produced = resolve_type(nw, c)
                    if produced:
                        break
                produced = produced or resolve_type(m["ret"], c)
                if produced:
                    bargs = dict((a[0], a[1]) for a in m["anns"]).get("Bean", "")
                    bean_names[ann_str(bargs, ("name", "value")) or m["name"]] = produced
                    if "Primary" in an:
                        primary.add(produced)
                    created_by.setdefault(produced, []).append(m["_id"])

    for fq in created_by:  # classes Spring creates through @Bean methods are Spring components too
        if classes[fq]["layer"] in ("other", "util", "model"):
            classes[fq]["layer"] = "component"

    def field_meta(fq, name, depth=0):
        c = classes.get(fq)
        if not c or depth > 5:
            return None
        for f in c["fields"]:
            if f["name"] == name:
                return f
        return field_meta(c["_super"], name, depth + 1) if c["_super"] else None

    def pick_impls(iface, caller, recv):
        """Which implementation(s) of an interface a call reaches: @Qualifier, bean name = field name,
        actuator beans, @Primary - otherwise all of them (marked as 'maybe')."""
        imps = impls_of.get(iface, [])
        if len(imps) <= 1:
            return imps, False
        f = field_meta(caller, recv) if recv else None
        if f:
            aa = f.get("annArgs") or {}
            q = aa.get("Qualifier") or aa.get("Resource") or aa.get("Named")
            qn = None
            if q:
                qn = ann_str(q, ("value", "name"))
            for nm in (qn, f["name"]):
                if nm and bean_names.get(nm) in imps:
                    return [bean_names[nm]], False
        deps = bean_deps.get(caller)
        if deps:
            hit = [i for i in imps if i in deps]
            if len(hit) == 1:
                return hit, False
        pr = [i for i in imps if i in primary]
        if len(pr) == 1:
            return pr, False
        return imps[:6], True

    def fields_of(fq, seen=None):
        seen = seen or set()
        if fq in seen or fq not in classes:
            return {}
        seen.add(fq)
        c = classes[fq]
        f = {}
        if c["_super"]:
            f.update(fields_of(c["_super"], seen))
        if c["parent"]:
            outer = (c["pkg"] + "." if c["pkg"] else "") + c["parent"]
            for k, v in fields_of(outer, seen).items():
                f.setdefault(k, v)
        for fl in c["fields"]:
            f[fl["name"]] = fl["type"]
        return f

    synthetic = {}

    def find_method(fq, name, arity, depth=0):
        if fq not in classes or depth > 6:
            return None
        cands = [m for m in meth_by_cls.get(fq, []) if m["name"] == name]
        if cands:
            exact = [m for m in cands if len(m["params"]) == arity or arity < 0] or \
                    [m for m in cands if any("..." in p["type"] or "[]" in p["type"] for p in m["params"])] or cands
            return exact[0]["_id"]
        c = classes[fq]
        if c["_super"]:
            r = find_method(c["_super"], name, arity, depth + 1)
            if r:
                return r
        for i in c["_ifaces"]:
            r = find_method(i, name, arity, depth + 1)
            if r:
                return r
        return None

    def to_impl(fq, name, arity, target_id):
        c = classes.get(fq)
        if c and c["kind"] == "interface":
            imps = impls_of.get(fq, [])
            if len(imps) == 1:
                r = find_method(imps[0], name, arity)
                if r:
                    return r
        return target_id

    for fq, c in classes.items():
        flds = fields_of(fq)
        for m in meth_by_cls[fq]:
            ctx = {p["name"]: p["type"] for p in m["params"]}
            out_calls, ext, seen = [], [], set()
            for call in m["calls"]:
                r, name, ar = call["r"], call["m"], call["a"]
                tfq = None
                ttype = None
                if r is None or r == "this":
                    tfq = fq
                elif r == "super":
                    tfq = c["_super"]
                else:
                    ttype = m["locals"].get(r) or ctx.get(r) or flds.get(r)
                    if ttype is None and r[:1].isupper():
                        ttype = r
                    if ttype:
                        tfq = resolve_type(ttype, c)
                if tfq:
                    tid = find_method(tfq, name, ar)
                    if tid is None and r is None and c["parent"]:
                        outer = (c["pkg"] + "." if c["pkg"] else "") + c["parent"]
                        tid = find_method(outer, name, ar)
                    if tid is None and classes[tfq]["layer"] == "repository" and r not in (None, "this", "super"):
                        tid = "%s#%s(*)" % (tfq, name)
                        if tid not in synthetic:
                            synthetic[tid] = {"cls": tfq, "name": name, "builtin": True}
                    if tid:
                        targets = [(tid, {})]
                        tc = classes.get(tfq)
                        if tc and tc["kind"] == "interface" and impls_of.get(tfq):
                            imps, maybe = pick_impls(tfq, fq, r if r not in (None, "this", "super") else None)
                            t2 = []
                            for imp in imps:
                                rr = find_method(imp, name, ar)
                                if rr:
                                    t2.append((rr, {"maybe": True, "of": len(imps)} if maybe else {}))
                            if t2:
                                targets = t2
                        for tid2, flags in targets:
                            if tid2 == m["_id"] and r is not None:
                                continue
                            if tid2 in seen:
                                continue
                            seen.add(tid2)
                            ce = {"to": tid2, "line": call["l"]}
                            ce.update(flags)
                            if (r is None or r == "this") and tid2.split("#")[0] == fq:
                                pa = sorted(method_anns.get(tid2, set()) & PROXY_ANNS)
                                if pa:
                                    ce["selfCall"] = pa
                            out_calls.append(ce)
                    continue
                st = simple_type(ttype) if ttype else ""
                if st in NOTABLE and name not in ("toString", "hashCode", "equals"):
                    kind = NOTABLE[st]
                    a0 = call.get("args") or []
                    target = call.get("s")
                    if a0 and kind in ("kafka", "jms", "stream", "aws"):
                        pr_ = re.match(r"new\s+ProducerRecord\s*(?:<[^>]*>)?\s*\(\s*([^,]+)", a0[0])
                        target = resolve_str(pr_.group(1) if pr_ else a0[0], c) or target
                    if a0 and kind == "rabbit":
                        target = resolve_str(a0[1] if len(a0) >= 3 else a0[0], c) or target
                    e = {"kind": kind, "type": st, "call": name, "target": target, "line": call["l"]}
                    if kind == "event":
                        if name != "publishEvent":
                            continue
                        et = None
                        if a0:
                            mm = re.match(r"new\s+([A-Z][\w$.]*)", a0[0])
                            if mm:
                                et = mm.group(1)
                            elif re.fullmatch(r"[a-z_$][\w$]*", a0[0]):
                                et = m["locals"].get(a0[0]) or ctx.get(a0[0]) or flds.get(a0[0])
                        e["eventType"] = resolve_type(et, c) if et else None
                        e["target"] = simple_type(et) if et else target
                    ext.append(e)
            m["_calls"] = out_calls
            m["_ext"] = ext

    # ---------- assemble output
    def endpoint_of(c, m):
        base_path = ""
        for a in c["anns"]:
            if a[0] == "RequestMapping":
                lits = literals(named_arg(a[1], "value") or named_arg(a[1], "path") or a[1])
                base_path = lits[0] if lits else ""
        for a in m["anns"]:
            if a[0] in MAPPINGS:
                verb = MAPPINGS[a[0]]
                if verb is None:
                    vm = re.search(r"RequestMethod\.(\w+)", a[1])
                    verb = vm.group(1) if vm else "ANY"
                pv = named_arg(a[1], "value") or named_arg(a[1], "path")
                lits = literals(pv) if pv and '"' in (pv or "") else (pv.split(", ") if pv else literals(a[1].split("=")[0] if "=" not in a[1] else ""))
                if not lits and "=" not in a[1]:
                    lits = literals(a[1])
                p = lits[0] if lits else ""
                full = "/" + "/".join(x.strip("/") for x in (base_path, p) if x and x.strip("/"))
                return {"verb": verb, "path": full if full != "/" or not (base_path or p) else "/"}
        return None

    def trigger_of(c, m):
        for a in m["anns"]:
            if a[0] == "Scheduled":
                for k in ("cron", "fixedRate", "fixedDelay", "fixedRateString", "fixedDelayString"):
                    v = named_arg(a[1], k)
                    if v:
                        return {"kind": "scheduled", "detail": "%s = %s" % (k, v)}
                return {"kind": "scheduled", "detail": a[1]}
            if a[0] in TRIGGERS and TRIGGERS[a[0]]:
                if a[0] in ("EventListener", "TransactionalEventListener"):
                    types = [x[:-6].split(".")[-1] for x in ann_values(a[1], ("classes", "value")) if x.endswith(".class")]
                    if not types and m["params"]:
                        types = [simple_type(m["params"][0]["type"])]
                    return {"kind": "event", "detail": ", ".join(types)}
                raw = ann_values(a[1], ("topics", "queues", "destination", "value"))
                shown = []
                for x in raw:
                    rv = resolve_str(x, c)
                    shown.append(rv if rv and rv == x.strip('"') else ("%s (%s)" % (rv, x.strip('"')) if rv else x.strip('"')))
                return {"kind": TRIGGERS[a[0]], "detail": ", ".join(shown) or (a[1] or "")}
        return None

    out_classes, out_methods = {}, {}
    for fq, c in classes.items():
        feign = None
        for a in c["anns"]:
            if a[0] == "FeignClient":
                feign = named_arg(a[1], "url") or named_arg(a[1], "name") or named_arg(a[1], "value") or \
                        (literals(a[1])[0] if literals(a[1]) else a[1])
        out_classes[fq] = {"id": fq, "name": c["name"], "pkg": c["pkg"], "kind": c["kind"], "layer": c["layer"],
                           "module": c["module"], "group": c["group"], "file": c["file"], "line": c["line"],
                           "anns": [a[0] for a in c["anns"]], "annArgs": {a[0]: a[1] for a in c["anns"] if a[1]},
                           "doc": c["doc"], "extends": c["_super"] or c["extends"],
                           "implements": c["_ifaces"] or c["implements"], "implementedBy": impls_of.get(fq, []),
                           "fields": [{"name": f["name"], "type": f["type"], "ref": resolve_type(f["type"], c)}
                                      for f in c["fields"]],
                           "methods": [m["_id"] for m in meth_by_cls[fq]], "hash": c["hash"], "feign": feign,
                           "createdBy": created_by.get(fq, []), "primary": fq in primary}
        for m in meth_by_cls[fq]:
            om = {"id": m["_id"], "cls": fq, "name": m["name"], "ctor": m["ctor"], "ret": m["ret"],
                  "params": m["params"], "mods": m["mods"], "anns": [a[0] for a in m["anns"]],
                  "annArgs": {a[0]: a[1] for a in m["anns"] if a[1]}, "doc": m["doc"], "line": m["line"],
                  "endLine": m["endLine"], "abstract": m["abstract"], "hash": m["hash"], "calls": m["_calls"],
                  "ext": m["_ext"], "endpoint": endpoint_of(c, m), "trigger": trigger_of(c, m)}
            if c["layer"] == "client" and feign and om["endpoint"]:
                om["ext"] = [{"kind": "http", "type": "Feign", "call": om["endpoint"]["verb"] + " " + om["endpoint"]["path"],
                              "target": feign, "line": m["line"]}]
                om["outbound"] = om["endpoint"]
                om["endpoint"] = None
            if "snippet" in m:
                om["snippet"] = m["snippet"]
            out_methods[m["_id"]] = om
    # ---------- link Feign clients to the API they call in another service of this repo
    norm = lambda p: re.sub(r"\{[^}]*\}", "{}", (p or "/").rstrip("/") or "/")  # noqa: E731
    eps = [(om["cls"], om["endpoint"]["verb"], norm(om["endpoint"]["path"]), mid2)
           for mid2, om in out_methods.items() if om.get("endpoint")]
    linked = 0
    for mid2, om in out_methods.items():
        ob = om.get("outbound")
        if not ob:
            continue
        fname = (out_classes[om["cls"]].get("feign") or "").strip()
        cands = [e for e in eps if e[1] in (ob["verb"], "ANY")]
        same_grp = [e for e in cands if fname and (out_classes[e[0]]["group"] == fname or
                                                   out_classes[e[0]]["group"].split("/")[-1] == fname)]
        fp = norm(ob["path"])
        best = None
        for e in (same_grp or cands):
            if e[2] == fp:
                best = e
                break
            if fp.endswith(e[2]) and (same_grp or re.search(r"/[A-Za-z]", e[2])) and e[2] != "/":
                if best is None or len(e[2]) > len(best[2]):
                    best = e
        if best and best[3] != mid2:
            om["calls"].append({"to": best[3], "line": om["line"], "remote": True})
            linked += 1

    # ---------- link message senders / event publishers to their listeners
    listen = {}
    LKIND = {"KafkaListener": "kafka", "JmsListener": "jms", "RabbitListener": "rabbit", "SqsListener": "aws"}
    for fq, c in classes.items():
        for m in meth_by_cls[fq]:
            for a in m["anns"]:
                if a[0] in LKIND:
                    for v in ann_values(a[1], ("topics", "destination", "queues", "value")):
                        rv = resolve_str(v, c)
                        for t in (re.split(r"\s*,\s*", rv) if rv else []):
                            listen.setdefault((LKIND[a[0]], t), []).append(m["_id"])
                if a[0] in ("EventListener", "TransactionalEventListener"):
                    types = [x[:-6] for x in ann_values(a[1], ("classes", "value")) if x.endswith(".class")]
                    if not types and m["params"]:
                        types = [m["params"][0]["type"]]
                    for t in types:
                        r2 = resolve_type(t, c)
                        if r2:
                            listen.setdefault(("event", r2), []).append(m["_id"])
            if m["name"] == "onApplicationEvent" and m["params"]:
                r2 = resolve_type(m["params"][0]["type"], c)
                if r2:
                    listen.setdefault(("event", r2), []).append(m["_id"])
    msg_links = 0
    for mid2, om in out_methods.items():
        for e in om.get("ext", []):
            keys = []
            if e["kind"] in ("kafka", "jms", "rabbit", "aws", "stream") and e.get("target") and \
                    re.match(r"(send|convertAndSend|publish)", e["call"]):
                keys = [(e["kind"], e["target"])]
            elif e["kind"] == "event" and e.get("eventType"):
                t, chain = e["eventType"], []
                while t and t in classes and t not in chain:
                    chain.append(t)
                    t = classes[t]["_super"]
                keys = [("event", t) for t in chain]
            for k in keys:
                for lid in listen.get(k, []):
                    if lid != mid2 and not any(c2["to"] == lid for c2 in om["calls"]):
                        om["calls"].append({"to": lid, "line": e["line"], "via": e["kind"], "topic": e.get("target")})
                        e["linked"] = True
                        msg_links += 1

    # ---------- aspects (AOP): which functions each @Around/@Before/... advice wraps
    BEAN_LAYERS = {"controller", "service", "repository", "component", "client", "listener", "scheduler",
                   "security", "errorhandler", "mapper"}
    cand = []
    for fq, c in classes.items():
        if c["layer"] in BEAN_LAYERS or fq in created_by:
            sups, t = [fq], fq
            while t in classes and classes[t]["_super"] and classes[t]["_super"] not in sups:
                t = classes[t]["_super"]
                sups.append(t)
            sups += [i for x in sups if x in classes for i in classes[x]["_ifaces"]]
            bn = [k for k, v in bean_names.items() if v == fq]
            for m in meth_by_cls[fq]:
                if m["ctor"] or "private" in m["mods"] or "static" in m["mods"]:
                    continue
                cand.append((m["_id"], fq, sups, m["name"], method_anns.get(m["_id"], set()), ann_names(c), bn, m["mods"]))
    pointcuts = {}
    aspect_advice = []
    for fq, c in classes.items():
        if "Aspect" not in ann_names(c):
            continue
        for m in meth_by_cls[fq]:
            for a in m["anns"]:
                one = ann_str(a[1], ("value", "pointcut"))
                lits = [one] if one else []
                if a[0] == "Pointcut" and lits:
                    pointcuts[m["name"]] = (lits[0], fq)
                    pointcuts[c["simple"] + "." + m["name"]] = (lits[0], fq)
                    pointcuts[fq + "." + m["name"]] = (lits[0], fq)
                if a[0] in ("Around", "Before", "After", "AfterReturning", "AfterThrowing") and lits:
                    aspect_advice.append((m["_id"], a[0], lits[0], fq, {p["name"]: p["type"] for p in m["params"]}))

    def eval_pc(expr, afq, params, depth=0):
        """Set of candidate method ids matched, or None when the expression can't restrict anything statically."""
        expr = expr.strip()
        if depth > 8 or not expr:
            return None
        while expr.startswith("(") and match_close(expr, 0) == len(expr) - 1:
            expr = expr[1:-1].strip()
        ors = split_ops(expr, ("||", " or "))
        if len(ors) > 1:
            rs = [eval_pc(x, afq, params, depth + 1) for x in ors]
            return None if any(r_ is None for r_ in rs) else set().union(*rs)
        ands = split_ops(expr, ("&&", " and "))
        if len(ands) > 1:
            rs = [r_ for r_ in (eval_pc(x, afq, params, depth + 1) for x in ands) if r_ is not None]
            return set.intersection(*rs) if rs else None
        if expr.startswith("!"):
            return None
        m = re.match(r"(execution|within|@annotation|@within|@target|bean|args|this|target|@args)\s*\((.*)\)$", expr, re.S)
        if not m:
            ref = re.match(r"([\w.$]+)\s*\(.*\)$", expr, re.S)
            if ref:
                k = ref.group(1)
                pc = pointcuts.get(afq + "." + k) or pointcuts.get(k) or pointcuts.get(k.split(".")[-1])
                if pc:
                    return eval_pc(pc[0], pc[1], params, depth + 1)
            return None
        kind, inner = m.group(1), m.group(2).strip()
        if kind in ("args", "this", "target", "@args"):
            return None
        if kind in ("@annotation", "@within", "@target"):
            an = inner
            if re.fullmatch(r"[a-z_$][\w$]*", an) and an in params:
                an = params[an]
            an = simple_type(an)
            if kind == "@annotation":
                return {x[0] for x in cand if an in x[4]}
            return {x[0] for x in cand if an in x[5]}
        if kind == "bean":
            rx = glob_rx(inner)
            return {x[0] for x in cand if any(rx.match(b) for b in x[6])}
        if kind == "within":
            rx = type_rx(inner)
            return {x[0] for x in cand if rx.match(x[1]) or rx.match(x[1].split(".")[-1])}
        em = re.match(r"(.*?)([\w.*$+]+)\s*\((.*)\)\s*(?:throws.*)?$", inner, re.S)
        if not em:
            return None
        head, dm = em.group(1).split(), em.group(2)
        tpat, mpat = (dm.rsplit(".", 1) if "." in dm.replace("..", "\x00") else ("*", dm))
        if "\x00" in tpat:
            tpat = tpat.replace("\x00", "..")
        trx, mrx = type_rx(tpat), glob_rx(mpat)
        need_public = "public" in head
        return {x[0] for x in cand if mrx.match(x[3]) and (not need_public or "public" in x[7] or "default" in x[7])
                and any(trx.match(t) or trx.match(t.split(".")[-1]) for t in x[2])}

    advised = {}
    aop_links = 0
    for aid, akind, expr, afq, params in aspect_advice:
        hit = eval_pc(expr, afq, params)
        if not hit:
            continue
        hit.discard(aid)
        out_methods[aid]["advises"] = len(hit)
        out_methods[aid]["advisesSample"] = sorted(hit)[:200]
        out_methods[aid]["adviceKind"] = akind
        for h in hit:
            advised.setdefault(h, []).append(aid)
            aop_links += 1
    for mid2, aids in advised.items():
        if mid2 in out_methods:
            out_methods[mid2]["advisedBy"] = aids
    # same-class calls skip the aspect too
    for mid2, om in out_methods.items():
        for ce in om["calls"]:
            if ce["to"] in advised and ce["to"].split("#")[0] == om["cls"] and not ce.get("via") and not ce.get("remote"):
                ce["selfCall"] = sorted(set(ce.get("selfCall", [])) | {"aspect"})

    for tid, s in synthetic.items():
        out_methods[tid] = {"id": tid, "cls": s["cls"], "name": s["name"], "ctor": False, "ret": "", "params": [],
                            "mods": ["public"], "anns": [], "annArgs": {}, "doc": "", "line": out_classes[s["cls"]]["line"],
                            "endLine": None, "abstract": True, "hash": "builtin", "calls": [], "ext": [],
                            "endpoint": None, "trigger": None, "builtin": True}
        out_classes[s["cls"]]["methods"].append(tid)

    # ---------- changes vs previous scan
    data_p = os.path.join(out, "data.json")
    prev = None
    if os.path.isfile(data_p):
        try:
            prev = json.load(open(data_p, encoding="utf-8"))
        except (OSError, ValueError):
            prev = None
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    real_change = False
    if prev:
        pc, pm = prev.get("classes", {}), prev.get("methods", {})
        changes = {"since": prev.get("meta", {}).get("scannedAt"), "at": now,
                   "addedClasses": sorted(k for k in out_classes if k not in pc),
                   "removedClasses": sorted([{"id": k, "name": v["name"]} for k, v in pc.items() if k not in out_classes],
                                            key=lambda x: x["id"]),
                   "added": sorted(k for k, v in out_methods.items() if k not in pm and not v.get("builtin")),
                   "changed": sorted(k for k, v in out_methods.items() if k in pm and pm[k].get("hash") != v["hash"]),
                   "removed": sorted([{"id": k, "name": v["name"], "cls": v["cls"]} for k, v in pm.items()
                                      if k not in out_methods and not v.get("builtin")], key=lambda x: x["id"])}
        real_change = any(changes[k] for k in ("addedClasses", "removedClasses", "added", "changed", "removed"))
        if not real_change:
            changes = prev.get("changes") or changes  # keep showing the last real change set
            if changes is not None:
                changes = dict(changes)
                changes["lastCheck"] = now
    else:
        changes = {"since": None, "at": now, "first": True, "addedClasses": [], "removedClasses": [], "added": [],
                   "changed": [], "removed": []}

    imports_all = [i for c in classes.values() for i in c["imports"]]
    jak = sum(1 for i in imports_all if i.startswith("jakarta."))
    jav = sum(1 for i in imports_all if re.match(r"javax\.(persistence|validation|servlet|annotation|transaction|inject)", i))
    ver = read_versions(root, groups)
    apps = [fq for fq, c in out_classes.items() if c["layer"] == "app"]
    counts = {}
    for c in out_classes.values():
        counts[c["layer"]] = counts.get(c["layer"], 0) + 1
    meta = {"project": os.path.basename(root), "root": root, "scannedAt": now, "parser": PARSER_VERSION,
            "javaFiles": len(files), "reparsed": reparsed, "groups": groups if multi else [],
            "apps": apps, "modes": mode_of, "basePackages": group_base, "springBoot": ver["springBoot"],
            "java": ver["java"], "buildTool": ver["buildTool"],
            "namespace": "jakarta" if jak > jav else ("javax" if jav else None), "counts": counts,
            "methods": sum(1 for m in out_methods.values() if not m.get("builtin")),
            "endpoints": sum(1 for m in out_methods.values() if m.get("endpoint")),
            "links": {"feign": linked, "messaging": msg_links, "aspects": aop_links},
            "properties": len(props)}
    data = {"meta": meta, "modules": sorted(modules.values(), key=lambda m: (m["group"] or "", m["name"])),
            "classes": out_classes, "methods": out_methods, "changes": changes}
    json.dump(data, open(data_p, "w", encoding="utf-8"), separators=(",", ":"))

    hist_p = os.path.join(out, "history.json")
    hist = []
    if os.path.isfile(hist_p):
        try:
            hist = json.load(open(hist_p, encoding="utf-8"))
        except (OSError, ValueError):
            hist = []
    if prev is None or real_change:
        hist.append({"at": now, "classes": len(out_classes), "methods": meta["methods"],
                     "added": len(changes["added"]), "changed": len(changes["changed"]), "removed": len(changes["removed"])})
    json.dump(hist[-50:], open(hist_p, "w", encoding="utf-8"), indent=1)

    print("Scanned %d Java files (%d re-parsed), %d classes, %d functions, %d API endpoints, %d modules%s."
          % (len(files), reparsed, len(out_classes), meta["methods"], meta["endpoints"], len(modules),
             (" in %d build modules" % len(groups)) if multi else ""))
    print("Spring Boot %s, Java %s, %s imports." % (ver["springBoot"] or "?", ver["java"] or "?", meta["namespace"] or "?"))
    if linked:
        print("Linked %d Feign client calls to the API they call in another service." % linked)
    if msg_links:
        print("Linked %d message/event sends to their listeners (Kafka, JMS, RabbitMQ, Spring events)." % msg_links)
    if aspect_advice:
        print("Found %d aspect advice(s) wrapping %d functions." % (len(aspect_advice), len(advised)))
    if prev:
        print("Changes since last scan: %d new classes, %d removed classes, %d new / %d changed / %d removed functions."
              % (len(changes["addedClasses"]), len(changes["removedClasses"]), len(changes["added"]),
                 len(changes["changed"]), len(changes["removed"])))
    print("Wrote " + data_p)


if __name__ == "__main__":
    main()

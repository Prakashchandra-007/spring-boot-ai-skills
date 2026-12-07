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

PARSER_VERSION = 5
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
           "RedisTemplate": "redis", "StringRedisTemplate": "redis", "ApplicationEventPublisher": "event",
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
            cls["fields"].append({"type": " ".join(m.group(1).split()), "name": m.group(2),
                                  "anns": [a[0] for a in anns]})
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

        for cm in RECV_RE.finditer(bb):
            a, lit = arity_and_lit(cm.end() - 1)
            calls.append({"r": cm.group(1), "m": cm.group(2), "a": a, "l": line_of(b0 + cm.start()), "s": lit})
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
    cls["methods"].append(meth)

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
                        tid = to_impl(tfq, name, ar, tid)
                        if tid != m["_id"] or r is None:
                            key = tid
                            if key not in seen:
                                seen.add(key)
                                out_calls.append({"to": tid, "line": call["l"]})
                    continue
                st = simple_type(ttype) if ttype else ""
                if st in NOTABLE and name not in ("toString", "hashCode", "equals"):
                    ext.append({"kind": NOTABLE[st], "type": st, "call": name, "target": call.get("s"),
                                "line": call["l"]})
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
                v = named_arg(a[1], "topics") or named_arg(a[1], "queues") or named_arg(a[1], "destination") \
                    or named_arg(a[1], "value") or a[1]
                return {"kind": TRIGGERS[a[0]], "detail": v or ""}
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
                           "methods": [m["_id"] for m in meth_by_cls[fq]], "hash": c["hash"], "feign": feign}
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
            "endpoints": sum(1 for m in out_methods.values() if m.get("endpoint"))}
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
    if prev:
        print("Changes since last scan: %d new classes, %d removed classes, %d new / %d changed / %d removed functions."
              % (len(changes["addedClasses"]), len(changes["removedClasses"]), len(changes["added"]),
                 len(changes["changed"]), len(changes["removed"])))
    print("Wrote " + data_p)


if __name__ == "__main__":
    main()

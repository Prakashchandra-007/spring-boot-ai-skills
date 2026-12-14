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
import sys
from typing import List, Optional

from code_map.scanner import ScanError, ScanOptions, scan


def parse_arguments(argv: Optional[List[str]] = None) -> ScanOptions:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root")
    parser.add_argument("--group-by", default="auto", choices=["auto", "package", "name"])
    parser.add_argument("--base-package", default=None)
    parser.add_argument("--snippet-lines", type=int, default=80)
    parser.add_argument("--no-snippets", action="store_true")
    parser.add_argument("--include-tests", action="store_true")
    parser.add_argument(
        "--beans",
        default=None,
        help="optional JSON from Spring Boot Actuator /actuator/beans, "
        "to resolve which implementation is injected where",
    )
    parser.add_argument(
        "--exclude",
        default="",
        help="comma-separated texts; files whose path contains any of them are skipped, e.g. generated,legacy-batch",
    )
    args = parser.parse_args(argv)
    return ScanOptions(
        root=args.root,
        group_by=args.group_by,
        base_package=args.base_package,
        snippet_lines=args.snippet_lines,
        include_snippets=not args.no_snippets,
        include_tests=args.include_tests,
        beans_file=args.beans,
        exclude=[part.strip() for part in args.exclude.split(",") if part.strip()],
    )


def main(argv: Optional[List[str]] = None) -> None:
    try:
        scan(parse_arguments(argv))
    except ScanError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

"""Run scan.py on a copy of a fixture project and return its output in a comparable form.

Used by the golden-output tests and by ``update_golden.py``. Every scenario copies the fixture into a
fresh temporary folder, so the fixtures in the repository are never written to.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
REPO_DIR = SKILL_DIR.parent.parent
SCAN_SCRIPT = SKILL_DIR / "scripts" / "scan.py"
FIXTURES_DIR = TESTS_DIR / "fixtures"
GOLDEN_DIR = TESTS_DIR / "golden"
EDGE_PROJECT = FIXTURES_DIR / "edge-project"
DEMO_SHOP = REPO_DIR / "examples" / "demo-shop"

TIME_PLACEHOLDER = "<time>"
ROOT_PLACEHOLDER = "<root>"
FIXTURES_PLACEHOLDER = "<fixtures>"


class Scenario(NamedTuple):
    """One golden-output case: which project to scan, with which options, and what to edit between scans."""

    name: str
    project: Path
    args: List[str]
    edit_between_scans: Optional[Callable[[Path], None]] = None


def edit_edge_project(root: Path) -> None:
    """Change the edge project so the second scan sees an added, a changed and a removed class."""
    service = root / "orders-service/src/main/java/com/edge/orders/service/StandardOrderService.java"
    text = service.read_text(encoding="utf-8")
    service.write_text(text.replace("this.audit(order);", "audit(order);\n        audit(order);"), encoding="utf-8")
    (root / "orders-service/src/main/java/com/edge/orders/support/Outer.java").unlink()
    new_class = root / "orders-service/src/main/java/com/edge/orders/service/RefundService.java"
    new_class.write_text(
        "package com.edge.orders.service;\n\n"
        "import org.springframework.stereotype.Service;\n\n"
        "@Service\npublic class RefundService {\n"
        "    private final OrderService orders;\n\n"
        "    public RefundService(OrderService orders) {\n        this.orders = orders;\n    }\n\n"
        "    public void refund(Long id) {\n        orders.cancel(id);\n    }\n}\n",
        encoding="utf-8",
    )


SCENARIOS = [
    Scenario("demo-shop", DEMO_SHOP, []),
    Scenario("edge-project", EDGE_PROJECT, [], edit_edge_project),
    Scenario(
        "edge-project-options",
        EDGE_PROJECT,
        [
            "--include-tests",
            "--no-snippets",
            "--group-by",
            "name",
            "--exclude",
            "support,billing",
            "--beans",
            str(FIXTURES_DIR / "beans.json"),
        ],
    ),
    Scenario("edge-project-short-snippets", EDGE_PROJECT, ["--snippet-lines", "3", "--base-package", "com.edge"]),
]


def normalise(value: Any, root: str) -> Any:
    """Replace the scan time and the temporary project path so two runs can be compared byte for byte."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("scannedAt", "at", "since", "lastCheck") and isinstance(item, str):
                out[key] = TIME_PLACEHOLDER
            else:
                out[key] = normalise(item, root)
        return out
    if isinstance(value, list):
        return [normalise(item, root) for item in value]
    if isinstance(value, str):
        return value.replace(root, ROOT_PLACEHOLDER).replace(str(FIXTURES_DIR), FIXTURES_PLACEHOLDER)
    return value


def run_scan(project: Path, args: List[str], script: Path = SCAN_SCRIPT) -> subprocess.CompletedProcess:
    """Run scan.py on ``project`` and fail loudly if it does not exit cleanly."""
    result = subprocess.run(
        [sys.executable, str(script), str(project), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError("scan.py failed:\n" + result.stdout + result.stderr)
    return result


def read_outputs(project: Path) -> Dict[str, Any]:
    """Load data.json and history.json written by a scan."""
    out_dir = project / ".project-map"
    with open(out_dir / "data.json", encoding="utf-8") as handle:
        data = json.load(handle)
    with open(out_dir / "history.json", encoding="utf-8") as handle:
        history = json.load(handle)
    return {"data": data, "history": history}


def run_scenario(scenario: Scenario, script: Path = SCAN_SCRIPT) -> Dict[str, Any]:
    """Scan a fresh copy of the scenario's project (twice when it edits files) and return normalised output."""
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / scenario.project.name
        shutil.copytree(scenario.project, project, ignore=shutil.ignore_patterns(".project-map"))
        result: Dict[str, Any] = {}
        first = run_scan(project, scenario.args, script)
        result["first"] = read_outputs(project)
        result["first"]["stdout"] = first.stdout
        if scenario.edit_between_scans is not None:
            scenario.edit_between_scans(project)
            second = run_scan(project, scenario.args, script)
            result["second"] = read_outputs(project)
            result["second"]["stdout"] = second.stdout
        return normalise(result, str(project))


def golden_path(scenario: Scenario) -> Path:
    return GOLDEN_DIR / (scenario.name + ".json")


def dump(value: Any) -> str:
    """Stable, readable JSON so golden files diff well in review."""
    return json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n"

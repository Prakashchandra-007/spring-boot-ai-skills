"""Build the map pages the viewer test opens: the demo shop, and the edge-case fixture after a second scan.

Usage: python3 build_pages.py <output folder>

Writes demo-shop.html and edge-project.html. The fixtures are copied to a temporary folder first, so the
repository is never written to.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scan_runner import DEMO_SHOP, EDGE_PROJECT, SCAN_SCRIPT, edit_edge_project, run_scan

BUILD_SCRIPT = SCAN_SCRIPT.parent / "build.py"


def main() -> None:
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for source, edit in ((DEMO_SHOP, None), (EDGE_PROJECT, edit_edge_project)):
            project = Path(tmp) / source.name
            shutil.copytree(source, project)
            run_scan(project, [])
            if edit is not None:
                edit(project)
                run_scan(project, [])
            subprocess.run([sys.executable, str(BUILD_SCRIPT), str(project)], check=True, capture_output=True)
            shutil.copy(project / ".project-map" / "project-map.html", output / (source.name + ".html"))


if __name__ == "__main__":
    main()

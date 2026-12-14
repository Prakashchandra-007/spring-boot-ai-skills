"""Build the map pages the viewer test opens.

Usage: python3 build_pages.py <output folder>

Writes demo-shop.html, edge-project.html (after a second scan, so it has changes) and two-way.html, a
small project whose two modules call each other. The projects are copied or written to a temporary
folder first, so the repository is never written to.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scan_runner import DEMO_SHOP, EDGE_PROJECT, SCAN_SCRIPT, edit_edge_project, run_scan
from support import write_project

BUILD_SCRIPT = SCAN_SCRIPT.parent / "build.py"

# Orders calls Billing and Billing calls Orders back, so in each module's view the other module's class is
# drawn on both sides: as a caller and as something called.
TWO_WAY = {
    "src/main/java/com/two/TwoApplication.java": """
        package com.two;
        @SpringBootApplication public class TwoApplication { }
    """,
    "src/main/java/com/two/orders/OrderService.java": """
        package com.two.orders;
        import com.two.billing.BillingService;
        @Service public class OrderService {
            private final BillingService billing;
            public void place(Long id) { billing.charge(id); }
            public String status(Long id) { return "PAID"; }
        }
    """,
    "src/main/java/com/two/orders/OrderController.java": """
        package com.two.orders;
        @RestController public class OrderController {
            private final OrderService orders;
            @PostMapping("/orders") public void place() { orders.place(1L); }
        }
    """,
    "src/main/java/com/two/billing/BillingService.java": """
        package com.two.billing;
        import com.two.orders.OrderService;
        @Service public class BillingService {
            private final OrderService orders;
            public void charge(Long id) { orders.status(id); }
        }
    """,
}


def main() -> None:
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        two_way = Path(tmp) / "two-way"
        write_project(two_way, TWO_WAY)
        for source, edit in ((DEMO_SHOP, None), (EDGE_PROJECT, edit_edge_project), (two_way, None)):
            project = Path(tmp) / "pages" / source.name
            shutil.copytree(source, project)
            run_scan(project, [])
            if edit is not None:
                edit(project)
                run_scan(project, [])
            subprocess.run([sys.executable, str(BUILD_SCRIPT), str(project)], check=True, capture_output=True)
            shutil.copy(project / ".project-map" / "project-map.html", output / (source.name + ".html"))


if __name__ == "__main__":
    main()

"""Regenerate the golden output files from the current scan.py.

Run this only when a change to the scanner's output is intended, and review the diff of
tests/golden/ in the same commit:

    python3 tests/update_golden.py [path/to/scan.py]

The optional argument records the output of another scanner version (used to record the
original scanner's output before the refactor).
"""

from __future__ import annotations

import sys
from pathlib import Path

from scan_runner import GOLDEN_DIR, SCAN_SCRIPT, SCENARIOS, dump, golden_path, run_scenario


def main() -> None:
    script = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else SCAN_SCRIPT
    GOLDEN_DIR.mkdir(exist_ok=True)
    for scenario in SCENARIOS:
        golden_path(scenario).write_text(dump(run_scenario(scenario, script)), encoding="utf-8")
        print("wrote", golden_path(scenario))


if __name__ == "__main__":
    main()

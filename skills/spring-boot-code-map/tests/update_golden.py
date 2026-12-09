"""Regenerate the golden output files from the current scan.py.

Run this only when a change to the scanner's output is intended, and review the diff of
tests/golden/ in the same commit:

    python3 tests/update_golden.py
"""

from __future__ import annotations

from scan_runner import GOLDEN_DIR, SCENARIOS, dump, golden_path, run_scenario


def main() -> None:
    GOLDEN_DIR.mkdir(exist_ok=True)
    for scenario in SCENARIOS:
        golden_path(scenario).write_text(dump(run_scenario(scenario)), encoding="utf-8")
        print("wrote", golden_path(scenario))


if __name__ == "__main__":
    main()

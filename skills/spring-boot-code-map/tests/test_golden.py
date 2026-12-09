"""End-to-end tests: scan.py must produce exactly the recorded output for every fixture scenario.

The golden files were recorded from the original single-file scan.py before the refactor, so these
tests prove the refactor kept behaviour. Intended output changes regenerate them with
``python3 tests/update_golden.py`` and show up as a reviewable diff.
"""

from __future__ import annotations

import json
import unittest

from scan_runner import SCENARIOS, dump, golden_path, run_scenario


class GoldenOutputTest(unittest.TestCase):
    def test_every_scenario_matches_its_golden_file(self) -> None:
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario.name):
                expected = golden_path(scenario).read_text(encoding="utf-8")
                actual = dump(run_scenario(scenario))
                if actual != expected:
                    self.assertEqual(json.loads(expected), json.loads(actual))
                    self.fail("same data, different formatting: " + scenario.name)


if __name__ == "__main__":
    unittest.main()

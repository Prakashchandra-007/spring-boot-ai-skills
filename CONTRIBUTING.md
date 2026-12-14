# Contributing

Bug reports and pull requests are welcome. Most useful are Java or Spring patterns from real code that the
scanner reads wrongly: a missing call, a wrong implementation, an endpoint with the wrong path.

## Reporting a scanner problem

Include:

- the smallest Java snippet that shows it (a class or two is usually enough; rename anything confidential),
- what the map shows, and what you expected,
- the command you ran and the scanner version (`parser` in `.project-map/data.json`).

## Working on the code map scripts

The scripts need only Python 3.8 or later and its standard library. Everything below runs from
`skills/spring-boot-code-map`.

```bash
python3 -m unittest discover -s tests        # unit tests and golden-output tests
pip install ruff==0.16.9 mypy==2.3.1           # development tools only, same versions as CI
ruff check . && ruff format --check .
mypy --strict scripts/code_map scripts/scan.py scripts/describe.py scripts/build.py
```

If you change `assets/viewer.html`, also run the browser test (Node 18+):

```bash
cd tests/viewer && npm install && npx playwright install chromium && npm test
```

CI runs the tests on Python 3.8 and 3.13, the linters on 3.13 and the browser test on Chromium, for every
change under `skills/spring-boot-code-map` or `examples/demo-shop`.

Layout:

- `scripts/scan.py`, `describe.py`, `build.py` are thin command lines. The logic is in `scripts/code_map/`,
  one module per step; the [skill README](skills/spring-boot-code-map/README.md) has a table of them.
- `tests/fixtures/edge-project` is a small two-service project made of parser edge cases. Add a case there
  (or a unit test next to the code it exercises) with every parser fix.
- `tests/viewer/` builds the page for the demo shop, the fixture project and a small two-module project,
  checks every view in a browser and clicks through the main interactions.
- `tests/golden/` holds the expected `data.json`, `history.json` and console output for the demo shop and the
  fixture project.

### Changing the scan output

`data.json` is read by `describe.py`, `build.py` and `assets/viewer.html`, so its field names are a contract.
If you change what the scanner writes:

1. run `python3 tests/update_golden.py`,
2. read the golden diff and check every changed line is intended,
3. commit the golden files with the code change, so reviewers see exactly what moved,
4. bump `PARSER_VERSION` in `code_map/scanner.py` if old caches or maps should not be mixed with new ones,
   and add a line to [CHANGELOG.md](CHANGELOG.md).

### Style

- Standard library only, no network access: the scripts run inside company networks on private code.
- The page (`assets/viewer.html`) stays one file with no libraries and no build step, so it opens offline
  from disk. Keep markup in small functions, styles in the stylesheet (inline styles only for data-driven
  colours), and check a change in the browser test.
- Descriptive names and type hints on everything in `code_map/` (`mypy --strict` passes).
- Comments say why, not what. A known limit of the parser gets a test that pins it, so a fix shows up as a
  test change.
